-- One row per station, cut out of ghcnd-stations.txt.
--
-- The file is fixed width. Field positions (1-based) from NOAA's readme:
--   ID 1-11, LATITUDE 13-20, LONGITUDE 22-30, ELEVATION 32-37, STATE 39-40, NAME 42-71
-- The same positions are checked before load in ingestion/checks.py.

with parsed as (

    select
        substr(line, 1, 11)                                as station_id,
        -- The first two characters of a station ID are its country code (FIPS).
        substr(line, 1, 2)                                 as country_code,
        nullif(trim(substr(line, 39, 2)), '')              as state_code,
        trim(substr(line, 42, 30))                         as station_name,
        to_decimal(trim(substr(line, 13, 8)), 9, 4)        as latitude,
        to_decimal(trim(substr(line, 22, 9)), 9, 4)        as longitude,
        -- NOAA writes -999.9 when the elevation is unknown. The checks before
        -- load do not cover elevation, so a malformed one becomes null (TRY_)
        -- instead of stopping the build. Latitude and longitude are checked.
        nullif(try_to_decimal(trim(substr(line, 32, 6)), 7, 1), -999.9) as elevation_m,
        to_date(
            regexp_substr(source_file, 'ingest_date=([0-9]{4}-[0-9]{2}-[0-9]{2})', 1, 1, 'e', 1)
        )                                                  as ingest_date,
        loaded_at
    from {{ source('ghcn', 'stations_raw') }}

)

select
    station_id,
    country_code,
    state_code,
    station_name,
    latitude,
    longitude,
    elevation_m,
    ingest_date
from parsed
-- Every run loads a fresh copy of the list. Keep each station's newest copy,
-- so a station that NOAA later drops still matches its old observations.
qualify row_number() over (
    partition by station_id
    order by ingest_date desc, loaded_at desc
) = 1
