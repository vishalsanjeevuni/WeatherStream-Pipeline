# WeatherStream v2: design

Status: draft, December 2026. Owner: Vishal Sanjeevuni. Built on the `v2-batch-warehouse` branch.

## Goal

Turn WeatherStream from a small live feed into a batch warehouse that refills itself every night from public NOAA weather data, with working Snowflake, Airflow, dbt and Terraform on AWS. v1 (Kafka streaming) stays in the repo as it is.

**In scope:** S3 raw zone, checks before each load, Snowflake loads that are safe to rerun, a dbt star schema with tests and a data contract, Airflow orchestration with failure alerts, Terraform for AWS and Snowflake, GitHub Actions CI, README, architecture diagram, cost notes, a one-page Streamlit app on the star schema and a 60-second demo.

**Out of scope:** Spark and Databricks, changes to v1, any reporting beyond the one Streamlit page.

## Architecture

```mermaid
flowchart LR
    noaa["NOAA GHCN-Daily<br/>s3://noaa-ghcn-pds"] --> raw["S3 raw zone<br/>one copy per run"]
    raw --> checks{"Checks<br/>before load"}
    checks -- pass --> landing["Snowflake landing table<br/>COPY INTO"]
    checks -- fail --> quarantine["S3 quarantine<br/>+ alert"]
    landing --> staging["Staging table<br/>MERGE on station, date, element"]
    staging --> dbt["dbt star schema<br/>tests + data contract"]
    dbt --> app["Streamlit page<br/>in Snowflake"]
    airflow(["Airflow, local Docker"]) -. runs nightly .-> raw
    terraform(["Terraform"]) -. builds .-> raw
```

## Source data: NOAA GHCN-Daily

- **What:** daily weather summaries from land-based stations worldwide, published by NOAA on the AWS Registry of Open Data.
- **Where:** `s3://noaa-ghcn-pds` in `us-east-1`. It can be read without an AWS account (`--no-sign-request`).
- **Files used:** `csv.gz/by_year/YYYY.csv.gz`, one file per year with one row per station, day and element, and `ghcnd-stations.txt`, the fixed-width station list.
- **Elements kept:** TMAX and TMIN (tenths of °C), PRCP (tenths of mm), SNOW and SNWD (mm). Units are from NOAA's GHCN-Daily readme; confirm them against a real file in week 1.
- **Why it fits:** years of history for a real backfill, and NOAA rewrites every yearly file each day (on Jan 1, 2027 the files for 2020 to 2026 all carried that day's timestamp), so each load has to handle changed rows and be safe to rerun.
- **Confirmed against the 2025 file (Dec 27, 2026):** the path is `csv.gz/by_year/YYYY.csv.gz`, with no header row and no quoted fields. Eight columns: station ID, date, element, value, measurement flag, quality flag, source flag, observation time. If NOAA adds a header later, the checks fail the file until `--expect-header` and `ghcn_csv_skip_header` in `infra/snowflake` are both changed.
- **Backfill:** open question. Proposal: the last three full years plus the current year, widened once costs are known.

## Raw zone (S3)

```
s3://<raw-bucket>/incoming/...                (not checked yet, Snowflake cannot read it)
s3://<raw-bucket>/ghcn/by_year/ingest_date=YYYY-MM-DD/YYYY.csv.gz
s3://<raw-bucket>/ghcn/stations/ingest_date=YYYY-MM-DD/ghcnd-stations.txt
s3://<raw-bucket>/quarantine/ingest_date=YYYY-MM-DD/...
```

- Each run writes to a new `ingest_date=` prefix and never overwrites, so any run can be replayed from exactly the file it used.
- Each night copies the newest two years: the year of yesterday's date and the one before it. Late reports keep arriving long after a year ends (on Jan 1, 2027 the 2026 file was 144 MB against 165 MB for 2025), so last year's file still changes. Older years are copied by a back-fill run and stay as loaded. Week 4 changed this from "only the current year".
- NOAA's bucket is the system of record. The raw zone is a short replay buffer, so a lifecycle rule deletes copies after 90 days (`raw_retention_days`). A full rebuild copies again from NOAA.

## Checks before each load

Python checks each file in `incoming/`, before Snowflake can see it. A file that passes moves to `ghcn/`. The checks:

- the file is complete and readable: it unzips to the end and is valid UTF-8
- a header row is there only if one is expected
- the columns match the data contract
- the file has rows, and not far fewer than the previous copy of the same year (a shrinking file is a warning sign)
- every date falls inside the file's year
- the kept element codes are present

A file that fails moves to `quarantine/`, the run stops, and an alert goes out.

## Loading into Snowflake

- A storage integration and an external stage on the raw bucket, using the IAM role Terraform creates.
- `COPY INTO` a landing table that also records the file name and load time. Every run's files have a new path, so a changed file is never skipped and the same file is never loaded twice. Week 3: `warehouse/load/`, plain SQL run as the loader role. Landing columns are all text; typing happens in staging.
- `MERGE` from the newest landing load into the staging table on station, date and element: changed values are updated and new rows are inserted. Running the same day twice gives the same result. Week 3: this is the dbt incremental model `stg_ghcn__daily_observation`. It reads the rows loaded since its last run (plus all rows of a newly added element), keeps the newest copy of each year's file, never goes back to an older copy, and dbt writes the `MERGE` from its unique key. MERGE never deletes, so a row NOAA drops stays until `dbt build --full-refresh`, which rebuilds each year from its newest copy.

## Data model (dbt)

Week 3 builds this in `warehouse/` (not yet run against Snowflake).

| Model | Grain | Notes |
|---|---|---|
| `stg_ghcn__daily_observation` | one row per station, date and element | incremental MERGE; raw units; contract enforced |
| `stg_ghcn__stations` | one row per station | view: fields cut from the fixed-width list, newest copy of each station |
| `fct_daily_observation` | one row per station, date and element | value converted to standard units, NOAA flags kept |
| `dim_station` | one row per station | from `ghcnd-stations.txt`: name, country, state, latitude, longitude, elevation |
| `dim_date` | one row per day | generated calendar |
| `dim_element` | one row per element code | seed file: code, name, unit, scale factor |

**Data contract:** dbt model contracts are enforced on staging and the fact table (column names, types, not null). Tests cover the unique grain, accepted element codes, relationships to the dimensions, plausible value ranges and source freshness.

## Streamlit page (planned)

One page that shows the data being used, and gives the demo something to show. It runs as Streamlit in Snowflake and reads only the marts, with a read-only role.

- Two or three charts: temperature by station over time, precipitation by month, and stations reporting per day.
- The app code lives in the repo, so it is reviewed like everything else.
- It uses the X-Small warehouse and only costs credits while someone has it open.
- It stops working when the Snowflake trial ends, so a screenshot goes in the README.

## Orchestration (Airflow)

Week 4 builds this in `orchestration/` (checked offline, not yet run). Airflow 3.4 runs locally with Docker Compose: Postgres, the API server, the scheduler (LocalExecutor) and the DAG processor. One DAG, `weatherstream_daily`, runs every night at 23:00 UTC:

`copy_and_check_raw` → `copy_into_landing` → `dbt_build` → `prune_landing`

- `copy_and_check_raw` runs the week 2 ingestion for the newest two years. The copy and the checks are one command, so they are one task. A file that fails its checks stops the run at once, without retries.
- `copy_into_landing` runs `warehouse/load/02_copy_into_landing.sql` as the loader role.
- `dbt_build` runs `dbt build`, which includes the staging `MERGE` (week 3), so there is no `merge_staging` task.
- `prune_landing` runs `warehouse/load/03_prune_landing.sql`, which deletes the older copies of each year from landing.
- The run's date is its `ingest_date`, so a rerun of the same day writes to the same prefix and every step skips what it already did.
- Other failures retry twice, after 2 and then 4 minutes. After the last try, an `on_failure_callback` publishes to an SNS topic, which emails the failure. There is no final `notify` task: a task that runs after a failure and succeeds would mark the whole run as successful.
- A back-fill triggers the same DAG with the years to copy, for example `{"years": [2024]}`.
- Catch-up is off. Airflow runs only while Docker does, and a missed night loses nothing, because the next copy of each file holds every day.

## Infrastructure (Terraform)

- **Week 1 (`infra/terraform`):** S3 raw bucket (private, encrypted, versioned, HTTPS only, lifecycle rules), the IAM role and policy that let Snowflake read the bucket, a policy for the ingestion job to write to it, and a monthly AWS budget alert.
- **Week 2 (`infra/snowflake`, a separate root with its own state):** the Snowflake provider: database, schemas, X-Small warehouse with 60-second auto-suspend, resource monitor, roles, storage integration, file format and stage. In `infra/terraform`, a `weatherstream-ingest` role for the ingestion job.
- **Week 4 (`infra/terraform`):** an SNS topic for failure alerts with an email subscription, and permission for the ingest role to publish to it.
- State is local for now (gitignored).

## CI (GitHub Actions)

Week 1: `terraform fmt -check` and `terraform validate`. Week 2: the same for `infra/snowflake`, plus ruff and pytest for `ingestion/`. Week 3: `dbt parse` for `warehouse/`, failing on any warning. Week 4: ruff, unit tests and an Airflow DAG import test for `orchestration/`, a `docker compose config` check, and a build of the Airflow image.

## Cost guardrails

- Snowflake trial: 30 days or $400 of credit, whichever runs out first. Start it on load week (planned for Sat Jan 2) so the trial covers the demo week.
- X-Small warehouse, 60-second auto-suspend, resource monitor.
- AWS budget alert. All AWS resources in `us-east-1`, the NOAA bucket's region, so loads never cross regions.
- No always-on compute: no MWAA, NAT gateways or load balancers.

## Decisions

| Decision | Pick | Instead | Why the pick |
|---|---|---|---|
| Data | NOAA GHCN-Daily | OpenWeatherMap API | Large backfill plus daily changes test reruns |
| Airflow | Local Docker | Amazon MWAA | MWAA bills every hour the environment exists |
| Reporting | One Streamlit page in Snowflake | Snowsight dashboard, or Power BI | Snowflake retired Snowsight dashboards in 2026; Streamlit is code in this repo and needs no extra account |
| Kafka v1 | Leave as is | Reroute into S3 | Not one of the gaps; stays as v1 |
| Snowflake trial | Start on load week | Start in week 1 | 30-day window has to cover the demo week |
| Spark | Leave out | Add to the project | Covered by separate study |
| Ingestion credentials | Its own IAM role, assumed from your profile | Your personal profile, or an IAM user with keys | Least privilege, and no long-lived keys |
| Snowflake Terraform | Separate root (`infra/snowflake`) | Same root as AWS | Separate state and credentials; a Snowflake change never needs AWS access |
| Staging MERGE | dbt incremental model with a unique key | Hand-written `MERGE` run before dbt | dbt writes the `MERGE`; the contract and tests cover staging; one tool owns every transformation |
| Landing columns | All text, plus file path, line and load time | Typed columns | `COPY INTO` never fails on a type, and typing lives in one place, under the contract |
| Years copied each night | The newest two: yesterday's year and the one before | Only the current year | NOAA rewrites every yearly file daily and last year's file keeps growing; on Jan 1 the new year's file does not exist yet |
| Alert channel | Email through an SNS topic, published as the ingest role | Slack webhook, or Airflow's SMTP email | No new accounts or credentials, the topic is in Terraform, and alerts go to a private inbox |
| Failure alerts | `on_failure_callback` on every task | A final `notify` task | A task that runs after a failure and succeeds marks the run successful |

## Weekly plan

Claude drafts one pull request per week. Vishal reviews it and runs the steps that need his accounts. Each week's review and account steps should take him about an hour.

| Week of | Claude drafts | Vishal runs |
|---|---|---|
| Dec 21 | This design, `CLAUDE.md`, Terraform for S3, IAM and the budget alert, CI | Review; confirm the CSV columns; `terraform apply` |
| Dec 28 | Ingestion script and file checks with unit tests; Terraform for Snowflake objects | Sat Jan 2: start the Snowflake trial; apply; back-fill one year |
| Jan 4 | Landing tables and `COPY INTO`; dbt project: staging, star schema, tests, data contract | Load landing; `dbt build` against Snowflake; rerun both and compare counts |
| Jan 11 | Airflow in Docker Compose, the daily DAG, safe reruns, failure alerts | Run the DAG; run the same day twice and confirm no duplicates |
| Jan 18 | CI for Python, dbt and DAGs; README section; architecture diagram; cost notes; the one-page Streamlit app and its read-only role | Review the README; deploy the Streamlit app and take a screenshot |
| Jan 25 | Draft resume line, LinkedIn project text and site case study for review | Record the 60-second demo before the trial ends; rehearse the walk-through |

## Definition of done

- A nightly DAG loads the current year from S3 into Snowflake, runs `dbt build`, and the tests pass.
- Running the same day twice leaves the same row counts.
- A bad file is quarantined and the run stops with an alert.
- `terraform apply` builds everything from scratch and `terraform destroy` removes it.
- CI passes on the branch.
- The README, architecture diagram and cost notes describe only what was built and run.
- The Streamlit page reads the marts and its charts load.
- The 60-second demo is recorded.

## Open questions

- How many years to back-fill? (Proposal above.) 2025 is loaded. Week 4 adds the `years` parameter, so the rest is one triggered run.
- Alert channel: week 4 uses email through SNS, since this was still open. Confirm, or ask for a Slack webhook.
- Years copied each night: week 4 copies the newest two instead of only the current year (see Raw zone). Accept or reject.
- Landing growth: week 4 does the proposal. After a good `dbt build`, `prune_landing` deletes landing rows older than the newest copy of each year.
