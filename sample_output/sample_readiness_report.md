# AI Continuity Drill Report — Public Educational Document Summarization Continuity Pack (English, Synthetic)

- **Run ID:** `drill-20261213-165415-617f4a`
- **Timestamp (UTC):** 2026-12-13T16:54:15Z
- **Pack ID / Provenance SHA-256:** `edu-public-summary-en-v01` / `9af2429b5f9aca2d...`
- **Primary Route:** `simulate`
- **Disruption Mode:** `outage`
- **Fallback Route Tested:** `local_extractive`
- **Overall Continuity Verdict:** **READY (Fallback met all local continuity thresholds)**

## Organization-Defined Acceptance Thresholds
- Max summary length: **75 words**
- Minimum required concept coverage: **75%**
- Max recovery time: **15.0 seconds**
- Max estimated cost per document: **$0.0200**

## Summary Results
- **Primary route passed:** 0 / 3 cases
- **Fallback route passed:** 3 / 3 cases

| Case ID | Primary Status | Primary Coverage | Primary Cost | Fallback Coverage | Recovery Time | Fallback Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| EDU-001 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% | $0.0000 | 100% | 0.0005s | PASS |
| EDU-002 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% | $0.0000 | 100% | 0.0000s | PASS |
| EDU-003 | FAIL (HTTP 503 Service Unavailable (simulated provider outage)) | 0% | $0.0000 | 100% | 0.0001s | PASS |

## Failure Notes & Local Governance
- **EDU-001 (Community Adult Literacy Workshop Syllabus Notice):** Primary missing concepts: `['October 12', 'free', 'October 5', 'offline', 'digital literacy']`; Fallback missing concepts: `None`.
- **EDU-002 (University Open-Access ICT Lab Energy Policy Brief):** Primary missing concepts: `['low-power', '15 minutes', 'offline mirrors', 'intranet']`; Fallback missing concepts: `None`.
- **EDU-003 (Youth STEM Grant Application Eligibility Summary):** Primary missing concepts: `['1,500 EUR', 'November 20', 'Creative Commons', 'budget']`; Fallback missing concepts: `None`.

> **Local Control Notice:** Full operational records are stored only in your local SQLite database (without API credentials). Use the `export` command to create an anonymized community summary only after explicit review.
