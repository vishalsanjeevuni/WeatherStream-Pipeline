"""End-to-end tests of python -m ingestion against moto's fake S3.

moto replaces AWS inside the test process: the buckets below exist only in
memory, and the fake credentials make sure nothing can reach a real account.
"""

import gzip
import json
from datetime import date

import boto3
import pytest
from moto import mock_aws

from ingestion.__main__ import run
from ingestion.raw_zone import NOAA_BUCKET, previous_row_count
from ingestion.tests.test_checks import GOOD_ROWS, STATIONS

RAW_BUCKET = "test-raw-bucket"
DAY_1 = date(2026, 12, 28)
DAY_2 = date(2026, 12, 29)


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
    client.put_object(
        Bucket=NOAA_BUCKET,
        Key="csv.gz/by_year/2025.csv.gz",
        Body=gzip.compress("".join(year_rows).encode()),
    )
    client.put_object(Bucket=NOAA_BUCKET, Key="ghcnd-stations.txt", Body="".join(STATIONS).encode())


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
