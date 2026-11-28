"""Motors from ThrustCurve.org's public API (``/api/v1``): the catalogue of
every motor it knows, and the thrust points of one motor.

The catalogue is one GET of ``search.json`` with no criterion and a
``maxResults`` large enough for all (about 1200 motors, 1 MB, 5 s), kept on
this computer (``engine.cache_dir``) and in memory, so the app searches and
filters it itself. A copy younger than ``MAX_AGE`` is the answer without
asking again; an older one is the answer, with a warning, when the service
cannot be asked.

The download mirrors RocketPy's ``GenericMotor._call_thrustcurve_api``: a
GET of ``download.json`` for the motor's id with ``data=file``, whose
``data`` is the motor file in base64. Here the id is already known, so the
download is one request; the file is read as a file the app read itself
(``engine.builders.thrust_files``), a RASP one when there is one, else a
RockSim one. It is not kept: a person asking again is asking again.

Each request waits at most ``TIMEOUT`` s (the catalogue
``CATALOGUE_TIMEOUT`` s for its answer) and is tried at most twice. Every
failure (no connection, no answer, a service error, nothing found) is a
problem with a plain message, on the request's ``catalogue`` or ``id``.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests

from engine.builders.thrust_files import read_thrust_file
from engine.cache_dir import cache_dir
from engine.results.motor import (
    ThrustCurveCatalogue,
    ThrustCurveMotor,
    ThrustPoints,
)
from engine.specs.common import problem
from engine.specs.motor import ThrustFromThrustCurve

BASE_URL = "https://www.thrustcurve.org/api/v1"
# Seconds to connect, and again to read the answer.
TIMEOUT = 10
# One try and one retry.
ATTEMPTS = 2
SERVICE = "ThrustCurve.org"

# The catalogue: how long a copy is used without asking again, how long its
# answer may take to come, and how many motors to ask for (more than it
# knows; when it says it knows more, it is asked again for that many).
MAX_AGE = timedelta(days=7)
CATALOGUE_TIMEOUT = 30
CATALOGUE_RESULTS = 9999
CATALOGUE_FILE = "thrustcurve-catalogue.json"
CATALOGUE_VERSION = 1
_CATALOGUE_REQUEST = "the search for all motors"

# A file of each format is taken in this order: RASP (.eng) first, as
# RocketPy downloads, and the certifying body's data before the maker's or
# a user's.
_FORMATS = {"RASP": ".eng", "RockSim": ".rse"}
_SOURCES = ("cert", "mfr", "user")

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


class ServiceError(Exception):
    """The service could not be asked or gave no usable answer; the message
    is for a person."""


# ---- the catalogue ----


class _Stored:
    """A catalogue and when it was fetched from the service (UTC)."""

    def __init__(self, fetched_at: datetime, motors: list[ThrustCurveMotor]):
        self.fetched_at, self.motors = fetched_at, motors


# The catalogue read or fetched by this process, by the file it is kept in.
_memory: dict[Path, _Stored] = {}


def forget_catalogue() -> None:
    """Forget the catalogue kept in memory; the file on disk stays."""
    _memory.clear()


def catalogue(refresh: bool = False) -> ThrustCurveCatalogue:
    """Every motor ThrustCurve.org knows, with ``fetched_at``: the copy kept
    while it is younger than ``MAX_AGE`` and ``refresh`` is false, else
    fetched again and kept. When the service cannot be asked, the copy kept
    (of any age) is shown with a warning; with no copy, there are no
    motors and an error."""
    path = cache_dir() / CATALOGUE_FILE
    stored = _stored(path)
    if stored and not refresh and _now() - stored.fetched_at < MAX_AGE:
        return _answer(stored, "ThrustCurve.org catalogue")
    try:
        motors = _fetch_catalogue()
    except ServiceError as error:
        if stored:
            return _answer(
                stored,
                "ThrustCurve.org not reached, an older catalogue shown",
                problem(
                    "motor",
                    f"{error} The catalogue of {_date(stored.fetched_at)} "
                    "is shown instead.",
                    field="catalogue",
                    severity="warning",
                ),
            )
        return ThrustCurveCatalogue(
            message="ThrustCurve.org catalogue not fetched",
            problems=[
                problem(
                    "motor",
                    f"{error} No copy of it is kept on this computer yet, "
                    "so no motor can be shown.",
                    field="catalogue",
                )
            ],
        )
    fresh = _Stored(_now(), motors)
    _memory[path] = fresh
    _write(path, fresh)
    return _answer(fresh, "ThrustCurve.org catalogue fetched")


def _answer(stored: _Stored, message: str, *problems) -> ThrustCurveCatalogue:
    return ThrustCurveCatalogue(
        message=message,
        problems=list(problems),
        motors=stored.motors,
        fetched_at=_iso(stored.fetched_at),
    )


def _fetch_catalogue() -> list[ThrustCurveMotor]:
    results, matches = _search_all(CATALOGUE_RESULTS)
    if matches > len(results):
        results, _matches = _search_all(matches)
    motors = [_motor(r) for r in results if _has_id(r)]
    if not motors:
        raise ServiceError(
            f"{SERVICE} gave no motor for {_CATALOGUE_REQUEST}: try again "
            "later."
        )
    return motors


def _search_all(most: int) -> tuple[list, int]:
    """The results of a search with no criterion for at most ``most``
    motors, and how many motors the service says it has (0 when it does
    not say)."""
    answer = _get_json(
        "search.json",
        {"maxResults": most},
        _CATALOGUE_REQUEST,
        read_timeout=CATALOGUE_TIMEOUT,
    )
    results = answer.get("results")
    if not isinstance(results, list):
        raise ServiceError(_unreadable(_CATALOGUE_REQUEST))
    matches = answer.get("matches")
    if isinstance(matches, bool) or not isinstance(matches, int):
        matches = 0
    return results, matches


def _stored(path: Path) -> Optional[_Stored]:
    """The catalogue kept: the one in memory, or the file's when that is
    newer (another process may have fetched it)."""
    known = _memory.get(path)
    if known and _now() - known.fetched_at < MAX_AGE:
        return known
    read = _read_file(path)
    if read and (not known or read.fetched_at > known.fetched_at):
        _memory[path] = read
        return read
    return known


def _read_file(path: Path) -> Optional[_Stored]:
    """The catalogue in ``path``; None when there is none, or it cannot be
    read, or it is not of this version."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            return None
        if data.get("version") != CATALOGUE_VERSION:
            return None
        fetched_at = _parse_time(data.get("fetched_at"))
        rows = data.get("motors")
        if fetched_at is None or not isinstance(rows, list):
            return None
        motors = [ThrustCurveMotor.model_validate(row) for row in rows]
    except (OSError, ValueError, TypeError):
        # A pydantic ValidationError is a ValueError.
        return None
    return _Stored(fetched_at, motors)


def _write(path: Path, stored: _Stored) -> None:
    """Keep ``stored`` in ``path``, whole or not at all: a directory that
    cannot be written leaves the file as it was."""
    data = {
        "version": CATALOGUE_VERSION,
        "fetched_at": _iso(stored.fetched_at),
        "motors": [motor.model_dump() for motor in stored.motors],
    }
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary = file.name
            json.dump(data, file)
        os.replace(temporary, path)
    except OSError:
        if temporary:
            try:
                os.remove(temporary)
            except OSError:
                pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def _date(moment: datetime) -> str:
    return f"{moment.day} {_MONTHS[moment.month - 1]} {moment.year}"


def _has_id(result) -> bool:
    return isinstance(result, dict) and bool(result.get("motorId"))


def _motor(result: dict) -> ThrustCurveMotor:
    availability = _text(result.get("availability"))
    return ThrustCurveMotor(
        id=str(result["motorId"]),
        designation=_text(result.get("designation")),
        common_name=_text(result.get("commonName")),
        manufacturer=_text(result.get("manufacturer")),
        manufacturer_abbreviation=_text(result.get("manufacturerAbbrev")),
        impulse_class=_text(result.get("impulseClass")),
        motor_type=_text(result.get("type")),
        diameter=_number(result.get("diameter"), 1e-3),
        length=_number(result.get("length"), 1e-3),
        total_impulse=_number(result.get("totImpulseNs")),
        average_thrust=_number(result.get("avgThrustN")),
        max_thrust=_number(result.get("maxThrustN")),
        burn_time=_number(result.get("burnTimeS")),
        propellant_mass=_number(result.get("propWeightG"), 1e-3),
        total_mass=_number(result.get("totalWeightG"), 1e-3),
        delays=_text(result.get("delays")),
        data_files=_count(result.get("dataFiles")),
        in_production=(
            None if availability is None else availability.upper() != "OOP"
        ),
        propellant=_text(result.get("propInfo")),
        case=_text(result.get("caseInfo")),
    )


# ---- download ----


def download_motor(motor_id: str) -> ThrustPoints:
    """The thrust points and header of the motor ``motor_id``, with
    ``thrust_from`` naming it."""
    motor_id = motor_id.strip()
    try:
        answer = _get_json(
            "download.json",
            {"motorIds": motor_id, "data": "file"},
            "the download",
        )
        files = answer.get("results")
        if not isinstance(files, list):
            raise ServiceError(_unreadable("the download"))
        candidates = _in_order(files)
        if not candidates:
            raise ServiceError(
                f"{SERVICE} has no thrust curve this app reads (RASP or "
                f"RockSim) for the motor '{motor_id}': check the motor, or "
                "choose another."
            )
        found = None
        for extension, data in candidates:
            found = _read(motor_id, extension, data)
            if found.thrust_source:
                break
    except ServiceError as error:
        return ThrustPoints(
            message="ThrustCurve.org download failed",
            problems=[problem("motor", str(error), field="id")],
        )
    for each in found.problems:
        each.field = "id"
    if found.thrust_source:
        designation = (found.header and found.header.designation) or motor_id
        found.message = "Thrust points downloaded"
        found.thrust_from = ThrustFromThrustCurve(
            id=motor_id, designation=designation
        )
    return found


def _in_order(files: list) -> list[tuple[str, str]]:
    """(extension, base64 data) of each file this app reads, best first."""

    def rank(item) -> tuple[int, int]:
        fmt = list(_FORMATS).index(item.get("format"))
        source = item.get("source")
        place = _SOURCES.index(source) if source in _SOURCES else 3
        return fmt, place

    usable = [
        item
        for item in files
        if isinstance(item, dict)
        and item.get("format") in _FORMATS
        and isinstance(item.get("data"), str)
        and item.get("data")
    ]
    return [
        (_FORMATS[item["format"]], item["data"])
        for item in sorted(usable, key=rank)
    ]


def _read(motor_id: str, extension: str, data: str) -> ThrustPoints:
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ServiceError(
            f"The thrust curve {SERVICE} gave for the motor '{motor_id}' "
            "cannot be decoded: try again later."
        ) from error
    text = raw.decode("utf-8", errors="replace")
    return read_thrust_file(f"{SERVICE} motor {motor_id}{extension}", text)


# ---- the requests ----


def _get_json(
    path: str,
    params: dict,
    what: str,
    read_timeout: Optional[float] = None,
) -> dict:
    """The JSON answer of ``path`` with ``params``, tried at most
    ``ATTEMPTS`` times when the service cannot be reached, does not answer
    in time or fails on its side; ``what`` names the request in messages.
    The answer is waited for ``read_timeout`` s, ``TIMEOUT`` when not
    given."""
    if read_timeout is None:
        timeout, waited = TIMEOUT, TIMEOUT
    else:
        timeout, waited = (TIMEOUT, read_timeout), read_timeout
    failure: Optional[ServiceError] = None
    for _attempt in range(ATTEMPTS):
        try:
            response = requests.get(
                f"{BASE_URL}/{path}", params=params, timeout=timeout
            )
        except requests.Timeout:
            failure = ServiceError(
                f"{SERVICE} did not answer {what} within {waited} s: try "
                "again later."
            )
            continue
        except requests.ConnectionError:
            failure = ServiceError(
                f"Could not reach {SERVICE}: check the internet connection, "
                "or try again later."
            )
            continue
        except requests.RequestException as error:
            raise ServiceError(
                f"Could not ask {SERVICE} for {what}: {_why(error)}."
            ) from error
        status = response.status_code
        if status >= 500:
            failure = ServiceError(
                f"{SERVICE} failed to answer {what} (HTTP {status}): try "
                "again later."
            )
            continue
        if status >= 400:
            raise ServiceError(
                f"{SERVICE} refused {what} (HTTP {status}): check what was "
                "asked."
            )
        try:
            answer = response.json()
        except ValueError as error:
            raise ServiceError(_unreadable(what)) from error
        if not isinstance(answer, dict):
            raise ServiceError(_unreadable(what))
        if answer.get("error"):
            raise ServiceError(
                f"{SERVICE} refused {what}: {_why(answer['error'])}."
            )
        return answer
    raise failure


def _unreadable(what: str) -> str:
    return (
        f"{SERVICE} gave an answer to {what} this app cannot read: try "
        "again later."
    )


def _number(value, scale: float = 1.0) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value) * scale
    return value if value > 0 else None


def _count(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(value, 0)


def _text(value) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _why(error) -> str:
    text = " ".join(str(error).split()) or type(error).__name__
    return text[:-1] if text.endswith(".") else text
