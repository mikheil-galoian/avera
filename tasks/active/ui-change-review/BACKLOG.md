# US-02.01 Local explanations
As a reviewer I want a short explanation of the selected check without changing the decision.
Scope: src/avera/web, tests, scripts, docs. Depends on ee3984d and optional local Bonsai.
T-02.01.01 (Codex, done): select supported facts and phrasing locally, validate, expose via Explain.
Acceptance: on demand only, bound to displayed evidence, no generated claims in export or gate,
safe refusal on missing model or invalid selections. Test negative cases and measure all fixtures.

12 web tests passed. Browser click verified on adas-model-update-regression.
Local Mac, Ternary-Bonsai-27B-PQ2_0 via llama-server, sequential POST /api/explain.
One sample per fixture. 20/20 structurally accepted. No human accuracy or GPU comparison inferred.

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
