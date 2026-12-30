-- Load every raw file that is not in the landing tables yet. Run as
-- WEATHERSTREAM_LOADER after each ingestion run. In week 4 this becomes the
-- copy_into_landing task in Airflow.
--
-- Why a rerun is safe: Snowflake keeps load metadata for each table (which
-- files it loaded, for 64 days) and skips files it has already loaded. Every
-- ingestion run writes to a new ingest_date= path, so tonight's copy of the
-- current year is a new file and loads, and last night's copy is skipped. A
-- second run right after a good one loads 0 files.
--
-- First run against Snowflake on Dec 30, 2026.

USE ROLE WEATHERSTREAM_LOADER;
USE WAREHOUSE WEATHERSTREAM_WH;
USE SCHEMA WEATHERSTREAM.LANDING;

-- Yearly files. The stage's default file format (GHCN_CSV, from
-- infra/snowflake/stage.tf) reads them. The SELECT adds three columns that are
-- not in the file: its path, the line number and the time the load read it.
-- PATTERN loads only *.csv.gz, so the .checks.json reports next to each file
-- are skipped. The $ pins the match to the end of the path.
COPY INTO GHCN_DAILY_RAW (
    station_id, obs_date, element, value, m_flag, q_flag, s_flag, obs_time,
    source_file, source_file_row, loaded_at
)
FROM (
    SELECT
        t.$1, t.$2, t.$3, t.$4, t.$5, t.$6, t.$7, t.$8,
        METADATA$FILENAME,
        METADATA$FILE_ROW_NUMBER,
        METADATA$START_SCAN_TIME
    FROM @GHCN_RAW/by_year/ t
)
PATTERN = '.*[.]csv[.]gz$'
ON_ERROR = ABORT_STATEMENT;

-- Station list. Plain text, fixed width: with no field delimiter, each whole
-- line is one column ($1).
COPY INTO GHCN_STATIONS_RAW (line, source_file, source_file_row, loaded_at)
FROM (
    SELECT
        t.$1,
        METADATA$FILENAME,
        METADATA$FILE_ROW_NUMBER,
        METADATA$START_SCAN_TIME
    FROM @GHCN_RAW/stations/ t
)
PATTERN = '.*ghcnd-stations[.]txt$'
FILE_FORMAT = (
    TYPE = CSV
    FIELD_DELIMITER = NONE
    ESCAPE_UNENCLOSED_FIELD = NONE
    SKIP_BLANK_LINES = TRUE
)
ON_ERROR = ABORT_STATEMENT;
