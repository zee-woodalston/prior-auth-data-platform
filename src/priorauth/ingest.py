"""Load FHIR NDJSON into the raw layer, checking every line against its contract.

Lines that fail go to ``raw.quarantine`` with a reason and a position in the file. The
content is left out on purpose, because a broken row can still hold PHI.
"""

from __future__ import annotations

import json
import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import duckdb
from pydantic import ValidationError

from priorauth.config import Settings
from priorauth.contracts import CONTRACTS

logger = logging.getLogger(__name__)

_COLUMNS = """{resource_type: 'VARCHAR', resource_id: 'VARCHAR', version: 'INTEGER',
last_updated: 'TIMESTAMPTZ', payload: 'JSON', source_file: 'VARCHAR', line_number: 'INTEGER'}"""


class IngestError(RuntimeError):
    """A source file is missing or too much of it was rejected."""


def _reason(exc: ValidationError) -> str:
    first = exc.errors(include_input=False, include_url=False)[0]
    where = ".".join(str(part) for part in first["loc"]) or "resource"
    return f"{where}: {first['msg']}"


def ingest(settings: Settings) -> dict[str, tuple[int, int]]:
    """Replace the raw layer. Returns {resource type: (loaded, rejected)}."""
    paths = settings.paths
    paths.warehouse.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC)
    counts: dict[str, tuple[int, int]] = {}
    rejects: list[tuple[str, int, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        accepted_path = Path(tmp) / "accepted.ndjson"
        with accepted_path.open("w", encoding="utf-8") as accepted:
            for resource_type, contract in CONTRACTS.items():
                source = paths.fhir_dir / f"{resource_type}.ndjson"
                if not source.is_file():
                    raise IngestError(f"Missing source file {source}; run `priorauth generate`")
                loaded = rejected = 0
                with source.open(encoding="utf-8") as handle:
                    for number, line in enumerate(handle, start=1):
                        if not line.strip():
                            continue
                        try:
                            resource = contract.model_validate_json(line)
                        except ValidationError as exc:
                            rejects.append((source.name, number, _reason(exc)))
                            rejected += 1
                            continue
                        record = {
                            "resource_type": resource_type,
                            "resource_id": resource.id,
                            "version": int(resource.meta.versionId),
                            "last_updated": resource.meta.lastUpdated.isoformat(),
                            "payload": json.loads(line),
                            "source_file": source.name,
                            "line_number": number,
                        }
                        accepted.write(json.dumps(record) + "\n")
                        loaded += 1
                rate = rejected / max(loaded + rejected, 1)
                if rate > settings.ingest.max_reject_rate:
                    raise IngestError(f"{source.name}: {rate:.1%} of rows rejected")
                counts[resource_type] = (loaded, rejected)
        with duckdb.connect(str(paths.warehouse)) as con:
            con.execute("create schema if not exists raw")
            con.execute(
                "create or replace table raw.fhir_resources as "
                "select *, ?::timestamptz as loaded_at "
                f"from read_json(?, format='newline_delimited', columns={_COLUMNS})",
                [started, str(accepted_path)],
            )
            con.execute(
                "create or replace table raw.quarantine "
                "(source_file varchar, line_number integer, reason varchar)"
            )
            if rejects:
                con.executemany("insert into raw.quarantine values (?, ?, ?)", rejects)
            con.execute(
                "create table if not exists raw.load_log "
                "(loaded_at timestamptz, resource_type varchar, loaded integer, rejected integer)"
            )
            con.executemany(
                "insert into raw.load_log values (?, ?, ?, ?)",
                [(started, name, ok, bad) for name, (ok, bad) in counts.items()],
            )
    logger.info("Loaded (accepted, rejected): %s", counts)
    return counts
