# Continuity Drill Drift & Regression Comparison

- **Baseline Run:** `drill-20261213-215627-2414c4` (2026-12-13T21:56:27Z, primary `simulate`, disruption `none`)
- **Latest Run:** `drill-20261213-215628-83bd8c` (2026-12-13T21:56:28Z, primary `simulate`, disruption `silent_drift`)
- **Pack SHA-256 Match:** YES
- **Regressions Detected:** **3**

| Case ID | Change | Primary Pass (Base -> Latest) | Coverage Delta | Cost Delta | Latency Delta |
| :--- | :--- | :--- | :--- | :--- | :--- |
| EDU-001 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | -0.0003s |
| EDU-002 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | +0.0000s |
| EDU-003 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | +0.0000s |

## Configuration / method provenance
- Baseline: software 0.1.0; evaluation polarity-screen-2; configuration SHA-256 c1325797253d2dcff08c2dc8674fe46d90097dd0d41d5da3291781c7228be748
- Latest: software 0.1.0; evaluation polarity-screen-2; configuration SHA-256 ee523424f320697d6dcc62553b34789269ffe8aa8d3dd75f156672e6e937c54e
- WARNING: configuration changed; inspect local run metadata before attributing changes to the provider.

## Findings
- EDU-001: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
- EDU-002: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
- EDU-003: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
