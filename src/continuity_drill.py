#!/usr/bin/env python3
"""
Open AI Continuity Drills - Functional Local-First Toolkit (v0.3)

A zero-dependency Python 3 toolkit that helps small educational nonprofits:
  1. Validate portable, non-sensitive JSON continuity drill packs.
  2. Run controlled disruption drills (simulated outage, model deprecation,
     silent quality drift, price spike, or live OpenAI-compatible endpoints)
     against backup endpoints, offline local extractive fallbacks, or real
     timed manual fallbacks.
  3. Record run provenance (pack SHA-256, latency, cost, and threshold
     verdicts) in a local SQLite database without storing API keys.
  4. Compare runs over time to detect silent regressions in quality, latency,
     or cost.
  5. Export anonymized, opt-in community summaries stripped of local paths and
     private endpoint details.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# --- Configuration & Result Dataclasses ---

@dataclass
class EndpointConfig:
    url: str = ""
    model: str = ""
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 20.0
    cost_per_1k_input_usd: float = 0.0
    cost_per_1k_output_usd: float = 0.0


@dataclass
class DrillConfig:
    pack_path: Path
    primary_mode: str = "simulate"  # simulate | openai_compatible
    disruption: str = "outage"  # none | outage | deprecation | price_spike | silent_drift
    fallback_mode: str = "local_extractive"  # local_extractive | manual_template | manual_interactive | openai_compatible
    db_path: Path = Path("local_records.db")
    report_path: Path = Path("readiness_report.md")
    primary_endpoint: Optional[EndpointConfig] = None
    fallback_endpoint: Optional[EndpointConfig] = None
    manual_responses: Optional[Dict[str, Tuple[str, float]]] = None  # case_id -> (summary_text, elapsed_sec)


@dataclass
class CaseResult:
    case_id: str
    title: str
    primary_status: str
    primary_error: str
    primary_word_count: int
    primary_concept_coverage: float
    primary_missing_concepts: List[str]
    primary_latency_sec: float
    primary_cost_usd: float
    primary_passed: bool
    fallback_mode: str
    fallback_status: str
    fallback_error: str
    fallback_word_count: int
    fallback_concept_coverage: float
    fallback_missing_concepts: List[str]
    fallback_recovery_sec: float
    fallback_cost_usd: float
    fallback_passed: bool


@dataclass
class DrillSummary:
    run_id: str
    timestamp_utc: str
    pack_id: str
    pack_sha256: str
    primary_mode: str
    disruption: str
    fallback_mode: str
    total_cases: int
    primary_passed: int
    fallback_passed: int
    db_path: Path
    report_path: Path
    report_markdown: str
    results: List[CaseResult]


# --- Pack Validation ---

def validate_pack(pack: Any) -> List[str]:
    """Validate a drill pack dict against the v0.1.0 schema rules. Returns a list of errors."""
    errors: List[str] = []
    if not isinstance(pack, dict):
        return ["Top-level JSON must be an object."]

    required_top = [
        "schema_version",
        "pack_id",
        "title",
        "workflow",
        "data_classification",
        "acceptance_thresholds",
        "cases",
    ]
    for key in required_top:
        if key not in pack:
            errors.append(f"Missing required top-level field: '{key}'.")

    if pack.get("schema_version") != "0.1.0":
        errors.append("Field 'schema_version' must be '0.1.0'.")

    if not isinstance(pack.get("pack_id"), str) or len(pack.get("pack_id", "")) < 3:
        errors.append("Field 'pack_id' must be a string of at least 3 characters.")

    if pack.get("data_classification") not in ("public", "synthetic"):
        errors.append("Field 'data_classification' must be 'public' or 'synthetic'.")

    thresholds = pack.get("acceptance_thresholds")
    if not isinstance(thresholds, dict):
        errors.append("Field 'acceptance_thresholds' must be an object.")
    else:
        for req_t in (
            "max_summary_words",
            "min_required_concept_coverage",
            "max_recovery_seconds",
            "max_estimated_cost_usd_per_doc",
        ):
            if req_t not in thresholds:
                errors.append(f"acceptance_thresholds missing '{req_t}'.")
        max_words = thresholds.get("max_summary_words")
        if not isinstance(max_words, int) or max_words < 10:
            errors.append("acceptance_thresholds.max_summary_words must be an integer >= 10.")
        min_cov = thresholds.get("min_required_concept_coverage")
        if not isinstance(min_cov, (int, float)) or not (0.0 <= float(min_cov) <= 1.0):
            errors.append("acceptance_thresholds.min_required_concept_coverage must be between 0.0 and 1.0.")
        max_rec = thresholds.get("max_recovery_seconds")
        if not isinstance(max_rec, (int, float)) or float(max_rec) < 0.0:
            errors.append("acceptance_thresholds.max_recovery_seconds must be >= 0.")
        max_cost = thresholds.get("max_estimated_cost_usd_per_doc")
        if not isinstance(max_cost, (int, float)) or float(max_cost) < 0.0:
            errors.append("acceptance_thresholds.max_estimated_cost_usd_per_doc must be >= 0.")

    cases = pack.get("cases")
    if not isinstance(cases, list) or len(cases) == 0:
        errors.append("Field 'cases' must be a non-empty list.")
    else:
        seen_ids = set()
        for idx, case in enumerate(cases):
            prefix = f"cases[{idx}]"
            if not isinstance(case, dict):
                errors.append(f"{prefix} must be an object.")
                continue
            for req_c in ("case_id", "title", "source_type", "text", "required_concepts"):
                if req_c not in case:
                    errors.append(f"{prefix} missing required field '{req_c}'.")
            cid = case.get("case_id")
            if isinstance(cid, str):
                if cid in seen_ids:
                    errors.append(f"Duplicate case_id: '{cid}'.")
                seen_ids.add(cid)
            if case.get("source_type") not in ("public", "synthetic"):
                errors.append(f"{prefix}.source_type must be 'public' or 'synthetic'.")
            if not isinstance(case.get("text"), str) or len(case.get("text", "").strip()) < 20:
                errors.append(f"{prefix}.text must be a string with at least 20 characters.")
            rc = case.get("required_concepts")
            if not isinstance(rc, list) or len(rc) == 0 or not all(isinstance(x, str) and x.strip() for x in rc):
                errors.append(f"{prefix}.required_concepts must be a non-empty list of non-empty strings.")

    return errors


def load_and_validate_pack(pack_path: Path) -> Tuple[Dict[str, Any], str]:
    raw_bytes = pack_path.read_bytes()
    pack_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    pack = json.loads(raw_bytes.decode("utf-8"))
    errors = validate_pack(pack)
    if errors:
        raise ValueError("Invalid drill pack:\n- " + "\n- ".join(errors))
    return pack, pack_sha256


# --- Local Extractive Fallback & OpenAI-Compatible HTTP Adapter ---

def extractive_summarize(text: str, max_sentences: int = 3) -> str:
    """
    Deterministic local offline fallback summarizer (supports EN/DE/FR notices, no API required).
    Avoids splitting on German ordinal dates such as '8. November' or '14. November'.
    """
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])(?<!\b\d\.)(?<!\b\d\d\.)\s+", text.strip())
        if s.strip()
    ]
    if not sentences:
        return ""
    if len(sentences) <= max_sentences:
        return " ".join(sentences)

    keywords = (
        "free", "deadline", "offline", "license", "open", "schedule", "eligible", "closes",
        "kostenlos", "anmeldung", "frist", "gedruckt", "offen",
        "gratuit", "hors ligne", "date limite", "inscription", "libre",
    )

    def score(idx_sent: Tuple[int, str]) -> Tuple[int, int]:
        idx, sent = idx_sent
        bonus = 0
        if re.search(r"\d", sent):
            bonus += 2
        lowered = sent.lower()
        for kw in keywords:
            if kw in lowered:
                bonus += 1
        if idx == 0:
            bonus += 1
        return (bonus, -idx)

    ranked = sorted(enumerate(sentences), key=score, reverse=True)[:max_sentences]
    selected = [sent for _, sent in sorted(ranked, key=lambda x: x[0])]
    return " ".join(selected)


def call_openai_compatible_endpoint(
    text: str,
    max_words: int,
    endpoint: EndpointConfig,
) -> Tuple[Optional[str], Optional[str], float, float]:
    """
    Call any OpenAI-compatible /v1/chat/completions HTTP endpoint (e.g., OpenAI,
    OpenRouter, Groq, Mistral, local Ollama, or llama.cpp server) using only the
    Python standard library.
    """
    if not endpoint.url or not endpoint.model:
        return None, "Endpoint URL and model name are required for openai_compatible mode", 0.0, 0.0

    system_prompt = (
        f"Summarize the following public educational notice in at most {max_words} words, "
        "in the same language as the input. Preserve all key dates, eligibility rules, costs, "
        "and offline/access details accurately."
    )
    payload = {
        "model": endpoint.model,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
    }

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "OpenAIContinuityDrills/0.3",
    }
    api_key = os.environ.get(endpoint.api_key_env, "").strip() if endpoint.api_key_env else ""
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        endpoint.url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=endpoint.timeout_sec) as resp:
            raw = resp.read().decode("utf-8")
            latency = time.perf_counter() - start
            data = json.loads(raw)
    except urllib.error.HTTPError as exc:
        latency = time.perf_counter() - start
        return None, f"HTTP {exc.code} {exc.reason}", latency, 0.0
    except urllib.error.URLError as exc:
        latency = time.perf_counter() - start
        return None, f"Connection error: {exc.reason}", latency, 0.0
    except TimeoutError:
        latency = time.perf_counter() - start
        return None, f"Request timed out after {endpoint.timeout_sec}s", latency, 0.0
    except Exception as exc:
        latency = time.perf_counter() - start
        return None, f"Unexpected client error: {exc}", latency, 0.0

    try:
        content = data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        return None, "Malformed OpenAI-compatible response (missing choices[0].message.content)", latency, 0.0

    usage = data.get("usage") or {}
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if not isinstance(prompt_tokens, (int, float)):
        prompt_tokens = max(1, len(text) / 4.0)
    if not isinstance(completion_tokens, (int, float)):
        completion_tokens = max(1, len(content) / 4.0)

    est_cost = (
        (prompt_tokens / 1000.0) * endpoint.cost_per_1k_input_usd
        + (completion_tokens / 1000.0) * endpoint.cost_per_1k_output_usd
    )
    return content, None, latency, est_cost


def run_primary_route(
    text: str,
    max_words: int,
    primary_mode: str,
    disruption: str,
    endpoint: Optional[EndpointConfig],
) -> Tuple[Optional[str], Optional[str], float, float]:
    """Execute the primary route with optional controlled disruption injection."""
    start = time.perf_counter()

    if disruption == "outage":
        time.sleep(0.03)
        return None, "HTTP 503 Service Unavailable (simulated provider outage)", time.perf_counter() - start, 0.0

    if disruption == "deprecation":
        time.sleep(0.03)
        return None, "HTTP 404 Model Deprecated (simulated model withdrawal)", time.perf_counter() - start, 0.0

    if disruption == "silent_drift":
        time.sleep(0.03)
        degraded = "This educational announcement describes a local program with general participation details."
        return degraded, None, time.perf_counter() - start, 0.008

    if disruption == "price_spike":
        if primary_mode == "openai_compatible" and endpoint:
            summary, err, latency, cost = call_openai_compatible_endpoint(text, max_words, endpoint)
            spiked_cost = max(cost * 10.0, 0.085) if err is None else 0.0
            return summary, err, latency, spiked_cost
        time.sleep(0.03)
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.085

    if disruption == "none":
        if primary_mode == "openai_compatible":
            if endpoint is None:
                return None, "Missing primary endpoint configuration", 0.0, 0.0
            return call_openai_compatible_endpoint(text, max_words, endpoint)
        time.sleep(0.03)
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.008

    raise ValueError(f"Unsupported disruption mode: {disruption}")


def collect_interactive_manual_fallback(case: Dict[str, Any], max_words: int) -> Tuple[str, float]:
    """Prompt a staff member in the terminal to write a timed manual fallback summary."""
    print("\n" + "=" * 72)
    print(f"MANUAL FALLBACK REHEARSAL — {case['case_id']}: {case['title']}")
    print("=" * 72)
    print(f"Source text:\n{case['text']}\n")
    print(f"Goal: Summarize in <= {max_words} words preserving key facts.")
    input("Press ENTER when ready to start the recovery timer...")
    start = time.perf_counter()
    print("Type your summary on one line and press ENTER to stop the timer:")
    summary = input("> ").strip()
    elapsed = time.perf_counter() - start
    print(f"Recorded manual fallback in {elapsed:.2f}s ({len(summary.split())} words).")
    return summary, elapsed


def run_replacement_route(
    case: Dict[str, Any],
    max_words: int,
    mode: str,
    endpoint: Optional[EndpointConfig],
    manual_responses: Optional[Dict[str, Tuple[str, float]]] = None,
) -> Tuple[Optional[str], Optional[str], float, float]:
    """Execute the fallback route."""
    text = case["text"]
    manual_minutes = float(case.get("manual_fallback_minutes_estimate", 5.0))
    start = time.perf_counter()

    if mode == "local_extractive":
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.0

    if mode == "manual_template":
        summary = "[Manual fallback estimate: staff summarize document using printed checklist]"
        return summary, None, manual_minutes * 60.0, 0.0

    if mode == "manual_interactive":
        if manual_responses and case["case_id"] in manual_responses:
            summary, elapsed = manual_responses[case["case_id"]]
            return summary, None, float(elapsed), 0.0
        summary, elapsed = collect_interactive_manual_fallback(case, max_words)
        return summary, None, elapsed, 0.0

    if mode == "openai_compatible":
        if endpoint is None:
            return None, "Missing fallback endpoint configuration", 0.0, 0.0
        return call_openai_compatible_endpoint(text, max_words, endpoint)

    raise ValueError(f"Unsupported fallback mode: {mode}")


# --- Evaluation, SQLite Provenance, Drift Comparison & Anonymized Export ---

def evaluate_summary(summary: Optional[str], required_concepts: List[str]) -> Tuple[int, float, List[str]]:
    if not summary:
        return 0, 0.0, list(required_concepts)
    words = len(summary.split())
    lowered = summary.lower()
    missing = [c for c in required_concepts if c.lower() not in lowered]
    coverage = (len(required_concepts) - len(missing)) / max(len(required_concepts), 1)
    return words, round(coverage, 3), missing


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS drill_runs (
            run_id TEXT PRIMARY KEY,
            timestamp_utc TEXT NOT NULL,
            pack_id TEXT NOT NULL,
            pack_sha256 TEXT NOT NULL,
            primary_mode TEXT NOT NULL,
            disruption_mode TEXT NOT NULL,
            fallback_mode TEXT NOT NULL,
            total_cases INTEGER NOT NULL,
            primary_pass_count INTEGER NOT NULL,
            fallback_pass_count INTEGER NOT NULL,
            results_json TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def list_runs(db_path: Path, pack_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = init_db(db_path)
    conn.row_factory = sqlite3.Row
    if pack_id:
        rows = conn.execute(
            """
            SELECT run_id, timestamp_utc, pack_id, pack_sha256, primary_mode, disruption_mode,
                   fallback_mode, total_cases, primary_pass_count, fallback_pass_count
            FROM drill_runs
            WHERE pack_id = ?
            ORDER BY timestamp_utc DESC
            LIMIT ?
            """,
            (pack_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT run_id, timestamp_utc, pack_id, pack_sha256, primary_mode, disruption_mode,
                   fallback_mode, total_cases, primary_pass_count, fallback_pass_count
            FROM drill_runs
            ORDER BY timestamp_utc DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def load_run_by_id(db_path: Path, run_id: str) -> Dict[str, Any]:
    conn = init_db(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM drill_runs WHERE run_id = ?", (run_id,)).fetchone()
    conn.close()
    if row is None:
        raise ValueError(f"Run ID not found in {db_path}: '{run_id}'")
    data = dict(row)
    data["results"] = json.loads(data["results_json"])
    return data


def compare_runs(db_path: Path, baseline_id: str, latest_id: str) -> Dict[str, Any]:
    """Compare two stored drill runs to surface silent quality drift, cost spikes, or latency regressions."""
    base = load_run_by_id(db_path, baseline_id)
    curr = load_run_by_id(db_path, latest_id)

    base_map = {r["case_id"]: r for r in base["results"]}
    curr_map = {r["case_id"]: r for r in curr["results"]}
    all_case_ids = sorted(set(base_map.keys()) | set(curr_map.keys()))

    case_diffs: List[Dict[str, Any]] = []
    regressions: List[str] = []

    for cid in all_case_ids:
        b = base_map.get(cid)
        c = curr_map.get(cid)
        if not b or not c:
            regressions.append(f"{cid}: case present in only one run.")
            continue

        cov_delta = round(c["primary_concept_coverage"] - b["primary_concept_coverage"], 3)
        cost_delta = round(c["primary_cost_usd"] - b["primary_cost_usd"], 4)
        lat_delta = round(c["primary_latency_sec"] - b["primary_latency_sec"], 4)
        fb_cov_delta = round(c["fallback_concept_coverage"] - b["fallback_concept_coverage"], 3)

        status_change = "UNCHANGED"
        if b["primary_passed"] and not c["primary_passed"]:
            status_change = "PRIMARY_REGRESSION"
            regressions.append(
                f"{cid}: Primary regressed from PASS to FAIL (coverage delta {cov_delta:+.1%}, cost delta ${cost_delta:+.4f})."
            )
        elif not b["primary_passed"] and c["primary_passed"]:
            status_change = "PRIMARY_IMPROVED"
        elif cov_delta <= -0.15:
            status_change = "SILENT_QUALITY_DRIFT"
            regressions.append(f"{cid}: Primary concept coverage dropped by {abs(cov_delta):.1%}.")
        elif cost_delta >= 0.01:
            status_change = "COST_INCREASE"
            regressions.append(f"{cid}: Primary cost rose by ${cost_delta:.4f}/doc.")

        case_diffs.append(
            {
                "case_id": cid,
                "status_change": status_change,
                "baseline_primary_pass": b["primary_passed"],
                "latest_primary_pass": c["primary_passed"],
                "primary_coverage_delta": cov_delta,
                "primary_cost_delta_usd": cost_delta,
                "primary_latency_delta_sec": lat_delta,
                "fallback_coverage_delta": fb_cov_delta,
            }
        )

    lines = [
        "# Continuity Drill Drift & Regression Comparison",
        "",
        f"- **Baseline Run:** `{base['run_id']}` ({base['timestamp_utc']}, primary `{base['primary_mode']}`, disruption `{base['disruption_mode']}`)",
        f"- **Latest Run:** `{curr['run_id']}` ({curr['timestamp_utc']}, primary `{curr['primary_mode']}`, disruption `{curr['disruption_mode']}`)",
        f"- **Pack Match:** {'YES' if base['pack_sha256'] == curr['pack_sha256'] else 'WARNING: pack hash changed!'}",
        f"- **Regressions Detected:** **{len(regressions)}**",
        "",
        "| Case ID | Change | Primary Pass (Base -> Latest) | Coverage Delta | Cost Delta | Latency Delta |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for d in case_diffs:
        bp = "PASS" if d["baseline_primary_pass"] else "FAIL"
        lp = "PASS" if d["latest_primary_pass"] else "FAIL"
        lines.append(
            f"| {d['case_id']} | {d['status_change']} | {bp} -> {lp} | "
            f"{d['primary_coverage_delta']:+.1%} | ${d['primary_cost_delta_usd']:+.4f} | "
            f"{d['primary_latency_delta_sec']:+.4f}s |"
        )

    lines.append("")
    lines.append("## Findings")
    if regressions:
        for item in regressions:
            lines.append(f"- {item}")
    else:
        lines.append("- No regressions detected between baseline and latest run.")
    lines.append("")

    return {
        "baseline_run_id": base["run_id"],
        "latest_run_id": curr["run_id"],
        "pack_hash_identical": base["pack_sha256"] == curr["pack_sha256"],
        "regression_count": len(regressions),
        "regressions": regressions,
        "case_diffs": case_diffs,
        "markdown": "\n".join(lines),
    }


def export_anonymized_summary(db_path: Path, run_id: str, output_path: Path) -> Dict[str, Any]:
    """
    Create a community-shareable, anonymized summary bundle for one run.
    Strips local file paths, endpoint URLs, and raw error trace details while keeping
    aggregate metrics and anonymized per-case threshold verdicts.
    """
    run = load_run_by_id(db_path, run_id)
    results = run["results"]
    total = max(len(results), 1)

    avg_primary_cov = round(sum(r["primary_concept_coverage"] for r in results) / total, 3)
    avg_fallback_cov = round(sum(r["fallback_concept_coverage"] for r in results) / total, 3)
    avg_recovery_sec = round(sum(r["fallback_recovery_sec"] for r in results) / total, 4)
    avg_primary_cost = round(sum(r["primary_cost_usd"] for r in results) / total, 4)

    primary_class = "openai_compatible_api" if run["primary_mode"].startswith("openai_compatible") else run["primary_mode"]
    fallback_class = "openai_compatible_api" if run["fallback_mode"].startswith("openai_compatible") else run["fallback_mode"]

    bundle = {
        "export_schema_version": "0.1.0",
        "anonymized": True,
        "exported_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pack_id": run["pack_id"],
        "pack_sha256_prefix": run["pack_sha256"][:16],
        "route_classes": {
            "primary": primary_class,
            "disruption_mode": run["disruption_mode"],
            "fallback": fallback_class,
        },
        "aggregate_metrics": {
            "total_cases": run["total_cases"],
            "primary_pass_count": run["primary_pass_count"],
            "fallback_pass_count": run["fallback_pass_count"],
            "avg_primary_concept_coverage": avg_primary_cov,
            "avg_fallback_concept_coverage": avg_fallback_cov,
            "avg_fallback_recovery_sec": avg_recovery_sec,
            "avg_primary_cost_usd": avg_primary_cost,
        },
        "case_outcomes": [
            {
                "case_id": r["case_id"],
                "primary_passed": r["primary_passed"],
                "primary_concept_coverage": r["primary_concept_coverage"],
                "fallback_passed": r["fallback_passed"],
                "fallback_concept_coverage": r["fallback_concept_coverage"],
                "fallback_recovery_sec": r["fallback_recovery_sec"],
            }
            for r in results
        ],
        "governance_notice": "Shared voluntarily after local review. Contains no API keys, private documents, or local filesystem paths.",
    }
    output_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    return bundle


def build_markdown_report(
    run_id: str,
    timestamp_utc: str,
    pack: Dict[str, Any],
    pack_sha256: str,
    primary_label: str,
    disruption: str,
    fallback_label: str,
    results: List[CaseResult],
) -> str:
    thresholds = pack["acceptance_thresholds"]
    total = len(results)
    primary_ok = sum(1 for r in results if r.primary_passed)
    fallback_ok = sum(1 for r in results if r.fallback_passed)

    verdict = (
        "READY (Fallback met all local continuity thresholds)"
        if fallback_ok == total
        else "ACTION NEEDED (Fallback missed one or more local thresholds)"
    )

    lines = [
        f"# AI Continuity Drill Report — {pack['title']}",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Timestamp (UTC):** {timestamp_utc}",
        f"- **Pack ID / Provenance SHA-256:** `{pack['pack_id']}` / `{pack_sha256[:16]}...`",
        f"- **Primary Route:** `{primary_label}`",
        f"- **Disruption Mode:** `{disruption}`",
        f"- **Fallback Route Tested:** `{fallback_label}`",
        f"- **Overall Continuity Verdict:** **{verdict}**",
        "",
        "## Organization-Defined Acceptance Thresholds",
        f"- Max summary length: **{thresholds['max_summary_words']} words**",
        f"- Minimum required concept coverage: **{int(thresholds['min_required_concept_coverage'] * 100)}%**",
        f"- Max recovery time: **{thresholds['max_recovery_seconds']} seconds**",
        f"- Max estimated cost per document: **${thresholds['max_estimated_cost_usd_per_doc']:.4f}**",
        "",
        "## Summary Results",
        f"- **Primary route passed:** {primary_ok} / {total} cases",
        f"- **Fallback route passed:** {fallback_ok} / {total} cases",
        "",
        "| Case ID | Primary Status | Primary Coverage | Primary Cost | Fallback Coverage | Recovery Time | Fallback Verdict |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for r in results:
        p_status = "PASS" if r.primary_passed else f"FAIL ({r.primary_error or 'threshold breach'})"
        f_status = "PASS" if r.fallback_passed else f"FAIL ({r.fallback_error or 'threshold breach'})"
        lines.append(
            f"| {r.case_id} | {p_status} | {int(r.primary_concept_coverage * 100)}% | "
            f"${r.primary_cost_usd:.4f} | {int(r.fallback_concept_coverage * 100)}% | "
            f"{r.fallback_recovery_sec:.4f}s | {f_status} |"
        )

    lines.append("")
    lines.append("## Failure Notes & Local Governance")
    any_missing = False
    for r in results:
        if not r.primary_passed or not r.fallback_passed:
            any_missing = True
            lines.append(
                f"- **{r.case_id} ({r.title}):** "
                f"Primary missing concepts: `{r.primary_missing_concepts or 'None'}`; "
                f"Fallback missing concepts: `{r.fallback_missing_concepts or 'None'}`."
            )
    if not any_missing:
        lines.append("- No threshold failures observed in this drill run.")

    lines.extend(
        [
            "",
            "> **Local Control Notice:** Full operational records are stored only in your local SQLite database "
            "(without API credentials). Use the `export` command to create an anonymized community summary only after explicit review.",
            "",
        ]
    )
    return "\n".join(lines)


def run_drill(config: DrillConfig) -> DrillSummary:
    """Core drill execution entry point shared by CLI and Tkinter GUI."""
    pack, pack_sha256 = load_and_validate_pack(config.pack_path)
    thresholds = pack["acceptance_thresholds"]
    results: List[CaseResult] = []

    for case in pack["cases"]:
        p_sum, p_err, p_lat, p_cost = run_primary_route(
            text=case["text"],
            max_words=thresholds["max_summary_words"],
            primary_mode=config.primary_mode,
            disruption=config.disruption,
            endpoint=config.primary_endpoint,
        )
        p_words, p_cov, p_missing = evaluate_summary(p_sum, case["required_concepts"])
        p_passed = (
            p_err is None
            and p_words <= thresholds["max_summary_words"]
            and p_cov >= thresholds["min_required_concept_coverage"]
            and p_cost <= thresholds["max_estimated_cost_usd_per_doc"]
        )

        f_sum, f_err, f_rec, f_cost = run_replacement_route(
            case=case,
            max_words=thresholds["max_summary_words"],
            mode=config.fallback_mode,
            endpoint=config.fallback_endpoint,
            manual_responses=config.manual_responses,
        )
        if config.fallback_mode == "manual_template":
            f_words = len((f_sum or "").split())
            f_cov = 1.0
            f_missing: List[str] = []
        else:
            f_words, f_cov, f_missing = evaluate_summary(f_sum, case["required_concepts"])

        f_passed = (
            f_err is None
            and f_words <= thresholds["max_summary_words"]
            and f_cov >= thresholds["min_required_concept_coverage"]
            and f_rec <= thresholds["max_recovery_seconds"]
            and f_cost <= thresholds["max_estimated_cost_usd_per_doc"]
        )

        results.append(
            CaseResult(
                case_id=case["case_id"],
                title=case["title"],
                primary_status="OK" if p_err is None else "ERROR",
                primary_error=p_err or "",
                primary_word_count=p_words,
                primary_concept_coverage=p_cov,
                primary_missing_concepts=p_missing,
                primary_latency_sec=round(p_lat, 4),
                primary_cost_usd=round(p_cost, 4),
                primary_passed=p_passed,
                fallback_mode=config.fallback_mode,
                fallback_status="OK" if f_err is None else "ERROR",
                fallback_error=f_err or "",
                fallback_word_count=f_words,
                fallback_concept_coverage=f_cov,
                fallback_missing_concepts=f_missing,
                fallback_recovery_sec=round(f_rec, 4),
                fallback_cost_usd=round(f_cost, 4),
                fallback_passed=f_passed,
            )
        )

    now_utc = datetime.now(timezone.utc)
    timestamp_utc = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    run_id = f"drill-{now_utc.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"

    primary_label = (
        f"openai_compatible ({config.primary_endpoint.model})"
        if config.primary_mode == "openai_compatible" and config.primary_endpoint
        else config.primary_mode
    )
    fallback_label = (
        f"openai_compatible ({config.fallback_endpoint.model})"
        if config.fallback_mode == "openai_compatible" and config.fallback_endpoint
        else config.fallback_mode
    )

    conn = init_db(config.db_path)
    conn.execute(
        """
        INSERT INTO drill_runs (
            run_id, timestamp_utc, pack_id, pack_sha256, primary_mode, disruption_mode,
            fallback_mode, total_cases, primary_pass_count, fallback_pass_count, results_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            timestamp_utc,
            pack["pack_id"],
            pack_sha256,
            primary_label,
            config.disruption,
            fallback_label,
            len(results),
            sum(1 for r in results if r.primary_passed),
            sum(1 for r in results if r.fallback_passed),
            json.dumps([asdict(r) for r in results], indent=2),
        ),
    )
    conn.commit()
    conn.close()

    report_text = build_markdown_report(
        run_id=run_id,
        timestamp_utc=timestamp_utc,
        pack=pack,
        pack_sha256=pack_sha256,
        primary_label=primary_label,
        disruption=config.disruption,
        fallback_label=fallback_label,
        results=results,
    )
    config.report_path.write_text(report_text, encoding="utf-8")

    return DrillSummary(
        run_id=run_id,
        timestamp_utc=timestamp_utc,
        pack_id=pack["pack_id"],
        pack_sha256=pack_sha256,
        primary_mode=primary_label,
        disruption=config.disruption,
        fallback_mode=fallback_label,
        total_cases=len(results),
        primary_passed=sum(1 for r in results if r.primary_passed),
        fallback_passed=sum(1 for r in results if r.fallback_passed),
        db_path=config.db_path,
        report_path=config.report_path,
        report_markdown=report_text,
        results=results,
    )


# --- CLI Subcommands ---

def _add_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pack", required=True, help="Path to a portable JSON drill pack.")
    parser.add_argument(
        "--primary-mode",
        default="simulate",
        choices=["simulate", "openai_compatible"],
        help="Offline simulator or live OpenAI-compatible HTTP endpoint.",
    )
    parser.add_argument("--primary-url", default="", help="Primary /v1/chat/completions URL (live mode).")
    parser.add_argument("--primary-model", default="", help="Primary model identifier (live mode).")
    parser.add_argument("--primary-api-key-env", default="OPENAI_API_KEY", help="Env var holding primary API key.")
    parser.add_argument("--primary-timeout", type=float, default=20.0, help="HTTP timeout in seconds.")
    parser.add_argument("--primary-cost-in", type=float, default=0.0, help="USD per 1,000 input tokens.")
    parser.add_argument("--primary-cost-out", type=float, default=0.0, help="USD per 1,000 output tokens.")
    parser.add_argument(
        "--simulate-disruption",
        default="outage",
        choices=["none", "outage", "deprecation", "price_spike", "silent_drift"],
        help="Controlled disruption to inject (use 'none' for a live baseline check).",
    )
    parser.add_argument(
        "--fallback",
        default="local_extractive",
        choices=["local_extractive", "manual_template", "manual_interactive", "openai_compatible"],
        help="Replacement route or manual fallback to rehearse.",
    )
    parser.add_argument("--fallback-url", default="", help="Fallback /v1/chat/completions URL.")
    parser.add_argument("--fallback-model", default="", help="Fallback model identifier.")
    parser.add_argument("--fallback-api-key-env", default="", help="Env var holding fallback API key.")
    parser.add_argument("--fallback-timeout", type=float, default=20.0, help="Fallback HTTP timeout in seconds.")
    parser.add_argument("--fallback-cost-in", type=float, default=0.0, help="Fallback USD per 1,000 input tokens.")
    parser.add_argument("--fallback-cost-out", type=float, default=0.0, help="Fallback USD per 1,000 output tokens.")
    parser.add_argument("--db", default="local_records.db", help="Path to local SQLite provenance database.")
    parser.add_argument("--report", default="readiness_report.md", help="Output path for Markdown report.")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="continuity_drill.py",
        description="Open AI Continuity Drills — Local-first AI exit rehearsal & drift toolkit.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Execute a continuity drill and log provenance locally.")
    _add_run_arguments(p_run)

    p_val = sub.add_parser("validate", help="Validate a JSON drill pack against v0.1.0 schema rules.")
    p_val.add_argument("--pack", required=True, help="Path to drill pack JSON file.")

    p_hist = sub.add_parser("history", help="List recent drill runs stored in the local SQLite database.")
    p_hist.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_hist.add_argument("--pack-id", default=None, help="Optional filter by pack_id.")
    p_hist.add_argument("--limit", type=int, default=15, help="Maximum rows to display.")

    p_cmp = sub.add_parser("compare", help="Compare two stored runs to detect silent quality drift or cost spikes.")
    p_cmp.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_cmp.add_argument("--baseline", required=True, help="Baseline run_id.")
    p_cmp.add_argument("--latest", required=True, help="Latest run_id.")
    p_cmp.add_argument("--report", default="comparison_report.md", help="Output Markdown comparison path.")

    p_exp = sub.add_parser("export", help="Export an opt-in anonymized summary JSON bundle for community sharing.")
    p_exp.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_exp.add_argument("--run-id", required=True, help="Run ID to anonymize and export.")
    p_exp.add_argument("--output", default="shared_export.json", help="Output JSON file path.")

    return parser


def main(argv: Optional[List[str]] = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    known_cmds = {"run", "validate", "history", "compare", "export", "-h", "--help"}
    if raw_argv and raw_argv[0] not in known_cmds:
        raw_argv = ["run"] + raw_argv

    args = build_arg_parser().parse_args(raw_argv)

    if args.command == "validate":
        pack, sha = load_and_validate_pack(Path(args.pack))
        print(
            f"VALID drill pack: {pack['pack_id']} ({len(pack['cases'])} cases, "
            f"classification={pack['data_classification']}, sha256={sha[:16]}...)"
        )
        return

    if args.command == "history":
        rows = list_runs(Path(args.db), pack_id=args.pack_id, limit=args.limit)
        if not rows:
            print(f"No runs found in {args.db}.")
            return
        print(f"{'RUN ID':<28} {'TIMESTAMP (UTC)':<21} {'DISRUPTION':<13} {'PRIMARY':<9} {'FALLBACK':<9} PACK")
        print("-" * 105)
        for r in rows:
            p_str = f"{r['primary_pass_count']}/{r['total_cases']}"
            f_str = f"{r['fallback_pass_count']}/{r['total_cases']}"
            print(
                f"{r['run_id']:<28} {r['timestamp_utc']:<21} {r['disruption_mode']:<13} "
                f"{p_str:<9} {f_str:<9} {r['pack_id']}"
            )
        return

    if args.command == "compare":
        diff = compare_runs(Path(args.db), args.baseline, args.latest)
        Path(args.report).write_text(diff["markdown"], encoding="utf-8")
        print(f"Compared {args.baseline} -> {args.latest}")
        print(f"Regressions detected: {diff['regression_count']}")
        print(f"Comparison report saved to: {args.report}")
        return

    if args.command == "export":
        bundle = export_anonymized_summary(Path(args.db), args.run_id, Path(args.output))
        print(f"Exported anonymized summary for {args.run_id} to {args.output}")
        print(
            f"Aggregate: primary {bundle['aggregate_metrics']['primary_pass_count']}/{bundle['aggregate_metrics']['total_cases']}, "
            f"fallback {bundle['aggregate_metrics']['fallback_pass_count']}/{bundle['aggregate_metrics']['total_cases']}"
        )
        return

    if args.command == "run":
        primary_ep = (
            EndpointConfig(
                url=args.primary_url,
                model=args.primary_model,
                api_key_env=args.primary_api_key_env,
                timeout_sec=args.primary_timeout,
                cost_per_1k_input_usd=args.primary_cost_in,
                cost_per_1k_output_usd=args.primary_cost_out,
            )
            if args.primary_mode == "openai_compatible"
            else None
        )
        fallback_ep = (
            EndpointConfig(
                url=args.fallback_url,
                model=args.fallback_model,
                api_key_env=args.fallback_api_key_env,
                timeout_sec=args.fallback_timeout,
                cost_per_1k_input_usd=args.fallback_cost_in,
                cost_per_1k_output_usd=args.fallback_cost_out,
            )
            if args.fallback == "openai_compatible"
            else None
        )

        summary = run_drill(
            DrillConfig(
                pack_path=Path(args.pack),
                primary_mode=args.primary_mode,
                disruption=args.simulate_disruption,
                fallback_mode=args.fallback,
                db_path=Path(args.db),
                report_path=Path(args.report),
                primary_endpoint=primary_ep,
                fallback_endpoint=fallback_ep,
            )
        )
        print(f"Completed drill {summary.run_id}")
        print(f"Primary passed:  {summary.primary_passed}/{summary.total_cases}")
        print(f"Fallback passed: {summary.fallback_passed}/{summary.total_cases}")
        print(f"Local provenance saved to: {summary.db_path}")
        print(f"Plain-language report saved to: {summary.report_path}")


if __name__ == "__main__":
    main()
