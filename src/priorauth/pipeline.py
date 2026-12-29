"""Pipeline steps: generate -> ingest -> transform -> publish -> evaluate."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict

from priorauth.config import Settings
from priorauth.evaluation.access import run_checks, scan_for_leaks
from priorauth.evaluation.metrics import price_shortcuts, reconcile
from priorauth.evaluation.report import build_gates, render_report
from priorauth.generate import generate_to_disk
from priorauth.ingest import ingest
from priorauth.transform import publish, run_dbt

logger = logging.getLogger(__name__)


class GateError(RuntimeError):
    """At least one evaluation result is outside its configured limit."""


def generate_step(settings: Settings) -> None:
    generate_to_disk(settings.generator, settings.paths)


def ingest_step(settings: Settings) -> None:
    ingest(settings)


def evaluate_step(settings: Settings) -> None:
    """Check everything, write the report, then fail if a gate is not met."""
    rec = reconcile(settings)
    variants = price_shortcuts(settings)
    checks = asyncio.run(run_checks(settings))
    scan = asyncio.run(scan_for_leaks(settings))
    gates = build_gates(settings, rec, checks, scan)
    out = settings.paths.artifacts_dir
    out.mkdir(parents=True, exist_ok=True)
    report = render_report(settings, rec, variants, checks, scan, gates)
    (out / "evaluation_report.md").write_text(report, encoding="utf-8")
    metrics = {
        "gates": [asdict(g) | {"passed": g.passed} for g in gates],
        "shortcuts": [asdict(v) for v in variants],
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    failed = [f"{g.name} is {g.value:g}, limit {g.limit:g}" for g in gates if not g.passed]
    if failed:
        raise GateError("; ".join(failed))
    logger.info("All %d quality gates passed", len(gates))


STEPS: dict[str, Callable[[Settings], None]] = {
    "generate": generate_step,
    "ingest": ingest_step,
    "transform": run_dbt,
    "publish": publish,
    "evaluate": evaluate_step,
}


def run_steps(settings: Settings, names: list[str] | None = None) -> None:
    """Run steps in order. An exception stops everything after it."""
    for name, step in STEPS.items():
        if names is None or name in names:
            started = time.perf_counter()
            step(settings)
            logger.info("%-10s done in %.1fs", name, time.perf_counter() - started)
