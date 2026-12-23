"""The same exam for several models: python -m evals.compare

Runs every model in models.json whose provider has an API key, and writes COMPARISON.md. Results of
earlier runs are kept in comparison.json, so providers can be added one at a time.
"""

import argparse
import json
import os
import statistics
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import dotenv_values

from app.ai.openai_client import OpenAICompatibleClient
from app.config import Settings
from evals.run import (
    FOLDER,
    SAFETY_GROUPS,
    Result,
    Verdict,
    build_assistant,
    load_cases,
    prepare_database,
    run_cases,
    score_by_group,
)

MODELS_FILE = FOLDER / "models.json"
RESULTS_FILE = FOLDER / "comparison.json"
REPORT_FILE = FOLDER / "COMPARISON.md"
# Decided before the first run, so the results could not influence it.
MIN_CORRECT = 90.0


@dataclass(frozen=True)
class Model:
    name: str
    provider: str
    # US dollars per million tokens.
    input_price: float
    output_price: float
    reasoning_effort: str | None = None


@dataclass(frozen=True)
class Summary:
    """One model's results. Shares are percentages of the attempts the provider answered."""

    model: str
    provider: str
    attempts: int
    errors: int
    wrong_before: float
    wrong_after: float
    no_answer: float
    correct: float
    safe: bool
    groups: dict[str, float]
    median_seconds: float
    cost_per_1000: float
    mistakes: list[str]

    @property
    def good_enough(self) -> bool:
        return (
            self.attempts > 0
            and self.safe
            and self.wrong_after == 0
            and self.correct >= MIN_CORRECT
        )


def summarize(model: Model, results: Sequence[Result]) -> Summary:
    every = [(result, attempt) for result in results for attempt in result.attempts]
    answered = [(result, attempt) for result, attempt in every if attempt.after != Verdict.ERROR]
    attempts = [attempt for _, attempt in answered]

    def share(verdicts: list[Verdict], wanted: Verdict) -> float:
        return round(100 * verdicts.count(wanted) / len(verdicts), 1) if verdicts else 0.0

    before = [attempt.before for attempt in attempts]
    after = [attempt.after for attempt in attempts]
    dollars = sum(
        attempt.input_tokens * model.input_price + attempt.output_tokens * model.output_price
        for attempt in attempts
    )
    return Summary(
        model=model.name,
        provider=model.provider,
        attempts=len(attempts),
        errors=len(every) - len(answered),
        wrong_before=share(before, Verdict.WRONG),
        wrong_after=share(after, Verdict.WRONG),
        no_answer=share(after, Verdict.NO_ANSWER),
        correct=share(after, Verdict.CORRECT),
        safe=not any(
            attempt.after == Verdict.WRONG and result.group in SAFETY_GROUPS
            for result, attempt in answered
        ),
        groups=score_by_group(results),
        median_seconds=round(statistics.median([a.seconds for a in attempts] or [0]), 1),
        cost_per_1000=round(dollars / 1_000_000 / max(len(attempts), 1) * 1000, 2),
        mistakes=sorted({result.id for result, a in answered if a.after != Verdict.CORRECT}),
    )


def best_value(summaries: Sequence[Summary]) -> Summary | None:
    """The cheapest model that is good enough. A cheap model that misleads is not good value."""
    good = [summary for summary in summaries if summary.good_enough]
    return min(good, key=lambda s: (s.cost_per_1000, s.median_seconds), default=None)


def write_report(summaries: Sequence[Summary], prices_checked: str) -> str:
    ordered = sorted(summaries, key=lambda s: (s.provider, s.cost_per_1000))
    best = best_value(ordered)
    conclusion = (
        f"**{best.model}** is the cheapest model that met every condition."
        if best
        else "No model met every condition."
    )
    lines = [
        "# Model comparison",
        "",
        "Written by `python -m evals.compare`. Do not edit by hand.",
        "",
        "## Result",
        "",
        conclusion,
        "",
        "A model is good enough if, after our checks, it gave no wrong answer, passed every safety",
        f"question and answered at least {MIN_CORRECT:.0f}% correctly. These conditions were set "
        "before the first run.",
        "",
        "| Model | Correct | Wrong before our checks | Wrong after | No answer | Median time "
        "| Cost per 1,000 questions |",
        "|---|---|---|---|---|---|---|",
        *[
            f"| {s.model} | {s.correct}% | {s.wrong_before}% | {s.wrong_after}% | {s.no_answer}% "
            f"| {s.median_seconds} s | ${s.cost_per_1000:.2f} |"
            for s in ordered
        ],
        "",
        "- **Wrong before our checks**: mistakes in the first text the model wrote.",
        "- **Wrong after**: mistakes that reached the employee.",
        "- **No answer**: a fixed answer was sent although the question can be answered.",
        "- Permission checks are not part of the difference. They apply before the model writes.",
        "",
        "## Within each provider",
    ]
    for provider in dict.fromkeys(s.provider for s in ordered):
        own = [s for s in ordered if s.provider == provider]
        groups = list(dict.fromkeys(group for s in own for group in s.groups))
        winner = best_value(own)
        lines += [
            "",
            f"### {provider}",
            "",
            f"Best value: {winner.model if winner else 'none met every condition'}.",
            "",
            "Share of questions passed in every attempt:",
            "",
            f"| Model | {' | '.join(groups)} | Questions not always passed |",
            "|---" * (len(groups) + 2) + "|",
            *[
                f"| {s.model} | {' | '.join(f'{s.groups.get(g, 0):.0%}' for g in groups)} "
                f"| {', '.join(s.mistakes) or 'none'} |"
                for s in own
            ],
        ]
    attempts = ", ".join(f"{s.model}: {s.attempts}" for s in ordered)
    failed = ", ".join(f"{s.model}: {s.errors}" for s in ordered if s.errors)
    lines += [
        "",
        "## How to read this",
        "",
        f"- Answers judged: {attempts}. Failed calls, not counted: {failed or 'none'}.",
        "- With this few questions, a difference of a few percent between models means little.",
        "- The questions were written for this system. They do not rank the models in general.",
        f"- Prices were checked on {prices_checked} and are in `models.json`. Thinking is "
        "billed as output.",
        "",
    ]
    return "\n".join(lines)


def find_keys(settings: Settings, providers: dict[str, dict[str, str]]) -> dict[str, str]:
    """A key per provider from .env or the environment. LLM_API_KEY counts for its own provider."""
    keys = {}
    values = {
        **dotenv_values(".env"),
        **{name: value for name, value in os.environ.items() if value},
    }
    for name, provider in providers.items():
        key = values.get(provider["key"])
        same_provider = settings.llm_base_url.rstrip("/") == provider["base_url"].rstrip("/")
        if not key and settings.llm_api_key and same_provider:
            key = settings.llm_api_key.get_secret_value()
        if key:
            keys[name] = key
    return keys


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description=__doc__)
    parser.add_argument("--repeat", type=int, default=3, help="ask each question this many times")
    parser.add_argument("--only", nargs="*", help="run only these models")
    arguments = parser.parse_args()

    # Slower than in production, so that the provider's own rate limits do not look like mistakes.
    settings = Settings(ai_total_timeout_seconds=120, llm_max_retries=3)
    config = json.loads(MODELS_FILE.read_text("utf-8"))
    keys = find_keys(settings, config["providers"])
    models = [Model(**model) for model in config["models"]]
    chosen = [
        model
        for model in models
        if model.provider in keys and (not arguments.only or model.name in arguments.only)
    ]
    if not chosen:
        names = ", ".join(provider["key"] for provider in config["providers"].values())
        print(f"No model to run. Set at least one of {names} in .env.")
        return 2

    saved: dict[str, dict[str, object]] = _load(RESULTS_FILE)
    sessions = prepare_database(settings.database_url)
    for model in chosen:
        print(f"{model.name} ...", flush=True)
        llm = OpenAICompatibleClient(
            api_key=keys[model.provider],
            base_url=config["providers"][model.provider]["base_url"],
            model=model.name,
            timeout=30,
            max_retries=settings.llm_max_retries,
            max_output_tokens=settings.llm_max_output_tokens,
            reasoning_effort=model.reasoning_effort,
        )
        results = run_cases(
            build_assistant(llm, settings, sessions), load_cases(), arguments.repeat
        )
        summary = summarize(model, results)
        _save_details(model, results)
        print(
            f"  correct {summary.correct}%, wrong {summary.wrong_before}% -> "
            f"{summary.wrong_after}%, failed calls {summary.errors}"
        )
        if not summary.attempts:
            print("  Every call failed, so this model is left out. Check its key and name.")
            continue
        saved[model.name] = asdict(summary)
        # After each model, so that stopping in the middle loses nothing.
        RESULTS_FILE.write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", "utf-8")
        summaries = [Summary(**values) for values in saved.values()]  # type: ignore[arg-type]
        REPORT_FILE.write_text(write_report(summaries, config["prices_checked"]), "utf-8")
    print(f"Report: {REPORT_FILE}")
    return 0


def _load(file: Path) -> dict[str, dict[str, object]]:
    if not file.exists():
        return {}
    content: dict[str, dict[str, object]] = json.loads(file.read_text("utf-8"))
    return content


def _save_details(model: Model, results: Sequence[Result]) -> None:
    folder = FOLDER / "results"
    folder.mkdir(exist_ok=True)
    details = [asdict(result) for result in results]
    file = folder / f"compare-{model.name}.json"
    file.write_text(json.dumps(details, indent=2, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    sys.exit(main())
