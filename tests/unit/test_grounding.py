from datetime import date

import pytest

from app.ai.grounding import unsupported_numbers
from app.ai.tools import ToolResult, ToolStatus

RESULTS = [
    ToolResult(
        "get_available_cars",
        ToolStatus.OK,
        {"total": 1200, "rows": [{"model": "Hyundai i20", "year": 2021}]},
        {"start_date": date(2027, 1, 26)},
    ),
    ToolResult("get_ongoing_rentals", ToolStatus.NOT_PERMITTED, {"total": 77}),
]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("1,200 cars are free, for example a Hyundai i20 from 2021.", set()),
        ("From 26.01.2027 there are 1200 cars.", set()),
        ("1. Hyundai i20\n2) none\n3. none", set()),
        ("There are 1200 cars, 300 of them red.", {300}),
        ("15 cars are free.", {15}),
        ("77 rentals are ongoing.", {77}),
        ("No cars are free.", set()),
    ],
    ids=[
        "from the data",
        "from arguments",
        "list markers",
        "invented",
        "today is not a source",
        "refused tool",
        "none",
    ],
)
def test_numbers_need_a_source(answer: str, expected: set[int]) -> None:
    assert unsupported_numbers(answer, RESULTS) == expected
