# Ingestion: NOAA GHCN-Daily into the S3 raw zone

Status: first run against AWS on Dec 30, 2026, with the station list (133,041 rows) and 2025 (36,431,093 rows). Unit tested against a fake S3 (moto).

## What it does

`python -m ingestion` copies files from NOAA's public bucket (`s3://noaa-ghcn-pds`) into the raw zone and checks each one before Snowflake can see it.

1. Copies `ghcnd-stations.txt` and each requested year (`csv.gz/by_year/YYYY.csv.gz`) to `incoming/`, which Snowflake cannot read. The copy runs inside S3, nothing is downloaded. A file that already passed for that date is skipped.
2. Streams each copy back, unzips it on the fly and runs the checks in `checks.py`:
   - the file is complete: it unzips to the end and is valid UTF-8
   - the first line is a header only if `--expect-header` is set
   - every row has the 8 contract columns, without quotes, a well-formed station ID (11 letters, digits, hyphens or underscores) and element code, and a whole-number value
   - every date is a real day inside the file's year
   - the file has rows, and at least 90% as many as the last good copy of the same year
   - all five kept elements (TMAX, TMIN, PRCP, SNOW, SNWD) are present
3. A file that passes moves to a new `ingest_date=` prefix under `ghcn/`, where Snowflake reads, with its report next to it (`2025.csv.gz.checks.json`). A file that fails moves to `quarantine/ingest_date=.../` with its report, and the run stops with exit code 1.

| File | What it holds |
|---|---|
| `__main__.py` | Command line and the order of steps |
| `checks.py` | The data contract and the checks. No AWS code, so it is easy to test |
| `raw_zone.py` | S3 keys, copy, stream, accept, quarantine and reports |
| `tests/` | Unit tests for the checks, and end-to-end tests against moto |

## Run the tests (no AWS needed)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r ingestion/requirements-dev.txt
ruff check ingestion
pytest ingestion/tests
```

## Run it against AWS

Run it as the `weatherstream-ingest` role that `infra/terraform` creates. It can read NOAA's bucket and write only to `incoming/`, `ghcn/` and `quarantine/` in the raw bucket. Add a profile to `~/.aws/config` that assumes it from your own profile:

```ini
[profile weatherstream-ingest]
role_arn       = <ingest_role_arn from terraform output>
source_profile = <your personal profile>
region         = us-east-1
```

Then back-fill one year:

```bash
pip install -r ingestion/requirements.txt
AWS_PROFILE=weatherstream-ingest python -m ingestion --raw-bucket <raw_bucket_name> --year 2025
```

Options: `--year` can repeat, `--ingest-date YYYY-MM-DD` replays a past run date (a future date is refused), `--expect-header` says the yearly files start with a header row (use it together with `ghcn_csv_skip_header = 1` in `infra/snowflake`), `--skip-stations` copies only yearly files, and `--noaa-prefix` changes where the yearly files are read from in NOAA's bucket.

## Cost

The copy from NOAA runs inside S3 in `us-east-1`. The checks read each copy back once to your machine, which counts as data transfer out of AWS. AWS includes 100 GB a month of free transfer out per account, well above what a few yearly files need.
