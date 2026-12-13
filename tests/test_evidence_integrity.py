"""Targeted v0.1.0 regression tests. No real credentials or external services."""
import json
import os
import sqlite3
from contextlib import closing
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from continuity_drill import (DrillConfig, EndpointConfig, evaluate_summary, run_drill,
    get_review_evidence, record_human_review, load_run_by_id, get_human_reviews,
    review_statistics, export_anonymized_summary, validate_endpoint, call_openai_compatible_endpoint,
    compare_runs, text_sha256)


class EvidenceIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / 'records.db'
        self.pack = ROOT / 'examples' / 'edu_summary_drill_pack.json'

    def tearDown(self):
        self.tmp.cleanup()

    def run_case(self, **kw):
        options = dict(pack_path=self.pack, db_path=self.db, report_path=self.root / 'report.md')
        options.update(kw)
        return run_drill(DrillConfig(**options))

    def review(self, summary, route='fallback', case='EDU-001', **kw):
        ev = get_review_evidence(self.db, summary.run_id, case, route)
        options = dict(db_path=self.db, run_id=summary.run_id, case_id=case, route=route,
                       output_sha256=ev['output_sha256'], task_completed=True, factual_fidelity_score=5)
        options.update(kw)
        return record_human_review(**options)

    def export(self, summary):
        return export_anonymized_summary(self.db, summary.run_id, self.root/'share.json', True,
                                          'Synthetic evaluation', 'Test coordinator')

    def test_mixed_post_negation_and_not_only(self):
        src = 'The workshop is free. Offline access is provided.'
        concepts = ['free', 'offline access']
        for text, expected in [
            ('The workshop is free. The workshop is not free. Offline access is provided.', .5),
            ('The workshop is free and offline access is not available.', .5),
            ('The workshop is not only free but also provides offline access.', 1),
            ('The workshop is NOT free and there is NO offline access.', 0),
            ('The workshop is free and offline access is available.', 1),
        ]:
            with self.subTest(text=text):
                _, coverage, _, _ = evaluate_summary(text, concepts, src)
                self.assertEqual(coverage, expected)
        self.assertEqual(evaluate_summary('Der Kurs ist kostenlos. Kostenlos ist er nicht.', ['kostenlos'], 'Der Kurs ist kostenlos.')[1], 0)
        self.assertEqual(evaluate_summary('Les supports hors ligne ne sont pas disponibles.', ['hors ligne'], 'Les supports hors ligne sont disponibles.')[1], 0)

    def test_empty_primary_and_manual_cannot_pass_zero_threshold(self):
        data = json.loads(self.pack.read_text()); data['acceptance_thresholds']['min_required_concept_coverage'] = 0
        data['acceptance_thresholds']['max_recovery_seconds'] = 999
        pack = self.root/'zero.json'; pack.write_text(json.dumps(data))
        answers = {c['case_id']: ('   ', 1) for c in data['cases']}
        with patch('continuity_drill.run_primary_route', return_value=('', None, .01, 0, 'none', 'SIMULATED_BASELINE')):
            result = self.run_case(pack_path=pack, fallback_mode='manual_interactive', manual_responses=answers)
        self.assertEqual((result.primary_passed, result.fallback_passed), (0,0))
        self.assertTrue(all(not r.fallback_task_completed and not r.primary_task_completed for r in result.results))
        with self.assertRaises(ValueError):
            get_review_evidence(self.db, result.run_id, 'EDU-001', 'fallback')

    def test_exact_route_evidence_hashes_and_config(self):
        result = self.run_case(disruption='none')
        run = load_run_by_id(self.db, result.run_id)
        self.assertEqual(run['metadata']['tool_version'], '0.1.0')
        self.assertTrue(run['metadata']['evaluation_version'])
        for route in ['primary','fallback']:
            ev = get_review_evidence(self.db, result.run_id, 'EDU-001', route)
            self.assertEqual(ev['source_sha256'], text_sha256(ev['source_text']))
            self.assertEqual(ev['output_sha256'], text_sha256(ev['output_text']))
            self.assertEqual(ev['source_text'], json.loads(self.pack.read_text())['cases'][0]['text'])
            rev = self.review(result, route)
            self.assertEqual(rev['route'], route); self.assertEqual(rev['output_sha256'], ev['output_sha256'])
        with self.assertRaises(ValueError):
            self.review(result, output_sha256='wrong')
        with self.assertRaises(ValueError):
            self.review(result, task_completed=False)
        with self.assertRaises(ValueError):
            self.review(result, contradictions_observed=1)

    def test_tampered_output_cannot_be_reviewed_or_counted(self):
        result = self.run_case(); self.review(result)
        run = load_run_by_id(self.db, result.run_id)
        run['results'][0]['fallback_output_text'] += ' changed'
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute('UPDATE drill_runs SET results_json=? WHERE run_id=?', (json.dumps(run['results']), result.run_id))
        with self.assertRaises(ValueError):
            get_review_evidence(self.db, result.run_id, 'EDU-001', 'fallback')
        self.assertEqual(self.export(result)['aggregate_metrics']['human_verified_routes'], 0)

    def test_hash_only_and_estimated_runs_not_reviewable(self):
        for kwargs in [dict(retain_evidence_text=False), dict(fallback_mode='manual_template')]:
            result = self.run_case(**kwargs)
            with self.assertRaises(ValueError):
                get_review_evidence(self.db, result.run_id, 'EDU-001', 'fallback')
            with self.assertRaises(ValueError):
                record_human_review(self.db, result.run_id, 'EDU-001', True, 5, output_sha256='fake')
        self.assertIsNone(load_run_by_id(self.db, result.run_id)['results'][0]['fallback_output_text'])

    def test_review_event_counts_and_latest_decision(self):
        result = self.run_case()
        for _ in range(3): self.review(result)
        self.review(result, human_agency_action='rejected', factual_fidelity_score=2)
        agg = self.export(result)['aggregate_metrics']
        self.assertEqual(agg['review_events'], 4)
        self.assertEqual(agg['distinct_reviewed_cases'], 1)
        self.assertEqual(agg['rejected_cases'], 1)
        self.assertEqual(agg['human_verified_routes'], 0)
        self.assertEqual(agg['unreviewed_cases'], 2)
        self.review(result)
        agg = self.export(result)['aggregate_metrics']
        self.assertEqual(agg['approved_cases_all_reviewable_routes'], 1)
        self.assertEqual(agg['human_verified_routes'], 1)
        self.assertEqual(agg['rejected_cases'], 0)

    def test_review_decisions_do_not_overwrite_screening(self):
        result = self.run_case()
        self.review(result, human_agency_action='corrected', factual_fidelity_score=3, notes='Correction required')
        exp = self.export(result)
        self.assertEqual(exp['case_outcomes'][0]['fallback_human_review_status'], 'CORRECTION_REQUIRED')
        self.assertTrue(exp['case_outcomes'][0]['fallback_passed'])
        self.assertEqual(exp['aggregate_metrics']['human_verified_routes'], 0)
        self.assertNotIn('verified_fallback_pass_count', exp['aggregate_metrics'])
        self.assertNotIn('READY —', result.report_markdown)

    def test_timing_separation(self):
        estimated = self.run_case(fallback_mode='manual_template', failover_overhead_sec=2)
        agg = self.export(estimated)['aggregate_metrics']
        self.assertEqual(agg['avg_fallback_estimated_execution_sec'], 240)
        self.assertIsNone(agg['avg_fallback_measured_execution_sec'])
        self.assertIsNone(agg['avg_fallback_measured_end_to_end_sec'])
        self.assertEqual(agg['avg_fallback_estimated_switching_sec'], 2)
        self.assertEqual(agg['avg_fallback_modelled_recovery_sec'], 242)
        self.assertNotIn('avg_fallback_recovery_sec', agg)
        measured = self.run_case(failover_overhead_sec=2)
        agg = self.export(measured)['aggregate_metrics']
        self.assertIsNotNone(agg['avg_fallback_measured_execution_sec'])
        self.assertIsNone(agg['avg_fallback_estimated_execution_sec'])
        self.assertIsNone(agg['avg_fallback_measured_end_to_end_sec'])
        answers = {c['case_id']: ('free test summary', 3) for c in json.loads(self.pack.read_text())['cases']}
        reported = self.run_case(fallback_mode='manual_interactive', manual_responses=answers)
        self.assertEqual(reported.results[0].fallback_reported_execution_sec, 3)
        self.assertIsNone(reported.results[0].fallback_measured_execution_sec)

    def test_export_requires_audited_override_and_no_raw_evidence(self):
        result = self.run_case(); self.review(result, notes='REVIEW_NOTES_PRIVATE')
        with self.assertRaises(ValueError):
            export_anonymized_summary(self.db, result.run_id, self.root/'share.json', True)
        exp = self.export(result)
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute('SELECT authorized_role, reason FROM export_audit').fetchone(), ('Test coordinator','Synthetic evaluation'))
        serialized = json.dumps(exp)
        for secret in ['REVIEW_NOTES_PRIVATE','EDU-001','Test coordinator','Regional Adult Learning Center', result.results[0].fallback_output_sha256]:
            self.assertNotIn(secret, serialized)
        self.assertTrue(exp['governance_override_used'])

    def test_endpoint_config_rejects_bad_values(self):
        for kwargs in [dict(cost_per_1k_input_usd=-1), dict(cost_per_1k_output_usd=float('nan')),
                       dict(timeout_sec=0), dict(cost_per_1k_input_usd=float('inf')),
                       dict(url='http://example.org/v1'), dict(url='file:///tmp/x'),
                       dict(url='https://user:password@example.org/v1'), dict(url='https://example.org/v1?key=x')]:
            options = dict(url='https://example.org/v1', model='test'); options.update(kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                validate_endpoint(EndpointConfig(**options))

    def test_redirect_never_forwards_auth_or_document(self):
        class Handler(BaseHTTPRequestHandler):
            hits = []
            def log_message(self, *args): pass
            def do_POST(self):
                self.hits.append(self.path)
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(307); self.send_header('Location', '/destination'); self.end_headers()
        server = HTTPServer(('127.0.0.1',0), Handler)
        t=threading.Thread(target=server.serve_forever, daemon=True); t.start()
        try:
            with patch.dict(os.environ, {'TEST_DRILL_KEY':'synthetic-test-key'}):
                result = call_openai_compatible_endpoint('Synthetic test document', 30,
                         EndpointConfig(url=f'http://127.0.0.1:{server.server_port}/start', model='test', api_key_env='TEST_DRILL_KEY'))
            self.assertEqual(Handler.hits, ['/start']); self.assertIsNone(result[0]); self.assertIn('307',result[1])
        finally:
            server.shutdown(); server.server_close(); t.join()

    def test_compare_discloses_configuration_changes(self):
        one = self.run_case(disruption='none'); two = self.run_case(disruption='outage')
        comparison = compare_runs(self.db, one.run_id, two.run_id)
        self.assertIn('configuration changed', comparison['markdown'])
        self.assertIn('evaluation polarity-screen-2', comparison['markdown'])

    def test_legacy_database_migration_preserves_unbound_review(self):
        # Reconstruct the v0.3.1 table layout, then load it with the updated code.
        original = self.run_case()
        run = load_run_by_id(self.db, original.run_id)
        with closing(sqlite3.connect(self.db)) as c, c:
            for field in ("metadata_json",):
                c.execute(f"ALTER TABLE drill_runs DROP COLUMN {field}")
            for field in ("route", "output_sha256", "source_sha256", "review_status"):
                c.execute(f"ALTER TABLE human_reviews DROP COLUMN {field}")
            for row in run["results"]:
                for field in list(row):
                    if field in ("source_text", "source_sha256") or "_output_" in field or "_task_completed" in field:
                        del row[field]
            c.execute("UPDATE drill_runs SET results_json=? WHERE run_id=?", (json.dumps(run["results"]),original.run_id))
            c.execute("INSERT INTO human_reviews VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ("legacy",original.run_id,"EDU-001","2026-01-01T00:00:00Z","Coordinator",1,5,0,0,"","approved","legacy"))
        agg = self.export(original)["aggregate_metrics"]
        self.assertEqual(agg["review_events"],1)
        self.assertEqual(agg["human_verified_routes"],0)
        self.assertEqual(agg["distinct_reviewed_cases"],0)
        with self.assertRaises(ValueError):
            get_review_evidence(self.db, original.run_id,"EDU-001","fallback")

    def test_all_scenarios_and_multilingual_offline(self):
        for scenario in ['none','outage','deprecation','silent_drift','price_spike']:
            with self.subTest(scenario=scenario):
                result = self.run_case(disruption=scenario)
                self.assertEqual(result.primary_passed, 3 if scenario=='none' else 0)
                self.assertEqual(result.fallback_passed, 3)
        result = self.run_case(pack_path=ROOT/'examples'/'multilingual_de_fr_drill_pack.json')
        self.assertEqual(result.fallback_passed, 2)

if __name__ == '__main__': unittest.main()
