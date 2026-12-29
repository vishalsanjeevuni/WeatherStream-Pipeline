-- One row per day, from var('dim_date_start') to Dec 31 of the current year.
-- "Current" is by UTC, the clock the ingestion job uses: SYSDATE() is UTC, while
-- CURRENT_DATE() follows the Snowflake session, Los Angeles time by default,
-- where the new year starts up to 8 hours later.
--
-- GENERATOR makes the rows. SEQ4() can skip numbers, so ROW_NUMBER() turns the
-- rows into a gap-free count of days. 120,000 rows is about 328 years, enough
-- to start in 1763, the first year of GHCN-Daily; the WHERE trims the end.

with days as (

    select
        dateadd(
            day,
            row_number() over (order by seq4()) - 1,
            '{{ var("dim_date_start") }}'::date
        ) as date_day
    from table(generator(rowcount => 120000))

)

select
    date_day,
    year(date_day)                   as calendar_year,
    quarter(date_day)                as calendar_quarter,
    month(date_day)                  as calendar_month,
    monthname(date_day)              as month_name,
    day(date_day)                    as day_of_month,
    dayofyear(date_day)              as day_of_year,
    dayofweekiso(date_day)           as day_of_week_iso,  -- 1 = Monday
    dayname(date_day)                as day_name,
    dayofweekiso(date_day) in (6, 7) as is_weekend
from days
where date_day <= date_from_parts(year(sysdate()), 12, 31)
