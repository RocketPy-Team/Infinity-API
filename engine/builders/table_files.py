"""Rows of numbers from a table file the app read itself: a ``.csv`` (or any
text) of rows separated by commas, with one header line at most, as
RocketPy reads a table given as a file.

Each row must hold exactly as many numbers as asked: 2 for a value against
time or a profile, 3 for a density against temperature and pressure, up to
12 for a coefficient against several variables (``alpha``, ``mach``, ...).
Asked for none, every row must hold as many as the first, 2 at least. There
must be at least as many rows as columns, as RocketPy's ``Function`` needs.
For two columns asked for, the first must grow from row to row. A first
line of names is the header, and its names come back. What cannot be read
is said in plain words, as one problem on the request's ``text``, naming
the line.
"""

from __future__ import annotations

from typing import Optional

from engine.builders.thrust_files import _NUMBER, _error, _warning
from engine.results.motor import TablePoints

_COUNTS = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
}


def _count(number: int) -> str:
    return _COUNTS.get(number, str(number))


def read_table_file(
    name: str, text: str, columns: Optional[int] = None
) -> TablePoints:
    """The rows of the table file ``name`` holding ``text``, each of
    ``columns`` numbers, or of as many as the first row when ``columns`` is
    None."""
    rows: list[list[float]] = []
    lines: list[int] = []
    header: Optional[list[str]] = None
    width = columns
    seen = 0
    for number, line in enumerate(text.lstrip("﻿").splitlines(), 1):
        if not line.strip():
            continue
        seen += 1
        values = [
            value.strip().strip('"').strip() for value in line.split(",")
        ]
        numeric = all(_NUMBER.match(value) for value in values)
        if seen == 1 and any(v and not _NUMBER.match(v) for v in values):
            header = values
            continue  # the header line: a name among its values
        if width is None:
            if not numeric:
                return _failed(
                    f"Line {number} of '{name}' is not a row of numbers: "
                    f"'{line.strip()[:60]}'. Each line holds numbers "
                    "separated by commas, after one header line at most."
                )
            if len(values) < 2:
                return _failed(
                    f"Line {number} of '{name}' holds one number: a table "
                    "has two columns at least."
                )
            width = len(values)
        if len(values) != width or not numeric:
            count = _count(width)
            if columns is None:
                return _failed(
                    f"Line {number} of '{name}' is not {count} numbers, as "
                    f"the first row is: '{line.strip()[:60]}'. Each line "
                    "holds the same count of numbers separated by commas, "
                    "after one header line at most."
                )
            return _failed(
                f"Line {number} of '{name}' is not {count} numbers: "
                f"'{line.strip()[:60]}'. Each line holds {count} numbers "
                "separated by commas, after one header line at most."
            )
        rows.append([float(value) for value in values])
        lines.append(number)
    if not rows:
        return _failed(f"'{name}' has no rows of numbers.")
    count = _count(width)
    if len(rows) < width:
        return _failed(
            f"'{name}' has {len(rows)} row{'s' if len(rows) > 1 else ''}: a "
            f"table of {count} columns needs {count} rows at least."
        )
    if columns == 2:
        for index in range(1, len(rows)):
            before, value = rows[index - 1][0], rows[index][0]
            if value <= before:
                return _failed(
                    f"The first column of '{name}' does not grow at line "
                    f"{lines[index]} ({before:g}, then {value:g}): each row "
                    "must come after the one before."
                )
    problems = []
    if header is not None and len(header) != width and columns not in (2, 3):
        problems.append(
            _warning(
                f"The header of '{name}' names {len(header)} column"
                f"{'s' if len(header) != 1 else ''} and its rows hold "
                f"{count} numbers."
            )
        )
    return TablePoints(rows=rows, header=header, problems=problems)


def _failed(message: str) -> TablePoints:
    return TablePoints(
        message="The file could not be read", problems=[_error(message)]
    )
