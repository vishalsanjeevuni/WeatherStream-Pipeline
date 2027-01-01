-- Delete the older copies of each year's file from the landing table. Run as
-- WEATHERSTREAM_LOADER. The nightly Airflow run does this as its last task,
-- prune_landing, after dbt build has succeeded.
--
-- Why it is safe: NOAA rewrites each yearly file every day, so the newest copy
-- of a year is the whole truth for that year. Staging only ever reads the
-- newest copy, even on dbt build --full-refresh, so an older copy is never
-- needed again. If you ever want one back, the raw zone keeps every copy for
-- raw_retention_days (90 by default) under its own ingest_date= path.
--
-- Why it is needed: each night appends a full copy of the newest years to
-- landing, tens of millions of rows a copy. Without this, landing grows by
-- that much every night.
--
-- Only GHCN_DAILY_RAW is pruned. The station list is small, and
-- stg_ghcn__stations keeps a station that drops out of NOAA's newest list by
-- reading it from an older copy, so those copies stay.
--
-- A rerun deletes nothing: after the first run there is one copy per year.
-- Time Travel keeps deleted rows for a day, if a delete ever needs undoing.
--
-- Not yet run against Snowflake.

USE ROLE WEATHERSTREAM_LOADER;
USE WAREHOUSE WEATHERSTREAM_WH;
USE SCHEMA WEATHERSTREAM.LANDING;

DELETE FROM GHCN_DAILY_RAW
WHERE source_file IN (
    SELECT source_file
    FROM (
        -- One row per loaded file, with the year it holds and the day it was
        -- copied. source_file looks like by_year/ingest_date=2027-01-12/2026.csv.gz
        SELECT DISTINCT
            source_file,
            REGEXP_SUBSTR(source_file, '([0-9]{4})[.]csv[.]gz$', 1, 1, 'e', 1) AS data_year,
            TO_DATE(
                REGEXP_SUBSTR(source_file, 'ingest_date=([0-9]{4}-[0-9]{2}-[0-9]{2})', 1, 1, 'e', 1)
            ) AS ingest_date
        FROM GHCN_DAILY_RAW
    )
    -- Every file of a year except the newest copy.
    QUALIFY ingest_date < MAX(ingest_date) OVER (PARTITION BY data_year)
);
