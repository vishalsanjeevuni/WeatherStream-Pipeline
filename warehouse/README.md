# Warehouse: landing tables and the dbt star schema

Status: first run against Snowflake on Dec 30, 2026, with the station list (133,041 rows) and 2025 (36,431,093 rows). All 29 dbt steps passed, and the fact table has 28,617,708 rows. A second load and build left every count the same. CI runs `dbt parse`.

## How data moves

```
S3 raw zone (ghcn/)                       ingestion/, weeks 1 and 2
  -> LANDING.GHCN_DAILY_RAW, GHCN_STATIONS_RAW   load/02_copy_into_landing.sql, as WEATHERSTREAM_LOADER
  -> STAGING.stg_ghcn__*                         dbt, as WEATHERSTREAM_TRANSFORMER
  -> MARTS.fct_daily_observation + dimensions    dbt
```

1. **Landing (`load/`).** Plain SQL, run as the loader role. `01_create_landing_tables.sql` runs once. `02_copy_into_landing.sql` runs after each ingestion run and loads only files it has not loaded before. Every column lands as text, plus the file path, line number and load time.
2. **Staging (dbt).** `stg_ghcn__daily_observation` types the rows and keeps one per station, date and element. It is incremental: each run reads newly loaded rows (and every row of an element it does not hold yet), keeps the newest copy of each year's file, and MERGEs on station, date and element. A copy older than the one staging was built from is skipped. `stg_ghcn__stations` cuts the fixed-width station list into fields.
3. **Marts (dbt).** The star schema.

| Model | Grain | Built as |
|---|---|---|
| `fct_daily_observation` | one row per station, date and element | table, rebuilt each run; value in degrees C or mm; NOAA flags kept; contract enforced |
| `dim_station` | one row per station | table: name, country code, state, latitude, longitude, elevation |
| `dim_date` | one row per day | table, generated from `dim_date_start` to the end of the current year (UTC) |
| `dim_element` | one row per element | seed (`seeds/dim_element.csv`): name, units, scale factor, plausible bounds |

## Tests and the data contract

- **Contract** on `stg_ghcn__daily_observation` and `fct_daily_observation`: dbt checks column names and types before it builds, and Snowflake enforces `NOT NULL` on every write. Snowflake does not enforce primary or unique keys, so the grain is a test.
- **Grain:** `unique_grain` (in `tests/generic/`) on station, date and element, for staging and the fact table.
- **Accepted values:** the five kept element codes in staging.
- **Relationships:** the fact table's keys exist in `dim_station`, `dim_date` and `dim_element`.
- **Plausible values:** `tests/assert_plausible_observation_values.sql` warns on any value outside its element's bounds that NOAA did not flag, and fails above 1,000 of them (that many usually means a unit bug).
- **Calendar:** `tests/assert_dim_date_reaches_end_of_year.sql` fails if `dim_date` stops before the end of the current year.
- **Unit tests** (in the YAML files): the newest copy of a year's file wins and a dropped row disappears on a full refresh; an older copy loaded later never overwrites a newer value; a new element gets its history; raw values convert to standard units.
- **Freshness:** `dbt source freshness` warns when the newest load is over 36 hours old and errors over 72.

## Run it

Before you start: `infra/snowflake` applied with `user_name` set (so both pipeline roles are granted to you), the AWS trust finished, and at least one year in the raw zone (the week 2 steps). In your terminal, the same `SNOWFLAKE_*` variables as for Terraform (`infra/snowflake/README.md`).

**1. Landing, in a Snowsight worksheet.** Paste and run all of `load/01_create_landing_tables.sql`, then `load/02_copy_into_landing.sql`. Success: each `COPY` returns one row per file with status `LOADED`, and `rows_loaded` for a yearly file equals `rows` in its `.checks.json` report. Then:

```sql
SELECT source_file, COUNT(*) AS rows_loaded, MIN(loaded_at) AS loaded_at
FROM WEATHERSTREAM.LANDING.GHCN_DAILY_RAW
GROUP BY source_file
ORDER BY loaded_at;
```

**2. dbt, from the `warehouse/` folder:**

```bash
python3.12 -m venv venv && source venv/bin/activate   # venv/ is gitignored, .venv/ is not
pip install -r requirements.txt
dbt debug                # Success: "All checks passed!"
dbt build                # seeds, models, unit tests and data tests, in order
dbt source freshness
```

Success: `dbt build` ends with `Completed successfully` and no errors. The plausible-values test may show as a warning; look at its rows before treating it as a problem.

**3. Rerun check.** Run `02_copy_into_landing.sql` again: it loads 0 files. Run `dbt build` again: the row counts stay the same.

```sql
SELECT COUNT(*) FROM WEATHERSTREAM.STAGING.STG_GHCN__DAILY_OBSERVATION;
SELECT COUNT(*) FROM WEATHERSTREAM.MARTS.FCT_DAILY_OBSERVATION;
```

## Adding an element

1. Add its row to `seeds/dim_element.csv`, with units, scale factor and plausible bounds.
2. Add its code to `accepted_values` in `models/staging/_staging.yml`.
3. Run `dbt build`. Staging has no rows for it yet, so it reads all of its rows from landing, including years loaded long ago.

If you remove an element and add it back later, run `dbt build --full-refresh` instead: staging still holds its old rows, so it would not look for the ones it missed.

## Known limits

- **MERGE never deletes.** If NOAA drops a row from the current year's file, the incremental run leaves the old row in staging. `dbt build --full-refresh` fixes it, because it rebuilds each year from its newest copy only.
- **An old replay after a newer load does nothing.** Staging skips a copy older than the one it was built from. To go back to an older copy on purpose, delete the newer rows from landing and run `dbt build --full-refresh`.
- **Landing grows.** Each nightly load appends a full copy of the current year. Staging only ever needs the newest copy of each year, so week 4 can delete older copies after a good build (open question in `docs/v2-design.md`).

## Cost

Everything runs on the X-Small warehouse, which suspends 60 seconds after the last query. On Dec 30, 2026, the first load of 2025 took about a minute, the first `dbt build` 37 seconds and the second 24 seconds. Credits used are not measured yet.
