"""Moves files between NOAA's public bucket and the raw zone in S3.

Raw zone layout (docs/v2-design.md):

    s3://<raw-bucket>/incoming/by_year/ingest_date=YYYY-MM-DD/YYYY.csv.gz
    s3://<raw-bucket>/incoming/stations/ingest_date=YYYY-MM-DD/ghcnd-stations.txt
    s3://<raw-bucket>/ghcn/by_year/ingest_date=YYYY-MM-DD/YYYY.csv.gz
    s3://<raw-bucket>/ghcn/stations/ingest_date=YYYY-MM-DD/ghcnd-stations.txt
    s3://<raw-bucket>/quarantine/ingest_date=YYYY-MM-DD/<file>

A new copy lands in incoming/, which Snowflake cannot read, and is checked there.
Only a file that passes moves to ghcn/, where Snowflake reads. A file that fails
moves to quarantine/.

Every file that passes the checks gets its check report next to it, for
example .../2025.csv.gz.checks.json. The next run reads that report to compare
row counts. COPY INTO must load only *.csv.gz files so it skips the reports.

All functions take a boto3 S3 client as their first argument, so the tests can
pass one that talks to moto's fake S3 instead of AWS.
"""

import gzip
import io
import json
from contextlib import contextmanager
from datetime import date

from botocore.exceptions import ClientError

from ingestion.checks import CheckReport

NOAA_BUCKET = "noaa-ghcn-pds"
# Confirmed against the real 2025 file on Dec 27, 2026. NOAA's AWS readme shows
# csv.gz/YYYY.csv.gz without by_year/, which does not return a gzip file.
NOAA_YEAR_PREFIX = "csv.gz/by_year/"
NOAA_STATIONS_KEY = "ghcnd-stations.txt"


def noaa_year_key(year: int, prefix: str = NOAA_YEAR_PREFIX) -> str:
    return f"{prefix}{year}.csv.gz"


def year_key(ingest_date: date, year: int) -> str:
    return f"ghcn/by_year/ingest_date={ingest_date.isoformat()}/{year}.csv.gz"


def stations_key(ingest_date: date) -> str:
    return f"ghcn/stations/ingest_date={ingest_date.isoformat()}/{NOAA_STATIONS_KEY}"


def report_key(key: str) -> str:
    return f"{key}.checks.json"


def incoming_key(raw_key: str) -> str:
    """ghcn/by_year/ingest_date=D/2025.csv.gz -> incoming/by_year/ingest_date=D/2025.csv.gz"""
    return f"incoming/{raw_key.removeprefix('ghcn/')}"


def quarantine_key(raw_key: str) -> str:
    """ghcn/by_year/ingest_date=D/2025.csv.gz -> quarantine/ingest_date=D/2025.csv.gz"""
    _, _, ingest_date_part, file_name = raw_key.split("/")
    return f"quarantine/{ingest_date_part}/{file_name}"


def object_exists(s3, bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
    except ClientError as error:
        if error.response["Error"]["Code"] in ("404", "NoSuchKey"):
            return False
        raise
    return True


def copy_from_noaa(s3, source_key: str, raw_bucket: str, target_key: str) -> bool:
    """Copy one NOAA file into the raw bucket. Returns False if it was already there.

    The copy happens inside S3 (no download), and boto3 switches to a multipart
    copy for large files. A copy that is already there is never overwritten, so
    a rerun after an interrupted check reads exactly the bytes the first run copied.
    """
    if object_exists(s3, raw_bucket, target_key):
        return False
    if not object_exists(s3, NOAA_BUCKET, source_key):
        # For example a wrong --noaa-prefix, or a new year's file on January 1.
        raise FileNotFoundError(f"s3://{NOAA_BUCKET}/{source_key} does not exist")
    s3.copy({"Bucket": NOAA_BUCKET, "Key": source_key}, raw_bucket, target_key)
    return True


@contextmanager
def open_lines(s3, bucket: str, key: str):
    """Stream a raw file as text lines, unzipping .gz files on the fly."""
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        if key.endswith(".gz"):
            # Reads and unzips a chunk at a time, so a large file never sits in memory.
            stream = gzip.GzipFile(fileobj=body)
        else:
            # The stations file is plain text and small enough to read at once.
            stream = io.BytesIO(body.read())
        # Invalid UTF-8 raises an error, because Snowflake would refuse to load it.
        with io.TextIOWrapper(stream, encoding="utf-8", newline="") as text:
            yield text
    finally:
        body.close()


def write_report(s3, bucket: str, key: str, report: CheckReport) -> None:
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(report.to_dict(), indent=2).encode("utf-8"),
        ContentType="application/json",
    )


def previous_row_count(s3, raw_bucket: str, year: int, before: date) -> int | None:
    """Row count from the newest passing check report for this year, written by
    a run before `before`. None if there is no earlier copy."""
    suffix = f"/{year}.csv.gz.checks.json"
    newest_key = None
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=raw_bucket, Prefix="ghcn/by_year/"):
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.endswith(suffix):
                continue
            # Keys look like ghcn/by_year/ingest_date=2026-12-28/2026.csv.gz.checks.json,
            # and ISO dates sort correctly as text.
            ingest_date = key.split("/")[2].removeprefix("ingest_date=")
            if ingest_date < before.isoformat() and (newest_key is None or key > newest_key):
                newest_key = key
    if newest_key is None:
        return None
    body = s3.get_object(Bucket=raw_bucket, Key=newest_key)["Body"].read()
    return json.loads(body)["rows"]


def accept(s3, raw_bucket: str, raw_key: str, report: CheckReport) -> None:
    """Move a file that passed from incoming/ to ghcn/, where Snowflake reads.

    The report goes first, so a data file in ghcn/ always has a passing report
    beside it. If a run stops half way, the next one checks incoming/ again.
    """
    source = incoming_key(raw_key)
    write_report(s3, raw_bucket, report_key(raw_key), report)
    s3.copy({"Bucket": raw_bucket, "Key": source}, raw_bucket, raw_key)
    s3.delete_object(Bucket=raw_bucket, Key=source)


def quarantine(s3, raw_bucket: str, raw_key: str, report: CheckReport) -> str:
    """Move a file that failed from incoming/ to quarantine/ and save the report
    beside it. Returns the new key."""
    source = incoming_key(raw_key)
    target = quarantine_key(raw_key)
    s3.copy({"Bucket": raw_bucket, "Key": source}, raw_bucket, target)
    write_report(s3, raw_bucket, report_key(target), report)
    # An earlier run may have stopped inside accept(), after saving a passing
    # report. Without this, the next day would compare row counts with it.
    s3.delete_object(Bucket=raw_bucket, Key=report_key(raw_key))
    s3.delete_object(Bucket=raw_bucket, Key=source)
    return target
