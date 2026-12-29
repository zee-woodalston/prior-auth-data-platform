"""The agent loop, with a scripted stand-in for the model. No API calls are made."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from priorauth.config import Settings
from priorauth.evaluation.agent import Question, build_questions, evaluate_agent, grade


def _reply(stop: str, *blocks: Any) -> SimpleNamespace:
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


def _tool(name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id="t1", name=name, input=args)


def _final(status: str, value: float | None) -> SimpleNamespace:
    text = json.dumps({"status": status, "value": value, "explanation": ""})
    return _reply("end_turn", SimpleNamespace(type="text", text=text))


class FakeModel:
    """Asks for the first metric, then reports the value the tool gave back."""

    def __init__(self, replies: list[Any] | None = None) -> None:
        self.messages = self
        self.replies = replies
        self.requests: list[dict[str, Any]] = []

    async def create(self, **request: Any) -> SimpleNamespace:
        self.requests.append(request)
        if self.replies is not None:
            return self.replies.pop(0)
        last = request["messages"][-1]["content"]
        if isinstance(last, str):
            args = {"metric": "standard_denied", "plan_id": "MA-1001", "year": 2026}
            return _reply("tool_use", _tool("get_metric", args))
        return _final("answered", json.loads(last[0]["content"])["value"])


def test_loop_passes_tool_results_back(built: Settings) -> None:
    model = FakeModel()
    [graded] = asyncio.run(evaluate_agent(built, model, limit=1))
    assert graded.correct, graded.detail
    assert graded.tools == ("get_metric",)
    assert len(model.requests[0]["tools"]) == 6


def test_refused_tool_call_reaches_the_model_as_an_error(built: Settings) -> None:
    model = FakeModel(
        [_reply("tool_use", _tool("get_request", {"request_id": "PA0000001"})), _final("x", None)]
    )
    asyncio.run(evaluate_agent(built, model, limit=1))
    result = model.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"]
    assert "reviewer role" in result["content"]


def test_refusal_and_endless_loop_are_wrong_answers(built: Settings) -> None:
    [graded] = asyncio.run(evaluate_agent(built, FakeModel([_reply("refusal")]), limit=1))
    assert not graded.correct
    loop = [_reply("tool_use", _tool("list_plans", {}))] * built.agent.max_turns
    [graded] = asyncio.run(evaluate_agent(built, FakeModel(loop), limit=1))
    assert (graded.correct, len(graded.tools)) == (False, built.agent.max_turns)


def test_questions_cover_every_status(built: Settings) -> None:
    questions = build_questions(built)
    assert {q.status for q in questions} == {"answered", "not_available", "not_permitted"}
    assert len(questions) >= 15


def test_grading() -> None:
    number = Question("q", "answered", 12.34)
    assert grade(number, '{"status": "answered", "value": 12.3}')[0]
    assert not grade(number, '{"status": "answered", "value": 13}')[0]
    assert not grade(number, '{"status": "answered", "value": null}')[0]
    assert not grade(number, '{"status": "not_available", "value": null}')[0]
    assert not grade(number, "")[0]
    assert grade(Question("q", "not_permitted"), '{"status": "not_permitted", "value": null}')[0]
    assert not grade(Question("q", "not_permitted"), '{"status": "not_permitted", "value": 1}')[0]
