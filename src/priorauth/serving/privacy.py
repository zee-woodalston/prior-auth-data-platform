"""Small-cell suppression for breakdown tables.

Counts from 1 to 10 can point to a person, so they are withheld. Hiding only those rows is
not enough: the plan total is public, and total minus the visible rows gives the hidden one
back. Further rows are hidden until what can be derived is no longer a small count.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Cell:
    segment: str
    decided: int
    flagged: int  # denied or late, whichever is being measured

    @property
    def counts(self) -> tuple[int, int, int]:
        """Every count a reader can see or work out from this row."""
        return (self.decided, self.flagged, self.decided - self.flagged)


def is_small(count: int, threshold: int) -> bool:
    return 0 < count < threshold


def _exposed(hidden: Sequence[Cell], threshold: int) -> bool:
    """True if subtracting the visible rows from the total gives away a small count."""
    if not hidden:
        return False
    totals = [sum(column) for column in zip(*(cell.counts for cell in hidden), strict=True)]
    return len(hidden) == 1 or any(is_small(total, threshold) for total in totals)


def suppress(cells: Sequence[Cell], threshold: int) -> tuple[list[Cell], list[str]]:
    """Split cells into those that may be shown and the names of those withheld."""
    hidden = [c for c in cells if any(is_small(n, threshold) for n in c.counts)]
    shown = sorted((c for c in cells if c not in hidden), key=lambda c: (c.decided, c.segment))
    while shown and _exposed(hidden, threshold):
        hidden.append(shown.pop(0))
    order = [c.segment for c in cells]
    shown.sort(key=lambda c: order.index(c.segment))
    return shown, sorted(c.segment for c in hidden)
