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
    export_anonymized_summary,
    list_runs,
    load_and_validate_pack,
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

    def test_pack_validation_passes_examples_and_rejects_private(self):
        pack_en, _ = load_and_validate_pack(self.en_pack)
        self.assertEqual(len(pack_en["cases"]), 3)
        pack_multi, _ = load_and_validate_pack(self.multi_pack)
        self.assertEqual(len(pack_multi["cases"]), 2)

        bad_pack = dict(pack_en)
        bad_pack["data_classification"] = "confidential"
        errors = validate_pack(bad_pack)
        self.assertTrue(any("data_classification" in e for e in errors))

    def test_multilingual_offline_fallback(self):
        summary = run_drill(
            DrillConfig(
                pack_path=self.multi_pack,
                primary_mode="simulate",
                disruption="outage",
                fallback_mode="local_extractive",
                db_path=self.db_path,
                report_path=self.report_path,
            )
        )
        self.assertEqual(summary.total_cases, 2)
        self.assertEqual(summary.primary_passed, 0)
        self.assertEqual(summary.fallback_passed, 2)

    def test_manual_interactive_scoring(self):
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
            )
        )
        self.assertEqual(summary.fallback_passed, 2)

    def test_live_http_drift_compare_and_anonymized_export(self):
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

            # Run 1: healthy live baseline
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

            # Run 2: silent quality drift on live endpoint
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

            # Verify history & drift comparison catches regressions
            history = list_runs(self.db_path)
            self.assertEqual(len(history), 2)

            diff = compare_runs(self.db_path, run1.run_id, run2.run_id)
            self.assertEqual(diff["regression_count"], 3)
            self.assertIn("PRIMARY_REGRESSION", diff["markdown"])

            # Verify anonymized export strips local paths & endpoint URLs
            export_path = Path(self.tmp.name) / "shared.json"
            bundle = export_anonymized_summary(self.db_path, run2.run_id, export_path)
            raw_export = export_path.read_text(encoding="utf-8")
            self.assertTrue(bundle["anonymized"])
            self.assertNotIn("127.0.0.1", raw_export)
            self.assertNotIn("mock-edu-model", raw_export)
            self.assertEqual(bundle["aggregate_metrics"]["primary_pass_count"], 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
