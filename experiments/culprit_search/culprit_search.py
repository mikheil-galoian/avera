"""Find the change that made a device worse, from noisy measurements.

Experiment, not part of the `avera` package. Standard library only, deterministic.

The unit of evidence is one *flash*: the mean of the readings taken after one
firmware upload. Readings within a flash share the same offset (temperature,
contact, start-up state), so they are not independent and are never counted as such.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from math import sqrt
from statistics import fmean, stdev

WORSE, NOT_WORSE, INSUFFICIENT = "worse", "not_worse", "insufficient_evidence"
EPS = 1e-12


def permutation_p(low: Sequence[float], high: Sequence[float]) -> float:
    """Exact one-sided p-value for "`high` tends to be larger than `low`"."""

    pooled, k = [*low, *high], len(high)
    total, observed = sum(pooled), sum(high)
    sums = [sum(group) for group in combinations(pooled, k)]
    return sum(s >= observed - EPS * max(1.0, abs(total)) for s in sums) / len(sums)


def compare(
    before: Sequence[float], after: Sequence[float], *, tolerance: float, alpha: float = 0.01
) -> str:
    """Is `after` worse (larger) than `before`? `tolerance` is a share, 0.02 = 2%.

    worse:       larger beyond chance, and by at least the tolerance
    not_worse:   an increase of the full tolerance is ruled out
    otherwise:   insufficient_evidence, never a silent pass
    """

    limit = tolerance * fmean(before)
    if fmean(after) - fmean(before) >= limit and permutation_p(before, after) <= alpha:
        return WORSE
    if permutation_p(after, [x + limit for x in before]) <= alpha:
        return NOT_WORSE
    return INSUFFICIENT


@dataclass(frozen=True)
class SearchResult:
    culprit: int | None
    reason: str
    flashes: int
    path: list[tuple[int, bool, int]] = field(default_factory=list)


def find_culprit(
    measure: Callable[[int], float],
    last: int,
    *,
    tolerance: float,
    alpha: float = 0.01,
    flashes: int = 5,
    max_flashes: int = 12,
    z: float = 2.6,
) -> SearchResult:
    """Search versions 0 (good) .. `last` (bad); version i contains changes 1..i.

    Names a change only if fresh measurements confirm that it is worse than its
    parent. Otherwise the answer is None with a reason.
    """

    used = 0

    def take(version: int, count: int) -> list[float]:
        nonlocal used
        used += count
        return [measure(version) for _ in range(count)]

    good, bad = take(0, flashes), take(last, flashes)
    if compare(good, bad, tolerance=tolerance, alpha=alpha) != WORSE:
        return SearchResult(None, "the last version is not proven worse", used)

    middle = (fmean(good) + fmean(bad)) / 2
    spread = sqrt((stdev(good) ** 2 + stdev(bad) ** 2) / 2)
    lo, hi, path = 0, last, []
    while hi - lo > 1:
        mid, values = (lo + hi) // 2, []
        while True:
            values += take(mid, 2)
            distance = fmean(values) - middle
            if abs(distance) >= z * spread / sqrt(len(values)):
                break
            if len(values) >= max_flashes:
                return SearchResult(None, f"version {mid} is neither good nor bad", used, path)
        path.append((mid, distance > 0, len(values)))
        lo, hi = (lo, mid) if distance > 0 else (mid, hi)

    parent, suspect = take(lo, flashes), take(hi, flashes)
    if compare(parent, suspect, tolerance=tolerance, alpha=alpha) != WORSE:
        return SearchResult(None, f"change {hi} was not confirmed", used, path)
    return SearchResult(hi, "confirmed against its parent", used, path)
