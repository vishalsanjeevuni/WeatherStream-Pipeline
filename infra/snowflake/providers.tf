# Connection details (organization, account, user and private key) come from
# SNOWFLAKE_* environment variables on your machine, never from this repo.
# See README.md.
provider "snowflake" {
  # Storage integrations and resource monitors need ACCOUNTADMIN. That is fine
  # for a personal trial account. A team would give Terraform its own role
  # with only the privileges these resources need.
  role = "ACCOUNTADMIN"
}

locals {
  # Snowflake object names are upper case by convention: WEATHERSTREAM_WH.
  prefix = upper(var.project_name)
}
