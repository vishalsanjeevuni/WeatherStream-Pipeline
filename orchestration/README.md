# Orchestration: the nightly run in Airflow

Status: written and checked offline (ruff, unit tests, the DAG import test, `docker compose config` and an image build, all in CI). Not yet run against AWS or Snowflake.

## What it does

Airflow 3.4 runs on your machine in Docker. One DAG, `weatherstream_daily`, runs every night at 23:00 UTC (6 PM in Toronto in winter):

```
copy_and_check_raw  ->  copy_into_landing  ->  dbt_build  ->  prune_landing
```

| Task | What it runs | Runs as |
|---|---|---|
| `copy_and_check_raw` | `python -m ingestion` (week 2) for the station list and the newest two years: yesterday's year and the one before | AWS role `weatherstream-ingest` |
| `copy_into_landing` | `warehouse/load/02_copy_into_landing.sql` (week 3) | Snowflake role `WEATHERSTREAM_LOADER` |
| `dbt_build` | `dbt build` in `warehouse/`: seeds, the staging `MERGE`, the star schema and every test | Snowflake role `WEATHERSTREAM_TRANSFORMER` |
| `prune_landing` | `warehouse/load/03_prune_landing.sql`: deletes older copies of each year from landing | Snowflake role `WEATHERSTREAM_LOADER` |

Why two years: NOAA rewrites every yearly file each day, and late reports keep arriving long after a year ends. On Jan 1, 2027 the 2026 file was 144 MB against 165 MB for 2025. Yesterday's year decides, because on Jan 1 the new year's file does not exist yet.

| File | What it holds |
|---|---|
| `dags/weatherstream_daily.py` | The DAG: schedule, retries, the four tasks and their order |
| `steps.py` | The work behind each task, as plain functions |
| `tests/` | The DAG import test and unit tests. No Airflow server, AWS or Snowflake needed |
| `Dockerfile` | The official Airflow image plus boto3, the Snowflake connector and dbt (in its own virtual environment) |
| `docker-compose.yml` | Postgres, the API server (web UI), the scheduler and the DAG processor |
| `.env.example` | The settings to copy into `.env` |

## Safe reruns

Running the same day twice leaves the same row counts, because every step skips what it already did:

1. The run's date is the `ingest_date`. A file that already passed its checks for that date is not copied again.
2. Snowflake remembers which files `COPY INTO` loaded into each table and skips them.
3. The staging `MERGE` finds nothing newer than what it holds and changes 0 rows.
4. The prune finds one copy per year and deletes nothing.

## Failures and alerts

- A file that fails its checks moves to `quarantine/` and the task fails at once, without retries: a retry would give the same answer.
- Any other failure, such as a network error, retries twice, after 2 and then 4 minutes.
- After the last try, `send_failure_alert` publishes to the SNS topic from `infra/terraform/alerts.tf`, and SNS emails you the task, the run date, the error and a link to the log. The tasks after it do not run.

## Run it

Before you start: the week 2 and 3 steps work on your machine (the `weatherstream-ingest` AWS profile and the Snowflake key pair), and `infra/terraform` is applied with `alerts.tf` and its email confirmed. Docker Desktop needs about 4 GB of memory.

**1. Settings.** From the repo root:

```bash
cp orchestration/.env.example orchestration/.env
echo "AIRFLOW_UID=$(id -u)" >> orchestration/.env
echo "AIRFLOW__API_AUTH__JWT_SECRET=$(openssl rand -hex 32)" >> orchestration/.env
mkdir -p orchestration/logs
```

Then edit `orchestration/.env`: the bucket and topic from `terraform output` in `infra/terraform`, the same Snowflake organization, account and login name you use for dbt, and the full path to your key file.

**2. Start Airflow.** The first build takes a few minutes.

```bash
docker compose -f orchestration/docker-compose.yml up -d --build
docker compose -f orchestration/docker-compose.yml ps
```

Success: `airflow-init` has exited with code 0, and `airflow-apiserver` shows `healthy`.

**3. Run the DAG.** Open http://localhost:8080. `weatherstream_daily` should be listed with no import errors. Unpause it, then press Trigger and leave `years` empty. Success: all four tasks turn green.

**4. Stop it** when you are done. Postgres keeps Airflow's history in a Docker volume.

```bash
docker compose -f orchestration/docker-compose.yml down
```

## Back-fill

Trigger the DAG with the years to copy, for example `{"years": [2024]}`. Older years are copied only this way.

## Known limits

- **It runs only while Docker does.** Catch-up is off, so nights missed while the laptop was off are not run later. Nothing is lost: the next copy of each file holds every day. Nothing alerts while Airflow is down either; `dbt source freshness` warns once the newest load is 36 hours old.
- **The AWS folder is mounted read-only.** If your personal profile signs in with AWS SSO, run `aws sso login` on your machine before a run, because the container cannot refresh the token.
- **The station list is not pruned.** It is small, and dropping old copies would remove stations that left NOAA's list from `dim_station`.

## Cost

Airflow itself runs on your machine and costs nothing. Each run copies about 150 to 300 MB of NOAA files into the raw zone, which keeps them 90 days (under $1 a month of S3 storage once full), and reads each copy back once for its checks, inside AWS's 100 GB a month of free transfer out. Snowflake uses the X-Small warehouse for a few minutes. SNS includes 1,000 emails a month at no charge.
