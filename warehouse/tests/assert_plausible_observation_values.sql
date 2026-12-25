-- Values that passed NOAA's own quality checks (empty q_flag) but fall outside
-- the element's plausible bounds in dim_element.
--
-- A handful is a warning: NOAA misses the odd bad reading. Over 1,000 is an
-- error, because that many usually means a unit bug, such as a temperature left
-- in tenths of a degree.
{{ config(severity='error', warn_if='>0', error_if='>1000') }}

select
    f.station_id,
    f.observation_date,
    f.element,
    f.value,
    e.plausible_min,
    e.plausible_max
from {{ ref('fct_daily_observation') }} as f
inner join {{ ref('dim_element') }} as e
    on f.element = e.element
where f.q_flag is null
  and (f.value < e.plausible_min or f.value > e.plausible_max)
