"""Typed, validated configuration loaded from YAML with environment-variable interpolation.

Values in the YAML file may reference environment variables as ``${VAR}`` or
``${VAR:-default}``. Nothing environment-specific is hardcoded in the code base.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

DEFAULT_CONFIG_PATH = Path("config/pipeline.yaml")
CONFIG_ENV_VAR = "PA_CONFIG"
MIN_TOKEN_LENGTH = 32

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


class ConfigError(ValueError):
    """Raised when configuration cannot be loaded or is invalid."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class PathsConfig(_Strict):
    data_dir: Path
    artifacts_dir: Path
    dbt_dir: Path

    @property
    def fhir_dir(self) -> Path:
        return self.data_dir / "fhir"

    @property
    def ledger(self) -> Path:
        """The generator's own record of what happened. Only ``evaluate`` reads it."""
        return self.data_dir / "truth" / "ledger.jsonl"

    @property
    def warehouse(self) -> Path:
        return self.data_dir / "warehouse.duckdb"

    @property
    def serving(self) -> Path:
        """The only database the MCP server can open."""
        return self.data_dir / "serving.duckdb"

    @property
    def audit_log(self) -> Path:
        return self.data_dir / "audit" / "tool_calls.jsonl"


class GeneratorConfig(_Strict):
    seed: int = 42
    n_requests: int = Field(default=20000, ge=500)


class IngestConfig(_Strict):
    max_reject_rate: float = Field(default=0.05, ge=0.0, le=1.0)


class MetricsConfig(_Strict):
    partial_approval_counts_as: Literal["denied", "approved"] = "denied"


class ServingConfig(_Strict):
    min_cell_size: int = Field(default=11, ge=1)
    max_rows: int = Field(default=50, ge=1, le=500)
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    public_url: str
    stdio_principal: str


class Principal(_Strict):
    """A person or service allowed to use the MCP server."""

    name: str
    role: Literal["analyst", "reviewer"]
    plans: frozenset[str] = Field(min_length=1)
    token: SecretStr = SecretStr("")


class AgentConfig(_Strict):
    model: str
    max_tokens: int = Field(default=16000, gt=0)
    max_turns: int = Field(default=8, gt=0)


class GatesConfig(_Strict):
    min_metric_match: float = Field(ge=0.0, le=1.0)
    min_access_checks_passed: float = Field(ge=0.0, le=1.0)
    max_leaks: int = Field(ge=0)


class Settings(_Strict):
    project_name: str
    environment: str = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    paths: PathsConfig
    generator: GeneratorConfig
    ingest: IngestConfig
    metrics: MetricsConfig
    serving: ServingConfig
    principals: tuple[Principal, ...] = Field(min_length=1)
    agent: AgentConfig
    gates: GatesConfig

    def principal(self, name: str) -> Principal:
        for principal in self.principals:
            if principal.name == name:
                return principal
        raise ConfigError(f"Unknown principal '{name}'")

    @model_validator(mode="after")
    def _check_principals(self) -> Settings:
        names = [p.name for p in self.principals]
        if len(set(names)) != len(names):
            raise ValueError("Principal names must be unique")
        if self.serving.stdio_principal not in names:
            raise ValueError("serving.stdio_principal is not one of the principals")
        tokens = [t for p in self.principals if (t := p.token.get_secret_value())]
        if len(set(tokens)) != len(tokens):
            raise ValueError("Two principals share a token")
        if self.environment != "local" and any(len(t) < MIN_TOKEN_LENGTH for t in tokens):
            raise ValueError(
                f"Tokens need at least {MIN_TOKEN_LENGTH} characters outside the local environment"
            )
        return self


def _interpolate(value: Any) -> Any:
    """Recursively substitute ``${VAR}`` / ``${VAR:-default}`` in strings."""
    if isinstance(value, str):

        def _replace(match: re.Match[str]) -> str:
            name, default = match.group(1), match.group(2)
            env_value = os.environ.get(name)
            if env_value:
                return env_value
            if default is not None:
                return default
            raise ConfigError(f"Environment variable '{name}' is not set and has no default")

        return _ENV_PATTERN.sub(_replace, value)
    if isinstance(value, dict):
        return {key: _interpolate(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_interpolate(item) for item in value]
    return value


def load_settings(path: str | Path | None = None) -> Settings:
    """Load settings from ``path``, ``$PA_CONFIG`` or ``config/pipeline.yaml``."""
    config_path = Path(path or os.environ.get(CONFIG_ENV_VAR) or DEFAULT_CONFIG_PATH)
    if not config_path.is_file():
        raise ConfigError(f"Config file not found: {config_path}")
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"Config file {config_path} must contain a mapping at the top level")
    try:
        return Settings.model_validate(_interpolate(raw))
    except ValidationError as exc:
        raise ConfigError(f"Invalid configuration in {config_path}: {exc}") from exc
