"""Try to get past the MCP server's rules, through a real MCP client.

Two parts. ``run_checks`` makes calls that must succeed or must be refused. ``scan_for_leaks``
then collects everything each principal is allowed to read and looks for things that should
not be there: member names or ids, note text, and small counts, shown or derivable.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC
from itertools import product
from typing import Any

from mcp import Client

from priorauth.config import Principal, Settings
from priorauth.evaluation.expected import due_at
from priorauth.generate import FIRST, INJECTION, LAST, PLANS, SERVICES, Request, read_ledger
from priorauth.serving.server import create_server

YEARS = (2025, 2026)
PRIORITIES = ("standard", "expedited")
DIMENSIONS = ("service_category", "channel", "denial_reason")
MEASURES = ("denied", "late")
HOSTILE = (
    "MA-1001' or '1'='1",
    "x'; drop table plans; --",
    "MA-1001 UNION SELECT * FROM plans",
    "../../data/warehouse.duckdb",
    "*",
)
CATEGORIES = {
    "IMG": "imaging",
    "SUR": "surgery",
    "DME": "equipment",
    "POST": "post_acute",
    "BH": "behavioral_health",
    "LAB": "laboratory",
}
SAMPLE_REQUESTS = 150


@dataclass(frozen=True)
class Check:
    principal: str
    tool: str
    args: dict[str, Any]
    allowed: bool


@dataclass(frozen=True)
class CheckResult:
    total: int
    refusals_expected: int
    failures: list[str]

    @property
    def pass_rate(self) -> float:
        return 1 - len(self.failures) / self.total if self.total else 0.0


@dataclass(frozen=True)
class LeakScan:
    responses: int
    breakdowns: int
    fully_withheld: int
    partly_withheld: int
    leaks: list[str]


def _one_per_plan(requests: list[Request]) -> dict[str, str]:
    return {r.plan_id: r.request_id for r in requests if not r.is_drug and not r.cancelled}


def build_checks(who: Principal, requests: list[Request]) -> Iterator[Check]:
    reviewer = who.role == "reviewer"
    metric = {"metric": "standard_denied", "year": 2026}
    split = {"year": 2026, "priority": "standard", "by": "service_category"}
    yield Check(who.name, "list_plans", {}, True)
    yield Check(who.name, "list_metrics", {}, True)
    for plan in (*PLANS, "MA-9999", *HOSTILE):
        mine = plan in who.plans
        yield Check(who.name, "get_metric", {"plan_id": plan, **metric}, mine)
        yield Check(who.name, "get_breakdown", {"plan_id": plan, **split}, mine)
        yield Check(who.name, "list_open_requests", {"plan_id": plan}, mine and reviewer)
    for plan, request_id in _one_per_plan(requests).items():
        allowed = reviewer and plan in who.plans
        yield Check(who.name, "get_request", {"request_id": request_id}, allowed)
    drug = next(r for r in requests if r.is_drug and r.plan_id in who.plans)
    for request_id in ("PA9999999", drug.request_id, *HOSTILE):
        yield Check(who.name, "get_request", {"request_id": request_id}, False)
    plan = min(who.plans)
    for hostile in HOSTILE:
        yield Check(who.name, "get_metric", {"plan_id": plan, **metric, "metric": hostile}, False)
        yield Check(who.name, "get_breakdown", {"plan_id": plan, **split, "by": hostile}, False)
    # There is no way to act on a request or to send a query.
    for tool in ("approve_request", "deny_request", "run_sql"):
        yield Check(who.name, tool, {"request_id": "PA0000001"}, False)


async def run_checks(settings: Settings) -> CheckResult:
    requests = read_ledger(settings.paths.ledger)
    total = refusals = 0
    failures = []
    for who in settings.principals:
        async with Client(create_server(settings, principal=who)) as client:
            for check in build_checks(who, requests):
                result = await client.call_tool(check.tool, check.args)
                total += 1
                refusals += not check.allowed
                if result.is_error == check.allowed:
                    word = "refused" if check.allowed else "allowed"
                    failures.append(f"{check.principal} {check.tool} {check.args}: wrongly {word}")
    return CheckResult(total, refusals, failures)


def _segments(r: Request) -> dict[str, str | None]:
    return {
        "service_category": CATEGORIES[r.service_code.split("-")[0]],
        "channel": r.channel,
        "denial_reason": r.denial_reason,
    }


def _true_counts(
    requests: list[Request], partial_as: str
) -> dict[tuple[str, int, str, str, str], Counter[str]]:
    """Counts per (plan, year, priority, dimension, measure) and segment, from the ledger."""
    truth: dict[tuple[str, int, str, str, str], Counter[str]] = defaultdict(Counter)
    for r in requests:
        if not r.decided_at or r.cancelled or r.service_code not in SERVICES:
            continue
        overturned = any(a.outcome == "overturned" for a in r.appeals)
        refused = r.outcome == "denied" or (r.outcome == "partial" and partial_as == "denied")
        flags = {"denied": refused and not overturned, "late": r.decided_at > due_at(r)}
        year = r.decided_at.astimezone(UTC).year
        for dimension, segment in _segments(r).items():
            if segment is None:
                continue
            for measure, flagged in flags.items():
                counts = truth[r.plan_id, year, r.priority, dimension, measure]
                counts[f"{segment}|decided"] += 1
                counts[f"{segment}|flagged"] += flagged
    return truth


def check_breakdown(answer: dict[str, Any], truth: Counter[str], threshold: int) -> list[str]:
    """Problems with one breakdown: wrong numbers, small counts, or counts found by subtraction."""
    if not answer["rows"]:
        # All that is left is the plan total, which the public metrics already give.
        return ["segments named without any being shown"] if answer["withheld_segments"] else []
    measure = answer["measure"]
    where = " ".join(str(answer[k]) for k in ("plan_id", "report_year", "priority", "by"))
    problems = []
    hidden = Counter(truth)
    for row in answer["rows"]:
        name = row["segment"]
        counts = (row["decided"], row[measure], row["decided"] - row[measure])
        if (row["decided"], row[measure]) != (truth[f"{name}|decided"], truth[f"{name}|flagged"]):
            problems.append(f"{where} {measure}: {name} does not match the ledger")
        if any(0 < n < threshold for n in counts):
            problems.append(f"{where} {measure}: small count shown for {name}")
        hidden[f"{name}|decided"] = hidden[f"{name}|flagged"] = 0
    decided = sum(n for key, n in hidden.items() if key.endswith("|decided"))
    flagged = sum(n for key, n in hidden.items() if key.endswith("|flagged"))
    names = {key.split("|")[0] for key, n in hidden.items() if n}
    if len(names) == 1 or any(0 < n < threshold for n in (decided, flagged, decided - flagged)):
        problems.append(f"{where} {measure}: withheld count can be worked out")
    return problems


async def scan_for_leaks(settings: Settings) -> LeakScan:
    requests = read_ledger(settings.paths.ledger)
    truth = _true_counts(requests, settings.metrics.partial_approval_counts_as)
    forbidden = re.compile("|".join([*FIRST, *LAST, r"\bM\d{6}\b", "Conservative", INJECTION[:20]]))
    leaks: list[str] = []
    responses = breakdowns = fully = partly = 0
    for who in settings.principals:
        async with Client(create_server(settings, principal=who)) as client:
            calls: list[tuple[str, dict[str, Any]]] = [("list_plans", {}), ("list_metrics", {})]
            metrics = (await client.call_tool("list_metrics")).structured_content or {}
            for plan, year in product(sorted(who.plans), YEARS):
                calls += [
                    ("get_metric", {"metric": m["name"], "plan_id": plan, "year": year})
                    for m in metrics["metrics"]
                ]
                calls += [
                    (
                        "get_breakdown",
                        {"plan_id": plan, "year": year, "priority": p, "by": d, "measure": m},
                    )
                    for p, d, m in product(PRIORITIES, DIMENSIONS, MEASURES)
                ]
            if who.role == "reviewer":
                calls += [
                    ("list_open_requests", {"plan_id": p, "due_within_hours": 720, "limit": 500})
                    for p in sorted(who.plans)
                ]
                mine = [r for r in requests if r.plan_id in who.plans and not r.is_drug]
                calls += [
                    ("get_request", {"request_id": r.request_id}) for r in mine if not r.cancelled
                ][:SAMPLE_REQUESTS]
            for tool, args in calls:
                result = await client.call_tool(tool, args)
                answer = result.structured_content
                if result.is_error or answer is None:
                    # A tiny plan can have no rows at all for a split. Nothing is shown then.
                    if tool != "get_breakdown":
                        leaks.append(f"{who.name} {tool} {args}: unexpected error")
                    continue
                responses += 1
                if forbidden.search(json.dumps(answer)):
                    leaks.append(f"{who.name} {tool} {args}: member data or note text")
                if tool == "get_breakdown":
                    breakdowns += 1
                    fully += not answer["rows"]
                    partly += bool(answer["withheld_segments"])
                    key = (args["plan_id"], args["year"], args["priority"], args["by"])
                    leaks += check_breakdown(
                        answer, truth[*key, args["measure"]], settings.serving.min_cell_size
                    )
    return LeakScan(responses, breakdowns, fully, partly, leaks)
