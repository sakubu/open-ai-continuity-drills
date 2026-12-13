#!/usr/bin/env python3
"""
Open AI Continuity Drills - Tabbed Desktop Application (Tkinter, Standard Library)

Tabs:
  1. Run Continuity Drill: Validate & run simulated or live OpenAI-compatible continuity drills.
  2. Timed Manual Fallback: Interactive stopwatch for staff to test real human fallback
     speed and concept accuracy without using an AI provider.
  3. History, Drift Compare & Export: Browse local SQLite runs, compare two runs for silent
     regressions, and export opt-in anonymized JSON bundles.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from continuity_drill import (  # noqa: E402
    DrillConfig,
    EndpointConfig,
    compare_runs,
    export_anonymized_summary,
    list_runs,
    load_and_validate_pack,
    run_drill,
)


class ContinuityDrillApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Open AI Continuity Drills (v0.3)")
        self.geometry("980x780")
        self.minsize(860, 680)

        self.repo_root = SRC_DIR.parent
        default_pack = self.repo_root / "examples" / "edu_summary_drill_pack.json"

        self.pack_var = tk.StringVar(value=str(default_pack) if default_pack.exists() else "")
        self.db_var = tk.StringVar(value=str(self.repo_root / "local_records.db"))
        self.report_var = tk.StringVar(value=str(self.repo_root / "readiness_report.md"))

        self.primary_mode_var = tk.StringVar(value="simulate")
        self.primary_url_var = tk.StringVar(value="http://localhost:11434/v1/chat/completions")
        self.primary_model_var = tk.StringVar(value="llama3.2")
        self.primary_key_env_var = tk.StringVar(value="OPENAI_API_KEY")
        self.disruption_var = tk.StringVar(value="outage")

        self.fallback_mode_var = tk.StringVar(value="local_extractive")
        self.fallback_url_var = tk.StringVar(value="http://localhost:11434/v1/chat/completions")
        self.fallback_model_var = tk.StringVar(value="llama3.2")
        self.fallback_key_env_var = tk.StringVar(value="")

        self.status_var = tk.StringVar(
            value="Ready. Use public or synthetic drill packs; API keys are read only from environment variables."
        )

        # State for Tab 2 (Manual Fallback Stopwatch)
        self.manual_pack = None
        self.manual_case_idx = 0
        self.manual_start_time = None
        self.manual_responses = {}
        self.timer_running = False
        self.timer_label_var = tk.StringVar(value="Timer: 0.0s")
        self.manual_progress_var = tk.StringVar(value="Load a drill pack to start a timed manual rehearsal.")

        self._build_ui()
        self._toggle_endpoint_fields()
        self._refresh_history()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            outer,
            text="Open AI Continuity Drills — Local-First Exit Rehearsal & Drift Audit",
            font=("TkDefaultFont", 13, "bold"),
        ).pack(anchor=tk.W, pady=(0, 6))

        notebook = ttk.Notebook(outer)
        notebook.pack(fill=tk.BOTH, expand=True)

        self.tab_run = ttk.Frame(notebook, padding=10)
        self.tab_manual = ttk.Frame(notebook, padding=10)
        self.tab_history = ttk.Frame(notebook, padding=10)

        notebook.add(self.tab_run, text="1. Run Continuity Drill")
        notebook.add(self.tab_manual, text="2. Timed Manual Fallback")
        notebook.add(self.tab_history, text="3. History, Drift Compare & Export")

        self._build_run_tab()
        self._build_manual_tab()
        self._build_history_tab()

        status_bar = ttk.Label(outer, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(6, 3))
        status_bar.pack(fill=tk.X, pady=(6, 0))

    # --- Tab 1: Run Drill ---
    def _build_run_tab(self) -> None:
        file_frame = ttk.LabelFrame(self.tab_run, text="Portable Drill Pack & Local Provenance", padding=8)
        file_frame.pack(fill=tk.X, pady=(0, 8))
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

        primary_frame = ttk.LabelFrame(self.tab_run, text="Primary Route & Disruption Mode", padding=8)
        primary_frame.pack(fill=tk.X, pady=(0, 8))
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

        fallback_frame = ttk.LabelFrame(self.tab_run, text="Fallback / Replacement Route", padding=8)
        fallback_frame.pack(fill=tk.X, pady=(0, 8))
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

        ttk.Label(fallback_frame, text="Fallback URL:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.fallback_url_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_url_var)
        self.fallback_url_entry.grid(row=1, column=1, columnspan=3, sticky=tk.EW, pady=2)

        ttk.Label(fallback_frame, text="Fallback Model:").grid(row=2, column=0, sticky=tk.W, padx=(0, 6), pady=2)
        self.fallback_model_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_model_var)
        self.fallback_model_entry.grid(row=2, column=1, sticky=tk.EW, pady=2)

        ttk.Label(fallback_frame, text="Fallback Key Env:").grid(row=2, column=2, sticky=tk.W, padx=(12, 6), pady=2)
        self.fallback_key_entry = ttk.Entry(fallback_frame, textvariable=self.fallback_key_env_var)
        self.fallback_key_entry.grid(row=2, column=3, sticky=tk.EW, pady=2)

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
            pack, _ = load_and_validate_pack(Path(self.pack_var.get().strip()))
        except Exception as exc:
            messagebox.showerror("Invalid Pack", str(exc))
            return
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
        elapsed = time.perf_counter() - self.manual_start_time
        self.timer_running = False
        case = self.manual_pack["cases"][self.manual_case_idx]
        text = self.manual_input_box.get("1.0", tk.END).strip()
        if not text:
            messagebox.showwarning("Empty Summary", "Please enter a manual summary before saving.")
            self.timer_running = True
            self._tick_timer()
            return
        self.manual_responses[case["case_id"]] = (text, round(elapsed, 3))
        self.manual_case_idx += 1
        self._display_manual_case()

    def _finish_manual_drill(self) -> None:
        try:
            summary = run_drill(
                DrillConfig(
                    pack_path=Path(self.pack_var.get().strip()),
                    primary_mode="simulate",
                    disruption=self.disruption_var.get(),
                    fallback_mode="manual_interactive",
                    db_path=Path(self.db_var.get().strip() or "local_records.db"),
                    report_path=Path(self.report_var.get().strip() or "readiness_report.md"),
                    manual_responses=self.manual_responses,
                )
            )
            self.output_box.delete("1.0", tk.END)
            self.output_box.insert(tk.END, summary.report_markdown)
            self._refresh_history()
            self.status_var.set(
                f"Manual drill saved ({summary.run_id}): Fallback {summary.fallback_passed}/{summary.total_cases} passed."
            )
            messagebox.showinfo(
                "Manual Rehearsal Complete",
                f"Saved report to {summary.report_path}.\nFallback passed: {summary.fallback_passed}/{summary.total_cases}.\n"
                "See Tab 1 or Tab 3 for full details.",
            )
        except Exception as exc:
            messagebox.showerror("Manual Drill Error", str(exc))

    # --- Tab 3: History, Drift Comparison & Anonymized Export ---
    def _build_history_tab(self) -> None:
        ctrl = ttk.Frame(self.tab_history)
        ctrl.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(ctrl, text="Refresh History", command=self._refresh_history).pack(side=tk.LEFT)
        ttk.Button(ctrl, text="Compare Selected (2 Runs)", command=self._compare_selected).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(ctrl, text="Export Anonymized Summary (Selected)", command=self._export_selected).pack(side=tk.LEFT, padx=(8, 0))

        cols = ("run_id", "timestamp_utc", "disruption_mode", "primary", "fallback", "pack_id")
        self.tree = ttk.Treeview(self.tab_history, columns=cols, show="headings", height=9, selectmode="extended")
        headers = {
            "run_id": "Run ID",
            "timestamp_utc": "Timestamp (UTC)",
            "disruption_mode": "Disruption",
            "primary": "Primary Pass",
            "fallback": "Fallback Pass",
            "pack_id": "Pack ID",
        }
        widths = {"run_id": 210, "timestamp_utc": 150, "disruption_mode": 100, "primary": 95, "fallback": 95, "pack_id": 210}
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
            self.tree.insert(
                "",
                tk.END,
                values=(
                    r["run_id"],
                    r["timestamp_utc"],
                    r["disruption_mode"],
                    f"{r['primary_pass_count']}/{r['total_cases']}",
                    f"{r['fallback_pass_count']}/{r['total_cases']}",
                    r["pack_id"],
                ),
            )

    def _compare_selected(self) -> None:
        selected = self.tree.selection()
        if len(selected) != 2:
            messagebox.showinfo("Select Two Runs", "Hold Ctrl/Cmd and select exactly 2 runs to compare (older = baseline, newer = latest).")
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
            messagebox.showinfo("Select One Run", "Select 1 run to create an anonymized opt-in community export.")
            return
        run_id = self.tree.item(selected[0], "values")[0]
        out_path = filedialog.asksaveasfilename(
            title="Save Anonymized Community Export",
            defaultextension=".json",
            initialfile=f"{run_id}_anonymized.json",
            filetypes=[("JSON files", "*.json")],
        )
        if not out_path:
            return
        try:
            bundle = export_anonymized_summary(Path(self.db_var.get().strip()), run_id, Path(out_path))
            self.history_output.delete("1.0", tk.END)
            self.history_output.insert(tk.END, json.dumps(bundle, indent=2))
            self.status_var.set(f"Exported anonymized summary to {Path(out_path).name}")
        except Exception as exc:
            messagebox.showerror("Export Error", str(exc))

    # --- Helpers ---
    def _toggle_endpoint_fields(self) -> None:
        p_state = tk.NORMAL if self.primary_mode_var.get() == "openai_compatible" else tk.DISABLED
        for w in (self.primary_url_entry, self.primary_model_entry, self.primary_key_entry):
            w.configure(state=p_state)
        f_state = tk.NORMAL if self.fallback_mode_var.get() == "openai_compatible" else tk.DISABLED
        for w in (self.fallback_url_entry, self.fallback_model_entry, self.fallback_key_entry):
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
                f"Pack '{pack['pack_id']}' is valid!\nCases: {len(pack['cases'])}\n"
                f"Classification: {pack['data_classification']}\nSHA-256: {sha[:16]}...",
            )
        except Exception as exc:
            messagebox.showerror("Validation Failed", str(exc))

    def _on_run(self) -> None:
        pack_path = Path(self.pack_var.get().strip())
        if not pack_path.is_file():
            messagebox.showerror("Missing Drill Pack", f"File not found:\n{pack_path}")
            return

        primary_ep = (
            EndpointConfig(
                url=self.primary_url_var.get().strip(),
                model=self.primary_model_var.get().strip(),
                api_key_env=self.primary_key_env_var.get().strip(),
            )
            if self.primary_mode_var.get() == "openai_compatible"
            else None
        )
        fallback_ep = (
            EndpointConfig(
                url=self.fallback_url_var.get().strip(),
                model=self.fallback_model_var.get().strip(),
                api_key_env=self.fallback_key_env_var.get().strip(),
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
        )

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
        self._refresh_history()
        self.status_var.set(
            f"Done ({summary.run_id}): Primary {summary.primary_passed}/{summary.total_cases} | "
            f"Fallback {summary.fallback_passed}/{summary.total_cases} — saved to {summary.report_path.name}"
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
