"""Checks that run on every raw file before Snowflake sees it.

Each check reads a file once, line by line, and returns a CheckReport. The
functions take plain text lines rather than S3 objects, so the unit tests can
feed them a few hand-written rows and the same code checks a full year.
"""

import csv
import gzip
import re
import zlib
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

# The data contract for the yearly files, from NOAA's GHCN-Daily readme:
# one row per station, day and element, eight comma-separated columns.
YEAR_FILE_COLUMNS = (
    "station_id",  # 11 characters, for example USW00094728
    "date",  # YYYYMMDD
    "element",  # 4 characters, for example TMAX
    "value",  # whole number, in the element's unit (tenths of a degree C for TMAX)
    "m_flag",  # measurement flag, often empty
    "q_flag",  # quality flag, empty when the value passed NOAA's checks
    "s_flag",  # source flag
    "obs_time",  # HHMM, often empty
)

# The elements the warehouse keeps. Every yearly file must contain all of them.
KEPT_ELEMENTS = ("TMAX", "TMIN", "PRCP", "SNOW", "SNWD")

# A station ID is exactly 11 letters, digits, hyphens or underscores. Most have only
# letters and digits, but NOAA's real files also hold IDs like BR00A6-0010 (Brazil)
# and US10box_001 (US). Seen in the first real run, Dec 30, 2026.
STATION_ID = re.compile(r"[A-Za-z0-9_-]{11}")

# A file with fewer rows than this share of the previous copy of the same year
# fails. NOAA revises old data, but a big drop usually means a truncated file.
DEFAULT_MIN_ROW_RATIO = 0.9

# What Python raises part way through a file that is itself damaged: cut short,
# not gzip, corrupt, or not UTF-8. A lost connection raises other errors, which
# are not caught here: the file may be fine, so the run stops and can be rerun.
DAMAGED_FILE_ERRORS = (EOFError, gzip.BadGzipFile, zlib.error, UnicodeDecodeError, csv.Error)


@dataclass
class CheckReport:
    """What the checks found in one file. Saved as JSON next to the file."""

    file: str
    rows: int = 0
    has_header: bool = False
    previous_rows: int | None = None
    element_counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {**asdict(self), "passed": self.passed}


class _Problems:
    """Counts row-level problems by kind and remembers the first line of each."""

    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()
        self.first_line: dict[str, int] = {}

    def add(self, kind: str, line_number: int) -> None:
        self.counts[kind] += 1
        self.first_line.setdefault(kind, line_number)

    def messages(self) -> list[str]:
        return [
            f"{count} rows with {kind} (first at line {self.first_line[kind]})"
            for kind, count in self.counts.items()
        ]


def _days_in_year(year: int) -> set[str]:
    """Every valid YYYYMMDD string in the year, so one set lookup per row checks
    both that the date is real and that it falls inside the file's year."""
    day = date(year, 1, 1)
    days = set()
    while day.year == year:
        days.add(day.strftime("%Y%m%d"))
        day += timedelta(days=1)
    return days


def _until_damaged(rows, report: CheckReport):
    """Yield rows until the end of the file. If the file turns out to be damaged,
    add that to the report and stop, so the file is quarantined like any other
    bad file instead of crashing the run."""
    try:
        yield from rows
    except DAMAGED_FILE_ERRORS as error:
        report.errors.append(
            f"the file is damaged, not readable to the end ({type(error).__name__}: {error})"
        )


def _looks_like_header(row: list[str]) -> bool:
    """A data row starts with an 11-character station ID and a numeric date.
    A header row has neither. A data row with only one of the two broken is
    still treated as data, so the row checks report it."""
    if len(row) < 2:
        return False
    looks_like_station = STATION_ID.fullmatch(row[0]) is not None
    looks_like_date = row[1].isdigit()
    return not looks_like_station and not looks_like_date


def check_year_file(
    lines,
    *,
    year: int,
    file: str,
    previous_rows: int | None = None,
    min_row_ratio: float = DEFAULT_MIN_ROW_RATIO,
    expect_header: bool = False,
) -> CheckReport:
    """Check one yearly GHCN-Daily file, such as 2025.csv.gz after unzipping.

    lines: any iterable of text lines (an open file, or a list in the tests).
    previous_rows: row count of the last good copy of the same year, if any.
    expect_header: must match ghcn_csv_skip_header in infra/snowflake. Snowflake
        skips a fixed number of lines, so a header that appears or disappears
        would load as data or cost the first real row.
    """
    report = CheckReport(file=file, previous_rows=previous_rows)
    valid_days = _days_in_year(year)
    problems = _Problems()
    elements: Counter[str] = Counter()
    # QUOTE_NONE reads quotes as plain characters, the way Snowflake's file format
    # (GHCN_CSV) does, so a file with quoted fields fails instead of loading badly.
    reader = csv.reader(lines, quoting=csv.QUOTE_NONE)

    for row in _until_damaged(reader, report):
        line = reader.line_num

        # Record a header on the first line. Whether it should be there is
        # checked after the loop.
        if line == 1 and _looks_like_header(row):
            report.has_header = True
            if len(row) != len(YEAR_FILE_COLUMNS):
                problems.add("a header that is not 8 columns", line)
            continue

        report.rows += 1
        if len(row) != len(YEAR_FILE_COLUMNS):
            problems.add("the wrong number of columns", line)
            continue  # the other checks need the columns in the right place

        station_id, day, element, value = row[0], row[1], row[2], row[3]
        if not STATION_ID.fullmatch(station_id):
            problems.add("a malformed station ID", line)
        if day not in valid_days:
            problems.add(f"a date that is not a day in {year}", line)
        if not (len(element) == 4 and element.isalnum() and element == element.upper()):
            problems.add("a malformed element code", line)
        if not value.lstrip("-").isdigit():
            problems.add("a value that is not a whole number", line)
        if element in KEPT_ELEMENTS:
            elements[element] += 1

    report.element_counts = {element: elements[element] for element in KEPT_ELEMENTS}
    report.errors.extend(problems.messages())

    if report.has_header and not expect_header:
        report.errors.append(
            "the file has a header row, but none is expected. If NOAA now adds one, set "
            "ghcn_csv_skip_header = 1 in infra/snowflake and run with --expect-header"
        )
    if expect_header and report.rows and not report.has_header:
        report.errors.append(
            "the file has no header row, but one is expected. If NOAA dropped it, set "
            "ghcn_csv_skip_header = 0 in infra/snowflake and run without --expect-header"
        )

    if report.rows == 0:
        report.errors.append("the file has no data rows")
    elif previous_rows and report.rows < previous_rows * min_row_ratio:
        report.errors.append(
            f"the file has {report.rows} rows, under {min_row_ratio:.0%} of the "
            f"{previous_rows} rows in the previous copy of {year}"
        )

    missing = [element for element in KEPT_ELEMENTS if elements[element] == 0]
    if report.rows and missing:
        report.errors.append(f"no rows for the kept elements {', '.join(missing)}")

    return report


def check_stations_file(lines, *, file: str) -> CheckReport:
    """Check ghcnd-stations.txt, a fixed-width file with one station per line.

    Columns (1-based, from NOAA's readme): ID 1-11, LATITUDE 13-20,
    LONGITUDE 22-30, ELEVATION 32-37, STATE 39-40, NAME 42-71.
    """
    report = CheckReport(file=file)
    problems = _Problems()

    for line_number, line in enumerate(_until_damaged(lines, report), start=1):
        if not line.strip():
            continue
        report.rows += 1

        station_id = line[0:11]
        if not STATION_ID.fullmatch(station_id):
            problems.add("a malformed station ID", line_number)

        try:
            latitude = float(line[12:20])
            longitude = float(line[21:30])
        except ValueError:
            problems.add("a latitude or longitude that is not a number", line_number)
            continue
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            problems.add("a latitude or longitude out of range", line_number)

    report.errors.extend(problems.messages())
    if report.rows == 0:
        report.errors.append("the file has no stations")
    return report
