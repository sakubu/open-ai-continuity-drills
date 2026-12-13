# Open AI Continuity Drills for Small Organizations (v0.3 Prototype)

**Make AI dependence testable:** A functional, local-first, zero-dependency Python 3 toolkit (CLI + tabbed Tkinter desktop application) that lets small educational nonprofits rehearse losing an AI provider—due to API outage, model deprecation, silent quality drift, or price spike—and verify whether their essential public-document summarization workflows can continue.

> **Project Context:** Developed as an open-source working prototype alongside a 2027–2028 Mozilla Foundation Fellowship proposal under *Shared Security and Audit Infrastructure for Small Organizations*.

---

## Core Capabilities

1. **Portable Drill-Pack Validation (`validate`):** Enforces a transparent JSON Schema (`schema/drill_pack.schema.json`) restricted to `public` or `synthetic` educational documents—preventing private records from entering shared test packs.
2. **Controlled Disruption & Live Endpoint Drills (`run`):**
   - Test simulated failure modes (`outage`, `deprecation`, `silent_drift`, `price_spike`, or `none`).
   - Connect live **OpenAI-compatible `/v1/chat/completions` endpoints** (OpenAI, OpenRouter, Groq, Mistral, or local open-weight models via Ollama / `llama.cpp`) using only the Python standard library.
   - Rehearse fallback routes: **offline deterministic summarizer** (`local_extractive`), **backup model endpoint** (`openai_compatible`), **estimated manual procedure** (`manual_template`), or **real timed human fallback** (`manual_interactive` + GUI stopwatch).
3. **Local-First Provenance (`history`):** Every run stores timestamps, pack SHA-256 hashes, latency, cost, and pass/fail verdicts in a local SQLite database (`local_records.db`). API keys are read only from environment variables and never persisted.
4. **Silent-Drift & Regression Detection (`compare`):** Compare any baseline run against a newer run to catch silent drops in concept coverage, cost spikes, or newly failing cases.
5. **Opt-In Community Governance (`export`):** Generate an anonymized JSON summary bundle stripped of local file paths, endpoint URLs, and credentials so organizations decide explicitly what to share.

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
│   ├── continuity_drill.py                  # Zero-dependency CLI & core engine
│   └── gui_runner.py                        # 3-tab Tkinter desktop application
├── tests/
│   └── test_continuity_drill.py             # Standard-library unittest suite (incl. mock HTTP server)
└── sample_output/
    ├── sample_readiness_report.md           # Example outage drill report
    ├── sample_comparison_report.md          # Example silent-drift regression comparison
    └── sample_anonymized_export.json        # Example opt-in community export bundle
```

---

## Quick Start (Zero External Dependencies)

Requires **Python 3.9+** (standard library only—no `pip install` needed).

### Option A: Launch the Standalone Desktop GUI (Recommended for Non-Technical Staff)
```bash
python3 src/gui_runner.py
```
Includes three tabs: **1. Run Continuity Drill**, **2. Timed Manual Fallback** (built-in stopwatch), and **3. History, Drift Compare & Export**.

### Option B: Command-Line Workflows

**1. Validate a drill pack:**
```bash
python3 src/continuity_drill.py validate --pack examples/edu_summary_drill_pack.json
```

**2. Rehearse a provider outage against the offline local fallback:**
```bash
python3 src/continuity_drill.py run \
  --pack examples/edu_summary_drill_pack.json \
  --simulate-disruption outage \
  --fallback local_extractive \
  --db local_records.db \
  --report readiness_report.md
```

**3. Rehearse a multilingual (DE/FR) pack with a real timed manual fallback:**
```bash
python3 src/continuity_drill.py run \
  --pack examples/multilingual_de_fr_drill_pack.json \
  --simulate-disruption deprecation \
  --fallback manual_interactive \
  --db local_records.db \
  --report manual_report.md
```

**4. Run a live OpenAI-compatible baseline check (cloud primary + local Ollama fallback):**
```bash
export OPENAI_API_KEY="your-key-here"
python3 src/continuity_drill.py run \
  --pack examples/edu_summary_drill_pack.json \
  --primary-mode openai_compatible \
  --primary-url https://api.openai.com/v1/chat/completions \
  --primary-model gpt-4o-mini \
  --primary-cost-in 0.00015 --primary-cost-out 0.0006 \
  --simulate-disruption none \
  --fallback openai_compatible \
  --fallback-url http://localhost:11434/v1/chat/completions \
  --fallback-model llama3.2 \
  --db local_records.db \
  --report live_report.md
```

**5. Inspect run history, detect drift between two runs, and export an anonymized summary:**
```bash
python3 src/continuity_drill.py history --db local_records.db
python3 src/continuity_drill.py compare --db local_records.db --baseline <OLD_RUN_ID> --latest <NEW_RUN_ID> --report comparison_report.md
python3 src/continuity_drill.py export --db local_records.db --run-id <RUN_ID> --output shared_export.json
```

### Option C: Run Automated Tests
```bash
python3 -m unittest discover -s tests -v
```

---

## License & Author

Released under the **MIT License**.  
Author: **Donatien Sakubu** — Independent ICT Researcher ([LinkedIn](https://www.linkedin.com/in/donatien-sakubu-ba2610119/) | [ResearchGate](https://www.researchgate.net/profile/Donatien-Sakubu) | [Google Scholar](https://scholar.google.de/citations?hl=en&user=HuTnWGkAAAAJ))
