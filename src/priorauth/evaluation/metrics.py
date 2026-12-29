"""Compare the dbt metrics with the ledger, and price the common shortcuts."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb

from priorauth.config import Settings
from priorauth.evaluation.expected import expected_metrics
from priorauth.generate import read_ledger

TOLERANCE = 0.001
EXAMPLE_PLAN, EXAMPLE_YEAR = "MA-1001", 2026


@dataclass(frozen=True)
class Reconciliation:
    compared: int
    mismatches: list[str]

    @property
    def match_rate(self) -> float:
        return 1 - len(self.mismatches) / self.compared if self.compared else 0.0


@dataclass(frozen=True)
class Variant:
    name: str
    requests: int
    denied_percent: float
    median_hours: float
    late_percent: float


def reconcile(settings: Settings) -> Reconciliation:
    partial_as = settings.metrics.partial_approval_counts_as
    expected = expected_metrics(read_ledger(settings.paths.ledger), partial_as)
    with duckdb.connect(str(settings.paths.warehouse), read_only=True) as con:
        rows = con.execute(
            "select plan_id, report_year, metric, value from marts.mart_cms_metrics"
        ).fetchall()
    actual = {(plan, year, metric): value for plan, year, metric, value in rows}
    bad = []
    keys = sorted(expected.keys() | actual.keys())
    for key in keys:
        want, got = expected.get(key), actual.get(key)
        same = want is got is None or (
            want is not None and got is not None and abs(want - got) <= TOLERANCE
        )
        if key not in expected or key not in actual or not same:
            bad.append(f"{key}: expected {want}, got {got}")
    return Reconciliation(len(keys), bad)


_LOCAL = "cast(substr(payload ->> '{path}', 1, 19) as timestamp)"
_BASE = {
    "claims": "staging.stg_claims",
    "start": "c.received_at",
    "finish": "d.responded_at",
    "keep": "not c.is_drug",
    "decision": "r.review_action <> 'pended'",
    "overturned": "coalesce(a.appeal_result = 'overturned', false)",
}
# Each entry changes one thing about the correct query.
_SHORTCUTS: dict[str, dict[str, str]] = {
    "Correct": {},
    "Leave drug requests in": {"keep": "true"},
    "Count every resubmission": {
        "claims": "(select s.* from staging.stg_claims s join raw.fhir_resources f "
        "on f.resource_id = s.request_id and f.resource_type = 'Claim')"
    },
    "Start the clock when the provider sent it": {"start": "c.submitted_at"},
    "Drop the time zone from timestamps": {
        "start": "(select cast(substr(e ->> '$.valueDateTime', 1, 19) as timestamp) from "
        "(select unnest(cast(f.payload -> '$.extension' as json[])) as e "
        "from raw.fhir_resources f where f.resource_type = 'Claim' "
        "and f.resource_id = c.request_id and f.version = c.versions_received) "
        "where e ->> '$.url' like '%received-at')",
        "finish": "d.responded_local",
    },
    "Treat a pended response as the decision": {"decision": "true"},
    "Ignore appeals": {"overturned": "false"},
}


def _variant_sql(changes: dict[str, str]) -> str:
    p = _BASE | changes
    local = _LOCAL.format(path="$.created")
    return f"""
    with responses as (
        select r.*, f.responded_local from staging.stg_claim_responses r
        join (select resource_id, {local} as responded_local from raw.fhir_resources
              where resource_type = 'ClaimResponse') f on f.resource_id = r.response_id
    ),
    d as (
        select * from responses r where {p["decision"]}
        qualify row_number() over (partition by request_id order by responded_at) = 1
    ),
    last as (
        select request_id, review_action from responses where review_action <> 'pended'
        qualify row_number() over (partition by request_id order by responded_at) = 1
    ),
    timed as (
        select
            {p["overturned"]} or last.review_action = 'approved'
                or (last.review_action = 'partial' and ? = 'approved') as approved,
            (epoch({p["finish"]}) - epoch({p["start"]})) / 3600.0 as hours,
            case when c.priority = 'expedited' then 72
                 when c.received_at < timestamp '2026-01-01' then 336 else 168 end
                + case when c.is_extended then 336 else 0 end as allowed
        from {p["claims"]} c
        join d on d.request_id = c.request_id
        join last on last.request_id = c.request_id
        left join intermediate.int_appeal_results a on a.request_id = c.request_id
        where c.status = 'active' and {p["keep"]} and c.priority = 'standard'
            and c.plan_id = ? and year(d.responded_at) = ?
    )
    select count(*), 100.0 * avg((not approved)::int), median(hours),
           100.0 * avg((hours > allowed)::int) from timed
    """


def price_shortcuts(settings: Settings) -> list[Variant]:
    """The same metrics for one plan, with one common mistake at a time."""
    params = [settings.metrics.partial_approval_counts_as, EXAMPLE_PLAN, EXAMPLE_YEAR]
    with duckdb.connect(str(settings.paths.warehouse), read_only=True) as con:
        out = []
        for name, changes in _SHORTCUTS.items():
            row = con.execute(_variant_sql(changes), params).fetchone()
            assert row is not None
            out.append(Variant(name, *row))
        other = "approved" if params[0] == "denied" else "denied"
        row = con.execute(_variant_sql({}), [other, *params[1:]]).fetchone()
        assert row is not None
        out.append(Variant(f"Judgment call: count partial approvals as {other}", *row))
    return out
