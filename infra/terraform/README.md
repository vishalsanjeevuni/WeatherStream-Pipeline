# Terraform: AWS for WeatherStream v2

Status: applied on Dec 30, 2026 (14 resources). Connecting Snowflake, below, is still planned.

## What it creates

| File | Resources |
|---|---|
| `s3.tf` | Raw zone bucket: private, owner-enforced, encrypted (SSE-S3), versioned, HTTPS only. Lifecycle rules delete `ghcn/` copies after `raw_retention_days` (default 90), `quarantine/` files after 30 days, `incoming/` files after 7 days, old versions after 7 days and unfinished uploads after 1 day. |
| `iam.tf` | Role and read-only policy for the Snowflake storage integration (`ghcn/` prefix only). Role `weatherstream-ingest` for the ingestion job: read NOAA's bucket, write `incoming/`, `ghcn/` and `quarantine/`. |
| `budget.tf` | Monthly AWS cost budget with email alerts at 80% of actual spend and 100% of forecast spend. |
| `alerts.tf` | SNS topic `weatherstream-alerts` with an email subscription to `budget_alert_email`, and permission for the ingestion role to publish to it. Airflow sends its failure alerts here (week 4, not yet applied). |
| `outputs.tf` | Bucket name and stage URL, the role ARN for Snowflake, the ingestion role and policy ARNs, and the alert topic ARN. |

## Run it

You need Terraform 1.6 or later and an AWS profile for your personal account.

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # then set budget_alert_email
export AWS_PROFILE=<your-personal-profile>
terraform init
terraform plan     # review: 14 resources to add, nothing to change or destroy
terraform apply
```

After the first `terraform init`, commit the generated `.terraform.lock.hcl` so CI and your machine use the same provider version.

## Connecting Snowflake

Snowflake only shows its IAM user ARN and external ID after the storage integration exists, so trust is set up in two steps:

1. Apply this folder with the `snowflake_*` variables unset. The role trusts only your own AWS account for now.
2. Apply `infra/snowflake` with `snowflake_role_arn` and `raw_bucket_url` from this folder's outputs (see `infra/snowflake/README.md`).
3. Copy its outputs `storage_aws_iam_user_arn` and `storage_aws_external_id` into `terraform.tfvars` here as `snowflake_iam_user_arn` and `snowflake_external_id`.
4. Apply this folder again. `snowflake_trust_ready` turns `true`.

## The ingestion role

`python -m ingestion` runs as the `weatherstream-ingest` role, not as your personal profile. Point an AWS CLI profile at `ingest_role_arn` with `source_profile` set to your own profile (`ingestion/README.md`). The CLI and boto3 then use short-lived role credentials, and no access keys are created.

## Failure alerts

Added in week 4, not yet applied. The nightly Airflow run (`orchestration/`) publishes to the `weatherstream-alerts` topic when a task fails for good, and SNS emails the message to `budget_alert_email`.

```bash
terraform plan     # review: 4 to add (topic, subscription, policy, attachment), nothing to change or destroy
terraform apply
terraform output alert_topic_arn
```

AWS then emails a confirmation link to that address. Nothing is delivered until you click it. Put `alert_topic_arn` in `orchestration/.env`.

## Tear it down

```bash
terraform destroy
```

The bucket holds only copies of public NOAA files, so `force_destroy` lets destroy remove it even when it is not empty.

## Cost

S3 storage for a few years of compressed GHCN-Daily files, plus requests. The budget alert covers the whole account.
