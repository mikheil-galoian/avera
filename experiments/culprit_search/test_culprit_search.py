from __future__ import annotations

import random

import pytest
from culprit_search import INSUFFICIENT, NOT_WORSE, WORSE, compare, find_culprit, permutation_p


def test_permutation_p_is_exact():
    assert permutation_p([1, 2, 3], [4, 5, 6]) == 1 / 20
    assert permutation_p([4, 5, 6], [1, 2, 3]) == 1
    assert permutation_p([1, 1, 1], [1, 1, 1]) == 1


def test_three_answers():
    base = [100, 100.2, 99.8, 100.1, 99.9]
    assert compare(base, [x + 5 for x in base], tolerance=0.02) == WORSE
    assert compare(base, [x + 0.1 for x in base], tolerance=0.02) == NOT_WORSE
    assert compare(base, [x + 2 for x in base], tolerance=0.02) in {WORSE, INSUFFICIENT}
    assert compare([90, 95, 100, 105, 110], [91, 96, 101, 106, 111], tolerance=0.02) == INSUFFICIENT


def test_a_real_but_small_increase_is_not_called_worse():
    base = [100, 100.02, 99.98, 100.01, 99.99]
    assert compare(base, [x + 0.5 for x in base], tolerance=0.02) == NOT_WORSE


def test_too_few_flashes_never_give_a_firm_answer():
    assert compare([100, 100], [150, 150], tolerance=0.02) == INSUFFICIENT


@pytest.mark.parametrize("culprit", [1, 2, 37, 63, 64, 99, 100])
def test_finds_every_position_with_little_noise(culprit):
    rng = random.Random(culprit)
    result = find_culprit(lambda v: (110 if v >= culprit else 100) + rng.gauss(0, 0.2), 100, tolerance=0.02)
    assert result.culprit == culprit


def test_no_regression_names_nobody():
    rng = random.Random(1)
    result = find_culprit(lambda v: 100 + rng.gauss(0, 0.5), 100, tolerance=0.02)
    assert result.culprit is None
    assert result.flashes == 10


def test_slow_creep_over_many_changes_names_nobody():
    rng = random.Random(1)
    result = find_culprit(lambda v: 100 + 0.1 * v + rng.gauss(0, 0.2), 100, tolerance=0.02)
    assert result.culprit is None


def test_measurements_are_counted():
    calls = []
    rng = random.Random(3)

    def measure(version):
        calls.append(version)
        return (110 if version >= 5 else 100) + rng.gauss(0, 0.2)

    assert find_culprit(measure, 8, tolerance=0.02).flashes == len(calls)
