from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from priorauth.config import Settings, load_settings
from priorauth.contracts import EXT, Claim
from priorauth.generate import build_requests, generate_to_disk, read_ledger
from priorauth.ingest import IngestError, ingest


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("PA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PA_N_REQUESTS", "600")
    return load_settings()


def _claim(**changes: Any) -> str:
    concept = {"coding": [{"code": "x"}]}
    return json.dumps(
        {
            "resourceType": "Claim",
            "id": "A1",
            "meta": {"versionId": "1", "lastUpdated": "2026-01-01T00:00:00Z"},
            "status": "active",
            "use": "preauthorization",
            "patient": {"reference": "Patient/M1"},
            "created": "2026-01-01T00:00:00Z",
            "insurer": {"reference": "Organization/P1"},
            "priority": concept,
            "item": [{"category": concept, "productOrService": concept}],
            "extension": [{"url": f"{EXT}/received-at", "valueDateTime": "2026-01-01T01:00:00Z"}],
            "somethingNew": True,
        }
        | changes
    )


def test_contract_ignores_unknown_fields() -> None:
    assert Claim.model_validate_json(_claim()).id == "A1"


@pytest.mark.parametrize(
    "changes",
    [
        {"extension": []},
        {"created": "2026-01-01T00:00:00"},  # no time zone, so not an instant
        {"created": "2026-02-01T00:00:00Z"},  # received before it was sent
        {"patient": {}},
        {"item": []},
        {"use": "other"},
    ],
)
def test_contract_rejects(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="validation error"):
        Claim.model_validate_json(_claim(**changes))


def test_generator_is_reproducible(settings: Settings) -> None:
    assert build_requests(settings.generator) == build_requests(settings.generator)


def test_ledger_round_trip(settings: Settings) -> None:
    generate_to_disk(settings.generator, settings.paths)
    assert read_ledger(settings.paths.ledger) == build_requests(settings.generator)


def test_bad_rows_are_quarantined_without_content(settings: Settings) -> None:
    generate_to_disk(settings.generator, settings.paths)
    counts = ingest(settings)
    assert counts["Claim"][1] >= 3
    with duckdb.connect(str(settings.paths.warehouse), read_only=True) as con:
        rows = con.execute("select source_file, line_number, reason from raw.quarantine").fetchall()
        assert con.execute("select count(*) from raw.load_log").fetchone() == (4,)
    assert len(rows) == sum(bad for _, bad in counts.values())
    assert not any("yesterday" in reason for _, _, reason in rows)


def test_rerun_replaces_the_raw_layer(settings: Settings) -> None:
    generate_to_disk(settings.generator, settings.paths)
    assert ingest(settings) == ingest(settings)


def test_load_fails_when_too_much_is_rejected(settings: Settings) -> None:
    generate_to_disk(settings.generator, settings.paths)
    path = settings.paths.fhir_dir / "Task.ndjson"
    path.write_text("{}\n\n" * 20)
    with pytest.raises(IngestError, match=r"100\.0% of rows rejected"):
        ingest(settings)
    path.unlink()
    with pytest.raises(IngestError, match="Missing source file"):
        ingest(settings)
