from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from priorauth.config import Settings, load_settings
from priorauth.pipeline import run_steps

ROOT = Path(__file__).parents[1]


@pytest.fixture(autouse=True)
def _from_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


@pytest.fixture(scope="session")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Settings]:
    """A small pipeline run, up to and including publish, shared by the tests that read it."""
    base = tmp_path_factory.mktemp("run")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(ROOT)
        patch.setenv("PA_DATA_DIR", str(base / "data"))
        patch.setenv("PA_ARTIFACTS_DIR", str(base / "artifacts"))
        patch.setenv("PA_N_REQUESTS", "4000")
        for principal in ("QUALITY_ANALYST", "MA_REVIEWER"):
            patch.setenv(f"PA_TOKEN_{principal}", f"test-token-{principal.lower():0<32}")
        settings = load_settings()
        run_steps(settings, ["generate", "ingest", "transform", "publish"])
        yield settings
