# Changelog

## v0.1.0 — Initial release baseline

- Adopted v0.1.0 as the release designation for the existing prototype previously labelled v0.3.2.
- Retained all functionality, safeguards, regression tests and the MIT licence.
- Updated version metadata, release documentation and sample outputs; reran local tests.
- Input schema 0.1.0 and export schema 0.3.0 remain unchanged.

- Pre-publication Windows compatibility correction: explicitly close SQLite test connections and HTTP error responses; extend CI matrix to Python 3.14.

## Historical development record

The entries below retain the original prototype version labels for traceability.

### v0.3.2 — Evidence Traceability and Human Verification Integrity

Changes relative to the supplied v0.3.1 package:

- Added explicit non-empty task-output gate to primary and fallback screening.
- Improved mixed, preceding and following polarity screening; excluded common “not only” expressions from negation. Heuristic only.
- Retained exact source/output texts and individual SHA-256 digests locally, with configurable hash-only retention.
- Added route-specific evidence lookup and CLI `evidence` command, side-by-side read-only desktop evidence panes and acknowledgement gate.
- Bound new review records to the run, case, route, source hash and output hash. Approvals require completed task and rubric consistency. Preserved historical reviews as legacy/unbound records.
- Separated current decisions from review-event counts and from screening. Latest valid review per route determines review status; distinct cases, rejected/correction-required cases and pending routes have separate counters.
- Separated measured execution, externally reported manual duration, estimated manual execution, estimated switching, modelled recovery and unavailable observed end-to-end recovery.
- Introduced rubric definitions and explicit GUI selections; corrected manual stopwatch handling and blocked submission if the selected pack changed during a rehearsal.
- Enforced finite nonnegative pricing and positive timeout, HTTPS for remote endpoints, restricted URLs and blocked redirects. Credential environment variable selection is explicit. No network service is needed for offline use.
- Added local governance-override record, tool/evaluation/configuration provenance and comparison warnings. Public exports omit exact evidence, reviewer notes and override role/reason.
- Updated examples, documentation, tests, and Windows launcher. Input schema remains 0.1.0; export schema becomes 0.3.0.

Compatibility: old databases are migrated additively. Older unbound reviews do not count as verification. API callers recording reviews must now supply the exact output hash and identify the route; export overrides must include authorization role and reason. Existing `fallback_recovery_sec` is retained internally for compatibility as the modelled value, not an observed end-to-end measurement. Use the new explicitly named timing fields for analysis.

### v0.3.1

Original supplied release: schema and data-pattern checks; polarity screening; estimated-only manual fallback; human-review rubric; cost and timing configuration; governed reduced-disclosure exports.

### v0.3

Initial working prototype: CLI/desktop routes, local history, simulated disruption, manual and local fallbacks, and export.
