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
--      The exception is an element this table has no rows for, because it was
--      just added to dim_element: read all of its rows, so it gets its history.
--   3. Keep only the newest copy of each year's file. NOAA rewrites the whole
--      file each day, so its newest copy is the full truth for that year. Skip
--      a copy that is older than the one this table was built from, even if it
--      was loaded later, so an old value never replaces a newer one.
--   4. dbt MERGEs the result on station, date and element: a changed value
--      updates its row, a new key inserts one. A second run changes nothing.
--
-- MERGE never deletes, so a row NOAA drops from the file stays here until
-- dbt build --full-refresh, which reads every row in landing and, by step 3,
-- rebuilds each year from its newest copy only.

with {% if is_incremental() %}already_built as (

    -- The ingest date of the newest copy of each year already in this table.
    select
        year(observation_date) as data_year,
        max(ingest_date)       as newest_ingest_date
    from {{ this }}
    group by year(observation_date)

),

built_elements as (

    select distinct element
    from {{ this }}

),

{% endif %}landing as (

    select
        raw.station_id,
        raw.obs_date,
        raw.element,
        raw.value,
        raw.m_flag,
        raw.q_flag,
        raw.s_flag,
        raw.obs_time,
        raw.source_file,
        raw.loaded_at,
        -- source_file looks like by_year/ingest_date=2027-01-04/2026.csv.gz
        to_date(
            regexp_substr(raw.source_file, 'ingest_date=([0-9]{4}-[0-9]{2}-[0-9]{2})', 1, 1, 'e', 1)
        ) as ingest_date
    from {{ source('ghcn', 'daily_raw') }} as raw
    inner join {{ ref('dim_element') }} as e
        on raw.element = e.element

    {% if is_incremental() %}
        left join built_elements
            on raw.element = built_elements.element
        where
            -- coalesce: if the table exists but is empty, read everything
            raw.loaded_at > (
                select coalesce(max(loaded_at), '1970-01-01'::timestamp_ltz) from {{ this }}
            )
            -- no match in built_elements: a new element, so read all its rows
            or built_elements.element is null
    {% endif %}

),

newest_copy as (

    -- The checks before load make sure every date in a file is in that file's
    -- year, so the year of obs_date tells which yearly file a row came from.
    select landing.*
    from landing

    {% if is_incremental() %}
        left join already_built
            on left(landing.obs_date, 4) = already_built.data_year::varchar
        where
            -- no match in already_built: a year this table does not hold yet
            already_built.data_year is null
            or landing.ingest_date >= already_built.newest_ingest_date
    {% endif %}

    qualify landing.ingest_date = max(landing.ingest_date) over (
        partition by left(landing.obs_date, 4)
    )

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
