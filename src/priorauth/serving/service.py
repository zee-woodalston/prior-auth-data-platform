"""What each tool does, independent of MCP.

Every method takes the caller first and checks permission before it reads anything. SQL is
fixed text with bound parameters: there is no tool that accepts a query.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import duckdb

from priorauth.catalog import Metric
from priorauth.config import Principal, ServingConfig
from priorauth.serving.privacy import Cell, suppress

Row = dict[str, Any]
Dimension = Literal["service_category", "channel", "denial_reason"]
Priority = Literal["standard", "expedited"]
Measure = Literal["denied", "late"]


class AccessDeniedError(Exception):
    """The caller may not do this. The message is safe to show to the caller."""


class NotAvailableError(Exception):
    """The request is allowed, but there is nothing to return."""


class PriorAuthService:
    def __init__(self, database: Path, catalog: dict[str, Metric], cfg: ServingConfig) -> None:
        if not database.is_file():
            raise FileNotFoundError(f"{database} not found; run `priorauth run` first")
        self._con = duckdb.connect(
            str(database), read_only=True, config={"enable_external_access": "false"}
        )
        self._catalog = catalog
        self._cfg = cfg

    def close(self) -> None:
        self._con.close()

    def _rows(self, sql: str, params: list[Any]) -> list[Row]:
        cursor = self._con.cursor().execute(sql, params)
        names = [column[0] for column in cursor.description or []]
        return [
            {
                name: value.isoformat() + "Z" if isinstance(value, datetime) else value
                for name, value in zip(names, row, strict=True)
            }
            for row in cursor.fetchall()
        ]

    @staticmethod
    def _check_plan(who: Principal, plan_id: str) -> None:
        # One message for "exists but not yours" and "does not exist".
        if plan_id not in who.plans:
            raise AccessDeniedError(
                f"No access to that plan. Plans you can use: {', '.join(sorted(who.plans))}"
            )

    @staticmethod
    def _check_reviewer(who: Principal) -> None:
        if who.role != "reviewer":
            raise AccessDeniedError("Single requests are limited to the reviewer role.")

    def list_plans(self, who: Principal) -> Row:
        rows = self._rows(
            "select p.*, list(distinct m.report_year order by m.report_year) as report_years "
            "from plans p join mart_cms_metrics m using (plan_id) "
            "where list_contains(?, p.plan_id) group by all order by p.plan_id",
            [sorted(who.plans)],
        )
        return {"role": who.role, "plans": rows}

    def list_metrics(self, who: Principal) -> Row:
        del who  # definitions are open to every caller
        return {"metrics": [m.model_dump() for m in self._catalog.values()]}

    def get_metric(self, who: Principal, metric: str, plan_id: str, year: int) -> Row:
        self._check_plan(who, plan_id)
        if metric not in self._catalog:
            raise NotAvailableError("Unknown metric. Call list_metrics for the valid names.")
        rows = self._rows(
            "select metric, plan_id, report_year, unit, value, numerator, denominator "
            "from mart_cms_metrics where metric = ? and plan_id = ? and report_year = ?",
            [metric, plan_id, year],
        )
        if not rows:
            raise NotAvailableError("No data for that plan and year.")
        row = rows[0]
        entry = self._catalog[metric]
        row |= {"label": entry.label, "definition": entry.definition, "scope": entry.scope}
        if row["value"] is None:
            row["note"] = "Nothing to measure: the denominator is 0. This is not the same as 0%."
        return row

    def get_breakdown(
        self,
        who: Principal,
        plan_id: str,
        year: int,
        priority: Priority,
        by: Dimension,
        measure: Measure,
    ) -> Row:
        self._check_plan(who, plan_id)
        column = {"denied": "denied", "late": "late"}[measure]
        rows = self._rows(
            f"select segment, decided, cast({column} as bigint) as flagged "
            "from mart_decision_breakdown where plan_id = ? and report_year = ? "
            "and priority = ? and dimension = ? order by decided desc, segment",
            [plan_id, year, priority, by],
        )
        if not rows:
            raise NotAvailableError("No data for that plan, year and priority.")
        shown, withheld = suppress([Cell(**row) for row in rows], self._cfg.min_cell_size)
        note = None
        if not shown:
            note = "Every group is too small to show."
        elif withheld:
            note = "Withheld segments have small counts, or would reveal one by subtraction."
        return {
            "plan_id": plan_id,
            "report_year": year,
            "priority": priority,
            "by": by,
            "measure": measure,
            "rows": [
                {
                    "segment": c.segment,
                    "decided": c.decided,
                    measure: c.flagged,
                    "percent": round(100 * c.flagged / c.decided, 1),
                }
                for c in shown
            ],
            # With nothing to show, naming the segments would tie the plan total to them.
            "withheld_segments": withheld if shown else [],
            "note": note,
        }

    def list_open_requests(
        self, who: Principal, plan_id: str, due_within_hours: float, limit: int
    ) -> Row:
        self._check_reviewer(who)
        self._check_plan(who, plan_id)
        where = "from mart_open_requests where plan_id = ? and hours_until_due <= ?"
        params: list[Any] = [plan_id, due_within_hours]
        total = self._rows(f"select count(*) as n {where}", params)[0]["n"]
        rows = self._rows(
            "select request_id, service_code, priority, channel, received_at, due_at, "
            f"hours_until_due, hours_until_due < 0 as overdue {where} "
            "order by due_at, request_id limit ?",
            [*params, max(1, min(limit, self._cfg.max_rows))],
        )
        return {"plan_id": plan_id, "matching": total, "returned": len(rows), "requests": rows}

    def get_request(self, who: Principal, request_id: str) -> Row:
        self._check_reviewer(who)
        rows = self._rows(
            "select f.request_id, f.plan_id, f.service_code, s.service_name, f.priority, "
            "f.channel, f.submitted_at, f.received_at, f.due_at, f.is_extended, f.decided_at, "
            "round(f.decision_hours, 1) as decision_hours, f.is_late, f.initial_outcome, "
            "f.denial_reason, f.appeal_result, f.final_outcome, f.has_clinical_note "
            "from fct_prior_auth_requests f join services s using (service_code) "
            "where f.request_id = ? and list_contains(?, f.plan_id)",
            [request_id, sorted(who.plans)],
        )
        if not rows:
            # Same answer for another plan's request, so ids cannot be probed.
            raise AccessDeniedError("No request with that id in the plans you can use.")
        return rows[0]
