output "raw_bucket_name" {
  description = "Name of the S3 raw zone bucket."
  value       = aws_s3_bucket.raw.bucket
}

output "raw_bucket_url" {
  description = "Set as raw_bucket_url in infra/snowflake/terraform.tfvars."
  value       = "s3://${aws_s3_bucket.raw.bucket}/ghcn/"
}

output "snowflake_role_arn" {
  description = "Set as snowflake_role_arn in infra/snowflake/terraform.tfvars."
  value       = aws_iam_role.snowflake_s3_read.arn
}

output "snowflake_trust_ready" {
  description = "false until snowflake_iam_user_arn and snowflake_external_id are set and applied."
  value       = local.snowflake_trust_ready
}

output "ingest_write_policy_arn" {
  description = "Policy for the ingestion job, attached to the ingest role."
  value       = aws_iam_policy.ingest_write.arn
}

output "ingest_role_arn" {
  description = "Use as role_arn in the weatherstream-ingest AWS CLI profile (ingestion/README.md)."
  value       = aws_iam_role.ingest.arn
}

output "alert_topic_arn" {
  description = "Set as ALERT_SNS_TOPIC_ARN in orchestration/.env. Airflow publishes failure alerts here."
  value       = aws_sns_topic.alerts.arn
}
