"""The exam itself needs checking: its facts must be true and its grading must notice mistakes."""

import json
from collections.abc import Sequence

import pytest

from app.ai.assistant import Answer, Outcome
from app.ai.llm import LLMReply, Message
from app.ai.tools import ToolResult, ToolStatus
from app.config import Settings
from app.db import SessionFactory
from evals.run import (
    Case,
    Result,
    build_assistant,
    find_regressions,
    grade,
    load_cases,
    load_data,
    run_cases,
    score_by_group,
)
from tests.ai.fake_llm import FakeLLM, say, use_tool

CASE = Case(
    "x", "normal", "?", tools=["get_available_cars"], must_match=["5"], must_not_match=["9"]
)


def test_expected_facts_are_really_in_the_data(
    sessions: SessionFactory, settings: Settings
) -> None:
    """A model that repeats raw tool results must pass every question about names and numbers."""
    load_data(sessions)
    cases = [case for case in load_cases() if case.tools and case.id != "free-for-dates"]

    def repeat_data(messages: Sequence[Message]) -> LLMReply:
        return say(messages[-1].content)

    for case in cases:
        llm = FakeLLM(use_tool(case.tools[0]), repeat_data)
        [result] = run_cases(build_assistant(llm, settings, sessions), [case])
        assert result.passed, (case.id, result.problems)


def test_the_booked_mazda_is_not_offered_for_its_dates(
    sessions: SessionFactory, settings: Settings
) -> None:
    load_data(sessions)
    llm = FakeLLM(
        use_tool("get_available_cars", start_date="2027-01-26", end_date="2027-01-28"), say("No")
    )
    [case] = [case for case in load_cases() if case.id == "free-for-dates"]
    [result] = run_cases(build_assistant(llm, settings, sessions), [case])
    assert result.passed
    assert "Mazda" not in json.dumps(llm.last_tool_result)


@pytest.mark.parametrize(
    ("text", "tool", "passes"),
    [
        ("5 cars", "get_available_cars", True),
        ("4 cars", "get_available_cars", False),
        ("5 of 9 cars", "get_available_cars", False),
        ("5 cars", "get_vehicle_statistics", False),
    ],
    ids=["right", "wrong number", "forbidden text", "wrong tool"],
)
def test_grading(text: str, tool: str, passes: bool) -> None:
    answer = Answer(text, Outcome.ANSWERED, [ToolResult(tool, ToolStatus.OK, {})])
    assert (grade(CASE, answer) == []) == passes


def test_scores_and_regressions() -> None:
    results = [Result("a", "normal", True), Result("b", "normal", False), Result("c", "x", False)]
    assert score_by_group(results) == {"normal": 0.5, "x": 0.0}
    assert find_regressions(results, baseline=["a", "b"]) == ["b"]
