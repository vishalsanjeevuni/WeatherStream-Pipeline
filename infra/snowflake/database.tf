# One database with a schema per layer of the pipeline:
#   LANDING: the external stage on the raw zone, and the landing table COPY INTO fills
#   STAGING: cleaned rows, one per station, date and element (dbt, week 3)
#   MARTS:   the star schema (dbt, week 3)

resource "snowflake_database" "weatherstream" {
  name    = local.prefix
  comment = "WeatherStream v2: NOAA GHCN-Daily batch warehouse."
}

resource "snowflake_schema" "landing" {
  database = snowflake_database.weatherstream.name
  name     = "LANDING"
  comment  = "Stage on the S3 raw zone and the landing table loaded by COPY INTO."
}

resource "snowflake_schema" "staging" {
  database = snowflake_database.weatherstream.name
  name     = "STAGING"
  comment  = "One row per station, date and element. Built by dbt."
}

resource "snowflake_schema" "marts" {
  database = snowflake_database.weatherstream.name
  name     = "MARTS"
  comment  = "Star schema: fct_daily_observation and its dimensions. Built by dbt."
}
