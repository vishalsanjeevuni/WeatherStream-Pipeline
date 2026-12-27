"""End-to-end tests of python -m ingestion against moto's fake S3.

moto replaces AWS inside the test process: the buckets below exist only in
memory, and the fake credentials make sure nothing can reach a real account.
"""

import gzip
import json
from datetime import UTC, date, datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from ingestion import checks
from ingestion.__main__ import parse_args, run
from ingestion.raw_zone import NOAA_BUCKET, previous_row_count
from ingestion.tests.test_checks import GOOD_ROWS, HEADER, STATIONS

RAW_BUCKET = "test-raw-bucket"
DAY_1 = date(2026, 12, 28)
DAY_2 = date(2026, 12, 29)
DAY_3 = date(2026, 12, 30)


@pytest.fixture
def s3(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)

    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=NOAA_BUCKET)
        client.create_bucket(Bucket=RAW_BUCKET)
        # Versioning on, like the real raw bucket, so a test can see overwrites.
        client.put_bucket_versioning(
            Bucket=RAW_BUCKET, VersioningConfiguration={"Status": "Enabled"}
        )
        put_noaa_files(client, GOOD_ROWS)
        yield client


def put_noaa_files(client, year_rows):
    """Put a fake 2025.csv.gz and station list where NOAA keeps them."""
    put_noaa_year(client, gzip.compress("".join(year_rows).encode()))
    client.put_object(Bucket=NOAA_BUCKET, Key="ghcnd-stations.txt", Body="".join(STATIONS).encode())


def put_noaa_year(client, body):
    client.put_object(Bucket=NOAA_BUCKET, Key="csv.gz/by_year/2025.csv.gz", Body=body)


def keys(client, prefix=""):
    response = client.list_objects_v2(Bucket=RAW_BUCKET, Prefix=prefix)
    return sorted(item["Key"] for item in response.get("Contents", []))


def read_json(client, key):
    return json.loads(client.get_object(Bucket=RAW_BUCKET, Key=key)["Body"].read())


def test_good_run_copies_files_and_writes_reports(s3):
    assert run(s3, RAW_BUCKET, [2025], DAY_1) == 0

    assert keys(s3) == [
        "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz",
        "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz.checks.json",
        "ghcn/stations/ingest_date=2026-12-28/ghcnd-stations.txt",
        "ghcn/stations/ingest_date=2026-12-28/ghcnd-stations.txt.checks.json",
    ]
    report = read_json(s3, "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz.checks.json")
    assert report["passed"] is True
    assert report["rows"] == 6


def test_rerun_on_the_same_day_does_not_overwrite_the_copy(s3):
    run(s3, RAW_BUCKET, [2025], DAY_1)
    run(s3, RAW_BUCKET, [2025], DAY_1)

    versions = s3.list_object_versions(
        Bucket=RAW_BUCKET, Prefix="ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz"
    )["Versions"]
    data_versions = [v for v in versions if v["Key"].endswith(".csv.gz")]
    assert len(data_versions) == 1


def test_bad_file_is_quarantined_and_run_fails(s3):
    put_noaa_files(s3, [*GOOD_ROWS, "USW00094728,20240615,TMAX,250,,,W,\n"])

    assert run(s3, RAW_BUCKET, [2025], DAY_1) == 1

    # Gone from ghcn/, where Snowflake reads, and kept in quarantine/ with its report.
    assert keys(s3, "ghcn/by_year/") == []
    assert keys(s3, "quarantine/") == [
        "quarantine/ingest_date=2026-12-28/2025.csv.gz",
        "quarantine/ingest_date=2026-12-28/2025.csv.gz.checks.json",
    ]
    report = read_json(s3, "quarantine/ingest_date=2026-12-28/2025.csv.gz.checks.json")
    assert report["passed"] is False


def test_next_day_compares_with_the_previous_copy(s3):
    run(s3, RAW_BUCKET, [2025], DAY_1)
    assert previous_row_count(s3, RAW_BUCKET, 2025, before=DAY_2) == 6

    # NOAA's file drops from 6 rows to 3 overnight: the second run must fail.
    put_noaa_files(s3, GOOD_ROWS[:3])

    assert run(s3, RAW_BUCKET, [2025], DAY_2, include_stations=False) == 1
    report = read_json(s3, "quarantine/ingest_date=2026-12-29/2025.csv.gz.checks.json")
    assert report["previous_rows"] == 6
    assert any("previous copy of 2025" in error for error in report["errors"])


def test_missing_noaa_file_fails_without_copying_anything(s3):
    assert run(s3, RAW_BUCKET, [2024], DAY_1, include_stations=False) == 1

    assert keys(s3) == []


def test_previous_row_count_is_none_before_the_first_run(s3):
    assert previous_row_count(s3, RAW_BUCKET, 2025, before=DAY_1) is None


GOOD_GZIP = gzip.compress("".join(GOOD_ROWS).encode())


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(GOOD_GZIP[: len(GOOD_GZIP) // 2], id="truncated"),
        pytest.param(b"<html>Service unavailable</html>", id="not gzip"),
        pytest.param(GOOD_GZIP[:-8] + bytes(8), id="bad checksum"),
        pytest.param(GOOD_GZIP[:12] + b"\xff" * 20 + GOOD_GZIP[32:], id="damaged data"),
    ],
)
def test_unreadable_file_is_quarantined_and_next_run_gets_a_fresh_copy(s3, body):
    put_noaa_year(s3, body)

    assert run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False) == 1
    assert keys(s3) == [
        "quarantine/ingest_date=2026-12-28/2025.csv.gz",
        "quarantine/ingest_date=2026-12-28/2025.csv.gz.checks.json",
    ]

    put_noaa_year(s3, GOOD_GZIP)
    assert run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False) == 0


def test_invalid_utf8_in_a_yearly_file_is_quarantined(s3):
    # Snowflake refuses to load invalid UTF-8, so the checks must catch it first.
    bad_row = b"USW00094728,20250102,TMAX,80,\xe9,,W,2400\n"
    put_noaa_year(s3, gzip.compress("".join(GOOD_ROWS).encode() + bad_row))

    assert run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False) == 1
    assert keys(s3, "ghcn/") == []


def test_invalid_utf8_in_the_station_list_is_quarantined(s3):
    bad_line = b"SPW00000001  40.0000   -3.0000   10.1    A CORU\xd1A\n"
    body = "".join(STATIONS).encode() + bad_line
    s3.put_object(Bucket=NOAA_BUCKET, Key="ghcnd-stations.txt", Body=body)

    assert run(s3, RAW_BUCKET, [2025], DAY_1) == 1
    assert keys(s3, "ghcn/") == []


def test_interrupted_check_leaves_nothing_where_snowflake_reads(s3, monkeypatch):
    def connection_lost(*args, **kwargs):
        raise ConnectionError("laptop went to sleep")

    with monkeypatch.context() as patch:
        patch.setattr(checks, "check_year_file", connection_lost)
        with pytest.raises(ConnectionError):
            run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False)

    assert keys(s3, "ghcn/") == []

    # The rerun checks the bytes the first run copied, not NOAA's newer file.
    put_noaa_files(s3, GOOD_ROWS + GOOD_ROWS)
    assert run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False) == 0
    report = read_json(s3, "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz.checks.json")
    assert report["rows"] == 6
    assert keys(s3, "incoming/") == []


def test_interrupted_move_into_ghcn_finishes_on_the_rerun(s3):
    def fail_copy_into_ghcn(params, **kwargs):
        if "/ghcn/" in params["url_path"]:
            raise ConnectionError("connection lost")

    s3.meta.events.register("before-call.s3.CopyObject", fail_copy_into_ghcn)
    with pytest.raises(ConnectionError):
        run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False)
    s3.meta.events.unregister("before-call.s3.CopyObject", fail_copy_into_ghcn)

    assert run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False) == 0
    assert keys(s3) == [
        "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz",
        "ghcn/by_year/ingest_date=2026-12-28/2025.csv.gz.checks.json",
    ]


def test_quarantine_removes_an_earlier_passing_report(s3):
    run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False)
    # A run on day 2 saved its passing report, then stopped before the file moved.
    s3.put_object(
        Bucket=RAW_BUCKET,
        Key="ghcn/by_year/ingest_date=2026-12-29/2025.csv.gz.checks.json",
        Body=json.dumps({"rows": 3}),
    )
    put_noaa_files(s3, GOOD_ROWS[:3])

    assert run(s3, RAW_BUCKET, [2025], DAY_2, include_stations=False) == 1
    assert previous_row_count(s3, RAW_BUCKET, 2025, before=DAY_3) == 6


def test_header_appearing_overnight_is_quarantined(s3):
    run(s3, RAW_BUCKET, [2025], DAY_1, include_stations=False)
    put_noaa_files(s3, [HEADER, *GOOD_ROWS])

    assert run(s3, RAW_BUCKET, [2025], DAY_2, include_stations=False) == 1
    assert run(s3, RAW_BUCKET, [2025], DAY_2, include_stations=False, expect_header=True) == 0


def test_expect_header_flag():
    args = ["--raw-bucket", "b", "--year", "2025"]

    assert parse_args(args).expect_header is False
    assert parse_args([*args, "--expect-header"]).expect_header is True


def test_future_ingest_date_is_rejected():
    today = datetime.now(UTC).date()
    args = ["--raw-bucket", "b", "--year", "2025", "--ingest-date"]

    assert parse_args([*args, today.isoformat()]).ingest_date == today
    with pytest.raises(SystemExit):
        parse_args([*args, (today + timedelta(days=2)).isoformat()])
