"""The metrics worked out a second time, in plain Python, from the generator's ledger.

This shares no code with the dbt models. If both agree, an error would have to be made
twice, in two languages, from two representations of the data.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from statistics import mean, median

from priorauth.generate import Request

Key = tuple[str, int, str]


def _overturned(r: Request) -> bool:
    return any(a.outcome == "overturned" for a in r.appeals)


def _appeal_done(r: Request) -> bool:
    return bool(r.appeals) and (_overturned(r) or all(a.outcome for a in r.appeals))


def _approved(r: Request, partial_as: str) -> bool:
    if _overturned(r) or r.outcome == "approved":
        return True
    return r.outcome == "partial" and partial_as == "approved"


def due_at(r: Request) -> datetime:
    if r.priority == "expedited":
        limit = timedelta(hours=72)
    elif r.plan_id.startswith("QHP"):
        limit = timedelta(days=15)
    else:
        limit = timedelta(days=7 if r.received_at >= datetime(2026, 1, 1, tzinfo=UTC) else 14)
    return r.received_at + limit + timedelta(days=14 if r.extended else 0)


def _share(part: int, whole: int) -> float | None:
    return 100.0 * part / whole if whole else None


def expected_metrics(requests: Iterable[Request], partial_as: str) -> dict[Key, float | None]:
    groups: dict[tuple[str, int], list[Request]] = defaultdict(list)
    for r in requests:
        if r.decided_at and not r.is_drug and not r.cancelled:
            groups[r.plan_id, r.decided_at.astimezone(UTC).year].append(r)
    out: dict[Key, float | None] = {}
    for (plan, year), everything in groups.items():
        slow_yes = sum(r.extended and _approved(r, partial_as) for r in everything)
        out[plan, year, "extended_then_approved"] = _share(slow_yes, len(everything))
        for priority in ("standard", "expedited"):
            rows = [r for r in everything if r.priority == priority]
            hours = [
                (r.decided_at - r.received_at).total_seconds() / 3600 for r in rows if r.decided_at
            ]
            approved = sum(_approved(r, partial_as) for r in rows)
            appealed = [r for r in rows if _appeal_done(r)]
            on_time = sum(r.decided_at <= due_at(r) for r in rows if r.decided_at)
            out |= {
                (plan, year, f"{priority}_approved"): _share(approved, len(rows)),
                (plan, year, f"{priority}_denied"): _share(len(rows) - approved, len(rows)),
                (plan, year, f"{priority}_approved_after_appeal"): _share(
                    sum(_overturned(r) for r in appealed), len(appealed)
                ),
                (plan, year, f"{priority}_decided_on_time"): _share(on_time, len(rows)),
                (plan, year, f"{priority}_mean_hours"): mean(hours) if hours else None,
                (plan, year, f"{priority}_median_hours"): median(hours) if hours else None,
            }
    return out
