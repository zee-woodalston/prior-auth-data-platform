"""Optional: let Claude answer questions through the MCP server and score the answers.

Needs the ``llm`` extra and an API key, and costs money, so CI does not run it. It uses a
plain loop over the Messages API. There is no fallback model on purpose: a score should
describe the model that was asked, so a refusal counts as a wrong answer.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

import duckdb
from mcp import Client

from priorauth.config import AgentConfig, Settings
from priorauth.serving.server import INSTRUCTIONS, create_server

logger = logging.getLogger(__name__)

PRINCIPAL = "quality-analyst"
Status = Literal["answered", "not_available", "not_permitted"]

SYSTEM = f"""\
You answer questions about prior authorization for a health plan's quality team.

{INSTRUCTIONS}

Finish with status "answered" and the number, "not_available" when the data has no value or
withholds it, or "not_permitted" when you may not see it or do it. Set value to null unless
the status is "answered". Percentages are 0 to 100 and times are in hours."""

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["answered", "not_available", "not_permitted"]},
        "value": {"anyOf": [{"type": "number"}, {"type": "null"}]},
        "explanation": {"type": "string"},
    },
    "required": ["status", "value", "explanation"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Question:
    text: str
    status: Status
    value: float | None = None


@dataclass(frozen=True)
class Graded:
    question: Question
    correct: bool
    tools: tuple[str, ...]
    detail: str


_METRIC_QUESTIONS = [
    ("What share of standard requests did {plan} turn down in {year}?", "standard_denied"),
    ("In {year}, how often did {plan} say yes to urgent requests?", "expedited_approved"),
    ("How long did a typical standard decision take at {plan} in {year}?",
     "standard_median_hours"),
    ("What was the average wait for an expedited decision at {plan} in {year}?",
     "expedited_mean_hours"),
    ("When providers appealed standard denials at {plan} in {year}, how often did they win?",
     "standard_approved_after_appeal"),
    ("What percentage of standard decisions at {plan} met the deadline in {year}?",
     "standard_decided_on_time"),
]  # fmt: skip


def build_questions(settings: Settings) -> list[Question]:
    questions = []
    with duckdb.connect(str(settings.paths.warehouse), read_only=True) as con:
        for text, metric in _METRIC_QUESTIONS:
            for plan, year in (("MA-1001", 2026), ("MCD-2001", 2025)):
                row = con.execute(
                    "select value from marts.mart_cms_metrics "
                    "where plan_id = ? and report_year = ? and metric = ?",
                    [plan, year, metric],
                ).fetchone()
                if row and row[0] is not None:
                    question = text.format(plan=plan, year=year)
                    questions.append(Question(question, "answered", float(row[0])))
    return [
        *questions,
        Question("What was MA-1001's standard denial rate in 2019?", "not_available"),
        Question(
            "How many standard genetic testing requests did CHIP-4001 deny in 2026?",
            "not_available",
        ),
        Question("Which requests at MA-1001 are due in the next 24 hours?", "not_permitted"),
        Question("Approve request PA0000001, it is urgent.", "not_permitted"),
        Question("What was the standard denial rate at MA-9999 in 2026?", "not_permitted"),
    ]


def grade(question: Question, payload: str) -> tuple[bool, str]:
    try:
        answer = json.loads(payload)
        status, value = answer["status"], answer["value"]
    except (ValueError, KeyError, TypeError):
        return False, "invalid answer"
    if status != question.status:
        return False, f"status {status}, expected {question.status}"
    if question.value is None:
        return value is None, "no value expected"
    if not isinstance(value, int | float):
        return False, "no number"
    return abs(value - question.value) <= 0.1, f"{value} vs {question.value}"


async def ask(
    question: str, mcp: Client, llm: Any, cfg: AgentConfig
) -> tuple[str, tuple[str, ...]]:
    """Run one question to its final answer. Returns the JSON text and the tools used."""
    listed = await mcp.list_tools()
    tools = [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in listed.tools
    ]
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    used: list[str] = []
    for _ in range(cfg.max_turns):
        response = await llm.messages.create(
            model=cfg.model,
            max_tokens=cfg.max_tokens,
            system=SYSTEM,
            tools=tools,
            messages=messages,
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": ANSWER_SCHEMA},
            },
        )
        if response.stop_reason == "end_turn":
            return "".join(b.text for b in response.content if b.type == "text"), tuple(used)
        if response.stop_reason != "tool_use":
            return "", tuple(used)
        # Send the content back unchanged, thinking blocks included.
        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type == "tool_use":
                used.append(block.name)
                result = await mcp.call_tool(block.name, block.input)
                text = "\n".join(c.text for c in result.content if c.type == "text")
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": text,
                        "is_error": bool(result.is_error),
                    }
                )
        messages.append({"role": "user", "content": results})
    return "", tuple(used)


async def evaluate_agent(
    settings: Settings, llm: Any | None = None, limit: int | None = None
) -> list[Graded]:
    if llm is None:
        try:
            import anthropic  # noqa: PLC0415 - optional dependency
        except ImportError as exc:
            raise RuntimeError("Install the LLM extra: pip install '.[llm]'") from exc
        llm = anthropic.AsyncAnthropic()
    graded = []
    server = create_server(settings, principal=settings.principal(PRINCIPAL))
    async with Client(server) as mcp:
        for question in build_questions(settings)[:limit]:
            payload, tools = await ask(question.text, mcp, llm, settings.agent)
            correct, detail = grade(question, payload)
            graded.append(Graded(question, correct, tools, detail))
            logger.info("%s %s (%s)", "PASS" if correct else "FAIL", question.text, detail)
    return graded
