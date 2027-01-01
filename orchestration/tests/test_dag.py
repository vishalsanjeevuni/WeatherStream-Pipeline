"""The DAG import test.

Loads dags/ the way Airflow's DAG processor does and checks that the DAG has no
import errors, and that its tasks, order, schedule and retry settings are the
ones the design describes. No scheduler, database or cloud account is needed.
"""

from pathlib import Path

import pytest
from airflow.dag_processing.dagbag import DagBag

from orchestration import steps

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"
TASK_ORDER = ["copy_and_check_raw", "copy_into_landing", "dbt_build", "prune_landing"]


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS_DIR))


@pytest.fixture(scope="module")
def dag(dagbag):
    return dagbag.dags["weatherstream_daily"]


def test_dag_files_import_without_errors(dagbag):
    assert dagbag.import_errors == {}
    assert sorted(dagbag.dags) == ["weatherstream_daily"]


def test_tasks_run_in_order(dag):
    assert sorted(dag.task_ids) == sorted(TASK_ORDER)
    for upstream, downstream in zip(TASK_ORDER, TASK_ORDER[1:], strict=False):
        assert dag.get_task(downstream).upstream_task_ids == {upstream}


def test_runs_nightly_one_at_a_time_without_catching_up(dag):
    # A cron trigger timetable: a run's date (ds) is the day it starts, which
    # the ingestion uses as its ingest_date.
    assert type(dag.timetable).__name__ == "CronTriggerTimetable"
    assert dag.timetable.expression == "0 23 * * *"
    assert dag.catchup is False
    assert dag.max_active_runs == 1


def test_every_task_retries_and_sends_the_alert(dag):
    for task in dag.tasks:
        callbacks = task.on_failure_callback
        if not isinstance(callbacks, list):
            callbacks = [callbacks]
        assert steps.send_failure_alert in callbacks, task.task_id
        assert task.retries == 2, task.task_id


def test_dbt_build_runs_in_the_dbt_project(dag):
    dbt_build = dag.get_task("dbt_build")
    assert Path(dbt_build.cwd) == steps.WAREHOUSE_DIR
    assert (Path(dbt_build.cwd) / "dbt_project.yml").is_file()
    assert dbt_build.bash_command.endswith('"$DBT_EXECUTABLE" build')


def test_years_default_to_the_nightly_choice(dag):
    assert dag.params["years"] == []
