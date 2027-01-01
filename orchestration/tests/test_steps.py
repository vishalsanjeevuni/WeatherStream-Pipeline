"""Unit tests for orchestration/steps.py. Nothing here reaches AWS or Snowflake."""

import logging
from datetime import date
from types import SimpleNamespace

import pytest

from orchestration import steps

# --- which years a run copies --------------------------------------------------


@pytest.mark.parametrize(
    ("run_date", "years"),
    [
        (date(2027, 6, 15), [2026, 2027]),  # mid-year: this year and last year
        (date(2027, 1, 2), [2026, 2027]),  # NOAA's files now hold Jan 1, 2027
        (date(2027, 1, 1), [2025, 2026]),  # the 2027 file does not exist yet
        (date(2026, 12, 31), [2025, 2026]),
    ],
)
def test_nightly_run_copies_the_newest_two_years(run_date, years):
    assert steps.years_to_copy(run_date) == years


def test_no_years_requested_means_the_nightly_default():
    assert steps.choose_years(date(2027, 1, 12), []) == [2026, 2027]
    assert steps.choose_years(date(2027, 1, 12), None) == [2026, 2027]


def test_requested_years_are_sorted_and_deduplicated():
    assert steps.choose_years(date(2027, 1, 12), [2025, 2024, 2025]) == [2024, 2025]


@pytest.mark.parametrize("year", [1762, 2028])
def test_requested_years_must_exist(year):
    with pytest.raises(ValueError, match=str(year)):
        steps.choose_years(date(2027, 1, 12), [year])


# --- the ingestion command ------------------------------------------------------


def test_ingestion_gets_the_same_arguments_you_would_type():
    assert steps.ingestion_args("raw-bucket", [2026, 2027], "2027-01-12") == [
        "--raw-bucket",
        "raw-bucket",
        "--ingest-date",
        "2027-01-12",
        "--year",
        "2026",
        "--year",
        "2027",
    ]


def test_run_ingestion_passes_the_bucket_from_the_environment(monkeypatch):
    import ingestion.__main__

    seen = {}

    def fake_main(argv):
        seen["argv"] = argv
        return 1

    monkeypatch.setattr(ingestion.__main__, "main", fake_main)
    monkeypatch.setenv("RAW_BUCKET_NAME", "raw-bucket")

    assert steps.run_ingestion([2027], "2027-01-12") == 1
    assert seen["argv"][:2] == ["--raw-bucket", "raw-bucket"]


def test_refused_arguments_become_a_value_error(monkeypatch):
    import ingestion.__main__

    def fake_main(argv):
        raise SystemExit(2)  # what argparse does with a future --ingest-date

    monkeypatch.setattr(ingestion.__main__, "main", fake_main)
    monkeypatch.setenv("RAW_BUCKET_NAME", "raw-bucket")

    with pytest.raises(ValueError, match="refused its arguments"):
        steps.run_ingestion([2027], "2099-01-01")


def test_missing_setting_says_where_to_set_it(monkeypatch):
    monkeypatch.delenv("RAW_BUCKET_NAME", raising=False)
    with pytest.raises(RuntimeError, match="RAW_BUCKET_NAME.*orchestration/.env"):
        steps.run_ingestion([2027], "2027-01-12")


# --- the SQL files the DAG runs ------------------------------------------------


def test_copy_into_landing_runs_as_the_loader_and_loads_both_tables():
    statements = steps.read_statements(steps.COPY_INTO_LANDING_SQL)
    assert [sql.split()[0:2] for sql in statements] == [
        ["USE", "ROLE"],
        ["USE", "WAREHOUSE"],
        ["USE", "SCHEMA"],
        ["COPY", "INTO"],
        ["COPY", "INTO"],
    ]
    assert statements[0] == "USE ROLE WEATHERSTREAM_LOADER;"


def test_prune_deletes_only_from_the_daily_landing_table():
    statements = steps.read_statements(steps.PRUNE_LANDING_SQL)
    assert statements[0] == "USE ROLE WEATHERSTREAM_LOADER;"
    deletes = [sql for sql in statements if sql.upper().startswith("DELETE")]
    assert len(deletes) == 1
    assert deletes[0].startswith("DELETE FROM GHCN_DAILY_RAW\n")
    assert "STATIONS" not in " ".join(statements).upper()


@pytest.fixture
def snowflake_env(monkeypatch):
    monkeypatch.setenv("SNOWFLAKE_ORGANIZATION_NAME", "myorg")
    monkeypatch.setenv("SNOWFLAKE_ACCOUNT_NAME", "myaccount")
    monkeypatch.setenv("SNOWFLAKE_USER", "me")
    monkeypatch.setenv("SNOWFLAKE_PRIVATE_KEY_FILE", "/run/secrets/snowflake_private_key")


def test_snowflake_connection_uses_the_key_file_and_no_password(snowflake_env):
    args = steps.snowflake_connect_args(steps.LOADER_ROLE)

    assert args["account"] == "myorg-myaccount"
    assert args["authenticator"] == "SNOWFLAKE_JWT"
    assert args["private_key_file"] == "/run/secrets/snowflake_private_key"
    assert args["role"] == "WEATHERSTREAM_LOADER"
    assert "password" not in args


class FakeCursor:
    """Stands in for a Snowflake cursor. COPY INTO answers one LOADED file."""

    def __init__(self):
        self.executed = []
        self.description = []
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        self.executed.append(sql)
        if sql.startswith("COPY INTO"):
            self.description = [SimpleNamespace(name="file"), SimpleNamespace(name="status")]
            self.rows = [("by_year/ingest_date=2027-01-12/2027.csv.gz", "LOADED")]
        else:
            self.description = [SimpleNamespace(name="status")]
            self.rows = [("Statement executed successfully.",)]

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self._cursor


def test_run_sql_file_runs_each_statement_in_order(monkeypatch, snowflake_env):
    import snowflake.connector

    cursor = FakeCursor()
    seen = {}

    def fake_connect(**kwargs):
        seen.update(kwargs)
        return FakeConnection(cursor)

    monkeypatch.setattr(snowflake.connector, "connect", fake_connect)

    results = steps.run_sql_file(steps.COPY_INTO_LANDING_SQL)

    assert seen["role"] == "WEATHERSTREAM_LOADER"
    assert cursor.executed == steps.read_statements(steps.COPY_INTO_LANDING_SQL)
    loaded = {"file": "by_year/ingest_date=2027-01-12/2027.csv.gz", "status": "LOADED"}
    assert results.count(loaded) == 2  # one answer per COPY INTO


# --- failure alerts -------------------------------------------------------------


def fake_context(task_id="copy_and_check_raw"):
    ti = SimpleNamespace(
        dag_id="weatherstream_daily",
        task_id=task_id,
        run_id="scheduled__2027-01-12T23:00:00+00:00",
        try_number=1,
        log_url="http://localhost:8080/dags/weatherstream_daily/runs/x/tasks/y",
    )
    return {"ti": ti, "ds": "2027-01-12", "exception": RuntimeError("a file failed its checks")}


class FakeSns:
    """Stands in for boto3's SNS client and remembers what was published."""

    def __init__(self, fail=False):
        self.published = []
        self.fail = fail

    def publish(self, **kwargs):
        if self.fail:
            raise ConnectionError("no network")
        self.published.append(kwargs)


def test_alert_says_what_failed_and_where_the_log_is():
    subject, text = steps.failure_alert(fake_context())
    assert subject == "WeatherStream: copy_and_check_raw failed for 2027-01-12"
    assert "Task: copy_and_check_raw" in text
    assert "Error: a file failed its checks" in text
    assert "Log: http://localhost:8080/dags/weatherstream_daily" in text


def test_alert_subject_fits_sns_limit():
    subject, _ = steps.failure_alert(fake_context(task_id="x" * 200))
    assert len(subject) == 100


def test_alert_is_published_to_the_topic(monkeypatch):
    topic = "arn:aws:sns:us-east-1:000000000000:weatherstream-alerts"
    monkeypatch.setenv("ALERT_SNS_TOPIC_ARN", topic)
    sns = FakeSns()

    steps.send_failure_alert(fake_context(), sns_client=sns)

    assert len(sns.published) == 1
    assert sns.published[0]["TopicArn"] == topic
    assert sns.published[0]["Subject"].startswith("WeatherStream: copy_and_check_raw failed")


def test_no_topic_means_a_warning_not_a_crash(monkeypatch, caplog):
    monkeypatch.delenv("ALERT_SNS_TOPIC_ARN", raising=False)
    sns = FakeSns()
    with caplog.at_level(logging.WARNING):
        steps.send_failure_alert(fake_context(), sns_client=sns)
    assert sns.published == []
    assert "ALERT_SNS_TOPIC_ARN is not set" in caplog.text


def test_a_broken_alert_is_logged_and_does_not_raise(monkeypatch, caplog):
    monkeypatch.setenv("ALERT_SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:000000000000:x")
    with caplog.at_level(logging.ERROR):
        steps.send_failure_alert(fake_context(), sns_client=FakeSns(fail=True))
    assert "Could not send the failure alert" in caplog.text
