{#
  Where dbt builds each model.

  dbt's default joins the custom schema to the target schema, so +schema: marts
  would build in STAGING_MARTS. The TRANSFORMER role can only build in STAGING
  and MARTS (infra/snowflake/roles.tf), so use the custom schema name as it is.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim | upper }}
    {%- endif -%}
{%- endmacro %}
