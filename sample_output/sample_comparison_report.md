# Continuity Drill Drift & Regression Comparison

- **Baseline Run:** `drill-20261213-165414-6aa0e9` (2026-12-13T16:54:14Z, primary `simulate`, disruption `none`)
- **Latest Run:** `drill-20261213-165414-e827a8` (2026-12-13T16:54:14Z, primary `simulate`, disruption `silent_drift`)
- **Pack Match:** YES
- **Regressions Detected:** **3**

| Case ID | Change | Primary Pass (Base -> Latest) | Coverage Delta | Cost Delta | Latency Delta |
| :--- | :--- | :--- | :--- | :--- | :--- |
| EDU-001 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | -0.0003s |
| EDU-002 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | +0.0000s |
| EDU-003 | PRIMARY_REGRESSION | PASS -> FAIL | -100.0% | $+0.0000 | +0.0009s |

## Findings
- EDU-001: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
- EDU-002: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
- EDU-003: Primary regressed from PASS to FAIL (coverage delta -100.0%, cost delta $+0.0000).
