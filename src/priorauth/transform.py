"""Run the dbt project and publish the marts that the MCP server may read."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys

import duckdb

from priorauth.config import Settings

logger = logging.getLogger(__name__)

SERVED_TABLES = (
    "fct_prior_auth_requests",
    "mart_cms_metrics",
    "mart_decision_breakdown",
    "mart_open_requests",
)


class TransformError(RuntimeError):
    """A dbt model or test failed."""


def run_dbt(settings: Settings) -> None:
    """``dbt build``: seeds, models, unit tests and data tests in dependency order.

    dbt runs in its own process, so it releases the warehouse file when it is done.
    """
    paths = settings.paths
    project = str(paths.dbt_dir.resolve())
    target = paths.artifacts_dir.resolve() / "dbt"
    variables = {"partial_approval_counts_as": settings.metrics.partial_approval_counts_as}
    command = [sys.executable, "-m", "dbt.cli.main", "--quiet", "--no-use-colors"]
    command += ["--log-path", str(target / "logs"), "build"]
    command += ["--project-dir", project, "--profiles-dir", project]
    command += ["--target-path", str(target), "--vars", json.dumps(variables)]
    env = os.environ | {
        "PA_WAREHOUSE_PATH": str(paths.warehouse.resolve()),
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    done = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise TransformError(f"dbt build failed:\n{(done.stdout + done.stderr).strip()}")
    results = json.loads((target / "run_results.json").read_text(encoding="utf-8"))["results"]
    logger.info("dbt build passed: %d seeds, models and tests", len(results))


def publish(settings: Settings) -> None:
    """Copy the served marts into their own file and swap it in.

    The MCP server opens only this file, so raw FHIR, member ids and note text are not
    merely hidden from it: they are not there.
    """
    paths = settings.paths
    staging = paths.serving.with_suffix(".tmp")
    staging.unlink(missing_ok=True)
    with duckdb.connect(str(staging)) as con:
        con.execute(f"attach '{paths.warehouse}' as warehouse (read_only)")
        for table in SERVED_TABLES:
            con.execute(f"create table {table} as from warehouse.marts.{table}")
        con.execute("create table plans as from warehouse.seeds.plans")
        con.execute("create table services as from warehouse.seeds.services")
        con.execute("detach warehouse")
    staging.replace(paths.serving)
    logger.info("Published %d marts to %s", len(SERVED_TABLES), paths.serving.name)
