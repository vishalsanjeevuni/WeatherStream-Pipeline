# How Snowflake reads the raw zone without any AWS keys:
#   1. The storage integration names the IAM role from infra/terraform.
#   2. Snowflake creates an IAM user and an external ID for this integration
#      (outputs.tf). infra/terraform puts both in the role's trust policy.
#   3. The stage points at the raw zone through the integration. LIST and COPY
#      fail until step 2 is applied in AWS, and work after.

resource "snowflake_storage_integration_aws" "raw" {
  name                      = "${local.prefix}_RAW_S3"
  enabled                   = true
  storage_provider          = "S3"
  storage_allowed_locations = [var.raw_bucket_url]
  storage_aws_role_arn      = var.snowflake_role_arn
  comment                   = "Read-only access to the WeatherStream raw zone (ghcn/ prefix)."
}

# NOAA's yearly files: gzipped, comma-separated, eight columns. Empty fields,
# such as a missing quality flag, load as NULL.
resource "snowflake_file_format_csv" "ghcn" {
  database = snowflake_database.weatherstream.name
  schema   = snowflake_schema.landing.name
  name     = "GHCN_CSV"

  compression                    = "GZIP"
  field_delimiter                = ","
  skip_header                    = var.ghcn_csv_skip_header
  empty_field_as_null            = "true"
  error_on_column_count_mismatch = "true"
  comment                        = "NOAA GHCN-Daily yearly CSV files."
}

resource "snowflake_stage_external_s3" "raw" {
  database            = snowflake_database.weatherstream.name
  schema              = snowflake_schema.landing.name
  name                = "GHCN_RAW"
  url                 = var.raw_bucket_url
  storage_integration = snowflake_storage_integration_aws.raw.name
  comment             = "The S3 raw zone (ghcn/ prefix). Quarantined files are outside it."

  file_format {
    format_name = snowflake_file_format_csv.ghcn.fully_qualified_name
  }
}
