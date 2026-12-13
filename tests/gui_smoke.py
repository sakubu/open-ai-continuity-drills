"""Optional GUI smoke test; synthetic scripted review, not human factual verification."""
import sys
import tempfile
import traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import gui_runner as gui
from continuity_drill import get_human_reviews


def main():
    with tempfile.TemporaryDirectory() as d:
        app = gui.ContinuityDrillApp()
        app.db_var.set(str(Path(d) / 'records.db'))
        app.report_var.set(str(Path(d) / 'report.md'))
        errors, success = [], []
        original_error = gui.messagebox.showerror
        gui.messagebox.showerror = lambda title, msg: errors.append((title, msg))
        def finish():
            try:
                if app.run_btn.instate(['disabled']):
                    app.after(25, finish)
                    return
                assert not errors, errors
                assert Path(app.report_var.get()).is_file()
                app._load_review_cases()
                assert app.rev_evidence and app.rev_evidence['route'] == 'fallback'
                assert app.evidence_boxes[0].get('1.0', 'end-1c') == app.rev_evidence['source_text']
                assert app.evidence_boxes[1].get('1.0', 'end-1c') == app.rev_evidence['output_text']
                # Scripted test values, not a substantive human review of this summary.
                app.rev_inspected_var.set(True)
                app.rev_completed_var.set('yes')
                app.rev_fidelity_var.set('5')
                app.rev_agency_var.set('approved')
                app._save_human_review()
                assert not errors, errors
                reviews = get_human_reviews(Path(app.db_var.get()), app.rev_run_id_var.get())
                assert len(reviews) == 1 and reviews[0]['review_status'] == 'HUMAN_VERIFIED'
                app.rev_route_var.set('primary')
                app._display_review_evidence()
                assert app.rev_evidence is None
                success.append(True)
            except Exception:
                errors.append(traceback.format_exc())
            app.quit()
        def start():
            app._on_run()
            app.after(25, finish)
        try:
            app.after(0, start)
            app.after(10000, app.quit)
            app.mainloop()
        finally:
            app.destroy()
            gui.messagebox.showerror = original_error
        assert success and not errors, errors
    print('GUI smoke test PASSED: offline run, evidence display, scripted review save, unavailable primary route rejection.')


if __name__ == '__main__':
    main()
