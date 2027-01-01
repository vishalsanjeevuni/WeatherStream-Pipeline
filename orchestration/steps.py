"""The work behind each task of the weatherstream_daily DAG.

Plain functions, so they can be read and unit tested without Airflow running.
dags/weatherstream_daily.py only wires them together.

Settings come from environment variables that docker-compose.yml passes in from
orchestration/.env (see README.md). None of them is a secret. The one secret,
the Snowflake private key, is a file that Docker mounts into the container, and
only its path is in the environment.

boto3, the Snowflake connector and the ingestion code are imported inside the
functions that use them. Airflow parses the DAG file every few seconds, and
keeping heavy imports out of the top of the file keeps that parse fast.
"""

from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

# The repo is mounted read-only at /opt/weatherstream in the containers, so
# these paths point at the same files you edit on your machine.
REPO_ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE_DIR = REPO_ROOT / "warehouse"
COPY_INTO_LANDING_SQL = WAREHOUSE_DIR / "load" / "02_copy_into_landing.sql"
PRUNE_LANDING_SQL = WAREHOUSE_DIR / "load" / "03_prune_landing.sql"

FIRST_GHCN_YEAR = 1763  # GHCN-Daily starts in 1763, the same limit the ingestion uses
LOADER_ROLE = "WEATHERSTREAM_LOADER"


def require_env(name: str) -> str:
    """Return an environment variable, or fail with a message that says where to set it."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set. Add it to orchestration/.env (see .env.example).")
    return value


# --- copy_and_check_raw -------------------------------------------------------


def years_to_copy(run_date: date) -> list[int]:
    """The yearly files a nightly run copies: the year of the newest data, and the one before.

    NOAA rewrites every yearly file each day, and late reports keep arriving
    long after a year ends: on Jan 1, 2027 the 2026 file was 144 MB against
    165 MB for 2025. So last year's file still changes, and is copied too.

    The newest data in NOAA's files is at best from yesterday, so yesterday's
    year decides. A run on Jan 1 copies the two years before it, because the
    new year's file does not exist yet.
    """
    newest_data = run_date - timedelta(days=1)
    return [newest_data.year - 1, newest_data.year]


def choose_years(run_date: date, requested: list[int] | None) -> list[int]:
    """The years a run copies: the ones asked for when the run was triggered
    (a back-fill), otherwise the nightly default from years_to_copy()."""
    if not requested:
        return years_to_copy(run_date)
    years = sorted({int(year) for year in requested})
    for year in years:
        if not FIRST_GHCN_YEAR <= year <= run_date.year:
            raise ValueError(f"Year {year} is outside {FIRST_GHCN_YEAR} to {run_date.year}.")
    return years


def ingestion_args(raw_bucket: str, years: list[int], ingest_date: str) -> list[str]:
    """Command line arguments for python -m ingestion, the same ones you would type."""
    args = ["--raw-bucket", raw_bucket, "--ingest-date", ingest_date]
    for year in years:
        args += ["--year", str(year)]
    return args


def run_ingestion(years: list[int], ingest_date: str) -> int:
    """Run the week 2 ingestion in this process and return its exit code.

    0: every file passed its checks and sits in ghcn/, where Snowflake reads.
    1: a file failed its checks and was moved to quarantine/, or NOAA has no
       file for one of the years. The ingestion has already logged why.
    Refused arguments, such as a future date, raise ValueError. Any other
    problem, such as a network error, raises its own exception.
    """
    from ingestion.__main__ import main

    args = ingestion_args(require_env("RAW_BUCKET_NAME"), years, ingest_date)
    try:
        return main(args)
    except SystemExit as error:
        # argparse ends the process with exit code 2 when it refuses an
        # argument. Inside Airflow that would look like a crash and be retried.
        raise ValueError(f"python -m ingestion refused its arguments: {args}") from error


# --- copy_into_landing and prune_landing --------------------------------------


def snowflake_connect_args(role: str) -> dict:
    """Connection settings for the Snowflake connector: the same account, user and
    key pair that Terraform and dbt use (infra/snowflake/README.md)."""
    organization = require_env("SNOWFLAKE_ORGANIZATION_NAME")
    account = require_env("SNOWFLAKE_ACCOUNT_NAME")
    return {
        # As in your account URL, https://<org>-<account>.snowflakecomputing.com
        "account": f"{organization}-{account}",
        "user": require_env("SNOWFLAKE_USER"),
        # Key-pair sign-in: the connector reads the private key from the file
        # Docker mounts. No password exists anywhere.
        "authenticator": "SNOWFLAKE_JWT",
        "private_key_file": require_env("SNOWFLAKE_PRIVATE_KEY_FILE"),
        "role": role,
        "warehouse": "WEATHERSTREAM_WH",
        "database": "WEATHERSTREAM",
        # Shows up in Snowflake's query history, to tell Airflow's queries apart.
        "session_parameters": {"QUERY_TAG": "weatherstream-airflow"},
    }


def read_statements(path: Path) -> list[str]:
    """Split a .sql file into its statements, without the comments."""
    from snowflake.connector.util_text import split_statements

    with path.open(encoding="utf-8") as sql_file:
        return [sql for sql, _is_put_or_get in split_statements(sql_file, remove_comments=True)]


def run_sql_file(path: Path, role: str = LOADER_ROLE) -> list[dict]:
    """Run each statement of a .sql file in order, log what Snowflake answers,
    and return the answers. The first error stops the file and fails the task.

    For COPY INTO, Snowflake answers one row per file with its status and rows
    loaded, or a single row saying 0 files were processed. For DELETE, one row
    with the number of rows deleted.
    """
    import snowflake.connector

    results = []
    with (
        snowflake.connector.connect(**snowflake_connect_args(role)) as connection,
        connection.cursor() as cursor,
    ):
        for sql in read_statements(path):
            log.info("Running: %s", sql.splitlines()[0])
            cursor.execute(sql)
            columns = [column.name for column in cursor.description]
            for row in cursor.fetchall():
                answer = dict(zip(columns, row, strict=True))
                log.info("  %s", answer)
                results.append(answer)
    return results


# --- failure alerts -----------------------------------------------------------


def failure_alert(context) -> tuple[str, str]:
    """The subject and text of the email for a failed task."""
    ti = context["ti"]
    subject = f"WeatherStream: {ti.task_id} failed for {context['ds']}"
    text = "\n".join(
        [
            "The WeatherStream nightly run stopped.",
            "",
            f"DAG: {ti.dag_id}",
            f"Task: {ti.task_id}",
            f"Run date: {context['ds']}",
            f"Run: {ti.run_id}",
            f"Attempt: {ti.try_number}",
            f"Error: {context.get('exception')}",
            "",
            f"Log: {ti.log_url}",
        ]
    )
    # SNS refuses a subject longer than 100 characters.
    return subject[:100], text


def send_failure_alert(context, sns_client=None) -> None:
    """on_failure_callback for every task: email the failure through Amazon SNS.

    Airflow calls this once per failed task, after its last retry. The topic is
    alert_topic_arn from infra/terraform, and the message goes to every
    confirmed email subscription on it.
    """
    subject, text = failure_alert(context)
    topic_arn = os.environ.get("ALERT_SNS_TOPIC_ARN", "").strip()
    if not topic_arn:
        log.warning("ALERT_SNS_TOPIC_ARN is not set, so no alert was sent: %s", subject)
        return
    try:
        if sns_client is None:
            import boto3

            # The region is the fourth part of the ARN: arn:aws:sns:us-east-1:...
            sns_client = boto3.client("sns", region_name=topic_arn.split(":")[3])
        sns_client.publish(TopicArn=topic_arn, Subject=subject, Message=text)
        log.info("Sent the failure alert: %s", subject)
    except Exception:
        # A broken alert must never hide the failure it was reporting.
        log.exception("Could not send the failure alert: %s", subject)
