# Terraform: AWS for WeatherStream v2

Status: written, not yet applied.

## What it creates

| File | Resources |
|---|---|
| `s3.tf` | Raw zone bucket: private, owner-enforced, encrypted (SSE-S3), versioned, HTTPS only. Lifecycle rules delete `ghcn/` copies after `raw_retention_days` (default 90), `quarantine/` files after 30 days, old versions after 7 days and unfinished uploads after 1 day. |
| `iam.tf` | Role and read-only policy for the Snowflake storage integration (`ghcn/` prefix only). A write policy for the ingestion job, not attached yet. |
| `budget.tf` | Monthly AWS cost budget with email alerts at 80% of actual spend and 100% of forecast spend. |
| `outputs.tf` | Bucket name and stage URL, the role ARN for Snowflake, and the ingestion policy ARN. |

## Run it

You need Terraform 1.6 or later and an AWS profile for your personal account.

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # then set budget_alert_email
export AWS_PROFILE=<your-personal-profile>
terraform init
terraform plan     # review: 12 resources to add, nothing to change or destroy
terraform apply
```

After the first `terraform init`, commit the generated `.terraform.lock.hcl` so CI and your machine use the same provider version.

## Connecting Snowflake (week 2)

Snowflake only shows its IAM user ARN and external ID after the storage integration exists, so trust is set up in two steps:

1. Apply with the `snowflake_*` variables unset. The role trusts only your own AWS account for now.
2. Create the storage integration in Snowflake with `snowflake_role_arn` from the outputs.
3. Run `DESC INTEGRATION <name>;` and copy `STORAGE_AWS_IAM_USER_ARN` and `STORAGE_AWS_EXTERNAL_ID` into `terraform.tfvars`.
4. Apply again. `snowflake_trust_ready` turns `true`.

## Tear it down

```bash
terraform destroy
```

The bucket holds only copies of public NOAA files, so `force_destroy` lets destroy remove it even when it is not empty.

## Cost

S3 storage for a few years of compressed GHCN-Daily files, plus requests. The budget alert covers the whole account.
