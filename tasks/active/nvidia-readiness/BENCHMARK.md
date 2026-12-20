# Measurement protocol
## Paired run, 2026-12-20 UTC
Apple M4, llama-server b12303-ba8becbe8, Ternary-Bonsai-27B-PQ2_0.gguf
SHA256 e4781999f1997ef97ce0c58d05750835acc999d18d83ee6489ba7ac7b14cb5f6.
Runtime code 1ff20fb, general.v1, seed 12 for ordering, temperature 0, max 64 tokens, thinking off.
Run PYTHONPATH=src python3 scripts/measure_review.py with the model on loopback port 8090.
The first 20 JSONL rows contain rules-only results and canonical report hashes.
Five shuffled rounds yielded 100 accepted selections, zero report mismatches against the baseline.
Rules median 0.69 ms (20 samples). Optional selection including local inference and validation
median 9.95 s, nearest-rank p95 22.21 s (100 samples, range 6.97 to 35.30 s).
The first request took 22.21 s on an already running server. These are sequential calls,
not cold starts, concurrent throughput, GPU comparisons or a human quality study.

## Earlier single-pass HTTP run
Observed Mac data from 1ff20fb. Ternary-Bonsai-27B-PQ2_0 via llama-server. Sequential POST /api/explain.
20 responses accepted structurally. Mean 7.7945 seconds. Median 7.79 seconds. No measurements of review accuracy.
The raw times below come from the recorded fixture run. They exclude loading the original review.

| Fixture | Seconds |
|---|---:|
| adas-model-update-regression | 15.26 |
| adas-pedestrian-detection-regression | 8.1 |
| adas-simulation-adapted | 2.85 |
| bms-coverage-gap | 8.92 |
| bms-environment-failure | 6.06 |
| bms-fast-charge | 9.22 |
| bms-insufficient-evidence | 5.13 |
| bms-log-adapted | 7.89 |
| bms-mixed-results | 8.28 |
| bms-preexisting-failure | 6.18 |
| bms-requirements-adapted | 7.39 |
| bms-successful-change | 7.69 |
| bms-worsened-preexisting | 8.11 |
| etcs-brake-response-regression | 7.47 |
| fadec-overspeed-regression | 9.85 |
| fcc-envelope-regression | 8.59 |
| infusion-pump-flow-regression | 8.91 |
| powertrain-emissions-ok | 6.85 |
| powertrain-overspeed-regression | 6.29 |
| powertrain-shift-quality | 6.85 |

## Next experiment
1. Freeze commit, fixture inputs, options, policy and generation settings. Record system, backend, driver, model hash and precision.
2. Run the deterministic checks with inference offline. Save verdict, gate, risk and evidence fields for parity.
3. Separate first request from warm runs. Repeat every fixture five times in seeded random order per configuration.
4. Verify CUDA support for the exact model and quantization. Record GPU utilization and peak memory.
   If a different model or precision is required, report it as a different configuration. Do not infer a hardware-only speedup.
5. For single requests record end-to-end explanation latency, model time where available, timeouts, rejections,
   accepted selections and parity failures. Report p50 and nearest-rank p95 plus sample sizes.
6. Test four simultaneous requests separately. The current UI rejects overlapping inference requests as busy.
   Record these separately. Test backend throughput directly before claiming parallel UI support.
7. Have reviewers independently assess relevance and time to identify the new failure. Keep this score separate
   from schema acceptance. Reject release of the feature on any change to the deterministic gate.
