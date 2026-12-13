#!/usr/bin/env python3
"""
Open AI Continuity Drills - Desktop Application (Tkinter, Standard Library, v0.1.0)

Tabs:
  1. Run Continuity Drill: Validate & run simulated or live OpenAI-compatible drills
     with configurable token costs, staff hourly labor rates, failover overhead,
     and explicit external-transmission consent.
  2. Timed Manual Fallback: Built-in stopwatch for staff to perform real human
     fallback summarization and measure actual completion time & accuracy.
  3. Human Factual Verification: Structured human audit rubric (task completion,
     factual fidelity 1-5, contradictions, unsupported claims, omissions, agency).
  4. History, Drift Compare & Export: Browse local SQLite runs, compare two runs
     (with pack-hash check), and generate governance-enforced reduced-disclosure exports.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk, simpledialog

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from continuity_drill import (  # noqa: E402
    TOOL_VERSION,
    FIDELITY_RUBRIC,
    get_review_evidence,
    review_statistics,
    DrillConfig,
    EndpointConfig,
    compare_runs,
    export_anonymized_summary,
    get_human_reviews,
    list_runs,
    load_and_validate_pack,
    load_run_by_id,
    record_human_review,
    run_drill,
)


class ContinuityDrillApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Open AI Continuity Drills (v{TOOL_VERSION})")
        self.geometry("1040x840")
        self.minsize(900, 720)

        self.repo_root = SRC_DIR.parent
        default_pack = self.repo_root / "examples" / "edu_summary_drill_pack.json"

        self.pack_var = tk.StringVar(value=str(default_pack) if default_pack.exists() else "")
        self.db_var = tk.StringVar(value=str(self.repo_root / "local_records.db"))
        self.report_var = tk.StringVar(value=str(self.repo_root / "readiness_report.md"))

        self.primary_mode_var = tk.StringVar(value="simulate")
        self.primary_url_var = tk.StringVar(value="http://localhost:11434/v1/chat/completions")
        self.primary_model_var = tk.StringVar(value="llama3.2")
        self.primary_key_env_var = tk.StringVar(value="")
        self.primary_cost_in_var = tk.StringVar(value="0.00015")
        self.primary_cost_out_var = tk.StringVar(value="0.00060")
        self.disruption_var = tk.StringVar(value="outage")

        self.fallback_mode_var = tk.StringVar(value="local_extractive")
        self.fallback_url_var = tk.StringVar(value="http://localhost:11434/v1/chat/completions")
        self.fallback_model_var = tk.StringVar(value="llama3.2")
        self.fallback_key_env_var = tk.StringVar(value="")
        self.fallback_cost_in_var = tk.StringVar(value="0.0")
        self.fallback_cost_out_var = tk.StringVar(value="0.0")

        self.failover_overhead_var = tk.StringVar(value="0.0")
        self.staff_rate_var = tk.StringVar(value="0.0")
        self.confirm_external_var = tk.BooleanVar(value=False)
        self.retain_evidence_var = tk.BooleanVar(value=True)

        self.status_var = tk.StringVar(
            value="Ready. Public/synthetic packs only; evidence text stored locally by default. Pattern checks cannot guarantee privacy."
        )

        # Tab 2 state
        self.manual_pack = None
        self.manual_case_idx = 0
        self.manual_start_time = None
        self.manual_responses = {}
        self.timer_running = False
        self.timer_label_var = tk.StringVar(value="Timer: 0.0s")
        self.manual_progress_var = tk.StringVar(value="Load a drill pack to start a timed manual rehearsal.")

        # Tab 3 state (Human Factual Verification)
        self.rev_run_id_var = tk.StringVar()
        self.rev_case_id_var = tk.StringVar()
        self.rev_role_var = tk.StringVar(value="Program Coordinator")
        self.rev_route_var = tk.StringVar(value="fallback")
        self.rev_evidence = None
        self.rev_inspected_var = tk.BooleanVar(value=False)
        self.rev_completed_var = tk.StringVar(value="")
        self.rev_fidelity_var = tk.StringVar(value="")
        self.rev_contra_var = tk.StringVar(value="0")
        self.rev_unsup_var = tk.StringVar(value="0")
        self.rev_omissions_var = tk.StringVar(value="")
        self.rev_agency_var = tk.StringVar(value="")
        self.rev_notes_var = tk.StringVar(value="")

        self._build_ui()
        self._toggle_endpoint_fields()
        self._refresh_history()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            outer,
            text=f"Open AI Continuity Drills (v{TOOL_VERSION}) — Local-First Exit Rehearsal & Drift Audit",
            font=("TkDefaultFont", 13, "bold"),
        ).pack(anchor=tk.W, pady=(0, 6))

        notebook = ttk.Notebook(outer)
        notebook.pack(fill=tk.BOTH, expand=True)

        self.tab_run = ttk.Frame(notebook, padding=10)
        self.tab_manual = ttk.Frame(notebook, padding=10)
        self.tab_review = ttk.Frame(notebook, padding=10)
        self.tab_history = ttk.Frame(notebook, padding=10)

        notebook.add(self.tab_run, text="1. Run Continuity Drill")
        notebook.add(self.tab_manual, text="2. Timed Manual Fallback")
        notebook.add(self.tab_review, text="3. Human Factual Verification")
        notebook.add(self.tab_history, text="4. History, Drift Compare & Export")

        self._build_run_tab()
        self._build_manual_tab()
        self._build_review_tab()
        self._build_history_tab()

        status_bar = ttk.Label(outer, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(6, 3))
        status_bar.pack(fill=tk.X, pady=(6, 0))

    # --- Tab 1: Run Drill ---
    def _build_run_tab(self) -> None:
        file_frame = ttk.LabelFrame(self.tab_run, text="Portable Drill Pack & Local Provenance", padding=8)
        file_frame.pack(fill=tk.X, pady=(0, 6))
        file_frame.columnconfigure(1, weight=1)

        ttk.Label(file_frame, text="Drill Pack (JSON):").grid(row=0, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(file_frame, textvariable=self.pack_var).grid(row=0, column=1, sticky=tk.EW, pady=2)
        ttk.Button(file_frame, text="Browse...", command=self._browse_pack).grid(row=0, column=2, padx=(6, 0), pady=2)
        ttk.Button(file_frame, text="Validate Pack", command=self._validate_selected_pack).grid(row=0, column=3, padx=(6, 0), pady=2)

        ttk.Label(file_frame, text="Local SQLite DB:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(file_frame, textvariable=self.db_var).grid(row=1, column=1, sticky=tk.EW, pady=2)
        ttk.Button(file_frame, text="Choose...", command=self._browse_db).grid(row=1, column=2, padx=(6, 0), pady=2)

        ttk.Label(file_frame, text="Markdown Report:").grid(row=2, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(file_frame, textvariable=self.report_var).grid(row=2, column=1, sticky=tk.EW, pady=2)
        ttk.Button(file_frame, text="Save As...", command=self._browse_report).grid(row=2, column=2, padx=(6, 0), pady=2)

        primary_frame = ttk.LabelFrame(self.tab_run, text="Primary Route, Disruption & Token Pricing", padding=8)
        primary_frame.pack(fill=tk.X, pady=(0, 6))
        primary_frame.columnconfigure(1, weight=1)
        primary_frame.columnconfigure(3, weight=1)

        ttk.Label(primary_frame, text="Primary Mode:").grid(row=0, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        pm_combo = ttk.Combobox(
            primary_frame, textvariable=self.primary_mode_var, values=["simulate", "openai_compatible"], state="readonly", width=20
        )
        pm_combo.grid(row=0, column=1, sticky=tk.W, pady=2)
        pm_combo.bind("<<ComboboxSelected>>", lambda _e: self._toggle_endpoint_fields())

        ttk.Label(primary_frame, text="Disruption:").grid(row=0, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Combobox(
            primary_frame,
            textvariable=self.disruption_var,
            values=["outage", "deprecation", "silent_drift", "price_spike", "none"],
            state="readonly",
            width=18,
        ).grid(row=0, column=3, sticky=tk.W, pady=2)

        ttk.Label(primary_frame, text="Primary URL:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.primary_url_entry = ttk.Entry(primary_frame, textvariable=self.primary_url_var)
        self.primary_url_entry.grid(row=1, column=1, columnspan=3, sticky=tk.EW, pady=2)

        ttk.Label(primary_frame, text="Primary Model:").grid(row=2, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.primary_model_entry = ttk.Entry(primary_frame, textvariable=self.primary_model_var)
        self.primary_model_entry.grid(row=2, column=1, sticky=tk.EW, pady=2)

        ttk.Label(primary_frame, text="API Key Env Var:").grid(row=2, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        self.primary_key_entry = ttk.Entry(primary_frame, textvariable=self.primary_key_env_var)
        self.primary_key_entry.grid(row=2, column=3, sticky=tk.EW, pady=2)

        ttk.Label(primary_frame, text="In Cost ($/1k tok):").grid(row=3, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.primary_cin_entry = ttk.Entry(primary_frame, textvariable=self.primary_cost_in_var, width=14)
        self.primary_cin_entry.grid(row=3, column=1, sticky=tk.W, pady=2)

        ttk.Label(primary_frame, text="Out Cost ($/1k tok):").grid(row=3, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        self.primary_cout_entry = ttk.Entry(primary_frame, textvariable=self.primary_cost_out_var, width=14)
        self.primary_cout_entry.grid(row=3, column=3, sticky=tk.W, pady=2)

        fallback_frame = ttk.LabelFrame(self.tab_run, text="Fallback Route, Labor & Recovery Accounting", padding=8)
        fallback_frame.pack(fill=tk.X, pady=(0, 6))
        fallback_frame.columnconfigure(1, weight=1)
        fallback_frame.columnconfigure(3, weight=1)

        ttk.Label(fallback_frame, text="Fallback Mode:").grid(row=0, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        fb_combo = ttk.Combobox(
            fallback_frame,
            textvariable=self.fallback_mode_var,
            values=["local_extractive", "manual_template", "openai_compatible"],
            state="readonly",
            width=20,
        )
        fb_combo.grid(row=0, column=1, sticky=tk.W, pady=2)
        fb_combo.bind("<<ComboboxSelected>>", lambda _e: self._toggle_endpoint_fields())

        ttk.Label(fallback_frame, text="Est. switch (s):").grid(row=0, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Entry(fallback_frame, textvariable=self.failover_overhead_var, width=12).grid(row=0, column=3, sticky=tk.W, pady=2)

        ttk.Label(fallback_frame, text="Fallback URL:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.fallback_url_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_url_var)
        self.fallback_url_entry.grid(row=1, column=1, columnspan=3, sticky=tk.EW, pady=2)

        ttk.Label(fallback_frame, text="Fallback Model:").grid(row=2, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.fallback_model_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_model_var)
        self.fallback_model_entry.grid(row=2, column=1, sticky=tk.EW, pady=2)

        ttk.Label(fallback_frame, text="Fallback Key Env:").grid(row=2, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        self.fallback_key_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_key_env_var)
        self.fallback_key_entry.grid(row=2, column=3, sticky=tk.EW, pady=2)

        ttk.Label(fallback_frame, text="FB In/Out ($/1k):").grid(row=3, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        fb_cost_box = ttk.Frame(fallback_frame)
        fb_cost_box.grid(row=3, column=1, sticky=tk.W, pady=2)
        self.fallback_cin_entry = ttk.Entry(fb_cost_box, textvariable=self.fallback_cost_in_var, width=9)
        self.fallback_cin_entry.pack(side=tk.LEFT)
        ttk.Label(fb_cost_box, text=" / ").pack(side=tk.LEFT)
        self.fallback_cout_entry = ttk.Entry(fb_cost_box, textvariable=self.fallback_cost_out_var, width=9)
        self.fallback_cout_entry.pack(side=tk.LEFT)

        ttk.Label(fallback_frame, text="Staff Rate ($/hr):").grid(row=3, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Entry(fallback_frame, textvariable=self.staff_rate_var, width=12).grid(row=3, column=3, sticky=tk.W, pady=2)

        ttk.Checkbutton(
            fallback_frame,
            text="Confirm non-confidential pack data before sending to external (non-localhost) API endpoints",
            variable=self.confirm_external_var,
        ).grid(row=4, column=0, columnspan=4, sticky=tk.W, pady=(4, 0))

        ttk.Checkbutton(fallback_frame, text="Retain source and exact outputs locally for human review (untick for hashes only)",
                        variable=self.retain_evidence_var).grid(row=5, column=0, columnspan=4, sticky=tk.W)
        btn_bar = ttk.Frame(self.tab_run)
        btn_bar.pack(fill=tk.X, pady=(0, 6))
        self.run_btn = ttk.Button(btn_bar, text="Run Continuity Drill", command=self._on_run)
        self.run_btn.pack(side=tk.LEFT)
        ttk.Button(btn_bar, text="Clear Output", command=lambda: self.output_box.delete("1.0", tk.END)).pack(side=tk.LEFT, padx=(8, 0))

        report_frame = ttk.LabelFrame(self.tab_run, text="Plain-Language Readiness Report", padding=6)
        report_frame.pack(fill=tk.BOTH, expand=True)
        self.output_box = scrolledtext.ScrolledText(report_frame, wrap=tk.WORD, font=("Courier", 10))
        self.output_box.pack(fill=tk.BOTH, expand=True)

    # --- Tab 2: Timed Manual Fallback Rehearsal ---
    def _build_manual_tab(self) -> None:
        top = ttk.Frame(self.tab_manual)
        top.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(top, text="Load Current Drill Pack for Manual Rehearsal", command=self._load_manual_pack).pack(side=tk.LEFT)
        ttk.Label(top, textvariable=self.timer_label_var, font=("TkDefaultFont", 11, "bold")).pack(side=tk.RIGHT)

        ttk.Label(self.tab_manual, textvariable=self.manual_progress_var).pack(anchor=tk.W, pady=(0, 6))

        src_frame = ttk.LabelFrame(self.tab_manual, text="Source Document to Summarize Manually", padding=6)
        src_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.manual_src_box = scrolledtext.ScrolledText(src_frame, height=8, wrap=tk.WORD, state=tk.DISABLED)
        self.manual_src_box.pack(fill=tk.BOTH, expand=True)

        ans_frame = ttk.LabelFrame(self.tab_manual, text="Your Manual Summary (Start Timer, Type Summary, Save Case)", padding=6)
        ans_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.manual_input_box = scrolledtext.ScrolledText(ans_frame, height=6, wrap=tk.WORD)
        self.manual_input_box.pack(fill=tk.BOTH, expand=True)

        controls = ttk.Frame(self.tab_manual)
        controls.pack(fill=tk.X)
        self.start_timer_btn = ttk.Button(controls, text="Start Case Timer", command=self._start_manual_timer, state=tk.DISABLED)
        self.start_timer_btn.pack(side=tk.LEFT)
        self.save_case_btn = ttk.Button(controls, text="Stop Timer & Save Case", command=self._save_manual_case, state=tk.DISABLED)
        self.save_case_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.finish_manual_btn = ttk.Button(
            controls, text="Score & Save Manual Drill Report", command=self._finish_manual_drill, state=tk.DISABLED
        )
        self.finish_manual_btn.pack(side=tk.RIGHT)

    def _load_manual_pack(self) -> None:
        try:
            pack, pack_hash = load_and_validate_pack(Path(self.pack_var.get().strip()))
        except Exception as exc:
            messagebox.showerror("Invalid Pack", str(exc))
            return
        self.manual_pack_hash = pack_hash
        self.manual_pack_path = Path(self.pack_var.get().strip()).resolve()
        self.manual_pack = pack
        self.manual_case_idx = 0
        self.manual_responses = {}
        self.timer_running = False
        self.finish_manual_btn.configure(state=tk.DISABLED)
        self._display_manual_case()

    def _display_manual_case(self) -> None:
        if not self.manual_pack:
            return
        cases = self.manual_pack["cases"]
        if self.manual_case_idx >= len(cases):
            self.manual_progress_var.set(f"All {len(cases)} cases recorded! Click 'Score & Save Manual Drill Report'.")
            self.start_timer_btn.configure(state=tk.DISABLED)
            self.save_case_btn.configure(state=tk.DISABLED)
            self.finish_manual_btn.configure(state=tk.NORMAL)
            return

        case = cases[self.manual_case_idx]
        max_w = self.manual_pack["acceptance_thresholds"]["max_summary_words"]
        self.manual_progress_var.set(
            f"Case {self.manual_case_idx + 1}/{len(cases)} — {case['case_id']}: {case['title']} (Max {max_w} words)"
        )
        self.manual_src_box.configure(state=tk.NORMAL)
        self.manual_src_box.delete("1.0", tk.END)
        self.manual_src_box.insert(tk.END, case["text"])
        self.manual_src_box.configure(state=tk.DISABLED)
        self.manual_input_box.delete("1.0", tk.END)
        self.timer_label_var.set("Timer: 0.0s")
        self.start_timer_btn.configure(state=tk.NORMAL)
        self.save_case_btn.configure(state=tk.DISABLED)

    def _start_manual_timer(self) -> None:
        self.manual_start_time = time.perf_counter()
        self.timer_running = True
        self.start_timer_btn.configure(state=tk.DISABLED)
        self.save_case_btn.configure(state=tk.NORMAL)
        self._tick_timer()

    def _tick_timer(self) -> None:
        if self.timer_running and self.manual_start_time is not None:
            elapsed = time.perf_counter() - self.manual_start_time
            self.timer_label_var.set(f"Timer: {elapsed:.1f}s")
            self.after(200, self._tick_timer)

    def _save_manual_case(self) -> None:
        if not self.manual_pack or self.manual_start_time is None:
            return
        elapsed = max(time.perf_counter() - self.manual_start_time, 0.01)
        case = self.manual_pack["cases"][self.manual_case_idx]
        text = self.manual_input_box.get("1.0", tk.END).strip()
        if not text:
            messagebox.showwarning("Empty Summary", "Please enter a manual summary before saving.")
            return
        self.timer_running = False
        self.manual_responses[case["case_id"]] = (text, round(elapsed, 3))
        self.manual_case_idx += 1
        self._display_manual_case()

    def _finish_manual_drill(self) -> None:
        try:
            path = Path(self.pack_var.get().strip()).resolve()
            _, current_hash = load_and_validate_pack(path)
            if path != self.manual_pack_path or current_hash != self.manual_pack_hash:
                raise ValueError("Pack changed during manual rehearsal; reload the pack and restart.")
            summary = run_drill(
                DrillConfig(
                    pack_path=Path(self.pack_var.get().strip()),
                    primary_mode="simulate",
                    disruption=self.disruption_var.get(),
                    fallback_mode="manual_interactive",
                    db_path=Path(self.db_var.get().strip() or "local_records.db"),
                    report_path=Path(self.report_var.get().strip() or "readiness_report.md"),
                    manual_responses=self.manual_responses,
                    manual_timing_source="stopwatch",
                    retain_evidence_text=bool(self.retain_evidence_var.get()),
                    failover_overhead_sec=float(self.failover_overhead_var.get() or 0.0),
                    staff_hourly_rate_usd=float(self.staff_rate_var.get() or 0.0),
                )
            )
            self.output_box.delete("1.0", tk.END)
            self.output_box.insert(tk.END, summary.report_markdown)
            self._refresh_history()
            self.status_var.set(
                f"Manual drill saved ({summary.run_id}): Fallback screening {summary.fallback_passed}/{summary.total_cases} passed."
            )
            messagebox.showinfo(
                "Manual Rehearsal Complete",
                f"Saved report to {summary.report_path}.\nFallback screening passed: {summary.fallback_passed}/{summary.total_cases}.",
            )
        except Exception as exc:
            messagebox.showerror("Manual Drill Error", str(exc))

    # --- Tab 3: Human Factual Verification Rubric ---
    def _build_review_tab(self) -> None:
        form = ttk.LabelFrame(self.tab_review, text="Structured Human Verification Audit Rubric", padding=8)
        form.pack(fill=tk.X, pady=(0, 8))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

        ttk.Label(form, text="Run ID:").grid(row=0, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_run_id_var).grid(row=0, column=1, sticky=tk.EW, pady=2)
        ttk.Button(form, text="Load Cases", command=self._load_review_cases).grid(row=0, column=2, padx=(6, 0), pady=2)

        ttk.Label(form, text="Case ID:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.rev_case_combo = ttk.Combobox(form, textvariable=self.rev_case_id_var, state="readonly", width=18)
        self.rev_case_combo.grid(row=1, column=1, sticky=tk.W, pady=2)

        ttk.Label(form, text="Reviewer Role:").grid(row=1, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_role_var).grid(row=1, column=3, sticky=tk.EW, pady=2)

        ttk.Label(form, text="Task Completed?:").grid(row=2, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Combobox(form, textvariable=self.rev_completed_var, values=["yes", "no"], state="readonly", width=10).grid(
            row=2, column=1, sticky=tk.W, pady=2
        )

        ttk.Label(form, text="Factual Fidelity (1-5):").grid(row=2, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Combobox(form, textvariable=self.rev_fidelity_var, values=["5", "4", "3", "2", "1"], state="readonly", width=10).grid(
            row=2, column=3, sticky=tk.W, pady=2
        )

        ttk.Label(form, text="Contradictions Found:").grid(row=3, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_contra_var, width=10).grid(row=3, column=1, sticky=tk.W, pady=2)

        ttk.Label(form, text="Unsupported Claims:").grid(row=3, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_unsup_var, width=10).grid(row=3, column=3, sticky=tk.W, pady=2)

        ttk.Label(form, text="Critical Omissions:").grid(row=4, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_omissions_var).grid(row=4, column=1, columnspan=3, sticky=tk.EW, pady=2)

        ttk.Label(form, text="Human Agency Action:").grid(row=5, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Combobox(
            form,
            textvariable=self.rev_agency_var,
            values=["approved", "corrected", "rejected", "switched_to_manual"],
            state="readonly",
            width=20,
        ).grid(row=5, column=1, sticky=tk.W, pady=2)

        ttk.Label(form, text="Audit Notes:").grid(row=6, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        ttk.Entry(form, textvariable=self.rev_notes_var).grid(row=6, column=1, columnspan=3, sticky=tk.EW, pady=2)

        ttk.Label(form, text="Route:").grid(row=7, column=0, sticky=tk.W, pady=2)
        route_combo = ttk.Combobox(form, textvariable=self.rev_route_var, values=["primary", "fallback"], state="readonly", width=12)
        route_combo.grid(row=7, column=1, sticky=tk.W)
        ttk.Button(form, text="Inspect Evidence", command=self._display_review_evidence).grid(row=7, column=2, sticky=tk.W)
        ttk.Button(form, text="Fidelity rubric", command=lambda: messagebox.showinfo("Factual fidelity rubric", "\n".join(f"{k}: {v}" for k,v in FIDELITY_RUBRIC.items()))).grid(row=7, column=3, sticky=tk.W)
        ttk.Checkbutton(form, text="I inspected the exact source and route output shown below", variable=self.rev_inspected_var).grid(row=8, column=0, columnspan=3, sticky=tk.W)
        self.review_save_btn = ttk.Button(form, text="Save Review", command=self._save_human_review, state=tk.DISABLED)
        self.review_save_btn.grid(row=8, column=3, sticky=tk.W, pady=2)
        evidence_frame = ttk.Frame(self.tab_review)
        evidence_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        evidence_frame.columnconfigure(0, weight=1, uniform="evidence")
        evidence_frame.columnconfigure(1, weight=1, uniform="evidence")
        evidence_frame.rowconfigure(0, weight=1)
        self.evidence_boxes = []
        for col, label in enumerate(("Original source (local)", "Exact route output (local)")):
            pane = ttk.LabelFrame(evidence_frame, text=label, padding=4)
            pane.grid(row=0, column=col, sticky=tk.NSEW, padx=2)
            box = scrolledtext.ScrolledText(pane, wrap=tk.WORD, height=8, width=35, state=tk.DISABLED)
            box.pack(fill=tk.BOTH, expand=True)
            self.evidence_boxes.append(box)
        self.evidence_status_var = tk.StringVar(value="Load a run, select a case and route, then inspect evidence.")
        ttk.Label(self.tab_review, textvariable=self.evidence_status_var, wraplength=850).pack(fill=tk.X)
        self.rev_case_combo.bind("<<ComboboxSelected>>", lambda event: self._display_review_evidence())
        route_combo.bind("<<ComboboxSelected>>", lambda event: self._display_review_evidence())
        self.rev_run_id_var.trace_add("write", lambda *args: self._clear_review_evidence())
        self.db_var.trace_add("write", lambda *args: self._clear_review_evidence())

        rev_log_frame = ttk.LabelFrame(self.tab_review, text="Recorded Human Verification Audits for Run", padding=6)
        rev_log_frame.pack(fill=tk.BOTH, expand=True)
        self.review_output = scrolledtext.ScrolledText(rev_log_frame, wrap=tk.WORD, font=("Courier", 10), height=6)
        self.review_output.pack(fill=tk.BOTH, expand=True)

    def _clear_review_evidence(self) -> None:
        self.rev_evidence = None
        self.rev_inspected_var.set(False)
        self.rev_completed_var.set("")
        self.rev_fidelity_var.set("")
        self.rev_agency_var.set("")
        self.rev_contra_var.set("0")
        self.rev_unsup_var.set("0")
        self.rev_omissions_var.set("")
        self.rev_notes_var.set("")
        self.review_save_btn.configure(state=tk.DISABLED)
        for box in self.evidence_boxes:
            box.configure(state=tk.NORMAL)
            box.delete("1.0", tk.END)
            box.configure(state=tk.DISABLED)
        self.evidence_status_var.set("No evidence selected.")

    def _display_review_evidence(self) -> None:
        self._clear_review_evidence()
        try:
            evidence = get_review_evidence(Path(self.db_var.get().strip()), self.rev_run_id_var.get().strip(),
                                           self.rev_case_id_var.get(), self.rev_route_var.get())
            self.rev_evidence = evidence
            for box, text in zip(self.evidence_boxes, (evidence["source_text"], evidence["output_text"])):
                box.configure(state=tk.NORMAL)
                box.insert(tk.END, text)
                box.configure(state=tk.DISABLED)
            self.evidence_status_var.set(f"{evidence['evidence_type']} | {evidence['screening_status']} | SHA-256 {evidence['output_sha256'][:16]}…")
            self.review_save_btn.configure(state=tk.NORMAL)
        except Exception as exc:
            self.evidence_status_var.set(str(exc))

    def _load_review_cases(self) -> None:
        run_id = self.rev_run_id_var.get().strip()
        if not run_id:
            messagebox.showinfo("Enter Run ID", "Enter a Run ID (or select a run in Tab 4 first).")
            return
        try:
            db_path = Path(self.db_var.get().strip() or "local_records.db")
            run = load_run_by_id(db_path, run_id)
            cids = [r["case_id"] for r in run["results"]]
            self.rev_case_combo["values"] = cids
            if cids and self.rev_case_id_var.get() not in cids:
                self.rev_case_id_var.set(cids[0])
            reviews = get_human_reviews(db_path, run_id)
            self.review_output.delete("1.0", tk.END)
            stats = review_statistics(run, reviews)
            stats.pop("route_decisions")
            stats.pop("reviewable_route_keys")
            self.review_output.insert(tk.END, json.dumps(stats, indent=2) + "\n\nReview events:\n" + json.dumps(reviews, indent=2))
            self._display_review_evidence()
        except Exception as exc:
            messagebox.showerror("Load Error", str(exc))

    def _save_human_review(self) -> None:
        try:
            if not self.rev_inspected_var.get() or not self.rev_evidence:
                raise ValueError("Inspect and acknowledge the exact evidence first.")
            if self.rev_completed_var.get() not in ("yes", "no") or not self.rev_fidelity_var.get() or not self.rev_agency_var.get():
                raise ValueError("Choose completion, fidelity score and agency decision explicitly.")
            if (self.rev_evidence["run_id"], self.rev_evidence["case_id"], self.rev_evidence["route"]) != (self.rev_run_id_var.get().strip(), self.rev_case_id_var.get(), self.rev_route_var.get()):
                raise ValueError("Selection changed; reload evidence before reviewing.")
            db_path = Path(self.db_var.get().strip() or "local_records.db")
            rev = record_human_review(
                db_path=db_path,
                run_id=self.rev_run_id_var.get().strip(),
                case_id=self.rev_case_id_var.get().strip(),
                task_completed=(self.rev_completed_var.get() == "yes"),
                factual_fidelity_score=int(self.rev_fidelity_var.get()),
                contradictions_observed=int(self.rev_contra_var.get() or 0),
                unsupported_claims_observed=int(self.rev_unsup_var.get() or 0),
                critical_omissions=self.rev_omissions_var.get(),
                human_agency_action=self.rev_agency_var.get(),
                reviewer_role=self.rev_role_var.get(),
                notes=self.rev_notes_var.get(),
                route=self.rev_route_var.get(), output_sha256=self.rev_evidence["output_sha256"],
            )
            self._load_review_cases()
            self.status_var.set(f"Saved human audit {rev['review_id']} for {rev['case_id']}.")
        except Exception as exc:
            messagebox.showerror("Audit Save Error", str(exc))

    # --- Tab 4: History, Drift Comparison & Reduced-Disclosure Export ---
    def _build_history_tab(self) -> None:
        ctrl = ttk.Frame(self.tab_history)
        ctrl.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(ctrl, text="Refresh History", command=self._refresh_history).pack(side=tk.LEFT)
        ttk.Button(ctrl, text="Send Selected to Human Review", command=self._send_to_review).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(ctrl, text="Compare Selected (2 Runs)", command=self._compare_selected).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(ctrl, text="Reduced-Disclosure Export (Selected)", command=self._export_selected).pack(side=tk.LEFT, padx=(8, 0))

        cols = ("run_id", "timestamp_utc", "disruption_mode", "primary", "fallback", "pack_id")
        self.tree = ttk.Treeview(self.tab_history, columns=cols, show="headings", height=9, selectmode="extended")
        headers = {
            "run_id": "Run ID",
            "timestamp_utc": "Timestamp (UTC)",
            "disruption_mode": "Disruption",
            "primary": "Primary Pass",
            "fallback": "FB screening",
            "pack_id": "Pack ID",
        }
        widths = {"run_id": 215, "timestamp_utc": 150, "disruption_mode": 100, "primary": 95, "fallback": 105, "pack_id": 215}
        for c in cols:
            self.tree.heading(c, text=headers[c])
            self.tree.column(c, width=widths[c], anchor=tk.W)
        self.tree.pack(fill=tk.X, pady=(0, 8))

        diff_frame = ttk.LabelFrame(self.tab_history, text="Drift Comparison / Export Preview", padding=6)
        diff_frame.pack(fill=tk.BOTH, expand=True)
        self.history_output = scrolledtext.ScrolledText(diff_frame, wrap=tk.WORD, font=("Courier", 10))
        self.history_output.pack(fill=tk.BOTH, expand=True)

    def _refresh_history(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        db_path = Path(self.db_var.get().strip() or "local_records.db")
        rows = list_runs(db_path, limit=30)
        for r in rows:
            est = int(r.get("estimated_only_count", 0))
            fb_label = f"{r['fallback_pass_count']}/{r['total_cases']}" + (f" ({est} est)" if est else "")
            self.tree.insert(
                "",
                tk.END,
                values=(
                    r["run_id"],
                    r["timestamp_utc"],
                    r["disruption_mode"],
                    f"{r['primary_pass_count']}/{r['total_cases']}",
                    fb_label,
                    r["pack_id"],
                ),
            )
        if rows and not self.rev_run_id_var.get():
            self.rev_run_id_var.set(rows[0]["run_id"])

    def _send_to_review(self) -> None:
        selected = self.tree.selection()
        if len(selected) != 1:
            messagebox.showinfo("Select One Run", "Select 1 run to load into Tab 3 (Human Factual Verification).")
            return
        run_id = self.tree.item(selected[0], "values")[0]
        self.rev_run_id_var.set(run_id)
        self._load_review_cases()
        self.status_var.set(f"Loaded {run_id} into Tab 3 (Human Factual Verification).")

    def _compare_selected(self) -> None:
        selected = self.tree.selection()
        if len(selected) != 2:
            messagebox.showinfo("Select Two Runs", "Hold Ctrl/Cmd and select exactly 2 runs to compare.")
            return
        vals = [self.tree.item(s, "values") for s in selected]
        vals.sort(key=lambda v: v[1])
        baseline_id, latest_id = vals[0][0], vals[1][0]
        try:
            diff = compare_runs(Path(self.db_var.get().strip()), baseline_id, latest_id)
            self.history_output.delete("1.0", tk.END)
            self.history_output.insert(tk.END, diff["markdown"])
            self.status_var.set(f"Compared {baseline_id} -> {latest_id}: {diff['regression_count']} regression(s).")
        except Exception as exc:
            messagebox.showerror("Comparison Error", str(exc))

    def _export_selected(self) -> None:
        selected = self.tree.selection()
        if len(selected) != 1:
            messagebox.showinfo("Select One Run", "Select 1 run to create a reduced-disclosure community export.")
            return
        run_id = self.tree.item(selected[0], "values")[0]
        db_path = Path(self.db_var.get().strip())
        run = load_run_by_id(db_path, run_id)
        override = False
        reason = role = ""
        if not bool(run.get("share_anonymized_summary", 0)):
            override = messagebox.askyesno(
                "Governance Opt-In Required",
                "This drill pack sets 'share_anonymized_summary' to false.\n"
                "Do you want to override this governance preference after manual review?",
            )
            if not override:
                return
            role = simpledialog.askstring("Authorization", "Your authorized organizational role:", parent=self) or ""
            reason = simpledialog.askstring("Reason", "Why is this override authorized? (local audit log only)", parent=self) or ""
            if not role.strip() or not reason.strip():
                messagebox.showinfo("Export cancelled", "Role and reason are required.")
                return

        out_path = filedialog.asksaveasfilename(
            title="Save Reduced-Disclosure Community Export",
            defaultextension=".json",
            initialfile=f"{run_id}_sanitized_export.json",
            filetypes=[("JSON files", "*.json")],
        )
        if not out_path:
            return
        try:
            bundle = export_anonymized_summary(db_path, run_id, Path(out_path), allow_override_governance=override, override_reason=reason, authorized_role=role)
            self.history_output.delete("1.0", tk.END)
            self.history_output.insert(tk.END, json.dumps(bundle, indent=2))
            self.status_var.set(f"Exported sanitized summary to {Path(out_path).name}")
        except Exception as exc:
            messagebox.showerror("Export Error", str(exc))

    # --- Helpers ---
    def _toggle_endpoint_fields(self) -> None:
        p_state = tk.NORMAL if self.primary_mode_var.get() == "openai_compatible" else tk.DISABLED
        for w in (
            self.primary_url_entry,
            self.primary_model_entry,
            self.primary_key_entry,
            self.primary_cin_entry,
            self.primary_cout_entry,
        ):
            w.configure(state=p_state)
        f_state = tk.NORMAL if self.fallback_mode_var.get() == "openai_compatible" else tk.DISABLED
        for w in (
            self.fallback_url_entry,
            self.fallback_model_entry,
            self.fallback_key_entry,
            self.fallback_cin_entry,
            self.fallback_cout_entry,
        ):
            w.configure(state=f_state)

    def _browse_pack(self) -> None:
        path = filedialog.askopenfilename(title="Select Drill Pack JSON", filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if path:
            self.pack_var.set(path)

    def _browse_db(self) -> None:
        path = filedialog.asksaveasfilename(title="Select Local SQLite DB", defaultextension=".db", filetypes=[("SQLite DB", "*.db")])
        if path:
            self.db_var.set(path)
            self._refresh_history()

    def _browse_report(self) -> None:
        path = filedialog.asksaveasfilename(title="Save Markdown Report As", defaultextension=".md", filetypes=[("Markdown", "*.md")])
        if path:
            self.report_var.set(path)

    def _validate_selected_pack(self) -> None:
        try:
            pack, sha = load_and_validate_pack(Path(self.pack_var.get().strip()))
            messagebox.showinfo(
                "Valid Drill Pack",
                f"Pack '{pack['pack_id']}' passed schema & privacy checks!\nCases: {len(pack['cases'])}\n"
                f"Classification: {pack['data_classification']}\nSHA-256: {sha[:16]}...",
            )
        except Exception as exc:
            messagebox.showerror("Validation Failed", str(exc))

    def _on_run(self) -> None:
        pack_path = Path(self.pack_var.get().strip())
        if not pack_path.is_file():
            messagebox.showerror("Missing Drill Pack", f"File not found:\n{pack_path}")
            return

        try:
            primary_ep = (
                EndpointConfig(
                    url=self.primary_url_var.get().strip(),
                    model=self.primary_model_var.get().strip(),
                    api_key_env=self.primary_key_env_var.get().strip(),
                    cost_per_1k_input_usd=float(self.primary_cost_in_var.get() or 0.0),
                    cost_per_1k_output_usd=float(self.primary_cost_out_var.get() or 0.0),
                )
                if self.primary_mode_var.get() == "openai_compatible"
                else None
            )
            fallback_ep = (
                EndpointConfig(
                    url=self.fallback_url_var.get().strip(),
                    model=self.fallback_model_var.get().strip(),
                    api_key_env=self.fallback_key_env_var.get().strip(),
                    cost_per_1k_input_usd=float(self.fallback_cost_in_var.get() or 0.0),
                    cost_per_1k_output_usd=float(self.fallback_cost_out_var.get() or 0.0),
                )
                if self.fallback_mode_var.get() == "openai_compatible"
                else None
            )

            config = DrillConfig(
                pack_path=pack_path,
                primary_mode=self.primary_mode_var.get(),
                disruption=self.disruption_var.get(),
                fallback_mode=self.fallback_mode_var.get(),
                db_path=Path(self.db_var.get().strip() or "local_records.db"),
                report_path=Path(self.report_var.get().strip() or "readiness_report.md"),
                primary_endpoint=primary_ep,
                fallback_endpoint=fallback_ep,
                failover_overhead_sec=float(self.failover_overhead_var.get() or 0.0),
                staff_hourly_rate_usd=float(self.staff_rate_var.get() or 0.0),
                confirm_external_transmission=bool(self.confirm_external_var.get()),
                retain_evidence_text=bool(self.retain_evidence_var.get()),
            )
        except ValueError as exc:
            messagebox.showerror("Invalid Numeric Input", str(exc))
            return

        self.run_btn.configure(state=tk.DISABLED)
        self.status_var.set("Running continuity drill...")

        def worker() -> None:
            try:
                summary = run_drill(config)
                self.after(0, lambda: self._on_complete(summary))
            except Exception as exc:
                self.after(0, lambda err=exc: self._on_error(err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_complete(self, summary) -> None:
        self.output_box.delete("1.0", tk.END)
        self.output_box.insert(tk.END, summary.report_markdown)
        self.rev_run_id_var.set(summary.run_id)
        self._refresh_history()
        self.status_var.set(
            f"Done ({summary.run_id}): Primary {summary.primary_passed}/{summary.total_cases} | "
            f"Fallback screening {summary.fallback_passed}/{summary.total_cases} — saved to {summary.report_path.name}"
        )
        self.run_btn.configure(state=tk.NORMAL)

    def _on_error(self, exc: Exception) -> None:
        self.status_var.set("Drill failed — see error dialog.")
        self.run_btn.configure(state=tk.NORMAL)
        messagebox.showerror("Continuity Drill Error", str(exc))


def main() -> None:
    app = ContinuityDrillApp()
    app.mainloop()


if __name__ == "__main__":
    main()
