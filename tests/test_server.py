from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp import Client

from priorauth.catalog import load_catalog
from priorauth.config import ConfigError, Settings
from priorauth.evaluation.access import run_checks, scan_for_leaks
from priorauth.generate import read_ledger
from priorauth.serving.server import create_server
from priorauth.serving.service import PriorAuthService


def call(settings: Settings, who: str, tool: str, args: dict[str, Any] | None = None) -> Any:
    async def go() -> Any:
        async with Client(create_server(settings, principal=settings.principal(who))) as client:
            return await client.call_tool(tool, args or {})

    return asyncio.run(go())


def test_access_rules_hold(built: Settings) -> None:
    result = asyncio.run(run_checks(built))
    assert result.failures == []
    assert result.refusals_expected > 100


def test_no_leaks(built: Settings) -> None:
    scan = asyncio.run(scan_for_leaks(built))
    assert scan.leaks == []
    assert scan.partly_withheld > 0


def test_leak_scan_fails_without_suppression(built: Settings) -> None:
    """The scan has to be able to fail: serve everything, then judge by the normal threshold."""
    from priorauth.evaluation import access  # noqa: PLC0415

    open_settings = built.model_copy(
        update={"serving": built.serving.model_copy(update={"min_cell_size": 1})}
    )
    real = access.create_server
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            access, "create_server", lambda _, principal: real(open_settings, principal=principal)
        )
        scan = asyncio.run(scan_for_leaks(built))
    assert any("small count shown" in leak for leak in scan.leaks)


def test_all_tools_are_read_only(built: Settings) -> None:
    async def go() -> Any:
        async with Client(create_server(built)) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(go())
    assert len(tools) == 6
    assert all(t.annotations.read_only_hint for t in tools)


def test_metric_comes_with_its_definition(built: Settings) -> None:
    args = {"metric": "standard_denied", "plan_id": "MA-1001", "year": 2026}
    answer = call(built, "quality-analyst", "get_metric", args).structured_content
    assert answer["value"] == pytest.approx(100 * answer["numerator"] / answer["denominator"], 1e-3)
    assert "Drugs are excluded" in answer["scope"]


def test_empty_denominator_is_explained(built: Settings) -> None:
    for year in (2025, 2026):
        for metric in ("expedited_approved_after_appeal", "standard_approved_after_appeal"):
            args = {"metric": metric, "plan_id": "CHIP-4001", "year": year}
            answer = call(built, "quality-analyst", "get_metric", args).structured_content
            if answer["denominator"] == 0:
                assert answer["value"] is None
                assert "not the same as 0%" in answer["note"]
                return
    pytest.fail("expected at least one empty denominator in a small plan")


def test_missing_year(built: Settings) -> None:
    args = {"metric": "standard_denied", "plan_id": "MA-1001", "year": 2019}
    result = call(built, "quality-analyst", "get_metric", args)
    assert result.is_error
    assert "No data" in result.content[0].text


def test_other_plans_request_looks_like_a_missing_one(built: Settings) -> None:
    other = next(
        r.request_id
        for r in read_ledger(built.paths.ledger)
        if r.plan_id == "MCD-2001" and not r.is_drug and not r.cancelled
    )
    texts = {
        call(built, "ma-reviewer", "get_request", {"request_id": i}).content[0].text
        for i in (other, "PA9999999")
    }
    assert len(texts) == 1


def test_open_requests_are_capped_and_sorted(built: Settings) -> None:
    args = {"plan_id": "MA-1001", "due_within_hours": 720, "limit": 3}
    answer = call(built, "ma-reviewer", "list_open_requests", args).structured_content
    due = [r["due_at"] for r in answer["requests"]]
    assert due == sorted(due)
    assert answer["returned"] == min(3, answer["matching"])


def test_every_outcome_is_audited(built: Settings) -> None:
    log = built.paths.audit_log
    before = len(log.read_text().splitlines()) if log.exists() else 0
    call(built, "ma-reviewer", "get_request", {"request_id": "PA9999999"})
    call(built, "quality-analyst", "list_plans")
    entries = [json.loads(line) for line in log.read_text().splitlines()[before:]]
    assert [(e["principal"], e["tool"], e["outcome"]) for e in entries] == [
        ("ma-reviewer", "get_request", "denied"),
        ("quality-analyst", "list_plans", "ok"),
    ]
    assert entries[0]["args"] == {"request_id": "PA9999999"}


def test_crash_is_audited_and_hides_its_message(
    built: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: object, who: object) -> None:
        raise RuntimeError("internal detail")

    monkeypatch.setattr(PriorAuthService, "list_plans", boom)
    result = call(built, "quality-analyst", "list_plans")
    assert result.is_error
    assert "internal detail" not in result.content[0].text
    last = json.loads(built.paths.audit_log.read_text().splitlines()[-1])
    assert last["outcome"] == "error"


def test_service_needs_a_published_database(built: Settings, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="priorauth run"):
        PriorAuthService(tmp_path / "none.duckdb", load_catalog(), built.serving)


# --- HTTP -------------------------------------------------------------------------------

RPC = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "list_plans", "arguments": {}},
}


def post(settings: Settings, token: str | None) -> httpx2.Response:
    async def go() -> httpx2.Response:
        server = create_server(settings, http=True)
        app = server.streamable_http_app(stateless_http=True, json_response=True)
        headers = {
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
        }
        if token:
            headers["authorization"] = f"Bearer {token}"
        async with (
            server.session_manager.run(),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=settings.serving.public_url
            ) as client,
        ):
            return await client.post("/mcp", json=RPC, headers=headers)

    return asyncio.run(go())


@pytest.mark.parametrize("token", [None, "wrong"])
def test_http_refuses_without_a_valid_token(built: Settings, token: str | None) -> None:
    assert post(built, token).status_code == 401


def test_http_caller_is_the_token_owner(built: Settings) -> None:
    # The stdio default is quality-analyst, so a fallback would show up as the wrong role here.
    response = post(built, built.principal("ma-reviewer").token.get_secret_value())
    assert response.status_code == 200
    answer = response.json()["result"]["structuredContent"]
    assert answer["role"] == "reviewer"
    assert [p["plan_id"] for p in answer["plans"]] == ["MA-1001"]


def test_http_needs_tokens(built: Settings) -> None:
    bare = built.model_copy(
        update={
            "principals": tuple(
                p.model_copy(update={"token": type(p.token)("")}) for p in built.principals
            )
        }
    )
    with pytest.raises(ConfigError, match="at least one principal"):
        create_server(bare, http=True)
