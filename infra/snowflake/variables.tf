variable "project_name" {
  description = "Short name used in object names, upper-cased by Snowflake convention."
  type        = string
  default     = "weatherstream"
}

variable "snowflake_role_arn" {
  description = "snowflake_role_arn output of infra/terraform: the IAM role Snowflake assumes to read the raw zone."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:iam::[0-9]{12}:role/", var.snowflake_role_arn))
    error_message = "snowflake_role_arn must be an IAM role ARN."
  }
}

variable "raw_bucket_url" {
  description = "raw_bucket_url output of infra/terraform, for example s3://<bucket>/ghcn/."
  type        = string

  validation {
    condition     = startswith(var.raw_bucket_url, "s3://") && endswith(var.raw_bucket_url, "/")
    error_message = "raw_bucket_url must start with s3:// and end with /."
  }
}

variable "monthly_credit_quota" {
  description = "Credits the warehouse may use per month. An X-Small warehouse uses 1 credit per hour of running time."
  type        = number
  default     = 10
}

variable "ghcn_csv_skip_header" {
  description = "Header rows to skip in NOAA's yearly CSV files: 0 or 1. With 1, run the ingestion with --expect-header, so a file that does not match fails its checks."
  type        = number
  default     = 0

  validation {
    condition     = contains([0, 1], var.ghcn_csv_skip_header)
    error_message = "ghcn_csv_skip_header must be 0 or 1."
  }
}

variable "user_name" {
  description = "Your Snowflake user name. When set, both pipeline roles are granted to you and you get resource monitor emails."
  type        = string
  default     = null
}
