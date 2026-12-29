from __future__ import annotations

from pathlib import Path

import pytest

from priorauth.catalog import load_catalog
from priorauth.config import ConfigError, load_settings


def test_defaults_load() -> None:
    settings = load_settings()
    assert settings.metrics.partial_approval_counts_as == "denied"
    assert settings.principal("ma-reviewer").plans == {"MA-1001"}


def test_env_override_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PA_N_REQUESTS", "900")
    assert load_settings().generator.n_requests == 900
    monkeypatch.setenv("PA_N_REQUESTS", "-1")
    with pytest.raises(ConfigError, match="n_requests"):
        load_settings()


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"PA_PRINCIPAL": "nobody"}, "stdio_principal"),
        ({"PA_ENV": "prod", "PA_TOKEN_MA_REVIEWER": "short-secret"}, "32 characters"),
        (
            {"PA_TOKEN_MA_REVIEWER": "same-secret", "PA_TOKEN_QUALITY_ANALYST": "same-secret"},
            "share a token",
        ),
    ],
)
def test_unsafe_settings_rejected(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], message: str
) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ConfigError, match=message) as caught:
        load_settings()
    assert "secret" not in str(caught.value).replace("PA_TOKEN", "")


def test_missing_and_malformed_files(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "none.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("- a\n")
    with pytest.raises(ConfigError, match="mapping"):
        load_settings(bad)
    bad.write_text("project_name: ${PA_SURELY_UNSET}\n")
    with pytest.raises(ConfigError, match="PA_SURELY_UNSET"):
        load_settings(bad)


def test_unknown_principal() -> None:
    with pytest.raises(ConfigError, match="Unknown principal"):
        load_settings().principal("nobody")


def test_tokens_are_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PA_TOKEN_MA_REVIEWER", "do-not-print-me")
    assert "do-not-print-me" not in load_settings().model_dump_json()


def test_catalog_is_complete() -> None:
    catalog = load_catalog()
    assert len(catalog) == 13
    assert sum(m.source == "required" for m in catalog.values()) == 10
