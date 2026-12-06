"""Rows of numbers from a table file the app read: a value against time, a
profile, a density against temperature and pressure."""

import pytest

from engine.builders.table_files import read_table_file

LEVEL = "time (s),level (m)\n0,0.2\n1.5,0.1\n3,-0.25\n"
DENSITY = (
    "temperature,pressure,density\n"
    "250,100000,1100\n"
    "250,6e6,1106\n"
    "330,100000,860\n"
    "330,6e6,866\n"
)


def _error(points):
    assert points.rows == []
    (found,) = points.problems
    assert (found.stage, found.field, found.severity) == (
        "motor",
        "text",
        "error",
    )
    assert points.message == "The file could not be read"
    return found.message


def test_two_columns_with_a_header():
    points = read_table_file("level.csv", LEVEL, 2)
    assert points.problems == []
    assert points.message == "Table read"
    assert points.rows == [[0.0, 0.2], [1.5, 0.1], [3.0, -0.25]]


def test_three_columns():
    points = read_table_file("n2o.csv", DENSITY, 3)
    assert points.problems == []
    assert points.rows[1] == [250.0, 6e6, 1106.0]
    assert len(points.rows) == 4


def test_no_header_blank_lines_quotes_and_a_byte_order_mark():
    text = '﻿"0", "1.5"\n\n  1 ,1.0  \n2,.5\r\n\n'
    points = read_table_file("mass.csv", text, 2)
    assert points.problems == []
    assert points.rows == [[0.0, 1.5], [1.0, 1.0], [2.0, 0.5]]


def test_the_first_column_of_three_need_not_grow():
    text = "300,1e5,900\n250,1e5,1000\n275,3e6,980\n"
    assert read_table_file("d.csv", text, 3).rows[0] == [300.0, 1e5, 900.0]


@pytest.mark.parametrize(
    "text, columns, message",
    [
        (
            "t,v\n0,1\n1,2,3\n",
            2,
            "Line 3 of 'f.csv' is not two numbers: '1,2,3'. Each line holds "
            "two numbers separated by commas, after one header line at most.",
        ),
        (
            "t,v\n0,1\nx,2\n",
            2,
            "Line 3 of 'f.csv' is not two numbers: 'x,2'.",
        ),
        (
            "t,v\nunits,units\n0,1\n1,2\n",
            2,
            "Line 2 of 'f.csv' is not two numbers: 'units,units'.",
        ),
        ("0,1\n1\n", 2, "Line 2 of 'f.csv' is not two numbers: '1'."),
        (
            "250,1e5,1000\n260,1e5\n",
            3,
            "Line 2 of 'f.csv' is not three numbers: '260,1e5'.",
        ),
        ("0,1,\n1,2,\n", 2, "Line 1 of 'f.csv' is not two numbers"),
        ("", 2, "'f.csv' has no rows of numbers."),
        ("time,value\n", 2, "'f.csv' has no rows of numbers."),
        (
            "t,v\n0,1\n",
            2,
            "'f.csv' has 1 row: a table of two columns needs two rows at "
            "least.",
        ),
        (
            "250,1e5,1000\n260,1e5,990\n",
            3,
            "'f.csv' has 2 rows: a table of three columns needs three rows "
            "at least.",
        ),
        (
            "t,v\n0,1\n2,2\n1,3\n",
            2,
            "The first column of 'f.csv' does not grow at line 4 (2, then "
            "1): each row must come after the one before.",
        ),
        (
            "0,1\n0,2\n",
            2,
            "The first column of 'f.csv' does not grow at line 2 (0, then "
            "0)",
        ),
    ],
)
def test_what_cannot_be_read_names_the_line(text, columns, message):
    assert _error(read_table_file("f.csv", text, columns)).startswith(message)


# Tables of coefficients: any number of columns, named.

COEFFICIENTS = (
    "alpha, mach, beta, reynolds, cN\n"
    "0, 0, 0, 1e6, 0\n"
    "0.1, 0, 0, 1e6, 0.2\n"
    "0, 1, 0, 1e6, 0.1\n"
    "0, 0, 0.1, 1e6, 0\n"
    "0, 0, 0, 2e6, 0\n"
)


@pytest.mark.parametrize("columns", [5, None])
def test_five_columns_with_a_header_of_names(columns):
    points = read_table_file("cn.csv", COEFFICIENTS, columns)
    assert points.problems == []
    assert points.header == ["alpha", "mach", "beta", "reynolds", "cN"]
    assert points.rows[1] == [0.1, 0.0, 0.0, 1e6, 0.2]
    assert len(points.rows) == 5


@pytest.mark.parametrize("columns", [4, None])
def test_four_columns_without_a_header(columns):
    text = "3,0,0,1\n2,0,0,1\n1,1,0,1\n0,0,1,1\n"
    points = read_table_file("cn.csv", text, columns)
    assert (points.problems, points.header) == ([], None)
    # The first column of more than two need not grow
    assert [row[0] for row in points.rows] == [3.0, 2.0, 1.0, 0.0]


def test_the_header_is_given_for_two_and_three_columns_too():
    assert read_table_file("level.csv", LEVEL, 2).header == [
        "time (s)",
        "level (m)",
    ]
    assert read_table_file("n2o.csv", DENSITY, 3).header == [
        "temperature",
        "pressure",
        "density",
    ]


def test_a_header_of_another_width_is_a_warning():
    text = "alpha,cN\n0,0,0,0\n1,0,0,1\n2,0,0,2\n3,0,0,3\n"
    points = read_table_file("cn.csv", text, 4)
    (found,) = points.problems
    assert found.severity == "warning"
    assert found.message == (
        "The header of 'cn.csv' names 2 columns and its rows hold four "
        "numbers."
    )
    assert len(points.rows) == 4


@pytest.mark.parametrize(
    "text, columns, message",
    [
        (
            "a,b,c,d\n0,0,0,0\n1,1,1\n",
            4,
            "Line 3 of 'f.csv' is not four numbers: '1,1,1'. Each line holds "
            "four numbers separated by commas, after one header line at "
            "most.",
        ),
        (
            "a,b,c,d\n0,0,0,0\n1,1,1\n",
            None,
            "Line 3 of 'f.csv' is not four numbers, as the first row is: "
            "'1,1,1'. Each line holds the same count of numbers separated "
            "by commas, after one header line at most.",
        ),
        (
            "0,0,0\n1,1,1,1\n",
            None,
            "Line 2 of 'f.csv' is not three numbers, as the first row is",
        ),
        (
            "x\n1\n2\n",
            None,
            "Line 2 of 'f.csv' holds one number: a table has two columns at "
            "least.",
        ),
        (
            "a,b\nunits,units\n",
            None,
            "Line 2 of 'f.csv' is not a row of numbers: 'units,units'.",
        ),
        (
            "0,0,0,0,0\n1,1,1,1,1\n",
            5,
            "'f.csv' has 2 rows: a table of five columns needs five rows at "
            "least.",
        ),
        ("a,b,c\n", None, "'f.csv' has no rows of numbers."),
    ],
)
def test_what_cannot_be_read_in_a_table_of_any_width(text, columns, message):
    points = read_table_file("f.csv", text, columns)
    assert _error(points).startswith(message)
    assert points.header is None
