# Open AI Continuity Drills for Small Organizations — v0.1.0

**Make AI dependence testable.** An open-source, local-first Python toolkit (CLI and four-tab Tkinter desktop application) for rehearsing disruption of AI-assisted public educational document summarization. Compare a primary route with a local, alternative AI or manual fallback using organization-defined thresholds, and retain a traceable record for human review.

Project context: working prototype associated with a proposed Mozilla Foundation Fellowship 2027–2028 project under *Shared Security and Audit Infrastructure for Small Organizations*. This is not a certified auditing instrument or an independently validated field deployment.

## v0.1.0 — Initial release baseline

This release establishes the current prototype as the v0.1.0 baseline. It retains the features and corrections developed in earlier prototype builds (through v0.3.2). The version reset does not remove functionality or rewrite earlier development records. See [CHANGELOG.md](CHANGELOG.md) and [docs/VALIDATION.md](docs/VALIDATION.md) for the correction record and validation scope.

- Non-empty text is required for a route to pass screening, even at a zero coverage threshold. Mixed polarity, common post-concept negation and “not only” constructions are screened more carefully.
- The local database retains the original source and exact route outputs with SHA-256 digests by default. Choose hash-only retention if you do not wish to store the texts; later evidence review of that run is unavailable.
- Human reviewers select the exact case and route, inspect the evidence side by side, explicitly acknowledge inspection, and record a rubric-based decision. Reviews do not overwrite automated screening results. Counts distinguish review events from distinct cases and latest route decisions.
- Measured execution, supplied elapsed time, estimated execution, estimated switching overhead and modelled recovery are separate fields. Actual end-to-end recovery is **not measured by this release** and is recorded as unavailable (`null`).
- External endpoints require HTTPS and explicit transmission consent; loopback HTTP is supported. Redirects are blocked, prices and timeouts are validated, and credential environment variable names must be deliberately specified for authenticated endpoints.
- Reduced-disclosure exports exclude source/output texts and review notes. An override of a pack's sharing preference requires an authorized role and reason recorded locally. These are self-reported governance declarations, not identity authentication.
- Run metadata records toolkit, evaluation and configuration provenance. Comparisons warn when configurations or evaluation methods differ; these are not proof of provider drift.

## Quick start

Requires Python 3.10 or later with SQLite support. The desktop interface additionally needs Tkinter (included in standard Windows Python installations; some Linux distributions require the separate Tk package). No third-party Python packages are needed for the toolkit or its automated tests.

### Windows desktop

1. Extract the complete ZIP to a writable folder (do not launch from inside the archive).
2. Install Python 3 with Tcl/Tk support if not already installed; Python from https://www.python.org/downloads/ is suitable.
3. Double-click `Start_Windows.bat`, or open a terminal in the extracted project directory and run `py -3 src/gui_runner.py`.
4. On Tab 1, use the supplied English example pack, simulation mode and local extractive fallback. Click **Run Continuity Drill**. No account, external API or internet connection is necessary for this offline example.
5. On Tab 3, load the run and choose a case and the fallback route. Inspect the source and output, acknowledge inspection, select the rubric ratings and record the decision. For an outage simulation, there is no primary output to review.
6. Use Tab 4 to inspect run history, compare runs or export a reduced-disclosure JSON file. The supplied packs opt out of sharing by default.

### Linux / macOS desktop

From the extracted project directory:

```bash
python3 src/gui_runner.py
```

If Tkinter cannot be imported, install your operating system's Tkinter/Tcl-Tk support. Native Windows and macOS desktop behavior has not been tested for this release.

### CLI examples

All commands below are run from the project directory. On Windows, replace `python3` with `py -3` if needed. Replace angle-bracketed placeholders with actual values (do not include the angle brackets).

Validate the supplied pack:

```bash
python3 src/continuity_drill.py validate --pack examples/edu_summary_drill_pack.json
```

Run an offline outage rehearsal:

```bash
python3 src/continuity_drill.py run --pack examples/edu_summary_drill_pack.json --simulate-disruption outage --fallback local_extractive --failover-overhead-sec 1 --db local_records.db --report readiness_report.md
```

Inspect an actual output and its source before reviewing:

```bash
python3 src/continuity_drill.py evidence --db local_records.db --run-id <RUN_ID> --case-id EDU-001 --route fallback
```

Only after personally inspecting both texts, record your actual decision. The following illustrates the syntax for an approved output, not a recommended rating for any unexamined summary:

```bash
python3 src/continuity_drill.py review --db local_records.db --run-id <RUN_ID> --case-id EDU-001 --route fallback --output-sha256 <OUTPUT_SHA256> --task-completed yes --factual-fidelity 5 --contradictions 0 --unsupported 0 --agency approved --reviewer-role "Program Coordinator"
```

Use `--agency corrected`, `rejected` or `switched_to_manual` when appropriate. A correction does not make the original output verified. Re-run a corrected workflow to evaluate the new output.

Run with no retention of exact source/output texts by adding `--no-retain-evidence-text`. The run still retains hashes, case metadata, screening results and local diagnostic information; hash-only mode is not anonymous.

Compare two runs:

```bash
python3 src/continuity_drill.py history --db local_records.db
python3 src/continuity_drill.py compare --db local_records.db --baseline <OLD_RUN_ID> --latest <NEW_RUN_ID> --report comparison_report.md
```

Export if the pack has explicitly opted in:

```bash
python3 src/continuity_drill.py export --db local_records.db --run-id <RUN_ID> --output shared_export.json
```

If it has not opted in, export is blocked. If the organization has authorized an exception, an authorized person may use `--override-governance-opt-in --authorized-role "Program Coordinator" --override-reason "Documented authorization for this synthetic pack"`. The reason and role are recorded in the local database, not the shareable JSON. Inspect the generated file before sharing it.

### Optional real AI endpoint

The primary and fallback routes support OpenAI-compatible chat-completions endpoints. Use only a trusted endpoint. Remote HTTPS requests require explicit confirmation; local loopback services may still send data onward depending on their implementation. Authentication uses a deliberately selected environment variable, not a hard-coded token. Do not put credentials in the URL or in a drill pack.

For example, after setting a suitable credential environment variable privately, use the following template. Replace the endpoint, model, input/output prices and credential environment variable name with those for your service. Prices are illustrative placeholders, not actual provider rates. API costs may be incurred. The live price-spike scenario may also make a real call when a real primary route is configured; use simulation mode for an entirely offline rehearsal.

```bash
python3 src/continuity_drill.py run --pack examples/edu_summary_drill_pack.json --primary-mode openai_compatible --primary-url https://example.org/v1/chat/completions --primary-model YOUR_MODEL --primary-api-key-env YOUR_KEY_ENV --primary-cost-in 0.001 --primary-cost-out 0.002 --simulate-disruption none --fallback local_extractive --confirm-external-transmission
```

### Run the tests

```bash
python3 -m unittest discover -s tests -v
```

The tests use synthetic packs and a local mock HTTP server. They do not require external AI credentials. A Linux desktop smoke test can be run with `xvfb-run -a python3 tests/gui_smoke.py` where Tkinter and Xvfb are installed, or `python3 tests/gui_smoke.py` in a graphical session.

## Interpreting evidence correctly

| Dimension | Meaning |
|---|---|
| Automated screening passed/failed | Length, concept/polarity screening, configured cost and (for fallback) modelled recovery thresholds. Not factual proof. |
| Estimated only | No task output; no verified pass or observed execution time. |
| Human review pending | Exact retained evidence exists but has no traceable human decision. |
| Evidence unavailable | No reviewable output, e.g. missing, empty, legacy or hash-only records. |
| Human verified | Reviewer declared task completed, fidelity at least 4, no contradictions, unsupported claims or critical omissions, and approved the identified original output. Not independent certification. |
| Correction required / rejected | Reviewer did not approve the original output; subsequent corrections must be evaluated separately. |

Fidelity rubric: **1** unusable; **2** major errors or omissions; **3** partially accurate, material correction required; **4** essential facts accurate, minor non-material issues; **5** all relevant facts faithfully represented, no identified errors. These are proposed operational definitions, not a validated psychometric scale. Human reviewers must examine dates, quantities, eligibility, omissions and meaning independently of automatic scores.

Recovery time in the screening threshold is a modelled value: execution duration plus a user-configured estimate of switching overhead. Automated screening cannot prove organisational readiness. Real end-to-end measurements, staff workload validation, independent user testing and assessment of the tool's comparative originality remain research objectives.

## Privacy and upgrade guidance

Only use public or synthetic packs. Classification labels and pattern checks cannot prove the absence of sensitive content. AI outputs can themselves contain sensitive data. The local SQLite database is not encrypted, and hashes are integrity checks rather than tamper-proof signatures. Protect the local folder, back up your data, and apply your organization's retention policy. The reduced-disclosure export is not guaranteed anonymous; small sample sizes, aggregate values and deterministic pack pseudonyms may be linkable.

Keep your old ZIP and back up any existing local database before upgrading. The toolkit adds new database columns on opening older databases. Legacy runs and reviews are preserved, but because they lack exact source/output provenance they cannot be retroactively treated as verified. Re-run the drill in v0.1.0. The export JSON schema remains 0.3.0 and the portable input drill-pack schema remains 0.1.0. These schema identifiers are independent of the toolkit release number. Consumers of the older 0.2.0 export schema must update field names.

## Repository structure

- `src/`: CLI/core and desktop interface
- `examples/`: supplied English, German and French synthetic test cases
- `schema/`: input drill-pack JSON schema
- `tests/`: original and new regression tests, optional desktop smoke test
- `sample_output/`: regenerated synthetic examples, not field data
- `docs/`: validation record
- `.github/workflows/ci.yml`: automated test workflow configuration
- `Start_Windows.bat`: Windows convenience launcher (not tested on native Windows)

## Licence and author

MIT Licence (see `LICENSE`). Project author: **Donatien Sakubu**, Independent ICT Researcher. [GitHub](https://github.com/sakubu/open-ai-continuity-drills) · [ResearchGate](https://www.researchgate.net/profile/Donatien-Sakubu). Development of the prototype included AI-assisted code modification and testing against the supplied review. The project owner reports having verified the preceding build. The v0.1.0 release changes the version designation and documentation, not the underlying features.
