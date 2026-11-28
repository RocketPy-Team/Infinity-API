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
