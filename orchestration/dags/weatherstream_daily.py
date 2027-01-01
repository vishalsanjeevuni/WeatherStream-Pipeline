"""weatherstream_daily: the nightly WeatherStream v2 run, from NOAA to the star schema.

    copy_and_check_raw >> copy_into_landing >> dbt_build >> prune_landing

1. copy_and_check_raw: python -m ingestion (week 2) copies the station list
   and the newest two yearly files from NOAA into the raw zone and checks each
   one. A file that fails moves to quarantine/ and the run stops here.
2. copy_into_landing: warehouse/load/02_copy_into_landing.sql loads every
   file in the raw zone that Snowflake has not loaded yet.
3. dbt_build: builds and tests the staging MERGE and the star schema.
4. prune_landing: warehouse/load/03_prune_landing.sql deletes the older
   copies of each year from landing, now that staging holds the newest.

Every step is safe to rerun for the same day: the ingestion skips files that
already passed for that date, COPY INTO skips files it has loaded, the staging
MERGE changes 0 rows, and the prune finds nothing left to delete.

A failed task retries twice, except when a file fails its checks: a retry gives
the same answer, so that fails at once. After the last try, send_failure_alert
emails the failure through Amazon SNS.

To back-fill, trigger the DAG with the years to copy, for example
{"years": [2024, 2025]}. Leave "years" empty for the nightly default.
"""

from datetime import date, timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, dag, task
from airflow.sdk.exceptions import AirflowFailException

from orchestration import steps


@dag(
    dag_id="weatherstream_daily",
    # 23:00 UTC is 6 PM in Toronto in winter, when the laptop running Docker is
    # usually on. Airflow only runs while Docker does. A missed night loses
    # nothing: the next run copies NOAA's newer files, which hold every day.
    schedule="0 23 * * *",
    start_date=pendulum.datetime(2027, 1, 1, tz="UTC"),
    catchup=False,  # never start runs for nights that passed while Docker was off
    max_active_runs=1,  # two runs at once would load into the same tables
    dagrun_timeout=timedelta(hours=2),
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=2),
        "retry_exponential_backoff": 2.0,  # wait 2 minutes, then 4
        "execution_timeout": timedelta(hours=1),
        "on_failure_callback": steps.send_failure_alert,
    },
    params={
        "years": Param(
            [],
            type="array",
            items={"type": "integer", "minimum": steps.FIRST_GHCN_YEAR},
            title="Years to copy",
            description="Leave empty for the nightly default: the newest two years.",
        ),
    },
    tags=["weatherstream", "v2"],
    doc_md=__doc__,
)
def weatherstream_daily():
    @task
    def copy_and_check_raw(ds=None, params=None):
        # ds is the run's date, YYYY-MM-DD. It becomes the ingest_date= prefix,
        # so a rerun of the same run writes to the same place and is skipped.
        try:
            years = steps.choose_years(date.fromisoformat(ds), params["years"])
            exit_code = steps.run_ingestion(years, ingest_date=ds)
        except ValueError as error:
            # A year or date that can never work. Retrying would not help.
            raise AirflowFailException(str(error)) from error

        if exit_code != 0:
            # Retrying gives the same answer, so fail now and send the alert.
            raise AirflowFailException(
                f"A file failed its checks, or NOAA has no file for one of {years}. "
                f"A failed file is in quarantine/ingest_date={ds}/ with its .checks.json "
                "report. The log above says which check failed."
            )

    @task
    def copy_into_landing():
        steps.run_sql_file(steps.COPY_INTO_LANDING_SQL)

    dbt_build = BashOperator(
        task_id="dbt_build",
        # dbt reads the private key as text from SNOWFLAKE_PRIVATE_KEY
        # (warehouse/profiles.yml), so read it from the mounted file for this
        # one command. DBT_EXECUTABLE is dbt in its own virtual environment
        # (orchestration/Dockerfile).
        bash_command=(
            'SNOWFLAKE_PRIVATE_KEY="$(cat "$SNOWFLAKE_PRIVATE_KEY_FILE")" "$DBT_EXECUTABLE" build'
        ),
        cwd=str(steps.WAREHOUSE_DIR),
        # The repo is mounted read-only, so dbt writes its target/ and logs/ in /tmp.
        env={
            "DBT_TARGET_PATH": "/tmp/dbt/target",
            "DBT_LOG_PATH": "/tmp/dbt/logs",
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
        },
        append_env=True,  # keep the container's other variables, such as SNOWFLAKE_USER
    )

    @task
    def prune_landing():
        steps.run_sql_file(steps.PRUNE_LANDING_SQL)

    copy_and_check_raw() >> copy_into_landing() >> dbt_build >> prune_landing()


weatherstream_daily()
