# Two roles, each with only what its job needs:
#   LOADER:      runs COPY INTO from the stage into tables in LANDING
#   TRANSFORMER: dbt. Reads LANDING, builds tables and views in STAGING and MARTS
# Both roles are granted to SYSADMIN, Snowflake's recommended place for custom
# roles, so admins can manage what these roles create.

resource "snowflake_account_role" "loader" {
  name    = "${local.prefix}_LOADER"
  comment = "Loads raw files from the stage into LANDING."
}

resource "snowflake_account_role" "transformer" {
  name    = "${local.prefix}_TRANSFORMER"
  comment = "Runs dbt: reads LANDING, builds STAGING and MARTS."
}

locals {
  pipeline_roles = {
    loader      = snowflake_account_role.loader.name
    transformer = snowflake_account_role.transformer.name
  }
}

# Both roles: run queries on the warehouse and see the database.

resource "snowflake_grant_privileges_to_account_role" "warehouse_usage" {
  for_each = local.pipeline_roles

  account_role_name = each.value
  privileges        = ["USAGE"]

  on_account_object {
    object_type = "WAREHOUSE"
    object_name = snowflake_warehouse.pipeline.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "database_usage" {
  for_each = local.pipeline_roles

  account_role_name = each.value
  privileges        = ["USAGE"]

  on_account_object {
    object_type = "DATABASE"
    object_name = snowflake_database.weatherstream.name
  }
}

# LOADER: create the landing table and read files through the stage.

resource "snowflake_grant_privileges_to_account_role" "loader_landing" {
  account_role_name = snowflake_account_role.loader.name
  privileges        = ["USAGE", "CREATE TABLE"]

  on_schema {
    schema_name = snowflake_schema.landing.fully_qualified_name
  }
}

resource "snowflake_grant_privileges_to_account_role" "loader_stage" {
  account_role_name = snowflake_account_role.loader.name
  privileges        = ["USAGE"]

  on_schema_object {
    object_type = "STAGE"
    object_name = snowflake_stage_external_s3.raw.fully_qualified_name
  }
}

resource "snowflake_grant_privileges_to_account_role" "loader_file_format" {
  account_role_name = snowflake_account_role.loader.name
  privileges        = ["USAGE"]

  on_schema_object {
    object_type = "FILE FORMAT"
    object_name = snowflake_file_format_csv.ghcn.fully_qualified_name
  }
}

# TRANSFORMER: read every table in LANDING, including tables created later.

resource "snowflake_grant_privileges_to_account_role" "transformer_landing" {
  account_role_name = snowflake_account_role.transformer.name
  privileges        = ["USAGE"]

  on_schema {
    schema_name = snowflake_schema.landing.fully_qualified_name
  }
}

resource "snowflake_grant_privileges_to_account_role" "transformer_landing_future_tables" {
  account_role_name = snowflake_account_role.transformer.name
  privileges        = ["SELECT"]

  on_schema_object {
    future {
      object_type_plural = "TABLES"
      in_schema          = snowflake_schema.landing.fully_qualified_name
    }
  }
}

# TRANSFORMER: build tables and views in STAGING and MARTS.

resource "snowflake_grant_privileges_to_account_role" "transformer_build" {
  for_each = {
    staging = snowflake_schema.staging.fully_qualified_name
    marts   = snowflake_schema.marts.fully_qualified_name
  }

  account_role_name = snowflake_account_role.transformer.name
  privileges        = ["USAGE", "CREATE TABLE", "CREATE VIEW"]

  on_schema {
    schema_name = each.value
  }
}

# Role hierarchy.

resource "snowflake_grant_account_role" "to_sysadmin" {
  for_each = local.pipeline_roles

  role_name        = each.value
  parent_role_name = "SYSADMIN"
}

resource "snowflake_grant_account_role" "to_user" {
  for_each = { for key, role in local.pipeline_roles : key => role if var.user_name != null }

  role_name = each.value
  user_name = var.user_name
}
