-- Fails if the calendar stops before Dec 31 of the current year (UTC, the clock
-- the ingestion job uses). Then the newest observations would have no date row.
select max(date_day) as last_day
from {{ ref('dim_date') }}
having max(date_day) < date_from_parts(year(sysdate()), 12, 31)
