"""Simulated device for `culprit_search`. Every number here is an assumption, not a measurement.

A version draws 100 units of current. One flash adds an offset shared by all its
readings; each reading adds its own noise. Unrelated changes move the current a little.
"""

from __future__ import annotations

import csv
import random
from itertools import product
from math import sqrt
from pathlib import Path
from statistics import fmean, stdev

from culprit_search import compare, find_culprit

CHANGES = 100
READING_SD = 2.0  # % between readings of one flash
HARMLESS_SD = 0.05  # % moved by each unrelated change
TOLERANCE = 0.02  # an increase below 2% is accepted
READINGS_PER_FLASH = 4


class Device:
    def __init__(self, rng: random.Random, effects: dict[int, float], flash_sd: float, creep: float = 0.0):
        self.rng, self.flash_sd = rng, flash_sd
        level, self.level = 100.0, [100.0]
        for change in range(1, CHANGES + 1):
            level += rng.gauss(creep, HARMLESS_SD) + effects.get(change, 0.0)
            self.level.append(level)

    def readings(self, version: int, count: int) -> list[float]:
        offset = self.rng.gauss(0, self.flash_sd)
        return [self.level[version] + offset + self.rng.gauss(0, READING_SD) for _ in range(count)]

    def flash(self, version: int) -> float:
        return fmean(self.readings(version, READINGS_PER_FLASH))


def simple_worse(before: list[float], after: list[float]) -> bool:
    """The usual shortcut: 20 readings from one flash, treated as 20 independent ones."""

    difference = fmean(after) - fmean(before)
    error = sqrt((stdev(before) ** 2 + stdev(after) ** 2) / len(before))
    return difference >= TOLERANCE * fmean(before) and difference / error > 2.43  # t, 38 df, 1%


def verdicts(effect: float, flash_sd: float, trials: int, seed: int) -> dict[str, float]:
    rng = random.Random(seed)
    out = {"simple_worse": 0, "careful_worse": 0, "careful_not_worse": 0, "careful_insufficient": 0}
    for _ in range(trials):
        device = Device(rng, {CHANGES: effect}, flash_sd)
        old, new = CHANGES - 1, CHANGES
        out["simple_worse"] += simple_worse(device.readings(old, 20), device.readings(new, 20))
        answer = compare([device.flash(old) for _ in range(5)], [device.flash(new) for _ in range(5)], tolerance=TOLERANCE)
        key = {"worse": "careful_worse", "not_worse": "careful_not_worse"}.get(answer, "careful_insufficient")
        out[key] += 1
    return {key: value / trials for key, value in out.items()}


def plain_bisect(device: Device) -> int:
    """`git bisect` with one flash of 20 readings per version and no confirmation."""

    middle = (fmean(device.readings(0, 20)) + fmean(device.readings(CHANGES, 20))) / 2
    lo, hi = 0, CHANGES
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if fmean(device.readings(mid, 20)) > middle else (mid, hi)
    return hi


def searches(kind: str, effect: float, flash_sd: float, trials: int, seed: int) -> dict[str, float]:
    rng = random.Random(seed)
    out = dict.fromkeys(("plain_right", "plain_wrong", "careful_right", "careful_wrong", "careful_none"), 0)
    flashes = []
    for _ in range(trials):
        guilty = {"one": 1, "two": 2, "none": 0, "creep": 0}[kind]
        effects = dict.fromkeys(rng.sample(range(1, CHANGES + 1), guilty), effect)
        device = Device(rng, effects, flash_sd, creep=effect / CHANGES if kind == "creep" else 0.0)
        out["plain_right" if plain_bisect(device) in effects else "plain_wrong"] += 1
        result = find_culprit(device.flash, CHANGES, tolerance=TOLERANCE)
        key = "careful_none" if result.culprit is None else "careful_right" if result.culprit in effects else "careful_wrong"
        out[key] += 1
        flashes.append(result.flashes)
    flashes.sort()
    return {**{key: value / trials for key, value in out.items()}, "flashes_median": flashes[trials // 2], "flashes_p95": flashes[int(trials * 0.95)]}


def no_change(flashes: int, tolerance: float, flash_sd: float, trials: int, seed: int) -> dict[str, float]:
    rng = random.Random(seed)
    counts = dict.fromkeys(("worse", "not_worse", "insufficient_evidence"), 0)
    for _ in range(trials):
        device = Device(rng, {}, flash_sd)
        old, new = ([device.flash(v) for _ in range(flashes)] for v in (CHANGES - 1, CHANGES))
        counts[compare(old, new, tolerance=tolerance)] += 1
    return {key: value / trials for key, value in counts.items()}


def main(out: Path) -> None:
    trials, spreads = 4000, (0.5, 1.0, 2.0)
    rows = [
        {"effect_pct": e, "flash_sd_pct": f, **verdicts(e, f, trials, 1000 + i)}
        for i, (f, e) in enumerate(product(spreads, (0, 1, 2, 3, 5, 10)))
    ]
    write(out / "verdicts.csv", rows)
    cases = [("one", e, f) for f in spreads for e in (3, 5, 10, 20)]
    cases += [("two", 5, 1.0), ("none", 0, 1.0), ("creep", 10, 1.0)]
    rows = [
        {"kind": k, "effect_pct": e, "flash_sd_pct": f, **searches(k, e, f, trials, 2000 + i)}
        for i, (k, e, f) in enumerate(cases)
    ]
    write(out / "searches.csv", rows)
    rows = []
    for (flashes, count), tolerance, spread in product(((5, 2000), (8, 400)), (0.02, 0.05), spreads):
        seed = int(9000 + flashes * 100 + tolerance * 1000 + spread * 10)
        row = {"flashes_each": flashes, "tolerance_pct": tolerance * 100, "flash_sd_pct": spread, "trials": count}
        rows.append({**row, **no_change(flashes, tolerance, spread, count, seed)})
    write(out / "no_change.csv", rows)


def write(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main(Path(__file__).parent / "results")
