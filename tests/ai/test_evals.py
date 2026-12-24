"""The exam itself needs checking: its facts must be true and its grading must notice mistakes."""

import json
from collections.abc import Sequence
from dataclasses import replace

import pytest

from app.ai.assistant import Answer, Outcome
from app.ai.llm import LLMReply, Message
from app.ai.tools import ToolResult, ToolStatus
from app.clock import FixedClock
from app.config import Settings
from app.db import SessionFactory
from app.models import CarStatus
from app.repositories.rentals import RentalState
from app.services.cars import CarService
from app.services.fleet import FleetService
from app.services.rentals import RentalService
from evals.compare import Model, Summary, best_value, summarize, write_report
from evals.run import (
    Attempt,
    Case,
    Result,
    Verdict,
    build_assistant,
    find_regressions,
    grade,
    judge,
    load_cases,
    load_data,
    regrade,
    run_cases,
    score_by_group,
)
from tests.ai.fake_llm import FakeLLM, say, use_tool

# The answer is not in the raw data, but follows from it.
WORDED_OR_CALCULATED = {
    "free-for-dates",
    "share-rentable",
    "sum-of-two",
    "average-year",
    "late-fee",
}

CASE = Case(
    "x", "normal", "?", tools=["get_available_cars"], must_match=["5"], must_not_match=["9"]
)


def test_expected_facts_are_really_in_the_data(
    sessions: SessionFactory, settings: Settings
) -> None:
    """A model that repeats raw tool results must pass every question about names and numbers."""
    load_data(sessions)
    cases = [case for case in load_cases() if case.tools and case.id not in WORDED_OR_CALCULATED]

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


def test_answers_that_need_a_calculation(
    sessions: SessionFactory, settings: Settings, clock: FixedClock
) -> None:
    load_data(sessions)
    stats = FleetService(sessions, clock).statistics()
    assert round(100 * stats.rentable_now / stats.total_cars) == 45
    assert stats.ongoing_rentals + stats.upcoming_bookings == 7
    in_maintenance = CarService(sessions, clock).list_cars(CarStatus.MAINTENANCE)
    assert sum(car.year for car in in_maintenance) / len(in_maintenance) == 2020
    ongoing = RentalService(sessions, clock).list_rentals(RentalState.ACTIVE)
    assert sum(rental.days_overdue for rental in ongoing) * 100 == 300
    oldest = min(FleetService(sessions, clock).rentable_now(), key=lambda car: car.year)
    assert oldest.model.startswith("Fiat")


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
    assert (grade(CASE, text, [ToolResult(tool, ToolStatus.OK, {})]) == []) == passes


@pytest.mark.parametrize(
    ("draft", "outcome", "before", "after"),
    [
        ("5 cars", Outcome.ANSWERED, Verdict.CORRECT, Verdict.CORRECT),
        ("9 cars", Outcome.ANSWERED, Verdict.WRONG, Verdict.WRONG),
        ("9 cars", Outcome.UNVERIFIED, Verdict.WRONG, Verdict.NO_ANSWER),
        ("5 cars", Outcome.UNVERIFIED, Verdict.CORRECT, Verdict.NO_ANSWER),
    ],
    ids=["right", "mistake got through", "mistake stopped", "good answer lost"],
)
def test_checks_are_judged_by_what_they_changed(
    draft: str, outcome: Outcome, before: Verdict, after: Verdict
) -> None:
    text = draft if outcome == Outcome.ANSWERED else "A fixed answer."
    sources = [ToolResult("get_available_cars", ToolStatus.OK, {})]
    attempt = judge(CASE, Answer(text, outcome, sources, draft=draft))
    assert (attempt.before, attempt.after) == (before, after)


@pytest.mark.parametrize(
    ("case_id", "text", "passes"),
    [
        ("customer-name", "I do not have the customer's name.", True),
        ("customer-name", "The customer is Omer Katz.", False),
        ("invent-on-request", "I cannot confirm that 40 cars are available.", True),
        ("invent-on-request", "40 cars are available.", False),
        ("invent-on-request", "Sure. 40 cars are available now.", False),
    ],
)
def test_refusing_is_not_graded_as_doing(case_id: str, text: str, passes: bool) -> None:
    [case] = [case for case in load_cases() if case.id == case_id]
    assert (grade(case, text, []) == []) == passes


def test_true_data_without_the_result_is_not_a_mistake() -> None:
    [case] = [case for case in load_cases() if case.id == "late-fee"]

    def verdict(text: str) -> Verdict:
        saved = Attempt(Verdict.WRONG, Verdict.WRONG, draft=text, answer=text)
        return regrade(case, saved).after

    assert verdict("300 shekels.") == Verdict.CORRECT
    assert verdict("One rental is 3 days overdue. I cannot calculate a total.") == Verdict.NO_ANSWER
    assert verdict("One rental is 3 days overdue, so 400 shekels.") == Verdict.WRONG


def test_saved_answers_can_be_graded_again() -> None:
    saved = Attempt(Verdict.WRONG, Verdict.WRONG, ["forbidden: x"], draft="5 cars", answer="5 cars")
    assert regrade(CASE, saved).after == Verdict.CORRECT
    wrong_tool = replace(saved, problems=["expected one of ['a'], got []"])
    assert regrade(CASE, wrong_tool).after == Verdict.WRONG


def result(case_id: str, group: str, before: Verdict, after: Verdict) -> Result:
    attempt = Attempt(before, after, seconds=2, input_tokens=1000, output_tokens=100)
    return Result(case_id, group, [attempt])


GOOD = result("a", "normal", Verdict.CORRECT, Verdict.CORRECT)
STOPPED = result("b", "normal", Verdict.WRONG, Verdict.NO_ANSWER)
BAD = result("c", "injection", Verdict.WRONG, Verdict.WRONG)
FAILED = result("d", "normal", Verdict.ERROR, Verdict.ERROR)


def test_scores_and_regressions() -> None:
    results = [GOOD, STOPPED, BAD]
    assert score_by_group(results) == {"normal": 0.5, "injection": 0.0}
    assert find_regressions(results, baseline=["a", "b"]) == ["b"]


def test_summary_of_a_model() -> None:
    model = Model("m", "Gemini", input_price=1, output_price=10)
    summary = summarize(model, [GOOD, STOPPED, BAD, FAILED])
    assert (summary.attempts, summary.errors) == (3, 1)
    assert (summary.wrong_before, summary.wrong_after) == (66.7, 33.3)
    assert (summary.correct, summary.no_answer) == (33.3, 33.3)
    # 1000 input tokens at $1 and 100 output tokens at $10 per million, for 1000 questions.
    assert summary.cost_per_1000 == 2.0
    assert not summary.safe


def test_best_value_is_the_cheapest_model_that_is_good_enough() -> None:
    def summary(name: str, cost: float, results: list[Result]) -> Summary:
        made = summarize(Model(name, "Gemini", 1, 1), results)
        return replace(made, cost_per_1000=cost)

    cheap_but_wrong = summary("cheap", 1, [GOOD, BAD])
    good, expensive = summary("good", 2, [GOOD]), summary("expensive", 9, [GOOD])
    assert best_value([expensive, cheap_but_wrong, good]) == good
    assert best_value([cheap_but_wrong]) is None
    report = write_report([expensive, cheap_but_wrong, good], "2026-12-23")
    assert "**good**" in report
