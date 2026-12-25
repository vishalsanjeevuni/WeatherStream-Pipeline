{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key=['station_id', 'observation_date', 'element'],
        on_schema_change='fail'
    )
}}

-- One row per station, date and element, for the elements in dim_element.
--
-- How the table stays right when the same data arrives again and again:
--   1. Every night COPY INTO appends a full copy of the current year's file to
--      the landing table. Most rows match last night's copy; a few changed.
--   2. On an incremental run, read only the landing rows loaded since this
--      table was last built: loaded_at after the newest loaded_at already here.
--   3. If those rows hold more than one copy of a year's file (two nights'
--      files loaded together), keep only the newest copy. NOAA rewrites the
--      whole file each day, so its newest copy is the full truth for that year.
--   4. dbt MERGEs the result on station, date and element: a changed value
--      updates its row, a new key inserts one. A second run changes nothing.
--
-- MERGE never deletes, so a row NOAA drops from the file stays here until
-- dbt build --full-refresh, which reads every row in landing and, by step 3,
-- rebuilds each year from its newest copy only.

with landing as (

    select
        station_id,
        obs_date,
        element,
        value,
        m_flag,
        q_flag,
        s_flag,
        obs_time,
        source_file,
        loaded_at,
        -- source_file looks like by_year/ingest_date=2027-01-04/2026.csv.gz
        to_date(
            regexp_substr(source_file, 'ingest_date=([0-9]{4}-[0-9]{2}-[0-9]{2})', 1, 1, 'e', 1)
        ) as ingest_date
    from {{ source('ghcn', 'daily_raw') }}
    where element in (select element from {{ ref('dim_element') }})

    {% if is_incremental() %}
        -- coalesce: if the table exists but is empty, read everything
        and loaded_at > (
            select coalesce(max(loaded_at), '1970-01-01'::timestamp_ltz) from {{ this }}
        )
    {% endif %}

),

newest_copy as (

    select *
    from landing
    -- The checks before load make sure every date in a file is in that file's
    -- year, so the year of obs_date tells which yearly file a row came from.
    qualify ingest_date = max(ingest_date) over (partition by left(obs_date, 4))

),

one_row_per_key as (

    select *
    from newest_copy
    -- Snowflake's MERGE fails when two source rows match the same target row.
    -- After newest_copy that only happens if the same file was loaded twice,
    -- but keep exactly one row per key so the merge can never hit it.
    qualify row_number() over (
        partition by station_id, obs_date, element
        order by loaded_at desc
    ) = 1

)

-- Plain casts, not TRY_ casts: the checks before load already validated these
-- columns, so a failed cast here is a bug and should stop the build.
-- Each cast matches the data_type in _staging.yml, which the contract checks.
select
    station_id::varchar                  as station_id,
    to_date(obs_date, 'YYYYMMDD')        as observation_date,
    element::varchar                     as element,
    to_number(value)::number(38, 0)      as value_raw,
    m_flag::varchar                      as m_flag,
    q_flag::varchar                      as q_flag,
    s_flag::varchar                      as s_flag,
    obs_time::varchar                    as obs_time,
    ingest_date,
    source_file::varchar                 as source_file,
    loaded_at::timestamp_ltz             as loaded_at
from one_row_per_key
