-- The fact table: one row per station, date and element, with the value in
-- standard units (degrees C, mm). Its keys point at dim_station, dim_date and
-- dim_element.
--
-- Rebuilt in full from staging on every run. Staging is the incremental layer,
-- so this stays a simple, always-correct copy. Switch it to incremental only if
-- the build gets slow.

select
    o.station_id,
    o.observation_date,
    o.element,
    -- For example TMAX 253 (tenths of a degree) * 0.1 = 25.3 degrees C.
    (o.value_raw * e.scale_factor)::number(12, 1)  as value,
    o.m_flag,
    o.q_flag,
    o.s_flag,
    o.obs_time,
    o.ingest_date
from {{ ref('stg_ghcn__daily_observation') }} as o
-- Inner join is safe: staging keeps only elements that are in dim_element.
inner join {{ ref('dim_element') }} as e
    on o.element = e.element
