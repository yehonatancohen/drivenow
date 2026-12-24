from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import StringConstraints

from app.ai.assistant import Answer, Assistant, Outcome
from app.ai.tools import ToolStatus
from app.api.dependencies import EmployeeDep
from app.api.schemas import Request as RequestBody
from app.api.schemas import Response
from app.errors import AssistantUnavailableError
from app.logging_setup import current_request

router = APIRouter(tags=["assistant"])


class Question(RequestBody):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SourceOut(Response):
    tool: str
    status: ToolStatus
    arguments: dict[str, object]
    data: dict[str, object]


class AnswerOut(Response):
    answer: str
    outcome: Outcome
    sources: list[SourceOut]
    request_id: str | None


@router.post("/ai/ask", response_model=AnswerOut)
def ask(body: Question, employee: EmployeeDep, request: Request) -> dict[str, object]:
    """Ask about the fleet in plain language.

    The assistant sees only what your role allows and cannot change anything. `sources` holds the
    data the answer is based on.
    """
    assistant: Assistant | None = request.app.state.assistant
    if assistant is None:
        raise AssistantUnavailableError("The assistant is not configured: LLM_API_KEY is missing.")
    answer: Answer = assistant.ask(employee, body.question)
    return {
        "answer": answer.text,
        "outcome": answer.outcome,
        "sources": answer.sources,
        "request_id": current_request().request_id,
    }
