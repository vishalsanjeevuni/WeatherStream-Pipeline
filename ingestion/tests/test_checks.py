"""Unit tests for the checks. They feed hand-written rows, no S3 needed."""

from ingestion.checks import check_stations_file, check_year_file

# One row per kept element, in NOAA's column order:
# station, date, element, value, m_flag, q_flag, s_flag, obs_time
GOOD_ROWS = [
    "USW00094728,20250101,TMAX,72,,,W,2400\n",
    "USW00094728,20250101,TMIN,-38,,,W,2400\n",
    "USW00094728,20250101,PRCP,0,,,W,2400\n",
    "USW00094728,20250101,SNOW,0,,,W,\n",
    "USW00094728,20250101,SNWD,0,,,W,\n",
    "CA006158355,20251231,WT01,1,,,C,\n",  # an element the warehouse does not keep
]


def check(rows, **kwargs):
    return check_year_file(rows, year=2025, file="test.csv", **kwargs)


def test_good_file_without_header_passes():
    report = check(GOOD_ROWS)

    assert report.passed, report.errors
    assert report.rows == 6
    assert report.has_header is False
    assert report.element_counts == {"TMAX": 1, "TMIN": 1, "PRCP": 1, "SNOW": 1, "SNWD": 1}


HEADER = "ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME\n"


def test_expected_header_passes_and_is_not_counted():
    report = check([HEADER, *GOOD_ROWS], expect_header=True)

    assert report.passed, report.errors
    assert report.has_header is True
    assert report.rows == 6


def test_unexpected_header_fails():
    report = check([HEADER, *GOOD_ROWS])

    assert len(report.errors) == 1
    assert "has a header row" in report.errors[0]


def test_missing_header_fails_when_one_is_expected():
    report = check(GOOD_ROWS, expect_header=True)

    assert len(report.errors) == 1
    assert "no header row" in report.errors[0]


def test_quoted_fields_fail():
    # Snowflake's file format would load the quotes as part of each value.
    rows = [*GOOD_ROWS, '"USW00094728","20250102","TMAX","72","","","W","2400"\n']

    report = check(rows)

    assert "1 rows with a malformed station ID (first at line 7)" in report.errors


def test_station_ids_with_a_hyphen_or_underscore_pass():
    # Real NOAA ID shapes: some Brazilian stations use "-", some US ones use "_".
    rows = [
        "BR00E3-0520,20250101,TAVG,223,H,,S,\n",
        *GOOD_ROWS,
        "US10box_001,20250101,PRCP,0,,,N,\n",
    ]

    report = check(rows)

    assert report.passed, report.errors
    assert report.rows == 8


def test_malformed_station_ids_fail():
    # Too short, a space, and a character NOAA does not use.
    for station_id in ("USW0009472", "USW 0094728", "USW0009472*"):
        report = check([*GOOD_ROWS, f"{station_id},20250102,TMAX,72,,,W,\n"])

        assert report.errors == ["1 rows with a malformed station ID (first at line 7)"]


def test_first_row_with_a_hyphen_id_and_a_bad_date_is_not_a_header():
    report = check(["BR00E3-0520,2025-01-01,TAVG,223,H,,S,\n", *GOOD_ROWS])

    assert report.has_header is False
    assert report.errors == ["1 rows with a date that is not a day in 2025 (first at line 1)"]


def test_wrong_column_count_fails_with_line_number():
    rows = [*GOOD_ROWS, "USW00094728,20250102,TMAX,80\n"]

    report = check(rows)

    assert not report.passed
    assert report.errors == ["1 rows with the wrong number of columns (first at line 7)"]


def test_date_outside_the_files_year_fails():
    rows = [*GOOD_ROWS, "USW00094728,20240615,TMAX,250,,,W,\n"]

    report = check(rows)

    assert report.errors == ["1 rows with a date that is not a day in 2025 (first at line 7)"]


def test_impossible_date_fails():
    rows = [*GOOD_ROWS, "USW00094728,20250230,TMAX,250,,,W,\n"]  # February 30

    assert not check(rows).passed


def test_non_numeric_value_fails():
    rows = [*GOOD_ROWS, "USW00094728,20250102,TMAX,warm,,,W,\n"]

    report = check(rows)

    assert report.errors == ["1 rows with a value that is not a whole number (first at line 7)"]


def test_missing_kept_element_fails():
    rows = [row for row in GOOD_ROWS if ",SNWD," not in row]

    report = check(rows)

    assert report.errors == ["no rows for the kept elements SNWD"]


def test_empty_file_fails():
    report = check([])

    assert report.errors == ["the file has no data rows"]


def test_file_much_smaller_than_previous_copy_fails():
    report = check(GOOD_ROWS, previous_rows=100)

    assert not report.passed
    assert "under 90% of the 100 rows" in report.errors[0]


def test_small_drop_from_previous_copy_passes():
    # 6 rows now against 6 or 5 before: NOAA revisions, not a truncated file.
    assert check(GOOD_ROWS, previous_rows=6).passed
    assert check(GOOD_ROWS[:5], previous_rows=5).passed


STATIONS = [
    "ACW00011604  17.1167  -61.7833   10.1    ST JOHNS COOLIDGE FLD\n",
    "USW00094728  40.7789  -73.9692   39.6 NY NEW YORK CNTRL PK TWR          HCN 72506\n",
]


def test_good_stations_file_passes():
    report = check_stations_file(STATIONS, file="stations.txt")

    assert report.passed, report.errors
    assert report.rows == 2


def test_station_list_ids_with_a_hyphen_or_underscore_pass():
    rows = [
        "BR00A6-0010 -19.9500  -49.6700  400.0    RIOLANDIA\n",
        "US10box_001  42.1911 -102.9518 1250.0 NE ALLIANCE 7.4 NW\n",
    ]

    report = check_stations_file([*STATIONS, *rows], file="stations.txt")

    assert report.passed, report.errors
    assert report.rows == 4


def test_station_with_impossible_latitude_fails():
    bad = "XXW00000001  97.0000  -61.7833   10.1    NOWHERE\n"

    report = check_stations_file([*STATIONS, bad], file="stations.txt")

    assert report.errors == ["1 rows with a latitude or longitude out of range (first at line 3)"]


def test_empty_stations_file_fails():
    assert check_stations_file([], file="stations.txt").errors == ["the file has no stations"]
