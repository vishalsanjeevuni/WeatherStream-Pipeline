"""Test settings for orchestration/.

Airflow reads its settings the first time it is imported, so they are set here,
before any test module imports it. AIRFLOW_HOME goes to a temporary folder so
the tests never write to ~/airflow.
"""

import os
import tempfile

os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp(prefix="airflow-home-"))
os.environ.setdefault("AIRFLOW__CORE__LOAD_EXAMPLES", "false")
