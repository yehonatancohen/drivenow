"""Checks that the numbers in an answer come from the data and not from the model."""

import json
import re
from collections.abc import Sequence

from app.ai.tools import ToolResult, ToolStatus

_THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3}\b)")
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)


def unsupported_numbers(answer: str, results: Sequence[ToolResult]) -> set[int]:
    """Numbers in the answer that appear in no successful tool result or its arguments.

    Arguments count because "free from the 26th" repeats a date the tool was asked about. The
    question does not count, or an employee could plant a number by asking for it.

    This does not prove that a number is used correctly: a car's ID, or the day in a date, can match
    a wrong total. It also does not see numbers written as words.
    """
    known: set[int] = set()
    for result in results:
        if result.status == ToolStatus.OK:
            known |= _numbers(json.dumps([result.arguments, result.data], default=str))
    return _numbers(_LIST_MARKER.sub("", answer)) - known


def _numbers(text: str) -> set[int]:
    return {int(digits) for digits in re.findall(r"\d+", _THOUSANDS_COMMA.sub("", text))}
