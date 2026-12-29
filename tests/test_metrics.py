from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import duckdb
import pytest

from priorauth.config import Settings
from priorauth.evaluation import metrics
from priorauth.evaluation.expected import due_at, expected_metrics
from priorauth.generate import Appeal, Request
from priorauth.transform import SERVED_TABLES, TransformError, run_dbt

START = datetime(2026, 3, 1, tzinfo=UTC)
BASE = Request(
    request_id="PA1",
    plan_id="MA-1001",
    member_id="M1",
    service_code="IMG-MRI",
    is_drug=False,
    priority="standard",
    channel="fax",
    submitted_at=START - timedelta(hours=20),
    received_at=START,
    extended=False,
    cancelled=False,
    decided_at=START + timedelta(hours=10),
    outcome="denied",
    denial_reason="not-covered",
)


def test_hand_worked_example() -> None:
    won = Appeal(2, START, START + timedelta(days=9), "overturned")
    lost = Appeal(1, START, START + timedelta(days=3), "upheld")
    rows = [
        replace(BASE, outcome="approved"),
        replace(BASE, appeals=(lost, won)),
        replace(BASE, appeals=(lost,)),
        replace(BASE, decided_at=START + timedelta(hours=170)),
        replace(BASE, is_drug=True),
        replace(BASE, cancelled=True),
        replace(BASE, decided_at=None, outcome=None),
    ]
    got = expected_metrics(rows, "denied")
    key = ("MA-1001", 2026)
    assert got[*key, "standard_approved"] == 50.0
    assert got[*key, "standard_denied"] == 50.0
    assert got[*key, "standard_approved_after_appeal"] == 50.0
    assert got[*key, "standard_decided_on_time"] == 75.0
    assert got[*key, "standard_median_hours"] == 10.0
    assert got[*key, "expedited_denied"] is None


@pytest.mark.parametrize(
    ("changes", "days"),
    [
        ({}, 7),
        ({"received_at": datetime(2025, 12, 31, tzinfo=UTC)}, 14),
        ({"priority": "expedited"}, 3),
        ({"plan_id": "QHP-3001"}, 15),
        ({"extended": True}, 21),
    ],
)
def test_deadlines(changes: dict[str, object], days: int) -> None:
    request = replace(BASE, **changes)  # type: ignore[arg-type]
    assert due_at(request) - request.received_at == timedelta(days=days)


def test_dbt_matches_the_ledger(built: Settings) -> None:
    result = metrics.reconcile(built)
    assert result.mismatches == []
    assert result.compared >= 100


def test_reconcile_notices_a_wrong_number(built: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    def off_by_a_little(*args: object) -> dict[tuple[str, int, str], float | None]:
        good = expected_metrics(*args)  # type: ignore[arg-type]
        good["MA-1001", 2026, "standard_denied"] = 1.0
        return good

    monkeypatch.setattr(metrics, "expected_metrics", off_by_a_little)
    assert len(metrics.reconcile(built).mismatches) == 1


def test_shortcut_baseline_equals_the_mart(built: Settings) -> None:
    variants = {v.name: v for v in metrics.price_shortcuts(built)}
    correct = variants.pop("Correct")
    with duckdb.connect(str(built.paths.warehouse), read_only=True) as con:
        mart = dict(
            con.execute(
                "select metric, value from marts.mart_cms_metrics "
                "where plan_id = 'MA-1001' and report_year = 2026"
            ).fetchall()
        )
    assert correct.denied_percent == pytest.approx(mart["standard_denied"], abs=1e-3)
    assert correct.median_hours == pytest.approx(mart["standard_median_hours"], abs=1e-3)
    assert 100 - correct.late_percent == pytest.approx(mart["standard_decided_on_time"], abs=1e-3)
    # Every shortcut has to change something, or the comparison shows nothing.
    assert all(replace(v, name="Correct") != correct for v in variants.values())


def test_served_database_has_no_member_data(built: Settings) -> None:
    with duckdb.connect(
        str(built.paths.serving), read_only=True, config={"enable_external_access": "false"}
    ) as con:
        found = con.execute("select table_name, column_name from information_schema.columns")
        columns = found.fetchall()
    assert {table for table, _ in columns} == {*SERVED_TABLES, "plans", "services"}
    assert not [c for _, c in columns if "member" in c or "patient" in c or c == "note"]


def test_dbt_failure_is_reported(built: Settings, tmp_path_factory: pytest.TempPathFactory) -> None:
    empty = tmp_path_factory.mktemp("empty")
    paths = built.paths.model_copy(update={"dbt_dir": empty, "artifacts_dir": empty})
    with pytest.raises(TransformError, match="dbt_project"):
        run_dbt(built.model_copy(update={"paths": paths}))
