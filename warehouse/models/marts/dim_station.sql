-- One row per weather station: where it is and what it is called.

select
    station_id,
    station_name,
    country_code,
    state_code,
    latitude,
    longitude,
    elevation_m
from {{ ref('stg_ghcn__stations') }}
