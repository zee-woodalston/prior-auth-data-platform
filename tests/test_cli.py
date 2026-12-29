from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from priorauth import cli, pipeline
from priorauth.config import Settings
from priorauth.logging_utils import JsonFormatter
from priorauth.pipeline import GateError, evaluate_step


@pytest.fixture
def cli_env(built: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("PA_DATA_DIR", str(built.paths.data_dir))
    monkeypatch.setenv("PA_ARTIFACTS_DIR", str(built.paths.artifacts_dir))
    return built


def test_evaluate_writes_a_report(cli_env: Settings) -> None:
    assert cli.main(["evaluate"]) == 0
    report = (cli_env.paths.artifacts_dir / "evaluation_report.md").read_text()
    assert "FAIL" not in report
    metrics = json.loads((cli_env.paths.artifacts_dir / "metrics.json").read_text())
    assert all(gate["passed"] for gate in metrics["gates"])


def test_failed_gate_stops_the_run(built: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from priorauth.evaluation.metrics import Reconciliation  # noqa: PLC0415

    monkeypatch.setattr(pipeline, "reconcile", lambda _: Reconciliation(10, ["one is off"]))
    with pytest.raises(GateError, match=r"0\.9, limit 1"):
        evaluate_step(built)
    assert "one is off" in (built.paths.artifacts_dir / "evaluation_report.md").read_text()


def test_call(cli_env: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["call", "list_plans", "--principal", "ma-reviewer"]) == 0
    assert json.loads(capsys.readouterr().out)["role"] == "reviewer"
    assert cli.main(["call", "get_request", '{"request_id": "PA0000001"}']) == 1
    assert "reviewer role" in capsys.readouterr().out


@pytest.mark.parametrize("http", [False, True])
def test_serve_picks_the_transport(
    cli_env: Settings, monkeypatch: pytest.MonkeyPatch, http: bool
) -> None:
    from mcp.server.mcpserver import MCPServer  # noqa: PLC0415

    monkeypatch.setenv("PA_TOKEN_MA_REVIEWER", "a-token-for-this-test")
    seen: list[str] = []
    monkeypatch.setattr(MCPServer, "run", lambda self, transport, **_: seen.append(transport))
    assert cli.main(["serve", "--http"] if http else ["serve"]) == 0
    assert seen == ["streamable-http" if http else "stdio"]


def test_errors_become_exit_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PA_DATA_DIR", str(tmp_path))
    assert cli.main(["--config", "missing.yaml", "run"]) == 2
    assert cli.main(["ingest"]) == 1
    assert cli.main(["call", "list_plans"]) == 1


def test_show_config(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["show-config"]) == 0
    assert "prior-auth-data-platform" in capsys.readouterr().out


def test_json_logs() -> None:
    record = logging.makeLogRecord({"msg": "loaded %d", "args": (3,), "levelname": "INFO"})
    assert json.loads(JsonFormatter().format(record))["message"] == "loaded 3"
