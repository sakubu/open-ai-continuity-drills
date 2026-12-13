# Open AI Continuity Drills for Small Organizations (v0.3.1)

**Make AI dependence testable:** A local-first, zero-dependency Python 3 toolkit (CLI + 4-tab Tkinter desktop application) that helps small educational nonprofits rehearse losing an AI provider—due to API outage, model deprecation, silent quality drift, or price spike—and evaluate whether their essential public-document summarization workflows can continue under local human control.

> **Project Context:** Developed as an open-source working prototype alongside a 2027–2028 Mozilla Foundation Fellowship proposal under *Shared Security and Audit Infrastructure for Small Organizations*.

---

## What Changed in v0.3.1 (Methodological Integrity & Technical Reliability)

Following an independent technical and methodological review of v0.3, **v0.3.1** implements five core safeguards:

1. **Polarity-Aware Concept & Contradiction Screening (`evaluate_summary`):** Prevents negated statements (e.g., *"The workshop is NOT free"*) from receiving 100% concept coverage by checking local English, German, and French negation context and flagging polarity contradictions.
2. **Honest Separation of Measured, Simulated & Estimated Outcomes:** Estimated manual procedures (`manual_template`) receive `NOT_TESTED_ESTIMATED` (`N/A` coverage) and **never** contribute to verified pass rates until a real timed human task (`manual_interactive`) is completed.
3. **Structured Human Factual Verification Rubric (`review` CLI + GUI Tab 3):** Records human audit judgments across organizational task completion, factual fidelity (1–5), contradictions, unsupported claims, critical omissions, and human agency actions (`approved`, `corrected`, `rejected`, `switched_to_manual`) without needing another AI model.
4. **Strict Schema, Timing & External-API Safeguards:** Rejects booleans disguised as integers, enforces string/numeric schema types, scans packs for accidental emails/IBANs/confidentiality markings, rejects negative manual timings, requires explicit confirmation before sending pack text to non-localhost API endpoints, and blocks `compare` across mismatched pack SHA-256 hashes by default.
5. **Governance-Enforced Reduced-Disclosure Export (`export`):** Enforces `governance.share_anonymized_summary` opt-in by default and pseudonymizes `pack_id` and `case_id`s alongside stripping local paths, endpoint URLs, model names, and API keys.

---

## Methodological & Data-Protection Boundaries

* **Automated screening is not factual proof:** Keyword and polarity checks catch omissions and direct negations, but human verification (`review`) remains essential to verify dates, amounts, and subtle meaning shifts.
* **Classification labels are organizational assertions:** Restricting packs to `public` or `synthetic` texts plus heuristic PII scans reduces risk, but organizations remain responsible for ensuring no confidential records are placed in drill packs.
* **Reduced-disclosure export vs. absolute anonymization:** Exported JSON files strip raw pack/case IDs, URLs, file paths, and credentials, but aggregate metrics are still inspectable and should be reviewed locally before sharing.

---

## Repository Structure

```text
open-ai-continuity-drills/
├── README.md
├── LICENSE                                  # MIT License
├── .gitignore
├── .github/workflows/ci.yml                 # Automated GitHub Actions CI test workflow
├── schema/
│   └── drill_pack.schema.json               # Portable JSON Schema (v0.1.0)
├── examples/
│   ├── edu_summary_drill_pack.json          # English synthetic educational pack (3 cases)
│   └── multilingual_de_fr_drill_pack.json   # Germany & Burundi pilot context pack (DE/FR)
├── src/
│   ├── continuity_drill.py                  # Zero-dependency CLI & core engine (v0.3.1)
│   └── gui_runner.py                        # 4-tab Tkinter desktop application (v0.3.1)
├── tests/
│   └── test_continuity_drill.py             # 7 automated unit & regression tests
└── sample_output/
    ├── sample_readiness_report.md           # Example outage drill report
    ├── sample_comparison_report.md          # Example silent-drift regression comparison
    └── sample_reduced_disclosure_export.json # Example reduced-disclosure export bundle
```

---

## Quick Start (Zero External Dependencies)

Requires **Python 3.9+** (standard library only—no `pip install` needed).

### Option A: Launch the Standalone 4-Tab Desktop GUI
```bash
python3 src/gui_runner.py
```
Includes four tabs: **1. Run Continuity Drill**, **2. Timed Manual Fallback**, **3. Human Factual Verification**, and **4. History, Drift Compare & Export**.

### Option B: Command-Line Workflows

**1. Validate a drill pack (schema + privacy scan):**
```bash
python3 src/continuity_drill.py validate --pack examples/edu_summary_drill_pack.json
```

**2. Rehearse a provider outage against the offline local fallback (with failover overhead & labor rate disclosure):**
```bash
python3 src/continuity_drill.py run \
  --pack examples/edu_summary_drill_pack.json \
  --simulate-disruption outage \
  --fallback local_extractive \
  --failover-overhead-sec 1.0 \
  --staff-hourly-rate-usd 25.0 \
  --db local_records.db \
  --report readiness_report.md
```

**3. Record a structured human factual verification audit:**
```bash
python3 src/continuity_drill.py review \
  --db local_records.db \
  --run-id <RUN_ID> \
  --case-id EDU-001 \
  --task-completed yes \
  --factual-fidelity 5 \
  --contradictions 0 \
  --unsupported 0 \
  --agency approved \
  --reviewer-role "Program Coordinator"
```

**4. Run a live OpenAI-compatible baseline check (requires explicit `--confirm-external-transmission` for remote endpoints):**
```bash
export OPENAI_API_KEY="your-key-here"
python3 src/continuity_drill.py run \
  --pack examples/edu_summary_drill_pack.json \
  --primary-mode openai_compatible \
  --primary-url https://api.openai.com/v1/chat/completions \
  --primary-model gpt-4o-mini \
  --primary-cost-in 0.00015 --primary-cost-out 0.0006 \
  --confirm-external-transmission \
  --simulate-disruption none \
  --fallback openai_compatible \
  --fallback-url http://localhost:11434/v1/chat/completions \
  --fallback-model llama3.2 \
  --db local_records.db \
  --report live_report.md
```

**5. Inspect history, detect drift between two runs, and create a reduced-disclosure export:**
```bash
python3 src/continuity_drill.py history --db local_records.db
python3 src/continuity_drill.py compare --db local_records.db --baseline <OLD_RUN_ID> --latest <NEW_RUN_ID> --report comparison_report.md
python3 src/continuity_drill.py export --db local_records.db --run-id <RUN_ID> --override-governance-opt-in --output shared_export.json
```

### Option C: Run Automated Unit & Regression Tests
```bash
python3 -m unittest discover -s tests -v
```

---

## License & Author

Released under the **MIT License**.  
Author: **Donatien Sakubu** — Independent ICT Researcher ([GitHub](https://github.com/sakubu/open-ai-continuity-drills) | [LinkedIn](https://www.linkedin.com/in/donatien-sakubu-ba2610119/) | [ResearchGate](https://www.researchgate.net/profile/Donatien-Sakubu) | [Google Scholar](https://scholar.google.de/citations?hl=en&user=HuTnWGkAAAAJ))
