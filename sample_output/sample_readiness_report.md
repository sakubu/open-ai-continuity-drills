# AI Continuity Drill Report — Public Educational Document Summarization Continuity Pack (English, Synthetic)

- **Toolkit Version:** v0.1.0
- **Run ID:** `drill-20261213-215626-7f4d16`
- **Timestamp (UTC):** 2026-12-13T21:56:26Z
- **Pack ID / Provenance SHA-256:** `edu-public-summary-en-v01` / `52cfd5ffce3afd0c...`
- **Primary Route:** `simulate` (`SIMULATED_FAULT`)
- **Disruption Mode:** `outage`
- **Fallback Route Tested:** `local_extractive` (`MEASURED_LOCAL_FALLBACK`)
- **Automatic screening outcome (snapshot):** **AUTOMATED SCREENING PASSED — HUMAN REVIEW PENDING (not a readiness certification)**

## Organization-Defined Acceptance Thresholds
- Max summary length: **75 words**
- Minimum required concept coverage: **75%** (with 0 polarity contradictions)
- Max recovery time: **15.0 seconds** (modelled: estimated switching + execution)
- Max estimated API cost per document: **$0.0200** (staff labor tracked separately)

## Summary Results (Measured vs. Simulated vs. Estimated)
- **Primary automated screening passed:** 0 / 3 cases
- **Fallback automated screening passed:** 3 / 3 cases
- **Estimated-only (unverified) cases:** 0 / 3 cases

| Case ID | Primary Verdict | Primary Cov. (Contra.) | Primary API Cost | Fallback Cov. | Modelled recovery (estimated switch + execution) | Fallback API / Labor | Fallback Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| EDU-001 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% (0) | $0.0000 (none) | 100% | 1.000s (measured_execution; switch estimate 1.00s) | $0.0000 / 0.00m ($0.0000) | PASS |
| EDU-002 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% (0) | $0.0000 (none) | 100% | 1.000s (measured_execution; switch estimate 1.00s) | $0.0000 / 0.00m ($0.0000) | PASS |
| EDU-003 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% (0) | $0.0000 (none) | 100% | 1.000s (measured_execution; switch estimate 1.00s) | $0.0000 / 0.00m ($0.0000) | PASS |

## Failure Notes, Contradictions & Human Verification
- **EDU-001 (Community Adult Literacy Workshop Syllabus Notice):** Primary missing: `['October 12', 'free', 'October 5', 'offline', 'digital literacy']`, contradicted: `None`; Fallback status: `AUTOMATED_SCREENING_PASSED`, missing: `None`, contradicted: `None`.
- **EDU-002 (University Open-Access ICT Lab Energy Policy Brief):** Primary missing: `['low-power', '15 minutes', 'offline mirrors', 'intranet']`, contradicted: `None`; Fallback status: `AUTOMATED_SCREENING_PASSED`, missing: `None`, contradicted: `None`.
- **EDU-003 (Youth STEM Grant Application Eligibility Summary):** Primary missing: `['1,500 EUR', 'November 20', 'Creative Commons', 'budget']`, contradicted: `None`; Fallback status: `AUTOMATED_SCREENING_PASSED`, missing: `None`, contradicted: `None`.

> **Methodological & Local Governance Notice:** Automated concept coverage checks keyword presence and local polarity but does not replace human factual verification. Use `continuity_drill.py review` (or GUI Tab 3) to record structured human verification ratings. This report is a run-time snapshot; subsequent decisions are in the local review log and export. Recovery is modelled, not observed end-to-end. Estimated, supplied and measured execution are stored separately. Local evidence text may include sensitive output; review before sharing. API keys are not stored by the toolkit.
