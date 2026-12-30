# The resource monitor is the hard cost limit: at 100% of the monthly quota it
# suspends the warehouse after running queries finish, and at 110% it cancels
# them. With no frequency or start time set, the quota resets monthly from the
# day it is created.
resource "snowflake_resource_monitor" "pipeline" {
  name         = "${local.prefix}_MONITOR"
  credit_quota = var.monthly_credit_quota
  notify_users = var.user_name == null ? null : [var.user_name]

  notify_triggers           = [75, 90]
  suspend_trigger           = 100
  suspend_immediate_trigger = 110
}

# X-Small is the smallest size, 1 credit per running hour. It suspends after
# 60 seconds without queries and wakes up on the next one, so idle time is free.
resource "snowflake_warehouse" "pipeline" {
  name                = "${local.prefix}_WH"
  warehouse_size      = "XSMALL"
  auto_suspend        = 60
  auto_resume         = "true"
  initially_suspended = true
  resource_monitor    = snowflake_resource_monitor.pipeline.name
  comment             = "Loads and dbt builds for WeatherStream."
}
