# WeatherStream: notes for Claude sessions

This is Vishal Sanjeevuni's personal portfolio project. It has two parts.

- **v1 (finished, March 2025):** OpenWeatherMap API → Python producer → Confluent Kafka → AWS RDS PostgreSQL → dbt (`weather_transforms/`), packaged for AWS Fargate. It lives in `src/`, `weather_transforms/`, `aws/`, `Dockerfile`, `docker-compose.yml`, the root scripts and `tests/`.
- **v2 (in progress):** a batch warehouse on NOAA GHCN-Daily. S3 raw zone → checks → Snowflake → dbt star schema, run by Airflow, built with Terraform, checked by GitHub Actions. The plan is `docs/v2-design.md`. Read it before you change anything.

## How the work happens

- All v2 work goes to the `v2-batch-warehouse` branch, or to a short-lived branch off it that is merged back by pull request. Never push to the default branch.
- One week of the plan per pull request. Before you start, read the weekly plan in `docs/v2-design.md` and check the open pull requests, so you pick up the next unfinished week and don't redo work.
- Claude writes code and docs. Vishal runs everything that touches his accounts: `terraform apply`, the Snowflake sign-up and setup, the first loads, and Airflow runs against real services. Never ask for, store or use AWS or Snowflake credentials.
- Everything must pass offline checks before a pull request is opened: `terraform fmt -check` and `terraform validate` (CI), and, as each part appears, Python lint and unit tests, `dbt parse` and an Airflow DAG import test.

## Every pull request ends with these four sections

1. **What changed:** a plain summary.
2. **What to understand:** the two or three ideas in the change that Vishal should be able to explain without notes.
3. **Interview questions:** two or three questions a technical screen could ask about the change.
4. **What Vishal needs to run:** exact commands, in order, and what success looks like.

The project exists to show that Vishal can do this work, so every change must be something he can read, run and explain. Prefer plain, commented code over clever code.

## Rules

- Leave v1 alone. No edits to `src/`, `weather_transforms/`, `aws/`, `Dockerfile`, `docker-compose.yml`, the root scripts or `tests/` unless Vishal asks.
- No credentials, account IDs, keys or real email addresses in the repo. Use variables, `*.example` files and environment variables. `*.tfvars`, `.env` and Terraform state are gitignored.
- Keep costs near zero: Snowflake X-Small warehouse with 60-second auto-suspend and a resource monitor; no Amazon MWAA, NAT gateways, load balancers or other always-on compute; Airflow runs locally in Docker; AWS resources in `us-east-1`, the same region as the NOAA bucket.
- Scope: Spark and Databricks stay out. Kafka v1 stays as it is.
- Docs describe only what is built and has run. Mark everything else as planned. Don't add a tool to the README until it is in the code and has run.
- No em dashes in docs, code comments or pull request text. Sentence case headings.
