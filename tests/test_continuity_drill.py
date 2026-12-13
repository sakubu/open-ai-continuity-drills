import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from continuity_drill import (  # noqa: E402
    DrillConfig,
    EndpointConfig,
    compare_runs,
    evaluate_summary,
    export_anonymized_summary,
    get_human_reviews,
    get_review_evidence,
    review_statistics,
    load_run_by_id,
    validate_endpoint,
    call_openai_compatible_endpoint,
    list_runs,
    load_and_validate_pack,
    record_human_review,
    run_drill,
    validate_pack,
)


class MockOpenAIHandler(BaseHTTPRequestHandler):
    """Local mock /v1/chat/completions server for offline end-to-end HTTP testing."""

    mode = "ok"

    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode("utf-8"))

        if self.mode == "outage":
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b'{"error": "service unavailable"}')
            return

        if self.mode == "silent_drift":
            summary = "General announcement with unspecified information."
        else:
            user_text = body["messages"][-1]["content"]
            summary = " ".join(user_text.split()[:55])

        resp = {
            "id": "chatcmpl-test",
            "choices": [{"message": {"role": "assistant", "content": summary}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 55},
        }
        encoded = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


class ContinuityDrillTests(unittest.TestCase):
    def setUp(self):
        self.en_pack = ROOT_DIR / "examples" / "edu_summary_drill_pack.json"
        self.multi_pack = ROOT_DIR / "examples" / "multilingual_de_fr_drill_pack.json"
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.report_path = Path(self.tmp.name) / "report.md"

    def tearDown(self):
        self.tmp.cleanup()

    def test_pack_validation_strict_types_and_pii_scan(self):
        pack_en, _ = load_and_validate_pack(self.en_pack)
        self.assertEqual(len(pack_en["cases"]), 3)
        pack_multi, _ = load_and_validate_pack(self.multi_pack)
        self.assertEqual(len(pack_multi["cases"]), 2)

        # Reject private classification
        bad_class = json.loads(json.dumps(pack_en))
        bad_class["data_classification"] = "confidential"
        self.assertTrue(any("data_classification" in e for e in validate_pack(bad_class)))

        # Reject boolean disguised as integer in thresholds (Finding 4.3)
        bad_bool = json.loads(json.dumps(pack_en))
        bad_bool["acceptance_thresholds"]["max_summary_words"] = True
        self.assertTrue(any("max_summary_words" in e for e in validate_pack(bad_bool)))

        # Reject non-string title (Finding 4.3)
        bad_title = json.loads(json.dumps(pack_en))
        bad_title["title"] = 12345
        self.assertTrue(any("title" in e for e in validate_pack(bad_title)))

        # Reject accidental email PII inside case text (Finding 4.3)
        bad_pii = json.loads(json.dumps(pack_en))
        bad_pii["cases"][0]["text"] += " Contact jane.doe@example.org for personal records."
        self.assertTrue(any("email address" in e for e in validate_pack(bad_pii)))

    def test_negation_contradiction_false_positive_prevention(self):
        """Regression test for Finding 4.1: negated required concepts must not score 100%."""
        source = "Attendance is free for residents, and offline printed handouts are provided."
        contradictory = "The workshop is NOT free and there is NO offline access."
        words, cov, missing, contradicted = evaluate_summary(
            contradictory, ["free", "offline"], source_text=source
        )
        self.assertGreater(words, 0)
        self.assertEqual(cov, 0.0)
        self.assertEqual(contradicted, ["free", "offline"])
        self.assertEqual(missing, [])

        # German & French negation checks
        de_contra = "Der Kurs ist nicht kostenlos und findet ohne Buergerhaus statt."
        _, de_cov, _, de_bad = evaluate_summary(
            de_contra, ["kostenlos", "Buergerhaus"], source_text="Der Kurs ist kostenlos im Buergerhaus."
        )
        self.assertEqual(de_cov, 0.0)
        self.assertEqual(len(de_bad), 2)

    def test_manual_template_never_gets_fake_100_pass(self):
        """Regression test for Finding 4.2: manual_template is unverified and must not pass."""
        summary = run_drill(
            DrillConfig(
                pack_path=self.en_pack,
                primary_mode="simulate",
                disruption="outage",
                fallback_mode="manual_template",
                db_path=self.db_path,
                report_path=self.report_path,
                staff_hourly_rate_usd=30.0,
            )
        )
        self.assertEqual(summary.fallback_passed, 0)
        self.assertEqual(summary.estimated_only_cases, 3)
        for r in summary.results:
            self.assertEqual(r.fallback_status, "NOT_TESTED_ESTIMATED")
            self.assertIsNone(r.fallback_concept_coverage)
            self.assertFalse(r.fallback_passed)
            self.assertGreater(r.fallback_labor_cost_usd, 0.0)

    def test_negative_manual_timing_rejected(self):
        """Regression test for Finding 4.5: negative elapsed seconds must raise ValueError."""
        with self.assertRaises(ValueError):
            run_drill(
                DrillConfig(
                    pack_path=self.multi_pack,
                    primary_mode="simulate",
                    disruption="outage",
                    fallback_mode="manual_interactive",
                    db_path=self.db_path,
                    report_path=self.report_path,
                    manual_responses={
                        "DE-001": ("Kostenlosen Kurs ab 14. November im Buergerhaus, Anmeldung bis 8. November.", -5.0),
                        "FR-001": ("Atelier gratuit des le 3 decembre, hors ligne, inscription 28 novembre.", 10.0),
                    },
                )
            )

    def test_multilingual_offline_and_manual_interactive_with_human_review(self):
        manual_answers = {
            "DE-001": ("Kostenlosen Kurs ab 14. November im Buergerhaus, Anmeldung bis 8. November.", 9.2),
            "FR-001": ("Atelier gratuit des le 3 decembre, supports hors ligne, inscription avant le 28 novembre.", 10.5),
        }
        summary = run_drill(
            DrillConfig(
                pack_path=self.multi_pack,
                primary_mode="simulate",
                disruption="deprecation",
                fallback_mode="manual_interactive",
                db_path=self.db_path,
                report_path=self.report_path,
                manual_responses=manual_answers,
                failover_overhead_sec=1.5,
                staff_hourly_rate_usd=25.0,
            )
        )
        self.assertEqual(summary.fallback_passed, 2)
        self.assertEqual(summary.results[0].fallback_recovery_sec, 10.7)
        self.assertGreater(summary.results[0].fallback_labor_cost_usd, 0.0)

        # Record structured human verification rubric (Section 5)
        rev = record_human_review(
            db_path=self.db_path,
            run_id=summary.run_id,
            case_id="DE-001",
            task_completed=True,
            factual_fidelity_score=5,
            contradictions_observed=0,
            unsupported_claims_observed=0,
            human_agency_action="approved",
            reviewer_role="Community Coordinator",
            route="fallback", output_sha256=summary.results[0].fallback_output_sha256,
        )
        self.assertEqual(rev["factual_fidelity_score"], 5)
        reviews = get_human_reviews(self.db_path, summary.run_id)
        self.assertEqual(len(reviews), 1)

    def test_external_api_requires_confirmation_gate(self):
        """Regression test for Finding 4.3: non-localhost API calls require explicit consent."""
        summary = run_drill(
            DrillConfig(
                pack_path=self.en_pack,
                primary_mode="openai_compatible",
                disruption="none",
                fallback_mode="local_extractive",
                db_path=self.db_path,
                report_path=self.report_path,
                primary_endpoint=EndpointConfig(url="https://api.example.org/v1/chat/completions", model="gpt-test"),
                confirm_external_transmission=False,
            )
        )
        self.assertEqual(summary.primary_passed, 0)
        self.assertIn("External API transmission blocked", summary.results[0].primary_error)

    def test_live_http_drift_compare_pack_mismatch_and_governance_export(self):
        server = HTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}/v1/chat/completions"
            ep = EndpointConfig(
                url=url,
                model="mock-edu-model",
                api_key_env="",
                cost_per_1k_input_usd=0.001,
                cost_per_1k_output_usd=0.002,
            )

            MockOpenAIHandler.mode = "ok"
            run1 = run_drill(
                DrillConfig(
                    pack_path=self.en_pack,
                    primary_mode="openai_compatible",
                    disruption="none",
                    fallback_mode="local_extractive",
                    db_path=self.db_path,
                    report_path=self.report_path,
                    primary_endpoint=ep,
                )
            )
            self.assertEqual(run1.primary_passed, 3)

            MockOpenAIHandler.mode = "silent_drift"
            run2 = run_drill(
                DrillConfig(
                    pack_path=self.en_pack,
                    primary_mode="openai_compatible",
                    disruption="none",
                    fallback_mode="local_extractive",
                    db_path=self.db_path,
                    report_path=self.report_path,
                    primary_endpoint=ep,
                )
            )
            self.assertEqual(run2.primary_passed, 0)

            # Run on a different pack (multilingual) and verify compare_runs blocks mismatched hashes by default
            run_other_pack = run_drill(
                DrillConfig(
                    pack_path=self.multi_pack,
                    primary_mode="simulate",
                    disruption="outage",
                    fallback_mode="local_extractive",
                    db_path=self.db_path,
                    report_path=self.report_path,
                )
            )
            with self.assertRaises(ValueError):
                compare_runs(self.db_path, run1.run_id, run_other_pack.run_id)

            history = list_runs(self.db_path)
            self.assertEqual(len(history), 3)

            diff = compare_runs(self.db_path, run1.run_id, run2.run_id)
            self.assertEqual(diff["regression_count"], 3)
            self.assertIn("PRIMARY_REGRESSION", diff["markdown"])

            # Governance enforcement (Finding 4.4): blocked when share_anonymized_summary is false
            export_path = Path(self.tmp.name) / "shared.json"
            with self.assertRaises(ValueError):
                export_anonymized_summary(self.db_path, run2.run_id, export_path, allow_override_governance=False)

            # Allowed when explicitly overridden; raw pack_id, case_id, URLs, and model names must be stripped
            bundle = export_anonymized_summary(
                self.db_path, run2.run_id, export_path, allow_override_governance=True,
                override_reason="Synthetic test export", authorized_role="Test coordinator"
            )
            raw_export = export_path.read_text(encoding="utf-8")
            self.assertEqual(bundle["disclosure_level"], "reduced_disclosure_sanitized")
            self.assertNotIn("127.0.0.1", raw_export)
            self.assertNotIn("mock-edu-model", raw_export)
            self.assertNotIn("edu-public-summary-en-v01", raw_export)
            self.assertNotIn("EDU-001", raw_export)
            self.assertIn("pack_pseudonym", bundle)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
