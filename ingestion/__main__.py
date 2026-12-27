"""Copy GHCN-Daily files into the raw zone and check them before load.

    python -m ingestion --raw-bucket <bucket> --year 2025
    python -m ingestion --raw-bucket <bucket> --year 2023 --year 2024 --year 2025

For each run date it copies the station list, then each requested year, from
NOAA's public bucket into incoming/, where Snowflake cannot read, and checks it.
A file that passes moves to ghcn/ under a new ingest_date= prefix. A file that
fails moves to quarantine/ and the run stops with exit code 1, so Airflow
(week 4) can mark the task failed and send the alert.

AWS credentials come from the usual boto3 chain, for example
AWS_PROFILE=weatherstream-ingest (see ingestion/README.md).
"""

import argparse
import logging
import sys
from datetime import UTC, date, datetime

import boto3

from ingestion import checks, raw_zone

log = logging.getLogger("ingestion")


def finish(s3, raw_bucket: str, raw_key: str, report: checks.CheckReport) -> bool:
    """Move a passing file to ghcn/ and a failing one to quarantine/."""
    if report.passed:
        raw_zone.accept(s3, raw_bucket, raw_key, report)
        log.info("PASS %s: %s rows", raw_key, f"{report.rows:,}")
        return True
    target = raw_zone.quarantine(s3, raw_bucket, raw_key, report)
    log.error("FAIL %s, moved to %s", raw_key, target)
    for error in report.errors:
        log.error("  %s", error)
    return False


def fetch(s3, source_key: str, raw_bucket: str, raw_key: str) -> str | None:
    """Copy one NOAA file to incoming/ and return its key there, or None if this
    date's copy already passed its checks and sits in ghcn/."""
    if raw_zone.object_exists(s3, raw_bucket, raw_key):
        log.info("Already checked for this date: %s", raw_key)
        return None
    incoming_key = raw_zone.incoming_key(raw_key)
    copied = raw_zone.copy_from_noaa(s3, source_key, raw_bucket, incoming_key)
    log.info("%s %s", "Copied" if copied else "Already copied, checking again:", incoming_key)
    return incoming_key


def ingest_stations(s3, raw_bucket: str, ingest_date: date) -> bool:
    raw_key = raw_zone.stations_key(ingest_date)
    incoming_key = fetch(s3, raw_zone.NOAA_STATIONS_KEY, raw_bucket, raw_key)
    if incoming_key is None:
        return True
    with raw_zone.open_lines(s3, raw_bucket, incoming_key) as lines:
        report = checks.check_stations_file(lines, file=f"s3://{raw_bucket}/{raw_key}")
    return finish(s3, raw_bucket, raw_key, report)


def ingest_year(
    s3,
    raw_bucket: str,
    year: int,
    ingest_date: date,
    noaa_prefix: str = raw_zone.NOAA_YEAR_PREFIX,
    min_row_ratio: float = checks.DEFAULT_MIN_ROW_RATIO,
    expect_header: bool = False,
) -> bool:
    raw_key = raw_zone.year_key(ingest_date, year)
    incoming_key = fetch(s3, raw_zone.noaa_year_key(year, noaa_prefix), raw_bucket, raw_key)
    if incoming_key is None:
        return True

    previous = raw_zone.previous_row_count(s3, raw_bucket, year, before=ingest_date)
    with raw_zone.open_lines(s3, raw_bucket, incoming_key) as lines:
        report = checks.check_year_file(
            lines,
            year=year,
            file=f"s3://{raw_bucket}/{raw_key}",
            previous_rows=previous,
            min_row_ratio=min_row_ratio,
            expect_header=expect_header,
        )
    return finish(s3, raw_bucket, raw_key, report)


def run(
    s3,
    raw_bucket: str,
    years: list[int],
    ingest_date: date,
    include_stations: bool = True,
    noaa_prefix: str = raw_zone.NOAA_YEAR_PREFIX,
    min_row_ratio: float = checks.DEFAULT_MIN_ROW_RATIO,
    expect_header: bool = False,
) -> int:
    """Run the whole ingestion. Returns the process exit code: 0 or 1."""
    try:
        if include_stations and not ingest_stations(s3, raw_bucket, ingest_date):
            return 1
        for year in years:
            if not ingest_year(
                s3, raw_bucket, year, ingest_date, noaa_prefix, min_row_ratio, expect_header
            ):
                return 1  # stop at the first bad file, as the design says
    except FileNotFoundError as error:
        log.error("%s", error)
        return 1
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    today = datetime.now(UTC).date()
    parser = argparse.ArgumentParser(prog="python -m ingestion", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--raw-bucket",
        required=True,
        help="raw zone bucket name (Terraform output raw_bucket_name)",
    )
    parser.add_argument(
        "--year", type=int, action="append", required=True, help="year to copy; repeat for several"
    )
    parser.add_argument(
        "--ingest-date",
        type=date.fromisoformat,
        default=today,
        help="run date for the ingest_date= prefix, YYYY-MM-DD (default: today in UTC)",
    )
    parser.add_argument("--skip-stations", action="store_true", help="copy only the yearly files")
    parser.add_argument(
        "--noaa-prefix", default=raw_zone.NOAA_YEAR_PREFIX, help="NOAA key prefix for yearly files"
    )
    parser.add_argument("--min-row-ratio", type=float, default=checks.DEFAULT_MIN_ROW_RATIO)
    parser.add_argument(
        "--expect-header",
        action="store_true",
        help="yearly files start with a header row; use with ghcn_csv_skip_header = 1",
    )
    args = parser.parse_args(argv)

    for year in args.year:
        if not 1763 <= year <= today.year:  # GHCN-Daily starts in 1763
            parser.error(f"--year {year} is outside 1763 to {today.year}")
    if args.ingest_date > today:  # it would count as the newest copy until that day
        parser.error(f"--ingest-date {args.ingest_date} is in the future (today is {today} UTC)")
    return args


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args(argv)
    # us-east-1 is where both NOAA's bucket and the raw zone live.
    s3 = boto3.client("s3", region_name="us-east-1")
    return run(
        s3,
        raw_bucket=args.raw_bucket,
        years=sorted(set(args.year)),
        ingest_date=args.ingest_date,
        include_stations=not args.skip_stations,
        noaa_prefix=args.noaa_prefix,
        min_row_ratio=args.min_row_ratio,
        expect_header=args.expect_header,
    )


if __name__ == "__main__":
    sys.exit(main())
