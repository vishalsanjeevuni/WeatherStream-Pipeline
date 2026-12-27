output "storage_aws_iam_user_arn" {
  description = "Set as snowflake_iam_user_arn in infra/terraform/terraform.tfvars, then apply infra/terraform again."
  value       = snowflake_storage_integration_aws.raw.describe_output[0].iam_user_arn
}

output "storage_aws_external_id" {
  description = "Set as snowflake_external_id in infra/terraform/terraform.tfvars, then apply infra/terraform again."
  value       = snowflake_storage_integration_aws.raw.describe_output[0].external_id
}

output "stage_name" {
  description = "Fully qualified name of the external stage on the raw zone."
  value       = snowflake_stage_external_s3.raw.fully_qualified_name
}

output "warehouse_name" {
  description = "Warehouse for loads and dbt."
  value       = snowflake_warehouse.pipeline.name
}
