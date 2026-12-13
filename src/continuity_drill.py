#!/usr/bin/env python3
"""
Open AI Continuity Drills - Local-First Toolkit (v0.3.1)

Methodological Integrity & Technical Reliability release:
  1. Strict JSON schema & type validation (rejects booleans disguised as ints,
     enforces string/numeric types, and scans for accidental PII/confidential markers).
  2. Polarity-aware concept coverage & contradiction screening (prevents negated
     statements like "NOT free" from receiving 100% concept coverage).
  3. Honest separation of MEASURED, SIMULATED, and ESTIMATED_ONLY outcomes
     (estimated manual templates never receive fake 100% pass scores).
  4. Structured human factual verification rubric (`review` CLI + GUI tab)
     capturing task completion, factual fidelity, contradictions, unsupported
     claims, critical omissions, and human agency decisions.
  5. Transparent recovery-time breakdown (detection/switch + fallback execution),
     API token accounting disclosure, and separate human labor effort/cost.
  6. Governance-enforced reduced-disclosure community export (`export`) with
     pseudonymized pack/case identifiers and strict pack-hash checks in `compare`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


TOOL_VERSION = "0.3.1"

NEGATION_WORDS = {
    # English
    "not", "no", "never", "without", "neither", "nor",
    "isn't", "aren't", "wasn't", "weren't", "won't", "wouldn't",
    "cannot", "can't", "couldn't", "don't", "doesn't", "didn't",
    # German
    "nicht", "kein", "keine", "keinen", "keinem", "keiner", "ohne", "nie", "niemals",
    # French
    "pas", "non", "sans", "jamais", "aucun", "aucune",
}

CLAUSE_SPLIT_RE = re.compile(r"(?:[.!?;,:]+|\b(?:and|but|however|whereas|und|aber|jedoch|et|mais|cependant)\b)", re.IGNORECASE)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
CONFIDENTIAL_RE = re.compile(r"\b(confidential|strictly\s+private|internal\s+only|vertraulich|confidentiel)\b", re.IGNORECASE)


# --- Helper Type Guards ---

def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def is_local_endpoint(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")
    except Exception:
        return False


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
    failover_overhead_sec: float = 0.0
    staff_hourly_rate_usd: float = 0.0
    confirm_external_transmission: bool = False


@dataclass
class CaseResult:
    case_id: str
    title: str
    primary_evidence_type: str
    primary_status: str
    primary_error: str
    primary_word_count: int
    primary_concept_coverage: float
    primary_missing_concepts: List[str]
    primary_contradicted_concepts: List[str]
    primary_contradiction_count: int
    primary_latency_sec: float
    primary_cost_usd: float
    primary_token_accounting: str
    primary_passed: bool
    fallback_mode: str
    fallback_evidence_type: str
    fallback_status: str
    fallback_error: str
    fallback_word_count: int
    fallback_concept_coverage: Optional[float]
    fallback_missing_concepts: List[str]
    fallback_contradicted_concepts: List[str]
    fallback_contradiction_count: int
    fallback_detection_overhead_sec: float
    fallback_execution_sec: float
    fallback_recovery_sec: float
    fallback_api_cost_usd: float
    fallback_token_accounting: str
    fallback_human_effort_minutes: float
    fallback_labor_cost_usd: float
    fallback_cost_usd: float
    fallback_passed: bool


@dataclass
class DrillSummary:
    run_id: str
    timestamp_utc: str
    pack_id: str
    pack_sha256: str
    share_anonymized_summary: bool
    primary_mode: str
    disruption: str
    fallback_mode: str
    total_cases: int
    primary_passed: int
    fallback_passed: int
    estimated_only_cases: int
    db_path: Path
    report_path: Path
    report_markdown: str
    results: List[CaseResult]


# --- Pack Schema & Privacy Validation ---

def scan_sensitive_patterns(pack: Dict[str, Any]) -> List[str]:
    """Heuristic scan to catch accidental PII or confidentiality markings in drill packs."""
    warnings: List[str] = []
    fields_to_scan: List[Tuple[str, str]] = []
    if isinstance(pack.get("title"), str):
        fields_to_scan.append(("title", pack["title"]))
    gov = pack.get("governance")
    if isinstance(gov, dict) and isinstance(gov.get("notes"), str):
        fields_to_scan.append(("governance.notes", gov["notes"]))

    cases = pack.get("cases")
    if isinstance(cases, list):
        for idx, case in enumerate(cases):
            if isinstance(case, dict):
                if isinstance(case.get("title"), str):
                    fields_to_scan.append((f"cases[{idx}].title", case["title"]))
                if isinstance(case.get("text"), str):
                    fields_to_scan.append((f"cases[{idx}].text", case["text"]))

    for location, content in fields_to_scan:
        if EMAIL_RE.search(content):
            warnings.append(f"{location} contains an email address; remove personal contact details before using.")
        if IBAN_RE.search(content):
            warnings.append(f"{location} contains an IBAN-like financial identifier; remove sensitive numbers.")
        if CONFIDENTIAL_RE.search(content):
            warnings.append(f"{location} contains a confidentiality marking; private documents are not permitted.")
    return warnings


def validate_pack(pack: Any) -> List[str]:
    """Strictly validate a drill pack dict against v0.1.0 schema rules and privacy safeguards."""
    errors: List[str] = []
    if not isinstance(pack, dict):
        return ["Top-level JSON must be an object."]

    allowed_top = {
        "schema_version",
        "pack_id",
        "title",
        "workflow",
        "data_classification",
        "governance",
        "acceptance_thresholds",
        "cases",
    }
    unknown_top = set(pack.keys()) - allowed_top
    if unknown_top:
        errors.append(f"Unexpected top-level field(s): {sorted(unknown_top)}.")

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

    if not isinstance(pack.get("pack_id"), str) or len(pack.get("pack_id", "").strip()) < 3:
        errors.append("Field 'pack_id' must be a string of at least 3 non-whitespace characters.")

    if not isinstance(pack.get("title"), str) or len(pack.get("title", "").strip()) < 3:
        errors.append("Field 'title' must be a string of at least 3 non-whitespace characters.")

    if not isinstance(pack.get("workflow"), str) or len(pack.get("workflow", "").strip()) < 3:
        errors.append("Field 'workflow' must be a string of at least 3 non-whitespace characters.")

    if pack.get("data_classification") not in ("public", "synthetic"):
        errors.append("Field 'data_classification' must be 'public' or 'synthetic'.")

    if "governance" in pack:
        gov = pack["governance"]
        if not isinstance(gov, dict):
            errors.append("Field 'governance' must be an object.")
        else:
            unknown_gov = set(gov.keys()) - {"owner_role", "share_anonymized_summary", "notes"}
            if unknown_gov:
                errors.append(f"governance contains unexpected field(s): {sorted(unknown_gov)}.")
            if "owner_role" in gov and not isinstance(gov["owner_role"], str):
                errors.append("governance.owner_role must be a string.")
            if "share_anonymized_summary" in gov and not isinstance(gov["share_anonymized_summary"], bool):
                errors.append("governance.share_anonymized_summary must be a boolean (true or false).")
            if "notes" in gov and not isinstance(gov["notes"], str):
                errors.append("governance.notes must be a string.")

    thresholds = pack.get("acceptance_thresholds")
    if not isinstance(thresholds, dict):
        errors.append("Field 'acceptance_thresholds' must be an object.")
    else:
        allowed_thresh = {
            "max_summary_words",
            "min_required_concept_coverage",
            "max_recovery_seconds",
            "max_estimated_cost_usd_per_doc",
        }
        unknown_t = set(thresholds.keys()) - allowed_thresh
        if unknown_t:
            errors.append(f"acceptance_thresholds contains unexpected field(s): {sorted(unknown_t)}.")
        for req_t in allowed_thresh:
            if req_t not in thresholds:
                errors.append(f"acceptance_thresholds missing '{req_t}'.")

        max_words = thresholds.get("max_summary_words")
        if not _is_int(max_words) or max_words < 10:
            errors.append("acceptance_thresholds.max_summary_words must be an integer >= 10 (booleans not allowed).")

        min_cov = thresholds.get("min_required_concept_coverage")
        if not _is_number(min_cov) or not (0.0 <= float(min_cov) <= 1.0):
            errors.append("acceptance_thresholds.min_required_concept_coverage must be a number between 0.0 and 1.0.")

        max_rec = thresholds.get("max_recovery_seconds")
        if not _is_number(max_rec) or float(max_rec) < 0.0:
            errors.append("acceptance_thresholds.max_recovery_seconds must be a number >= 0.")

        max_cost = thresholds.get("max_estimated_cost_usd_per_doc")
        if not _is_number(max_cost) or float(max_cost) < 0.0:
            errors.append("acceptance_thresholds.max_estimated_cost_usd_per_doc must be a number >= 0.")

    cases = pack.get("cases")
    if not isinstance(cases, list) or len(cases) == 0:
        errors.append("Field 'cases' must be a non-empty list.")
    else:
        seen_ids = set()
        allowed_case_keys = {
            "case_id",
            "title",
            "language",
            "source_type",
            "text",
            "required_concepts",
            "manual_fallback_minutes_estimate",
        }
        for idx, case in enumerate(cases):
            prefix = f"cases[{idx}]"
            if not isinstance(case, dict):
                errors.append(f"{prefix} must be an object.")
                continue
            unknown_c = set(case.keys()) - allowed_case_keys
            if unknown_c:
                errors.append(f"{prefix} contains unexpected field(s): {sorted(unknown_c)}.")
            for req_c in ("case_id", "title", "source_type", "text", "required_concepts"):
                if req_c not in case:
                    errors.append(f"{prefix} missing required field '{req_c}'.")

            cid = case.get("case_id")
            if not isinstance(cid, str) or not cid.strip():
                errors.append(f"{prefix}.case_id must be a non-empty string.")
            else:
                if cid in seen_ids:
                    errors.append(f"Duplicate case_id: '{cid}'.")
                seen_ids.add(cid)

            if not isinstance(case.get("title"), str) or not case.get("title", "").strip():
                errors.append(f"{prefix}.title must be a non-empty string.")

            if "language" in case and (not isinstance(case["language"], str) or len(case["language"].strip()) < 2):
                errors.append(f"{prefix}.language must be a string of at least 2 characters.")

            if case.get("source_type") not in ("public", "synthetic"):
                errors.append(f"{prefix}.source_type must be 'public' or 'synthetic'.")

            if not isinstance(case.get("text"), str) or len(case.get("text", "").strip()) < 20:
                errors.append(f"{prefix}.text must be a string with at least 20 characters.")

            rc = case.get("required_concepts")
            if not isinstance(rc, list) or len(rc) == 0 or not all(isinstance(x, str) and x.strip() for x in rc):
                errors.append(f"{prefix}.required_concepts must be a non-empty list of non-empty strings.")

            if "manual_fallback_minutes_estimate" in case:
                est = case["manual_fallback_minutes_estimate"]
                if not _is_number(est) or float(est) < 0.1:
                    errors.append(f"{prefix}.manual_fallback_minutes_estimate must be a number >= 0.1.")

    errors.extend(scan_sensitive_patterns(pack))
    return errors


def load_and_validate_pack(pack_path: Path) -> Tuple[Dict[str, Any], str]:
    raw_bytes = pack_path.read_bytes()
    pack_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    pack = json.loads(raw_bytes.decode("utf-8"))
    errors = validate_pack(pack)
    if errors:
        raise ValueError("Invalid drill pack:\n- " + "\n- ".join(errors))
    return pack, pack_sha256


# --- Polarity-Aware Concept & Contradiction Screening ---

def _concept_polarities_in_text(text: str, concept: str) -> List[bool]:
    """
    Return a list of booleans (one per occurrence of `concept` in `text`), where
    True means the occurrence appears in a negated local clause and False means affirmative.
    """
    pattern = re.compile(re.escape(concept.strip()), re.IGNORECASE)
    polarities: List[bool] = []
    for match in pattern.finditer(text):
        prefix = text[: match.start()]
        clauses = CLAUSE_SPLIT_RE.split(prefix)
        local_prefix = clauses[-1] if clauses else prefix
        words = [w.strip("()[]{}\"'") for w in local_prefix.lower().split()]
        recent_words = words[-5:]
        is_negated = any(w in NEGATION_WORDS for w in recent_words)
        polarities.append(is_negated)
    return polarities


def evaluate_summary(
    summary: Optional[str],
    required_concepts: List[str],
    source_text: str = "",
) -> Tuple[int, float, List[str], List[str]]:
    """
    Evaluate a summary against required concepts with polarity/contradiction screening.
    Returns:
      (word_count, positive_concept_coverage, missing_concepts, contradicted_concepts)
    """
    if not summary:
        return 0, 0.0, list(required_concepts), []

    words = len(summary.split())
    missing: List[str] = []
    contradicted: List[str] = []
    positively_covered = 0

    for concept in required_concepts:
        sum_polarities = _concept_polarities_in_text(summary, concept)
        if not sum_polarities:
            missing.append(concept)
            continue

        src_polarities = _concept_polarities_in_text(source_text, concept) if source_text else []
        expected_negated = bool(src_polarities) and all(src_polarities)

        if any(p == expected_negated for p in sum_polarities):
            positively_covered += 1
        else:
            contradicted.append(concept)

    coverage = positively_covered / max(len(required_concepts), 1)
    return words, round(coverage, 3), missing, contradicted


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
    confirm_external_transmission: bool = False,
) -> Tuple[Optional[str], Optional[str], float, float, str]:
    """
    Call any OpenAI-compatible /v1/chat/completions HTTP endpoint using only the
    Python standard library. Returns:
      (summary_text, error_msg, latency_sec, estimated_cost_usd, token_accounting_mode)
    """
    if not endpoint.url or not endpoint.model:
        return None, "Endpoint URL and model name are required for openai_compatible mode", 0.0, 0.0, "none"

    if not is_local_endpoint(endpoint.url) and not confirm_external_transmission:
        return (
            None,
            "External API transmission blocked: pass --confirm-external-transmission (or check GUI consent) after verifying no private data is in the pack.",
            0.0,
            0.0,
            "blocked_unconfirmed",
        )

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
        "User-Agent": f"OpenAIContinuityDrills/{TOOL_VERSION}",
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
        return None, f"HTTP {exc.code} {exc.reason}", latency, 0.0, "none"
    except urllib.error.URLError as exc:
        latency = time.perf_counter() - start
        return None, f"Connection error: {exc.reason}", latency, 0.0, "none"
    except TimeoutError:
        latency = time.perf_counter() - start
        return None, f"Request timed out after {endpoint.timeout_sec}s", latency, 0.0, "none"
    except Exception as exc:
        latency = time.perf_counter() - start
        return None, f"Unexpected client error: {exc}", latency, 0.0, "none"

    try:
        content = data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        return None, "Malformed OpenAI-compatible response (missing choices[0].message.content)", latency, 0.0, "none"

    usage = data.get("usage") or {}
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if _is_number(prompt_tokens) and _is_number(completion_tokens):
        token_mode = "reported_usage"
    else:
        prompt_tokens = max(1, len(text) / 4.0)
        completion_tokens = max(1, len(content) / 4.0)
        token_mode = "estimated_chars_div_4"

    est_cost = (
        (float(prompt_tokens) / 1000.0) * endpoint.cost_per_1k_input_usd
        + (float(completion_tokens) / 1000.0) * endpoint.cost_per_1k_output_usd
    )
    return content, None, latency, est_cost, token_mode


def run_primary_route(
    text: str,
    max_words: int,
    primary_mode: str,
    disruption: str,
    endpoint: Optional[EndpointConfig],
    confirm_external_transmission: bool = False,
) -> Tuple[Optional[str], Optional[str], float, float, str, str]:
    """
    Execute the primary route with optional controlled disruption injection.
    Returns:
      (summary, error, latency_sec, cost_usd, token_accounting, evidence_type)
    """
    start = time.perf_counter()

    if disruption == "outage":
        time.sleep(0.02)
        return None, "HTTP 503 Service Unavailable (simulated provider outage)", time.perf_counter() - start, 0.0, "none", "SIMULATED_FAULT"

    if disruption == "deprecation":
        time.sleep(0.02)
        return None, "HTTP 404 Model Deprecated (simulated model withdrawal)", time.perf_counter() - start, 0.0, "none", "SIMULATED_FAULT"

    if disruption == "silent_drift":
        time.sleep(0.02)
        degraded = "This educational announcement describes a local program with general participation details."
        return degraded, None, time.perf_counter() - start, 0.008, "simulated_flat", "SIMULATED_FAULT"

    if disruption == "price_spike":
        if primary_mode == "openai_compatible" and endpoint:
            summary, err, latency, cost, tok_mode = call_openai_compatible_endpoint(
                text, max_words, endpoint, confirm_external_transmission=confirm_external_transmission
            )
            spiked_cost = max(cost * 10.0, 0.085) if err is None else 0.0
            return summary, err, latency, spiked_cost, f"{tok_mode}_10x_spike", "SIMULATED_FAULT"
        time.sleep(0.02)
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.085, "simulated_flat", "SIMULATED_FAULT"

    if disruption == "none":
        if primary_mode == "openai_compatible":
            if endpoint is None:
                return None, "Missing primary endpoint configuration", 0.0, 0.0, "none", "MEASURED_LIVE_API"
            summary, err, latency, cost, tok_mode = call_openai_compatible_endpoint(
                text, max_words, endpoint, confirm_external_transmission=confirm_external_transmission
            )
            return summary, err, latency, cost, tok_mode, "MEASURED_LIVE_API"
        time.sleep(0.02)
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.008, "simulated_flat", "SIMULATED_BASELINE"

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
    elapsed = max(time.perf_counter() - start, 0.001)
    print(f"Recorded manual fallback in {elapsed:.2f}s ({len(summary.split())} words).")
    return summary, elapsed


def run_replacement_route(
    case: Dict[str, Any],
    max_words: int,
    mode: str,
    endpoint: Optional[EndpointConfig],
    manual_responses: Optional[Dict[str, Tuple[str, float]]] = None,
    confirm_external_transmission: bool = False,
) -> Tuple[Optional[str], Optional[str], float, float, str, str]:
    """
    Execute the fallback route.
    Returns:
      (summary, error, execution_sec, api_cost_usd, token_accounting, evidence_type)
    """
    text = case["text"]
    manual_minutes = float(case.get("manual_fallback_minutes_estimate", 5.0))
    start = time.perf_counter()

    if mode == "local_extractive":
        summary = extractive_summarize(text, max_sentences=3)
        return summary, None, time.perf_counter() - start, 0.0, "local_offline_zero_api", "MEASURED_LOCAL_FALLBACK"

    if mode == "manual_template":
        return None, None, manual_minutes * 60.0, 0.0, "none", "ESTIMATED_ONLY"

    if mode == "manual_interactive":
        if manual_responses and case["case_id"] in manual_responses:
            summary, elapsed = manual_responses[case["case_id"]]
            if not _is_number(elapsed) or float(elapsed) <= 0.0:
                raise ValueError(
                    f"Invalid manual timing for {case['case_id']}: elapsed seconds must be > 0 (got {elapsed})."
                )
            return summary, None, float(elapsed), 0.0, "human_manual_zero_api", "MEASURED_HUMAN_FALLBACK"
        summary, elapsed = collect_interactive_manual_fallback(case, max_words)
        return summary, None, elapsed, 0.0, "human_manual_zero_api", "MEASURED_HUMAN_FALLBACK"

    if mode == "openai_compatible":
        if endpoint is None:
            return None, "Missing fallback endpoint configuration", 0.0, 0.0, "none", "MEASURED_LIVE_API"
        summary, err, latency, cost, tok_mode = call_openai_compatible_endpoint(
            text, max_words, endpoint, confirm_external_transmission=confirm_external_transmission
        )
        return summary, err, latency, cost, tok_mode, "MEASURED_LIVE_API"

    raise ValueError(f"Unsupported fallback mode: {mode}")


# --- SQLite Provenance, Human Verification Rubric, Drift Compare & Export ---

def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS drill_runs (
            run_id TEXT PRIMARY KEY,
            timestamp_utc TEXT NOT NULL,
            pack_id TEXT NOT NULL,
            pack_sha256 TEXT NOT NULL,
            share_anonymized_summary INTEGER NOT NULL DEFAULT 0,
            primary_mode TEXT NOT NULL,
            disruption_mode TEXT NOT NULL,
            fallback_mode TEXT NOT NULL,
            total_cases INTEGER NOT NULL,
            primary_pass_count INTEGER NOT NULL,
            fallback_pass_count INTEGER NOT NULL,
            estimated_only_count INTEGER NOT NULL DEFAULT 0,
            results_json TEXT NOT NULL
        )
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(drill_runs)").fetchall()}
    if "share_anonymized_summary" not in cols:
        conn.execute("ALTER TABLE drill_runs ADD COLUMN share_anonymized_summary INTEGER NOT NULL DEFAULT 0")
    if "estimated_only_count" not in cols:
        conn.execute("ALTER TABLE drill_runs ADD COLUMN estimated_only_count INTEGER NOT NULL DEFAULT 0")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS human_reviews (
            review_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            case_id TEXT NOT NULL,
            reviewed_utc TEXT NOT NULL,
            reviewer_role TEXT NOT NULL,
            task_completed INTEGER NOT NULL,
            factual_fidelity_score INTEGER NOT NULL,
            contradictions_observed INTEGER NOT NULL,
            unsupported_claims_observed INTEGER NOT NULL,
            critical_omissions TEXT NOT NULL,
            human_agency_action TEXT NOT NULL,
            notes TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def record_human_review(
    db_path: Path,
    run_id: str,
    case_id: str,
    task_completed: bool,
    factual_fidelity_score: int,
    contradictions_observed: int = 0,
    unsupported_claims_observed: int = 0,
    critical_omissions: str = "",
    human_agency_action: str = "approved",
    reviewer_role: str = "Program Coordinator",
    notes: str = "",
) -> Dict[str, Any]:
    """Record a structured human verification rubric entry for a drill case."""
    run = load_run_by_id(db_path, run_id)
    valid_cases = {r["case_id"] for r in run["results"]}
    if case_id not in valid_cases:
        raise ValueError(f"Case '{case_id}' not found in run '{run_id}'. Valid cases: {sorted(valid_cases)}")

    if not _is_int(factual_fidelity_score) or not (1 <= factual_fidelity_score <= 5):
        raise ValueError("factual_fidelity_score must be an integer between 1 and 5.")
    if not _is_int(contradictions_observed) or contradictions_observed < 0:
        raise ValueError("contradictions_observed must be an integer >= 0.")
    if not _is_int(unsupported_claims_observed) or unsupported_claims_observed < 0:
        raise ValueError("unsupported_claims_observed must be an integer >= 0.")
    allowed_actions = ("approved", "corrected", "rejected", "switched_to_manual")
    if human_agency_action not in allowed_actions:
        raise ValueError(f"human_agency_action must be one of {allowed_actions}.")

    review_id = f"rev-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    reviewed_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    conn = init_db(db_path)
    conn.execute(
        """
        INSERT INTO human_reviews (
            review_id, run_id, case_id, reviewed_utc, reviewer_role,
            task_completed, factual_fidelity_score, contradictions_observed,
            unsupported_claims_observed, critical_omissions, human_agency_action, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            review_id,
            run_id,
            case_id,
            reviewed_utc,
            reviewer_role.strip() or "Staff Reviewer",
            1 if task_completed else 0,
            factual_fidelity_score,
            contradictions_observed,
            unsupported_claims_observed,
            critical_omissions.strip(),
            human_agency_action,
            notes.strip(),
        ),
    )
    conn.commit()
    conn.close()

    return {
        "review_id": review_id,
        "run_id": run_id,
        "case_id": case_id,
        "reviewed_utc": reviewed_utc,
        "reviewer_role": reviewer_role.strip() or "Staff Reviewer",
        "task_completed": bool(task_completed),
        "factual_fidelity_score": factual_fidelity_score,
        "contradictions_observed": contradictions_observed,
        "unsupported_claims_observed": unsupported_claims_observed,
        "critical_omissions": critical_omissions.strip(),
        "human_agency_action": human_agency_action,
        "notes": notes.strip(),
    }


def get_human_reviews(db_path: Path, run_id: str) -> List[Dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = init_db(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM human_reviews WHERE run_id = ? ORDER BY reviewed_utc ASC",
        (run_id,),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        item = dict(r)
        item["task_completed"] = bool(item["task_completed"])
        out.append(item)
    return out


def list_runs(db_path: Path, pack_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = init_db(db_path)
    conn.row_factory = sqlite3.Row
    if pack_id:
        rows = conn.execute(
            """
            SELECT run_id, timestamp_utc, pack_id, pack_sha256, share_anonymized_summary,
                   primary_mode, disruption_mode, fallback_mode, total_cases,
                   primary_pass_count, fallback_pass_count, estimated_only_count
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
            SELECT run_id, timestamp_utc, pack_id, pack_sha256, share_anonymized_summary,
                   primary_mode, disruption_mode, fallback_mode, total_cases,
                   primary_pass_count, fallback_pass_count, estimated_only_count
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


def compare_runs(
    db_path: Path,
    baseline_id: str,
    latest_id: str,
    allow_pack_mismatch: bool = False,
) -> Dict[str, Any]:
    """
    Compare two stored drill runs to surface silent quality drift, contradiction spikes,
    cost increases, or latency regressions. Refuses mismatched pack hashes unless explicitly overridden.
    """
    base = load_run_by_id(db_path, baseline_id)
    curr = load_run_by_id(db_path, latest_id)

    pack_match = base["pack_sha256"] == curr["pack_sha256"]
    if not pack_match and not allow_pack_mismatch:
        raise ValueError(
            f"Refusing to compare runs with different drill-pack hashes "
            f"({base['pack_id']} [{base['pack_sha256'][:12]}] vs {curr['pack_id']} [{curr['pack_sha256'][:12]}]). "
            "Pass --allow-pack-mismatch only if an intentional comparison across pack versions is desired."
        )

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
        b_contra = int(b.get("primary_contradiction_count", 0))
        c_contra = int(c.get("primary_contradiction_count", 0))

        b_fb_cov = b.get("fallback_concept_coverage")
        c_fb_cov = c.get("fallback_concept_coverage")
        fb_cov_delta = (
            round(float(c_fb_cov) - float(b_fb_cov), 3)
            if (b_fb_cov is not None and c_fb_cov is not None)
            else None
        )

        status_change = "UNCHANGED"
        if c_contra > b_contra:
            status_change = "NEW_CONTRADICTION"
            regressions.append(f"{cid}: New polarity contradiction(s) detected ({b_contra} -> {c_contra}).")
        elif b["primary_passed"] and not c["primary_passed"]:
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
        f"- **Pack SHA-256 Match:** {'YES' if pack_match else 'WARNING: PACK_SHA256_MISMATCH (explicitly overridden)'}",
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
        "pack_hash_identical": pack_match,
        "regression_count": len(regressions),
        "regressions": regressions,
        "case_diffs": case_diffs,
        "markdown": "\n".join(lines),
    }


def export_anonymized_summary(
    db_path: Path,
    run_id: str,
    output_path: Path,
    allow_override_governance: bool = False,
) -> Dict[str, Any]:
    """
    Create a reduced-disclosure, sanitized community export bundle for one run.
    - Enforces `governance.share_anonymized_summary == True` unless explicitly overridden.
    - Strips local file paths, endpoint URLs, model names, raw pack_id, raw pack_sha256,
      and raw case_ids (replacing them with one-way pseudonyms).
    """
    run = load_run_by_id(db_path, run_id)
    gov_allowed = bool(run.get("share_anonymized_summary", 0))
    if not gov_allowed and not allow_override_governance:
        raise ValueError(
            f"Export blocked by drill pack governance: 'share_anonymized_summary' is false for run '{run_id}'. "
            "Set 'share_anonymized_summary': true in the drill pack or pass --override-governance-opt-in after review."
        )

    results = run["results"]
    total = max(len(results), 1)
    measured_fb = [r for r in results if r.get("fallback_concept_coverage") is not None]

    avg_primary_cov = round(sum(r["primary_concept_coverage"] for r in results) / total, 3)
    avg_fallback_cov = (
        round(sum(float(r["fallback_concept_coverage"]) for r in measured_fb) / len(measured_fb), 3)
        if measured_fb
        else None
    )
    avg_recovery_sec = round(sum(r["fallback_recovery_sec"] for r in results) / total, 4)
    avg_primary_cost = round(sum(r["primary_cost_usd"] for r in results) / total, 4)

    primary_class = "openai_compatible_api" if run["primary_mode"].startswith("openai_compatible") else run["primary_mode"]
    fallback_class = "openai_compatible_api" if run["fallback_mode"].startswith("openai_compatible") else run["fallback_mode"]

    pack_pseudonym = "pack-" + hashlib.sha256(
        f"{run['pack_id']}:{run['pack_sha256']}".encode("utf-8")
    ).hexdigest()[:12]

    reviews = get_human_reviews(db_path, run_id)

    bundle = {
        "export_schema_version": "0.2.0",
        "disclosure_level": "reduced_disclosure_sanitized",
        "governance_opt_in_verified": gov_allowed,
        "exported_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pack_pseudonym": pack_pseudonym,
        "route_classes": {
            "primary": primary_class,
            "disruption_mode": run["disruption_mode"],
            "fallback": fallback_class,
        },
        "aggregate_metrics": {
            "total_cases": run["total_cases"],
            "primary_pass_count": run["primary_pass_count"],
            "verified_fallback_pass_count": run["fallback_pass_count"],
            "estimated_only_cases": int(run.get("estimated_only_count", 0)),
            "human_verified_case_reviews": len(reviews),
            "avg_primary_concept_coverage": avg_primary_cov,
            "avg_measured_fallback_concept_coverage": avg_fallback_cov,
            "avg_fallback_recovery_sec": avg_recovery_sec,
            "avg_primary_cost_usd": avg_primary_cost,
        },
        "case_outcomes": [
            {
                "case_index": idx + 1,
                "primary_evidence_type": r.get("primary_evidence_type", "UNKNOWN"),
                "primary_passed": r["primary_passed"],
                "primary_concept_coverage": r["primary_concept_coverage"],
                "primary_contradiction_count": int(r.get("primary_contradiction_count", 0)),
                "fallback_evidence_type": r.get("fallback_evidence_type", "UNKNOWN"),
                "fallback_passed": r["fallback_passed"],
                "fallback_concept_coverage": r["fallback_concept_coverage"],
                "fallback_recovery_sec": r["fallback_recovery_sec"],
            }
            for idx, r in enumerate(results)
        ],
        "governance_notice": (
            "Reduced-disclosure export created voluntarily after local review. Raw pack IDs, case IDs, "
            "file paths, endpoint URLs, and API keys are omitted, though aggregate metrics remain inspectable."
        ),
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
    estimated_only = sum(1 for r in results if r.fallback_status == "NOT_TESTED_ESTIMATED")

    if estimated_only == total:
        verdict = "UNVERIFIED (Estimated manual procedure only — run manual_interactive to measure real human performance)"
    elif fallback_ok == total:
        verdict = "READY — AUTOMATED SCREENING PASSED (Recommend human factual verification before deployment)"
    else:
        verdict = "ACTION NEEDED (Fallback missed one or more local thresholds)"

    lines = [
        f"# AI Continuity Drill Report — {pack['title']}",
        "",
        f"- **Toolkit Version:** v{TOOL_VERSION}",
        f"- **Run ID:** `{run_id}`",
        f"- **Timestamp (UTC):** {timestamp_utc}",
        f"- **Pack ID / Provenance SHA-256:** `{pack['pack_id']}` / `{pack_sha256[:16]}...`",
        f"- **Primary Route:** `{primary_label}` (`{results[0].primary_evidence_type if results else 'N/A'}`)",
        f"- **Disruption Mode:** `{disruption}`",
        f"- **Fallback Route Tested:** `{fallback_label}` (`{results[0].fallback_evidence_type if results else 'N/A'}`)",
        f"- **Overall Continuity Verdict:** **{verdict}**",
        "",
        "## Organization-Defined Acceptance Thresholds",
        f"- Max summary length: **{thresholds['max_summary_words']} words**",
        f"- Minimum required concept coverage: **{int(thresholds['min_required_concept_coverage'] * 100)}%** (with 0 polarity contradictions)",
        f"- Max recovery time: **{thresholds['max_recovery_seconds']} seconds** (detection/switch + fallback execution)",
        f"- Max estimated API cost per document: **${thresholds['max_estimated_cost_usd_per_doc']:.4f}** (staff labor tracked separately)",
        "",
        "## Summary Results (Measured vs. Simulated vs. Estimated)",
        f"- **Primary route passed:** {primary_ok} / {total} cases",
        f"- **Verified fallback route passed:** {fallback_ok} / {total} cases",
        f"- **Estimated-only (unverified) cases:** {estimated_only} / {total} cases",
        "",
        "| Case ID | Primary Verdict | Primary Cov. (Contra.) | Primary API Cost | Fallback Cov. | Recovery (Detect + Exec) | Fallback API / Labor | Fallback Verdict |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for r in results:
        p_status = "PASS" if r.primary_passed else f"FAIL ({r.primary_error or 'threshold/contradiction'})"
        if r.fallback_status == "NOT_TESTED_ESTIMATED":
            f_cov_str = "N/A (est.)"
            f_status = "NOT TESTED — ESTIMATED ONLY"
        else:
            f_cov_str = f"{int((r.fallback_concept_coverage or 0.0) * 100)}%"
            f_status = "PASS" if r.fallback_passed else f"FAIL ({r.fallback_error or 'threshold/contradiction'})"

        rec_breakdown = f"{r.fallback_recovery_sec:.3f}s ({r.fallback_detection_overhead_sec:.2f}s+{r.fallback_execution_sec:.3f}s)"
        labor_cost_str = f"${r.fallback_api_cost_usd:.4f} / {r.fallback_human_effort_minutes:.2f}m (${r.fallback_labor_cost_usd:.4f})"
        lines.append(
            f"| {r.case_id} | {p_status} | {int(r.primary_concept_coverage * 100)}% ({r.primary_contradiction_count}) | "
            f"${r.primary_cost_usd:.4f} ({r.primary_token_accounting}) | {f_cov_str} | "
            f"{rec_breakdown} | {labor_cost_str} | {f_status} |"
        )

    lines.append("")
    lines.append("## Failure Notes, Contradictions & Human Verification")
    any_notes = False
    for r in results:
        if not r.primary_passed or not r.fallback_passed:
            any_notes = True
            lines.append(
                f"- **{r.case_id} ({r.title}):** "
                f"Primary missing: `{r.primary_missing_concepts or 'None'}`, contradicted: `{r.primary_contradicted_concepts or 'None'}`; "
                f"Fallback status: `{r.fallback_status}`, missing: `{r.fallback_missing_concepts or 'None'}`, "
                f"contradicted: `{r.fallback_contradicted_concepts or 'None'}`."
            )
    if not any_notes:
        lines.append("- No threshold or polarity-contradiction failures observed in automated screening.")

    lines.extend(
        [
            "",
            "> **Methodological & Local Governance Notice:** Automated concept coverage checks keyword presence and local polarity "
            "but does not replace human factual verification. Use `continuity_drill.py review` (or GUI Tab 3) to record structured "
            "human verification ratings. Operational records stay in your local SQLite database without API keys.",
            "",
        ]
    )
    return "\n".join(lines)


def run_drill(config: DrillConfig) -> DrillSummary:
    """Core drill execution entry point shared by CLI and Tkinter GUI."""
    if not _is_number(config.failover_overhead_sec) or float(config.failover_overhead_sec) < 0.0:
        raise ValueError("failover_overhead_sec must be a number >= 0.")
    if not _is_number(config.staff_hourly_rate_usd) or float(config.staff_hourly_rate_usd) < 0.0:
        raise ValueError("staff_hourly_rate_usd must be a number >= 0.")

    pack, pack_sha256 = load_and_validate_pack(config.pack_path)
    thresholds = pack["acceptance_thresholds"]
    gov = pack.get("governance") or {}
    share_allowed = bool(gov.get("share_anonymized_summary", False))

    results: List[CaseResult] = []

    for case in pack["cases"]:
        p_sum, p_err, p_lat, p_cost, p_tok_mode, p_ev = run_primary_route(
            text=case["text"],
            max_words=thresholds["max_summary_words"],
            primary_mode=config.primary_mode,
            disruption=config.disruption,
            endpoint=config.primary_endpoint,
            confirm_external_transmission=config.confirm_external_transmission,
        )
        p_words, p_cov, p_missing, p_contra = evaluate_summary(
            p_sum, case["required_concepts"], source_text=case["text"]
        )
        p_passed = (
            p_err is None
            and len(p_contra) == 0
            and p_words <= thresholds["max_summary_words"]
            and p_cov >= thresholds["min_required_concept_coverage"]
            and p_cost <= thresholds["max_estimated_cost_usd_per_doc"]
        )

        f_sum, f_err, f_exec_sec, f_api_cost, f_tok_mode, f_ev = run_replacement_route(
            case=case,
            max_words=thresholds["max_summary_words"],
            mode=config.fallback_mode,
            endpoint=config.fallback_endpoint,
            manual_responses=config.manual_responses,
            confirm_external_transmission=config.confirm_external_transmission,
        )

        detect_sec = round(float(config.failover_overhead_sec), 4)
        total_rec_sec = round(detect_sec + f_exec_sec, 4)

        if config.fallback_mode == "manual_template":
            f_status = "NOT_TESTED_ESTIMATED"
            f_words = 0
            f_cov: Optional[float] = None
            f_missing: List[str] = []
            f_contra: List[str] = []
            human_minutes = round(float(case.get("manual_fallback_minutes_estimate", 5.0)), 3)
            labor_cost = round((human_minutes / 60.0) * float(config.staff_hourly_rate_usd), 4)
            total_fb_cost = round(f_api_cost + labor_cost, 4)
            f_passed = False
        else:
            f_status = "OK" if f_err is None else "ERROR"
            f_words, f_cov, f_missing, f_contra = evaluate_summary(
                f_sum, case["required_concepts"], source_text=case["text"]
            )
            human_minutes = (
                round(f_exec_sec / 60.0, 3) if config.fallback_mode == "manual_interactive" else 0.0
            )
            labor_cost = round((human_minutes / 60.0) * float(config.staff_hourly_rate_usd), 4)
            total_fb_cost = round(f_api_cost + labor_cost, 4)
            # API expenditure is evaluated against max_estimated_cost_usd_per_doc;
            # staff labor time and cost are recorded and reported transparently alongside it.
            f_passed = (
                f_err is None
                and len(f_contra) == 0
                and f_words <= thresholds["max_summary_words"]
                and (f_cov or 0.0) >= thresholds["min_required_concept_coverage"]
                and total_rec_sec <= thresholds["max_recovery_seconds"]
                and f_api_cost <= thresholds["max_estimated_cost_usd_per_doc"]
            )

        results.append(
            CaseResult(
                case_id=case["case_id"],
                title=case["title"],
                primary_evidence_type=p_ev,
                primary_status="OK" if p_err is None else "ERROR",
                primary_error=p_err or "",
                primary_word_count=p_words,
                primary_concept_coverage=p_cov,
                primary_missing_concepts=p_missing,
                primary_contradicted_concepts=p_contra,
                primary_contradiction_count=len(p_contra),
                primary_latency_sec=round(p_lat, 4),
                primary_cost_usd=round(p_cost, 4),
                primary_token_accounting=p_tok_mode,
                primary_passed=p_passed,
                fallback_mode=config.fallback_mode,
                fallback_evidence_type=f_ev,
                fallback_status=f_status,
                fallback_error=f_err or "",
                fallback_word_count=f_words,
                fallback_concept_coverage=f_cov,
                fallback_missing_concepts=f_missing,
                fallback_contradicted_concepts=f_contra,
                fallback_contradiction_count=len(f_contra),
                fallback_detection_overhead_sec=detect_sec,
                fallback_execution_sec=round(f_exec_sec, 4),
                fallback_recovery_sec=total_rec_sec,
                fallback_api_cost_usd=round(f_api_cost, 4),
                fallback_token_accounting=f_tok_mode,
                fallback_human_effort_minutes=human_minutes,
                fallback_labor_cost_usd=labor_cost,
                fallback_cost_usd=total_fb_cost,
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

    estimated_count = sum(1 for r in results if r.fallback_status == "NOT_TESTED_ESTIMATED")

    conn = init_db(config.db_path)
    conn.execute(
        """
        INSERT INTO drill_runs (
            run_id, timestamp_utc, pack_id, pack_sha256, share_anonymized_summary,
            primary_mode, disruption_mode, fallback_mode, total_cases,
            primary_pass_count, fallback_pass_count, estimated_only_count, results_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            timestamp_utc,
            pack["pack_id"],
            pack_sha256,
            1 if share_allowed else 0,
            primary_label,
            config.disruption,
            fallback_label,
            len(results),
            sum(1 for r in results if r.primary_passed),
            sum(1 for r in results if r.fallback_passed),
            estimated_count,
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
        share_anonymized_summary=share_allowed,
        primary_mode=primary_label,
        disruption=config.disruption,
        fallback_mode=fallback_label,
        total_cases=len(results),
        primary_passed=sum(1 for r in results if r.primary_passed),
        fallback_passed=sum(1 for r in results if r.fallback_passed),
        estimated_only_cases=estimated_count,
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
    parser.add_argument("--failover-overhead-sec", type=float, default=0.0, help="Estimated detection/switchover delay in seconds.")
    parser.add_argument("--staff-hourly-rate-usd", type=float, default=0.0, help="Optional staff hourly rate in USD for manual labor accounting.")
    parser.add_argument(
        "--confirm-external-transmission",
        action="store_true",
        help="Explicitly confirm that pack text is non-confidential before sending to a non-localhost API endpoint.",
    )
    parser.add_argument("--db", default="local_records.db", help="Path to local SQLite provenance database.")
    parser.add_argument("--report", default="readiness_report.md", help="Output path for Markdown report.")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="continuity_drill.py",
        description=f"Open AI Continuity Drills (v{TOOL_VERSION}) — Local-first AI exit rehearsal & drift toolkit.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Execute a continuity drill and log provenance locally.")
    _add_run_arguments(p_run)

    p_val = sub.add_parser("validate", help="Validate a JSON drill pack against v0.1.0 schema & privacy rules.")
    p_val.add_argument("--pack", required=True, help="Path to drill pack JSON file.")

    p_hist = sub.add_parser("history", help="List recent drill runs stored in the local SQLite database.")
    p_hist.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_hist.add_argument("--pack-id", default=None, help="Optional filter by pack_id.")
    p_hist.add_argument("--limit", type=int, default=15, help="Maximum rows to display.")

    p_rev = sub.add_parser("review", help="Record a structured human factual verification audit for a case.")
    p_rev.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_rev.add_argument("--run-id", required=True, help="Drill run_id to review.")
    p_rev.add_argument("--case-id", required=True, help="Case ID within the run.")
    p_rev.add_argument("--task-completed", required=True, choices=["yes", "no"], help="Was the organizational task completed?")
    p_rev.add_argument("--factual-fidelity", required=True, type=int, choices=[1, 2, 3, 4, 5], help="Factual accuracy rating (1=poor, 5=exact).")
    p_rev.add_argument("--contradictions", type=int, default=0, help="Number of factual contradictions observed.")
    p_rev.add_argument("--unsupported", type=int, default=0, help="Number of unsupported claims observed.")
    p_rev.add_argument("--omissions", default="", help="Description of any critical omissions.")
    p_rev.add_argument(
        "--agency",
        default="approved",
        choices=["approved", "corrected", "rejected", "switched_to_manual"],
        help="Human agency decision.",
    )
    p_rev.add_argument("--reviewer-role", default="Program Coordinator", help="Role of human reviewer (no personal PII needed).")
    p_rev.add_argument("--notes", default="", help="Optional audit notes.")

    p_cmp = sub.add_parser("compare", help="Compare two stored runs to detect silent quality drift or cost spikes.")
    p_cmp.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_cmp.add_argument("--baseline", required=True, help="Baseline run_id.")
    p_cmp.add_argument("--latest", required=True, help="Latest run_id.")
    p_cmp.add_argument("--allow-pack-mismatch", action="store_true", help="Allow comparison even if pack SHA-256 differs.")
    p_cmp.add_argument("--report", default="comparison_report.md", help="Output Markdown comparison path.")

    p_exp = sub.add_parser("export", help="Export a reduced-disclosure, sanitized JSON bundle for community sharing.")
    p_exp.add_argument("--db", default="local_records.db", help="Path to local SQLite database.")
    p_exp.add_argument("--run-id", required=True, help="Run ID to sanitize and export.")
    p_exp.add_argument(
        "--override-governance-opt-in",
        action="store_true",
        help="Export even if pack governance.share_anonymized_summary is false.",
    )
    p_exp.add_argument("--output", default="shared_export.json", help="Output JSON file path.")

    return parser


def main(argv: Optional[List[str]] = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    known_cmds = {"run", "validate", "history", "review", "compare", "export", "-h", "--help"}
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
        print(f"{'RUN ID':<28} {'TIMESTAMP (UTC)':<21} {'DISRUPTION':<13} {'PRIMARY':<9} {'FALLBACK':<12} PACK")
        print("-" * 110)
        for r in rows:
            p_str = f"{r['primary_pass_count']}/{r['total_cases']}"
            est = int(r.get("estimated_only_count", 0))
            f_str = f"{r['fallback_pass_count']}/{r['total_cases']}" + (f"({est}est)" if est else "")
            print(
                f"{r['run_id']:<28} {r['timestamp_utc']:<21} {r['disruption_mode']:<13} "
                f"{p_str:<9} {f_str:<12} {r['pack_id']}"
            )
        return

    if args.command == "review":
        rev = record_human_review(
            db_path=Path(args.db),
            run_id=args.run_id,
            case_id=args.case_id,
            task_completed=(args.task_completed == "yes"),
            factual_fidelity_score=args.factual_fidelity,
            contradictions_observed=args.contradictions,
            unsupported_claims_observed=args.unsupported,
            critical_omissions=args.omissions,
            human_agency_action=args.agency,
            reviewer_role=args.reviewer_role,
            notes=args.notes,
        )
        print(
            f"Recorded human review {rev['review_id']} for {rev['run_id']} / {rev['case_id']} "
            f"(fidelity={rev['factual_fidelity_score']}/5, action={rev['human_agency_action']})"
        )
        return

    if args.command == "compare":
        diff = compare_runs(
            Path(args.db),
            args.baseline,
            args.latest,
            allow_pack_mismatch=args.allow_pack_mismatch,
        )
        Path(args.report).write_text(diff["markdown"], encoding="utf-8")
        print(f"Compared {args.baseline} -> {args.latest}")
        print(f"Regressions detected: {diff['regression_count']}")
        print(f"Comparison report saved to: {args.report}")
        return

    if args.command == "export":
        bundle = export_anonymized_summary(
            Path(args.db),
            args.run_id,
            Path(args.output),
            allow_override_governance=args.override_governance_opt_in,
        )
        print(f"Exported reduced-disclosure summary for {args.run_id} to {args.output}")
        agg = bundle["aggregate_metrics"]
        print(
            f"Aggregate: primary {agg['primary_pass_count']}/{agg['total_cases']}, "
            f"verified fallback {agg['verified_fallback_pass_count']}/{agg['total_cases']} "
            f"(estimated-only: {agg['estimated_only_cases']})"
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
                failover_overhead_sec=args.failover_overhead_sec,
                staff_hourly_rate_usd=args.staff_hourly_rate_usd,
                confirm_external_transmission=args.confirm_external_transmission,
            )
        )
        print(f"Completed drill {summary.run_id}")
        print(f"Primary passed:           {summary.primary_passed}/{summary.total_cases}")
        print(f"Verified fallback passed: {summary.fallback_passed}/{summary.total_cases} (estimated-only: {summary.estimated_only_cases})")
        print(f"Local provenance saved to: {summary.db_path}")
        print(f"Plain-language report saved to: {summary.report_path}")


if __name__ == "__main__":
    main()
