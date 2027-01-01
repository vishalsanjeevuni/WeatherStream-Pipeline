# Failure alerts for the nightly Airflow run (orchestration/).
#
# One SNS topic with an email subscription. When a task fails for good, Airflow
# publishes a short message to the topic and SNS emails it. Airflow already
# runs as the weatherstream-ingest role, so publishing needs one more
# permission on that role and no new credentials.
#
# The message holds only task names, dates and error text, so the topic uses
# SNS's default settings, without a customer-managed KMS key.

resource "aws_sns_topic" "alerts" {
  name = "${var.project_name}-alerts"
}

# AWS emails a confirmation link to this address after apply. SNS delivers
# nothing until you click it. Same address as the budget alerts.
resource "aws_sns_topic_subscription" "alerts_email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.budget_alert_email
}

data "aws_iam_policy_document" "publish_alerts" {
  statement {
    sid       = "PublishFailureAlerts"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
}

resource "aws_iam_policy" "publish_alerts" {
  name        = "${var.project_name}-publish-alerts"
  description = "For Airflow, running as the ingest role: publish failure alerts to the alerts topic."
  policy      = data.aws_iam_policy_document.publish_alerts.json
}

resource "aws_iam_role_policy_attachment" "ingest_publish_alerts" {
  role       = aws_iam_role.ingest.name
  policy_arn = aws_iam_policy.publish_alerts.arn
}
