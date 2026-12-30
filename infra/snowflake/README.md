# Terraform: Snowflake for WeatherStream v2

Status: applied on Dec 30, 2026 (26 objects). CI checks formatting and `terraform validate`.

This is a separate Terraform root from `infra/terraform` (AWS), with its own state and its own credentials. A change to one never needs the other's credentials.

## What it creates

| File | Objects |
|---|---|
| `database.tf` | Database `WEATHERSTREAM` with schemas `LANDING`, `STAGING` and `MARTS` |
| `warehouse.tf` | X-Small warehouse `WEATHERSTREAM_WH` (60-second auto-suspend, starts suspended) and resource monitor `WEATHERSTREAM_MONITOR` (emails `user_name` at 75% and 90% of the monthly quota, suspends the warehouse at 100%, cancels running queries at 110%) |
| `stage.tf` | Storage integration `WEATHERSTREAM_RAW_S3`, file format `LANDING.GHCN_CSV` and external stage `LANDING.GHCN_RAW` on `s3://<raw-bucket>/ghcn/` |
| `roles.tf` | Roles `WEATHERSTREAM_LOADER` and `WEATHERSTREAM_TRANSFORMER`, their grants, and grants of both roles to `SYSADMIN` and, if `user_name` is set, to you |
| `outputs.tf` | The IAM user ARN and external ID that AWS needs, the stage name and the warehouse name |

`terraform plan` should show 26 objects to add with `user_name` set, or 24 without it.

## Connect Terraform to Snowflake

Terraform signs in as your user with a key pair, so no password is stored and MFA prompts don't block it. Once, on your machine:

```bash
mkdir -p ~/.snowflake
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out ~/.snowflake/terraform_key.p8 -nocrypt
openssl rsa -in ~/.snowflake/terraform_key.p8 -pubout -out ~/.snowflake/terraform_key.pub
chmod 600 ~/.snowflake/terraform_key.p8
```

In a Snowsight worksheet, paste the public key without its `BEGIN` and `END` lines:

```sql
ALTER USER <your_user> SET RSA_PUBLIC_KEY = '<public key body>';
```

Then in each terminal where you run Terraform (organization and account names are in your account URL, `https://<org>-<account>.snowflakecomputing.com`):

```bash
export SNOWFLAKE_ORGANIZATION_NAME=<org>
export SNOWFLAKE_ACCOUNT_NAME=<account>
export SNOWFLAKE_USER='<your_login_name>'
export SNOWFLAKE_AUTHENTICATOR=SNOWFLAKE_JWT
export SNOWFLAKE_PRIVATE_KEY="$(cat ~/.snowflake/terraform_key.p8)"
```

`SNOWFLAKE_USER` is the login name, the one you type to sign in to Snowsight. It is often your email, and can differ from your user name. With the wrong one, sign-in fails with `JWT token is invalid`.

## Run it

Apply `infra/terraform` first: this folder needs two of its outputs.

```bash
cd infra/snowflake
cp terraform.tfvars.example terraform.tfvars   # paste the two values, set user_name
terraform init
terraform plan
terraform apply
terraform output
```

Commit the `.terraform.lock.hcl` that the first `terraform init` creates.

## Finish the trust between Snowflake and AWS

Snowflake creates an IAM user and an external ID for the storage integration. The AWS role has to trust exactly that pair:

1. Copy `storage_aws_iam_user_arn` and `storage_aws_external_id` from `terraform output` into `infra/terraform/terraform.tfvars` as `snowflake_iam_user_arn` and `snowflake_external_id`.
2. Run `terraform apply` in `infra/terraform`. Its output `snowflake_trust_ready` turns `true`.
3. Check from Snowsight, after the first ingestion run has put a file in the raw zone:

```sql
USE ROLE WEATHERSTREAM_LOADER;
USE WAREHOUSE WEATHERSTREAM_WH;
LIST @WEATHERSTREAM.LANDING.GHCN_RAW/by_year/;
SELECT t.$1, t.$2, t.$3, t.$4
FROM @WEATHERSTREAM.LANDING.GHCN_RAW/by_year/ (PATTERN => '.*[.]csv[.]gz') t
LIMIT 5;
```

Success: `LIST` shows the `.csv.gz` file and its `.checks.json` report, and the query returns station, date, element and value. An access error from `LIST` means step 2 has not been applied yet.

## Cost

The trial gives 30 days or $400 of credit. The warehouse costs nothing while suspended, and the resource monitor stops it at `monthly_credit_quota` (default 10 credits). Storage integrations, stages, roles and empty schemas are free.

## Tear it down

```bash
terraform destroy
```
