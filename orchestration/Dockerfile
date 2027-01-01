# The Airflow image for WeatherStream v2: the official image plus what the DAG
# runs. Build it from the repo root, which docker-compose.yml does for you:
#   docker compose -f orchestration/docker-compose.yml build
#
# The repo's code is not copied in. docker-compose.yml mounts the repo
# read-only at /opt/weatherstream, so a change to a DAG or a model needs no
# rebuild. Only a change to a requirements file does.
FROM apache/airflow:3.4.1-python3.12

# The tasks' Python packages, held to the versions Airflow 3.4.1 was tested
# with. Naming apache-airflow in the same command stops pip from upgrading or
# downgrading Airflow itself.
COPY orchestration/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir \
        "apache-airflow==${AIRFLOW_VERSION}" \
        -r /tmp/requirements.txt \
        --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt"

# dbt gets its own virtual environment, because its dependencies and Airflow's
# would fight over versions. Same pins as CI and your machine. PIP_USER=false
# because a user-site install, which the Airflow image may default to, cannot
# go into a virtual environment.
COPY warehouse/requirements.txt /tmp/dbt-requirements.txt
RUN python -m venv /home/airflow/dbt-venv \
    && PIP_USER=false /home/airflow/dbt-venv/bin/pip install --no-cache-dir -r /tmp/dbt-requirements.txt
ENV DBT_EXECUTABLE=/home/airflow/dbt-venv/bin/dbt
