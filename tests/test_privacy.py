from __future__ import annotations

import random
from collections import Counter

from priorauth.evaluation.access import check_breakdown
from priorauth.serving.privacy import Cell, suppress


def test_nothing_hidden_when_all_large() -> None:
    cells = [Cell("a", 100, 40), Cell("b", 60, 0)]
    assert suppress(cells, 11) == (cells, [])


def test_second_group_hidden_to_block_subtraction() -> None:
    cells = [Cell("a", 100, 40), Cell("b", 60, 20), Cell("c", 30, 3)]
    shown, hidden = suppress(cells, 11)
    assert [c.segment for c in shown] == ["a"]
    assert hidden == ["b", "c"]


def test_large_remainder_counts_too() -> None:
    # 28 of 30 denied means 2 approved, which is just as small.
    _, hidden = suppress([Cell("a", 100, 40), Cell("b", 60, 20), Cell("c", 30, 28)], 11)
    assert "c" in hidden


def _problems_for_random_table(seed: int) -> list[str]:
    rng = random.Random(seed)
    cells = []
    for name in "abcdef"[: rng.randint(2, 6)]:
        decided = rng.randint(1, 120)
        cells.append(Cell(name, decided, rng.randint(0, decided)))
    shown, hidden = suppress(cells, 11)
    truth: Counter[str] = Counter()
    for c in cells:
        truth[f"{c.segment}|decided"], truth[f"{c.segment}|flagged"] = c.decided, c.flagged
    answer = {
        "plan_id": "p",
        "report_year": 2026,
        "priority": "standard",
        "by": "channel",
        "measure": "denied",
        "rows": [{"segment": c.segment, "decided": c.decided, "denied": c.flagged} for c in shown],
        "withheld_segments": hidden if shown else [],
    }
    return check_breakdown(answer, truth, 11)


def test_nothing_small_can_be_derived() -> None:
    assert [p for seed in range(500) for p in _problems_for_random_table(seed)] == []


def test_checker_catches_naive_suppression() -> None:
    truth = Counter({"a|decided": 100, "a|flagged": 40, "b|decided": 30, "b|flagged": 3})
    answer = {
        "plan_id": "p",
        "report_year": 2026,
        "priority": "standard",
        "by": "channel",
        "measure": "denied",
        "rows": [{"segment": "a", "decided": 100, "denied": 40}],
        "withheld_segments": ["b"],
    }
    assert "can be worked out" in check_breakdown(answer, truth, 11)[0]
    answer["rows"] = [{"segment": "b", "decided": 30, "denied": 3}]
    assert any("small count shown" in p for p in check_breakdown(answer, truth, 11))
