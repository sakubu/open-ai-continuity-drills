# v0.1.0 validation and correction record

Release designation: v0.1.0 is a version reset of the supplied v0.3.2 build, retaining its implementation. The historical correction record below is preserved.

Basis: supplied `open-ai-continuity-drills-v0.3.1.zip` and `Independent_Technical_Re_review_Open_AI_Continuity_Drills_v0.3.1.docx`. Changes are AI-assisted implementation and local verification, not an external certification or proof of applicant authorship. Original files are unchanged.

## Re-review checklist

| Review recommendation | Implementation and evidence | Remaining boundary |
|---|---|---|
| Reject empty outputs | Primary and fallback require nonempty text even at zero coverage threshold; regression test covers both. | Presence of text alone does not demonstrate meaningful completion. |
| Mixed and following polarity | Mixed occurrences fail screening; tested EN/DE/FR post-concept negation and not-only construction. | Heuristic screening can still miss semantic contradictions or generate false positives. |
| Retain exact summaries | Source and route outputs retained locally with digests; configurable opt-out. | Database not encrypted; hash-only runs cannot be reviewed. |
| Bind reviews to exact output | Route, source and output digests stored; wrong/missing digest and modified evidence rejected. CLI evidence command and GUI evidence view verified. | Hashes are not cryptographic signatures or authentication. |
| Separate screening and human review | Distinct screening statuses and human decisions; no readiness certification. | Human approval remains a reviewer declaration. |
| Count events separately | Latest valid route decision and distinct case statistics; four reviews of one case remain one reviewed case. | A case may have multiple route decisions; approved-case count requires all reviewable routes approved. |
| Separate time metrics | Separate measured, reported and estimated execution and switching fields; no populated observed end-to-end duration. | Actual end-to-end recovery is not instrumented; modelled recovery only. |
| Define fidelity rubric | Five operational anchors; approval requires completion, fidelity >=4, zero contradictions, unsupported claims and critical omissions. | Rubric has not undergone independent inter-rater validation. |
| Endpoint and configuration safeguards | Finite pricing and positive timeout, HTTPS remote, URL validation, no redirects, explicit credential selection; local mock redirect and API consent tests. | Real providers and comprehensive security assessment remain untested. |
| Add regression tests | 21 unit/regression test methods passed; GUI smoke test passed. | Test count is not comprehensive coverage. |

Additional actions: governance override role/reason logged locally; original schema retained; versioned configuration metadata recorded; legacy database migration preserves old entries but cannot assign new evidence to them. Cross-platform CI matrix configured, not run remotely. Windows launcher added for convenience, not executed on native Windows.

## Historical verification of the preceding build (v0.3.2)

Environment: Linux, Python 3.13.5, standard library SQLite, Tkinter in a virtual graphical desktop (Xvfb). The tests used synthetic public-education packs and a local mock HTTP service. No real commercial endpoint, API key, external participant, or organisational deployment was used. The GUI test entered scripted rubric responses solely to check functionality, not to assert substantive human verification.

- Automated suite: **21/21 passed** (historical test result; current log regenerated for v0.1.0). Includes the seven original tests adapted to the new evidence/override interfaces and 14 new regression tests.
- GUI smoke test: **passed** (historical smoke result; current log regenerated for v0.1.0): run offline drill, display original source and exact fallback text, save scripted route-bound review, and reject missing primary evidence.
- Simulated English cases: normal operation 3/3 primary screening passes; outage, deprecation, silent drift and price spike each 0/3 primary screening passes. Local fallback 3/3 in each scenario (15/15 across five scenarios). German/French pack: 2/2 local fallback screening passes.
- Estimated manual fallback: zero passing cases; no measured execution or factual verification claimed.
- Sample reports and export are regenerated from actual synthetic runs of v0.1.0. No human approval is included in those sample exports.

Reproduce:

```bash
python -m unittest discover -s tests -v
xvfb-run -a python tests/gui_smoke.py
```

The second command requires Xvfb on Linux; on a graphical desktop use `python tests/gui_smoke.py` instead.

## v0.1.0 release verification

- Reran all 21 automated tests locally under Python 3.13.5 on Linux: 21/21 passed (`automated_test_log.txt`).
- Reran the Tkinter GUI smoke test using Xvfb: passed (`gui_smoke_log.txt`).
- Regenerated the three sample outputs using the offline synthetic pack and verified the v0.1.0 toolkit metadata.
- No new claim of native Windows/macOS testing, field validation or commercial API testing is made.

## Further work

Native Windows/macOS GUI behavior, deployment usability, data-protection assessment, real provider compatibility, independent user adoption, semantic accuracy, actual end-to-end operational recovery, and comparative originality remain unverified. The next development cycle should prioritize these validation tasks rather than claiming the prototype is production-ready.

## Pre-publication Windows compatibility correction

A Windows Python 3.14 test run supplied by the applicant reported 18 successful tests and three cleanup errors caused by open SQLite handles in the regression tests. All three connection contexts now close explicitly after committing or rolling back. The HTTP error response is also explicitly closed. The CI matrix includes Python 3.14. After these corrections, all 21 tests passed on Linux with Python 3.13.5 using `-W error::ResourceWarning`. Native Windows confirmation of the corrected build is pending; no tests were removed or skipped.
