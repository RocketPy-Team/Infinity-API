"""Thrust points from a motor file the app read itself, read by RocketPy."""

import pytest

from engine.builders.thrust_files import read_thrust_file

ENG = """; A small motor
; second comment
F32  24 124 5-10-15 .0377 .0695 RV
0.01 20
0.5 30
1.0 0
"""

RSE = """<engine-database>
  <engine-list>
    <engine code="F32" mfg="RV" dia="24" len="124" initWt="69.5"
            propWt="37.7" delays="5,10,15" throatDia="5" exitDia="12">
      <data>
        <eng-data t="0" f="0" m="37.7" cg="62"/>
        <eng-data t="0.5" f="30" m="20" cg="62"/>
        <eng-data t="1.0" f="0" m="0" cg="62"/>
      </data>
    </engine>
  </engine-list>
</engine-database>
"""

CSV = "time,thrust\n0,0\n0.5,100\n1,0\n"


def _only_error(read):
    (found,) = read.problems
    assert (found.stage, found.field, found.severity) == (
        "motor",
        "text",
        "error",
    )
    assert read.thrust_source == [] and read.thrust_from is None
    assert "Traceback" not in found.message
    return found.message


def test_a_rasp_file():
    read = read_thrust_file("F32.eng", ENG)
    assert read.problems == []
    # RocketPy starts the curve at (0, 0).
    assert read.thrust_source == [(0, 0), (0.01, 20), (0.5, 30), (1.0, 0)]
    header = read.header
    assert header.designation == "F32"
    # Millimetres in the file.
    assert header.diameter == pytest.approx(0.024)
    assert header.length == pytest.approx(0.124)
    assert header.delays == "5-10-15"
    assert header.propellant_mass == pytest.approx(0.0377)
    assert header.total_mass == pytest.approx(0.0695)
    assert header.manufacturer == "RV"
    assert read.thrust_from.model_dump() == {"kind": "file", "name": "F32.eng"}


def test_a_rasp_file_starting_at_zero_is_not_given_a_second_zero():
    text = "F32 24 124 P .0377 .0695 RV\n0 0\n0.5 30\n1 0\n"
    read = read_thrust_file("F32.eng", text)
    assert read.thrust_source == [(0, 0), (0.5, 30), (1, 0)]
    assert read.header.delays == "P"


def test_a_rasp_header_with_fields_missing_is_a_warning():
    read = read_thrust_file("F32.eng", "F32 24 124\n0.5 30\n1 0\n")
    (found,) = read.problems
    assert found.severity == "warning"
    assert read.header.length == pytest.approx(0.124)
    assert read.header.total_mass is None and read.header.manufacturer is None
    assert len(read.thrust_source) == 3


def test_a_rasp_line_that_is_not_two_numbers():
    text = "F32 24 124 P .0377 .0695 RV\n0.2 30\n0.5 30 4\n1 0\n"
    message = _only_error(read_thrust_file("F32.eng", text))
    assert message.startswith("Line 3 of 'F32.eng' is not a time and a")


def test_a_rasp_file_without_a_header():
    message = _only_error(read_thrust_file("F32.eng", "0.5 30\n1 0\n"))
    assert "has no RASP header line" in message


def test_a_rocksim_file():
    read = read_thrust_file("F32.rse", RSE)
    assert read.problems == []
    assert read.thrust_source == [(0, 0), (0.5, 30), (1.0, 0)]
    header = read.header
    assert (header.designation, header.manufacturer) == ("F32", "RV")
    assert header.diameter == pytest.approx(0.024)
    assert header.length == pytest.approx(0.124)
    # Grams in the file.
    assert header.total_mass == pytest.approx(0.0695)
    assert header.propellant_mass == pytest.approx(0.0377)
    assert header.delays == "5,10,15"
    assert header.throat_diameter == pytest.approx(0.005)
    assert header.exit_diameter == pytest.approx(0.012)


def test_a_rocksim_file_without_some_values_leaves_them_empty():
    text = RSE.replace(' throatDia="5" exitDia="12"', "").replace(
        ' delays="5,10,15"', ""
    )
    header = read_thrust_file("F32.rse", text).header
    assert header.throat_diameter is None and header.delays is None


@pytest.mark.parametrize(
    "text, said",
    [
        ("<engine-database>", "it is not XML"),
        ("<engine-database/>", "it has no engine"),
        ('<engine code="F32"><data/></engine>', "has no thrust points"),
    ],
)
def test_a_broken_rocksim_file(text, said):
    assert said in _only_error(read_thrust_file("F32.rse", text))


@pytest.mark.parametrize("text", [CSV, CSV.split("\n", 1)[1]])
def test_a_csv_file_with_or_without_a_header(text):
    read = read_thrust_file("curve.csv", text)
    assert read.problems == []
    assert read.thrust_source == [(0, 0), (0.5, 100), (1, 0)]
    assert read.header is None
    assert read.thrust_from.name == "curve.csv"


def test_a_csv_line_that_is_not_two_numbers():
    message = _only_error(read_thrust_file("c.csv", "0,0\n0.5;100\n1,0\n"))
    assert message.startswith("Line 2 of 'c.csv' is not a time and a thrust")


def test_a_csv_file_with_three_columns():
    message = _only_error(read_thrust_file("c.csv", "0,0,1\n1,5,1\n2,0,1\n"))
    assert "has 3 columns" in message


@pytest.mark.parametrize(
    "name, text, said",
    [
        ("curve.txt", CSV, "not a motor file this app reads"),
        ("curve.csv", "  \n", "is empty"),
        ("curve.csv", "time,thrust\n0.5,100\n", "fewer than two"),
        (
            "F32.eng",
            "F32 24 124 P .0377 .0695 RV\n0.5 30\n0.4 30\n",
            "do not grow at point 3",
        ),
    ],
)
def test_files_that_cannot_be_flown(name, text, said):
    assert said in _only_error(read_thrust_file(name, text))


def test_negative_thrust_is_a_warning():
    read = read_thrust_file("c.csv", "0,0\n0.5,-10\n1,0\n")
    (found,) = read.problems
    assert found.severity == "warning"
    assert read.thrust_source
