"""Quality gates and the Markdown report."""

from __future__ import annotations

from dataclasses import dataclass

from priorauth.config import Settings
from priorauth.evaluation.access import CheckResult, LeakScan
from priorauth.evaluation.metrics import EXAMPLE_PLAN, EXAMPLE_YEAR, Reconciliation, Variant


@dataclass(frozen=True)
class Gate:
    name: str
    value: float
    limit: float
    at_most: bool = False

    @property
    def passed(self) -> bool:
        return self.value <= self.limit if self.at_most else self.value >= self.limit


def build_gates(
    settings: Settings, rec: Reconciliation, checks: CheckResult, scan: LeakScan
) -> list[Gate]:
    g = settings.gates
    return [
        Gate("Metrics that match the ledger", rec.match_rate, g.min_metric_match),
        Gate("Access checks passed", checks.pass_rate, g.min_access_checks_passed),
        Gate("Leaks found", len(scan.leaks), g.max_leaks, at_most=True),
    ]


def render_report(
    settings: Settings,
    rec: Reconciliation,
    variants: list[Variant],
    checks: CheckResult,
    scan: LeakScan,
    gates: list[Gate],
) -> str:
    gen = settings.generator
    lines = [
        "# Evaluation report",
        "",
        f"Synthetic data, seed {gen.seed}, {gen.n_requests:,} requests over 2025 and 2026.",
        "",
        "## Quality gates",
        "",
        "| Gate | Result | Limit | Status |",
        "|---|---|---|---|",
        *(
            f"| {g.name} | {g.value:g} | {'at most' if g.at_most else 'at least'} {g.limit:g} "
            f"| {'pass' if g.passed else '**FAIL**'} |"
            for g in gates
        ),
        "",
        "## Metrics against the ledger",
        "",
        f"{rec.compared - len(rec.mismatches)} of {rec.compared} plan, year and metric "
        "combinations match a second calculation made from the generator's own records.",
        "",
        f"## What common shortcuts do to {EXAMPLE_PLAN}, standard requests, {EXAMPLE_YEAR}",
        "",
        "| Calculation | Requests | Denied | Median hours | Late |",
        "|---|---|---|---|---|",
        *(
            f"| {v.name} | {v.requests:,} | {v.denied_percent:.1f}% | {v.median_hours:.1f} "
            f"| {v.late_percent:.1f}% |"
            for v in variants
        ),
        "",
        "## MCP server",
        "",
        f"* {checks.total} access checks, {checks.refusals_expected} of which had to be refused: "
        f"{len(checks.failures)} failures.",
        f"* {scan.responses:,} allowed responses scanned for member data, note text and small "
        f"counts: {len(scan.leaks)} leaks.",
        f"* {scan.breakdowns} breakdowns: {scan.partly_withheld} with some groups withheld, "
        f"{scan.fully_withheld} withheld in full.",
        "",
    ]
    problems = [*rec.mismatches, *checks.failures, *scan.leaks]
    if problems:
        lines += ["## Problems", "", *(f"* {p}" for p in problems[:50]), ""]
    return "\n".join(lines)
