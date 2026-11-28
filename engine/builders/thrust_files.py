"""Thrust points from a motor file the app read itself: a RASP ``.eng``, a
RockSim ``.rse`` or a ``.csv`` of (time, thrust) rows.

RocketPy reads each (``Motor.import_eng``, ``Motor.import_rse``, and its
``Function`` for a ``.csv``, as a motor given a .csv reads it), from a
temporary file since its readers take a path. What RocketPy cannot read is
said in plain words, as one problem on the request's ``text``; the header's
lengths are given in m (RASP and RockSim give mm) and its masses in kg.
"""

from __future__ import annotations

import locale
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from typing import Iterator, Optional

from engine.results.motor import MotorFileHeader, ThrustPoints
from engine.specs.common import Problem, Table, problem
from engine.specs.motor import ThrustFromFile

KINDS = (".eng", ".rse", ".csv")

_NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def read_thrust_file(name: str, text: str) -> ThrustPoints:
    """The thrust points and header of the file ``name`` holding ``text``,
    with ``thrust_from`` naming the file."""
    extension = os.path.splitext(name.strip())[1].lower()
    if extension not in KINDS:
        return _failed(
            f"'{name}' is not a motor file this app reads: choose a .eng "
            "(RASP), a .rse (RockSim) or a .csv file of time and thrust."
        )
    if not text.strip():
        return _failed(f"'{name}' is empty.")
    reader = {".eng": _read_eng, ".rse": _read_rse, ".csv": _read_csv}
    try:
        points, header, problems = reader[extension](name, text)
    except _UnreadableError as error:
        return _failed(str(error))
    refused = points_problem(name, points)
    if refused is not None:
        return ThrustPoints(
            message="The file could not be read",
            problems=problems + [refused],
            header=header,
        )
    return ThrustPoints(
        problems=problems + _thrust_warnings(name, points),
        thrust_source=points,
        header=header,
        thrust_from=ThrustFromFile(name=name),
    )


class _UnreadableError(Exception):
    """A file that cannot be read: its message says why, for a person."""


# ---- RASP ----


def _read_eng(name: str, text: str):
    from rocketpy import Motor

    try:
        with _as_file(text, ".eng") as path:
            _comments, description, points = Motor.import_eng(path)
    except (ValueError, TypeError) as error:
        raise _UnreadableError(_eng_line_problem(name, text, error)) from error
    # RocketPy splits the header on single spaces only.
    fields = " ".join(description).split()
    problems: list[Problem] = []
    header = None
    if fields and _NUMBER.match(fields[0]):
        raise _UnreadableError(
            f"'{name}' has no RASP header line: the first line that is not "
            "a comment must name the motor (designation, diameter in mm, "
            "length in mm, delays, propellant and total mass in kg, "
            "manufacturer)."
        )
    if fields:
        header = _eng_header(fields)
        if len(fields) < 7:
            problems.append(
                _warning(
                    f"The header line of '{name}' has {len(fields)} of its "
                    "7 fields (designation, diameter, length, delays, "
                    "propellant mass, total mass, manufacturer): the missing "
                    "ones are left empty."
                )
            )
    # RocketPy puts a (0, 0) point first; a file starting at 0 s has its own.
    rows = [(float(t), float(f)) for t, f in points]
    if len(rows) > 1 and rows[1][0] == 0:
        rows = rows[1:]
    return rows, header, problems


def _eng_header(fields: list[str]) -> MotorFileHeader:
    def number(index: int, scale: float = 1.0) -> Optional[float]:
        if index >= len(fields):
            return None
        try:
            value = float(fields[index]) * scale
        except ValueError:
            return None
        return value if value > 0 else None

    return MotorFileHeader(
        designation=fields[0],
        diameter=number(1, 1e-3),
        length=number(2, 1e-3),
        delays=fields[3] if len(fields) > 3 else None,
        propellant_mass=number(4),
        total_mass=number(5),
        manufacturer=" ".join(fields[6:]) or None,
    )


def _eng_line_problem(name: str, text: str, error: BaseException) -> str:
    """Which line of a RASP file RocketPy could not read."""
    header_seen = False
    for number, line in enumerate(text.splitlines(), start=1):
        content = line.split(";", 1)[0].strip()
        if not content:
            continue
        if not header_seen:
            header_seen = True
            continue
        values = content.split()
        if len(values) != 2 or not all(_NUMBER.match(v) for v in values):
            return (
                f"Line {number} of '{name}' is not a time and a thrust: "
                f"'{content[:60]}'. After the header line, each line of a "
                "RASP file holds two numbers."
            )
    return f"'{name}' is not a RASP file RocketPy can read ({_why(error)})."


# ---- RockSim ----


def _read_rse(name: str, text: str):
    from rocketpy import Motor

    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise _UnreadableError(
            f"'{name}' is not a RockSim file: it is not XML ({error})."
        ) from error
    engine = root if root.tag == "engine" else root.find(".//engine")
    if engine is None:
        raise _UnreadableError(
            f"'{name}' is not a RockSim file: it has no engine."
        )
    if engine.find("data") is None or not engine.find("data").findall(
        "eng-data"
    ):
        raise _UnreadableError(f"'{name}' has no thrust points (eng-data).")
    try:
        with _as_file(text, ".rse") as path:
            data, points = Motor.import_rse(path)
    except (ValueError, TypeError, AttributeError) as error:
        raise _UnreadableError(
            f"'{name}' is not a RockSim file RocketPy can read "
            f"({_why(error)})."
        ) from error
    model, description = data["model"], data["description"]

    def positive(key: str) -> Optional[float]:
        # RocketPy reads a missing value as 0.
        value = float(description.get(key) or 0)
        return value if value > 0 else None

    header = MotorFileHeader(
        designation=model.get("code") or None,
        manufacturer=model.get("manufacturer") or None,
        diameter=positive("diameter"),
        length=positive("length"),
        # RocketPy does not read the delays.
        delays=engine.attrib.get("delays") or None,
        propellant_mass=positive("propellant_mass"),
        total_mass=positive("total_mass"),
        throat_diameter=positive("throat_diameter"),
        exit_diameter=positive("exit_diameter"),
    )
    rows = [(float(t), float(f)) for t, f in points]
    return rows, header, []


# ---- CSV ----


def _read_csv(name: str, text: str):
    from rocketpy import Function

    try:
        with _as_file(text, ".csv") as path:
            source = Function(path).source
    except Exception as error:  # noqa: BLE001 - said in plain words
        raise _UnreadableError(_csv_line_problem(name, text, error)) from error
    if getattr(source, "ndim", 0) != 2 or source.shape[1] != 2:
        columns = source.shape[1] if getattr(source, "ndim", 0) == 2 else 1
        raise _UnreadableError(
            f"'{name}' has {columns} columns: a thrust file has two, the "
            "time in s and the thrust in N, separated by commas."
        )
    rows = [(float(t), float(f)) for t, f in source]
    return rows, None, []


def _csv_line_problem(name: str, text: str, error: BaseException) -> str:
    seen = rows = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        seen += 1
        values = [v.strip() for v in line.split(",")]
        if seen == 1 and not all(_NUMBER.match(v) for v in values):
            continue  # a header line
        rows += 1
        if len(values) != 2 or not all(_NUMBER.match(v) for v in values):
            return (
                f"Line {number} of '{name}' is not a time and a thrust: "
                f"'{line.strip()[:60]}'. Each line holds two numbers "
                "separated by a comma, after one header line at most."
            )
    if rows < 2:
        # RocketPy cannot read a single row under a header.
        return f"'{name}' has fewer than two thrust points."
    return f"'{name}' is not a CSV file RocketPy can read ({_why(error)})."


# ---- the points ----


def points_problem(name: str, points: Table) -> Optional[Problem]:
    """An error for points no motor can fly: fewer than two times, or
    times that do not grow."""
    if len(points) < 2:
        return _error(f"'{name}' has fewer than two thrust points.")
    for index in range(1, len(points)):
        if points[index][0] <= points[index - 1][0]:
            return _error(
                f"The times of '{name}' do not grow at point {index + 1} "
                f"({points[index - 1][0]:g} s, then {points[index][0]:g} "
                "s): each point must come after the one before."
            )
    return None


def _thrust_warnings(name: str, points: Table) -> list[Problem]:
    found = []
    if any(thrust < 0 for _, thrust in points):
        found.append(_warning(f"'{name}' has negative thrust at some points."))
    if all(thrust == 0 for _, thrust in points):
        found.append(_warning(f"'{name}' has no thrust at any point."))
    return found


# ---- helpers ----


@contextmanager
def _as_file(text: str, suffix: str) -> Iterator[str]:
    """``text`` in a temporary file, in the encoding RocketPy's readers
    open files with; removed afterwards."""
    encoding = locale.getpreferredencoding(False)
    handle, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(handle, "w", encoding=encoding, errors="replace") as f:
            f.write(text)
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _failed(message: str) -> ThrustPoints:
    return ThrustPoints(
        message="The file could not be read", problems=[_error(message)]
    )


def _error(message: str) -> Problem:
    return problem("motor", message, field="text")


def _warning(message: str) -> Problem:
    return problem("motor", message, field="text", severity="warning")


def _why(error: BaseException) -> str:
    text = " ".join(str(error).split()) or type(error).__name__
    return text[:-1] if text.endswith(".") else text
