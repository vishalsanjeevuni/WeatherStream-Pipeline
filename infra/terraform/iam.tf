# IAM for the raw zone.
#
# 1. A role that Snowflake's storage integration assumes to read the raw zone.
#    Snowflake only gives you its IAM user ARN and external ID after the
#    integration exists, so this is a two-step setup: apply now with the
#    snowflake_* variables unset, apply infra/snowflake with the role ARN from
#    the outputs, copy its two outputs into terraform.tfvars, then apply again.
# 2. A role and policy for the ingestion job that copies files into the raw zone.

locals {
  snowflake_trust_ready = var.snowflake_iam_user_arn != null && var.snowflake_external_id != null

  # Until Snowflake's details are set, the role trusts only this AWS account.
  snowflake_principal = local.snowflake_trust_ready ? var.snowflake_iam_user_arn : "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"
}

data "aws_iam_policy_document" "snowflake_trust" {
  statement {
    sid     = "SnowflakeAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = [local.snowflake_principal]
    }

    # The external ID stops any other Snowflake customer from using this role.
    dynamic "condition" {
      for_each = local.snowflake_trust_ready ? [var.snowflake_external_id] : []

      content {
        test     = "StringEquals"
        variable = "sts:ExternalId"
        values   = [condition.value]
      }
    }
  }
}

data "aws_iam_policy_document" "snowflake_read" {
  statement {
    sid       = "ReadRawFiles"
    effect    = "Allow"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.raw.arn}/ghcn/*"]
  }

  statement {
    sid       = "FindBucketRegion"
    effect    = "Allow"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.raw.arn]
  }

  statement {
    sid       = "ListRawPrefix"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["ghcn/*"]
    }
  }
}

resource "aws_iam_role" "snowflake_s3_read" {
  name               = "${var.project_name}-snowflake-s3-read"
  description        = "Assumed by the Snowflake storage integration to read the raw zone."
  assume_role_policy = data.aws_iam_policy_document.snowflake_trust.json
}

resource "aws_iam_policy" "snowflake_read" {
  name        = "${var.project_name}-snowflake-read-raw"
  description = "Read-only access to the ghcn/ prefix of the raw bucket."
  policy      = data.aws_iam_policy_document.snowflake_read.json
}

resource "aws_iam_role_policy_attachment" "snowflake_read" {
  role       = aws_iam_role.snowflake_s3_read.name
  policy_arn = aws_iam_policy.snowflake_read.arn
}

# The ingestion job (python -m ingestion, later run by Airflow) uses its own
# role instead of your personal profile, so it can only touch what it needs.
data "aws_iam_policy_document" "ingest_write" {
  statement {
    sid       = "WriteRawAndQuarantine"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = [
      "${aws_s3_bucket.raw.arn}/incoming/*",
      "${aws_s3_bucket.raw.arn}/ghcn/*",
      "${aws_s3_bucket.raw.arn}/quarantine/*",
    ]
  }

  statement {
    sid       = "ListRawBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]
  }

  # NOAA's bucket is public, but it is in another AWS account. A request signed
  # by this role is allowed only if this policy also allows it.
  statement {
    sid       = "ReadNoaaFiles"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["arn:aws:s3:::noaa-ghcn-pds/*"]
  }

  # Without list access, S3 answers a missing NOAA file with 403 instead of 404.
  statement {
    sid       = "ListNoaaBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = ["arn:aws:s3:::noaa-ghcn-pds"]
  }
}

resource "aws_iam_policy" "ingest_write" {
  name        = "${var.project_name}-ingest-write-raw"
  description = "For the ingestion job: copy NOAA files into the raw zone and move failed files to quarantine."
  policy      = data.aws_iam_policy_document.ingest_write.json
}

# Any principal in this account that is itself allowed sts:AssumeRole (your
# own admin profile, for example) can take on this role. No access keys are
# created: the AWS CLI and boto3 swap your profile for short-lived role
# credentials through a profile with role_arn and source_profile.
data "aws_iam_policy_document" "ingest_trust" {
  statement {
    sid     = "AssumeFromThisAccount"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
}

resource "aws_iam_role" "ingest" {
  name               = "${var.project_name}-ingest"
  description        = "Runs python -m ingestion: NOAA to the raw zone, checks and quarantine."
  assume_role_policy = data.aws_iam_policy_document.ingest_trust.json
}

resource "aws_iam_role_policy_attachment" "ingest_write" {
  role       = aws_iam_role.ingest.name
  policy_arn = aws_iam_policy.ingest_write.arn
}
