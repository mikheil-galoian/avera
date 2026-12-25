# Which change made the device worse?

**Experiment on a simulated device. Nothing here was measured on hardware, and nothing
here is part of the `avera` package.**

An ordinary test does not notice that new firmware draws more current. A measurement
does, but it is noisy, and blaming the wrong change is worse than blaming none. This
experiment asks whether AVERA's rule, "insufficient evidence instead of a guess",
carries over to measurements.

## Method

- **Evidence is counted per flash, not per reading.** Readings after one upload share
  the same offset, so 20 readings from one flash are not 20 independent measurements.
- **Three answers:** `worse`, `not_worse`, `insufficient_evidence` (exact permutation
  test, 1%, with a tolerance below which an increase is accepted).
- **Search:** bisection that repeats a doubtful version, and names a change only after
  fresh measurements confirm it against its parent.

## Assumptions

Offset between flashes 0.5, 1 or 2% (SD), 2% between readings, 100 changes, each
unrelated change moves the current by about 0.05%, normal noise, no drift over time.
4000 trials per case. The real spread of a device is unknown until it is measured.

## Results (tolerance 2%, 1% between flashes unless stated)

Nothing changed, but the answer was "worse":

| Offset between flashes | 20 readings, one flash | 5 flashes of 4 readings |
|---|---|---|
| 0.5% | 1.8% | 0.2% |
| 1% | 10.3% | 0.5% |
| 2% | 24.4% | 0.7% |

One guilty change among 100:

| It adds | Plain bisection: right / wrong | This search: right / wrong / no answer | Median flashes |
|---|---|---|---|
| 3% | 40% / 60% | 13% / 0% / 87% | 22 |
| 5% | 81% / 19% | 85% / 0% / 15% | 42 |
| 10% | 99.8% / 0.2% | 100% / 0% / 0% | 34 |

It named a wrong change in 0 of 60000 searches over all cases, including no regression
and a slow creep over all changes, where plain bisection always blames somebody.

## Weak points

- **It often refuses to clear a healthy change.** With 5 flashes and a 2% tolerance it
  said `not_worse` in only 28% of unchanged versions, and `insufficient_evidence` in
  71%. A 5% tolerance raises `not_worse` to 96%; 8 flashes at 2% to 59%.
- **Two guilty changes (5% each): 95% no answer.** The search assumes one step.
- Changes that are harmful only together, builds that fail, and drift during a long
  search are not modelled.

## Run

```bash
cd experiments/culprit_search
python -m pytest -q test_culprit_search.py
python simulate.py   # rewrites results/*.csv, same seeds, same numbers
```
