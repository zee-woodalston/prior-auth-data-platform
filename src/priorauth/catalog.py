"""The metric catalog: one agreed definition per metric, stored in config/metrics.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    label: str
    definition: str
    scope: str
    source: str


def load_catalog(path: Path = Path("config/metrics.yaml")) -> dict[str, Metric]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {
        name: Metric(name=name, **(raw["defaults"] | fields))
        for name, fields in raw["metrics"].items()
    }
