"""Review the new trial metrics using a temporary DB and offline demo data.

Run: .venv/bin/python docs/archive/reviews/scripts/round5_checks.py
"""
from pathlib import Path
import json
import tempfile

from review_study import db, demo, trial


def main():
    with tempfile.TemporaryDirectory(prefix="review-round5-") as directory:
        conn = db.open_db(Path(directory) / "test.db")
        experiment = demo.setup(conn)["experiment_id"]
        result = {}
        for name, texts in (
            ("zero_records", []),
            ("combined", ["課題に合う質問です。さらに課題外の質問もあります。"]),
            ("split", ["課題に合う質問です。", "課題外の質問もあります。"]),
        ):
            code = trial.create_invite(conn, experiment, method="free_text", first_slot=0)
            session = trial.start_session(conn, code)
            sid = session["id"]
            trial.complete_intro(conn, sid)
            slot = trial.slot_for_phase(conn, session, 1)
            needs = list(conn.execute(
                "SELECT * FROM scenario_need WHERE scenario_id = ? ORDER BY ord",
                (slot["scenario_id"],),
            ))
            for text in texts:
                trial.add_free_text(conn, sid, 1, text)
            trial.confirm_task(conn, sid, 1)
            for i, record in enumerate(trial.confirmed_records(conn, sid, 1)):
                for coder in ("reviewer1", "reviewer2"):
                    trial.save_coding(conn, coder, record["id"], {
                        n["id"]: "match" if i == 0 and j == 0 else "none"
                        for j, n in enumerate(needs)
                    })
            metrics = trial.session_metrics(conn, sid)
            result[name] = {k: metrics[k] for k in ("records_1", "precision", "recall")}
            result[name]["needs_total"] = len(needs)
            result[name]["needs_in_reviews"] = sum(n["in_reviews"] for n in needs)
        assert result["zero_records"]["recall"] is None
        assert result["combined"]["precision"] == 1
        assert result["split"]["precision"] == 0.5
        assert result["combined"]["recall"] == result["split"]["recall"]
        print(json.dumps(result, ensure_ascii=False, indent=2))
        conn.close()


if __name__ == "__main__":
    main()
