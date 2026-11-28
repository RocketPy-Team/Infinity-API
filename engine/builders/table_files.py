"""Rows of numbers from a table file the app read itself: a ``.csv`` (or any
text) of rows separated by commas, with one header line at most, as
RocketPy reads a table given as a file.

Each row must hold exactly as many numbers as asked (2 for a value against
time or a profile, 3 for a density against temperature and pressure), and
there must be at least that many rows, as RocketPy's ``Function`` needs.
For two columns the first must grow from row to row. What cannot be read is
said in plain words, as one problem on the request's ``text``, naming the
line.
"""

from __future__ import annotations

from engine.builders.thrust_files import _NUMBER, _error
from engine.results.motor import TablePoints

_COUNTS = {2: "two", 3: "three"}


def read_table_file(name: str, text: str, columns: int) -> TablePoints:
    """The rows of the table file ``name`` holding ``text``, each of
    ``columns`` numbers."""
    count = _COUNTS[columns]
    rows: list[list[float]] = []
    lines: list[int] = []
    seen = 0
    for number, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if not line.strip():
            continue
        seen += 1
        values = [
            value.strip().strip('"').strip() for value in line.split(",")
        ]
        numeric = all(_NUMBER.match(value) for value in values)
        if seen == 1 and any(v and not _NUMBER.match(v) for v in values):
            continue  # the header line: a name among its values
        if len(values) != columns or not numeric:
            return _failed(
                f"Line {number} of '{name}' is not {count} numbers: "
                f"'{line.strip()[:60]}'. Each line holds {count} numbers "
                "separated by commas, after one header line at most."
            )
        rows.append([float(value) for value in values])
        lines.append(number)
    if not rows:
        return _failed(f"'{name}' has no rows of numbers.")
    if len(rows) < columns:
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
    return TablePoints(rows=rows)


def _failed(message: str) -> TablePoints:
    return TablePoints(
        message="The file could not be read", problems=[_error(message)]
    )
