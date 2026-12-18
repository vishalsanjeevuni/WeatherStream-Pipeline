output "raw_bucket_name" {
  description = "Name of the S3 raw zone bucket."
  value       = aws_s3_bucket.raw.bucket
}

output "raw_bucket_url" {
  description = "Use as the URL of the Snowflake external stage (week 2)."
  value       = "s3://${aws_s3_bucket.raw.bucket}/ghcn/"
}

output "snowflake_role_arn" {
  description = "Use as STORAGE_AWS_ROLE_ARN when creating the Snowflake storage integration (week 2)."
  value       = aws_iam_role.snowflake_s3_read.arn
}

output "snowflake_trust_ready" {
  description = "false until snowflake_iam_user_arn and snowflake_external_id are set and applied."
  value       = local.snowflake_trust_ready
}

output "ingest_write_policy_arn" {
  description = "Policy for the ingestion job. Attached in week 2."
  value       = aws_iam_policy.ingest_write.arn
}
