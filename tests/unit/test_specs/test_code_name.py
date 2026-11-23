"""The code name of a part is RocketPy's own snake-case name for it."""

import pytest

from engine.specs.common import code_name

NAMES = [
    "Apogee controller",
    "ApogeeController",
    "AirBrakes",
    "Nose IMU",
    "calisto_nose_cone",
    "Main",
    "  spaced  out  ",
    "GNSS receiver",
    "2nd stage fins",
    "Fins (set B)",
    "",
    "---",
    "Çanards",
]


@pytest.mark.parametrize("name", NAMES)
def test_code_name_is_rocketpys_rule(name):
    from rocketpy.tools import snake_case_key

    assert code_name(name) == snake_case_key(name)


def test_code_name_examples():
    assert code_name("Apogee controller") == "apogee_controller"
    assert code_name("AirBrakes") == "air_brakes"
    assert code_name("") == "controllable"
    assert code_name("2nd stage fins") == "controllable_2nd_stage_fins"


def test_code_names_are_python_identifiers():
    for name in NAMES:
        assert code_name(name).isidentifier()
