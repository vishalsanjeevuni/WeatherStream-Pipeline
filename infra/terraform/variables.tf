variable "project_name" {
  description = "Short name used in resource names and tags."
  type        = string
  default     = "weatherstream"
}

variable "aws_region" {
  description = "AWS region. Keep us-east-1, where the NOAA bucket lives, so the copy from NOAA stays in one region. The Snowflake account can be in another region."
  type        = string
  default     = "us-east-1"
}

variable "raw_retention_days" {
  description = "Days to keep raw copies in S3. NOAA's bucket is the system of record, so the raw zone is only a replay buffer."
  type        = number
  default     = 90
}

variable "budget_limit_usd" {
  description = "Monthly AWS budget in USD. Alerts go out at 80% of actual spend and when forecast spend passes 100%."
  type        = number
  default     = 10
}

variable "budget_alert_email" {
  description = "Email address for the budget alerts. Set it in terraform.tfvars, which is gitignored."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+$", var.budget_alert_email))
    error_message = "budget_alert_email must be an email address."
  }
}

variable "snowflake_iam_user_arn" {
  description = "storage_aws_iam_user_arn output of infra/snowflake. Leave null until that is applied."
  type        = string
  default     = null
}

variable "snowflake_external_id" {
  description = "storage_aws_external_id output of infra/snowflake. Leave null until that is applied."
  type        = string
  default     = null
}
