-- Landing tables: run once, as WEATHERSTREAM_LOADER, before the first load.
-- Safe to rerun: CREATE TABLE IF NOT EXISTS leaves an existing table and its
-- rows alone.
--
-- A landing table holds each raw file as it arrived, every column as text, plus
-- where the row came from and when it was loaded. Nothing is cleaned or typed
-- here. dbt does that in STAGING, where the data contract is enforced.
--
-- First run against Snowflake on Dec 30, 2026.

USE ROLE WEATHERSTREAM_LOADER;
USE WAREHOUSE WEATHERSTREAM_WH;
USE SCHEMA WEATHERSTREAM.LANDING;

-- One row per line of a yearly file. The first eight columns follow the data
-- contract in ingestion/checks.py (YEAR_FILE_COLUMNS). "date" is called
-- obs_date here so it never reads like the DATE type.
CREATE TABLE IF NOT EXISTS GHCN_DAILY_RAW (
    station_id      VARCHAR,
    obs_date        VARCHAR,                -- YYYYMMDD
    element         VARCHAR,
    value           VARCHAR,                -- whole number, in the element's raw unit
    m_flag          VARCHAR,
    q_flag          VARCHAR,
    s_flag          VARCHAR,
    obs_time        VARCHAR,                -- HHMM, often empty
    source_file     VARCHAR       NOT NULL, -- path in the stage, includes ingest_date=
    source_file_row NUMBER        NOT NULL, -- line number in that file
    loaded_at       TIMESTAMP_LTZ NOT NULL  -- when COPY INTO read the file
)
COMMENT = 'NOAA GHCN-Daily yearly files as loaded by COPY INTO. One copy per ingest date.';

-- One row per line of ghcnd-stations.txt. The file is fixed width, so the whole
-- line lands in one column and dbt cuts it into fields by position.
CREATE TABLE IF NOT EXISTS GHCN_STATIONS_RAW (
    line            VARCHAR,
    source_file     VARCHAR       NOT NULL,
    source_file_row NUMBER        NOT NULL,
    loaded_at       TIMESTAMP_LTZ NOT NULL
)
COMMENT = 'NOAA ghcnd-stations.txt, one fixed-width line per row.';
