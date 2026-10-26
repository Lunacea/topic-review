"""Round 4 review reproductions; temporary DB, no network or production writes.

Run: .venv/bin/python docs/archive/reviews/scripts/round4_checks.py
Assertions preserve the observed behavior, not the desired specification.
"""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "study/tests"))
from test_round2_fixes import setup
from fastapi.testclient import TestClient
from review_study import analysis, assess, db, generate, participant
from review_study.adapters.offline import HashEmbed
from review_study.config import Settings
from review_study.experiment import create_invite, start_session
from review_study.ingest import base_corpus
from review_study.schemas import Assessment
from review_study.web.app import create_app


def main():
    result = {}
    for states in (("absent", "unverified"), ("unverified", "absent")):
        collector = assess._Collector([
            {"key": "e1", "text": "半年使用時の異音", "evidence": "conditional"}
        ])
        for state in states:
            collector.add(Assessment.model_validate({"elements": [
                {"key": "e1", "state": state}
            ]}), {}, {})
        actual = collector.finish()[0].state
        assert actual == "absent"
        result["explicit_unknown_" + "_then_".join(states)] = {
            "state": actual, "overall": db.derive_status([actual]),
            "fully_checked": collector._fully_checked("e1"),
        }

    with tempfile.TemporaryDirectory(prefix="topic-review-round4-") as directory:
        settings = Settings(db_path=Path(directory) / "test.db", daily_call_limit=10000)
        conn = db.open_db(settings.db_path)
        p = setup.__wrapped__(conn, settings, HashEmbed())
        client = TestClient(create_app(settings))
        _, code = create_invite(conn, condition_id=p["condition_id"], role="buyer")
        client.post("/p", data={"code": code})
        item = p["item_ids"][0]
        client.post("/p/demand", data={"item_id": item, "state": "pending"})
        client.post("/p/stage")
        page = client.get("/p/task").text
        response = client.post("/p/demand", data={"item_id": item, "state": "withdrawn"},
                               follow_redirects=False)
        actual = conn.execute("SELECT state FROM demand_current WHERE item_id = ?",
                              (item,)).fetchone()["state"]
        assert response.status_code == 303 and actual == "withdrawn"
        result["stage_two_edits_stage_one_current_record"] = {
            "demand_form_present": 'action="/p/demand"' in page,
            "withdraw_status": response.status_code, "current_state": actual,
            "historical_demand_rows": conn.execute("SELECT COUNT(*) FROM demand_event").fetchone()[0],
        }

        generate.unpublish(conn, [item])
        text = conn.execute("SELECT text FROM item WHERE id = ?", (item,)).fetchone()[0]
        result["frozen_item_text_after_unpublish"] = text in client.get("/p/task").text
        assert result["frozen_item_text_after_unpublish"]

        corpus = base_corpus(p["material_id"])
        gain_before = analysis.rq3_gain(conn, item_ids=[item], corpus_key=corpus,
                                       before=0, after=1)
        _, owner_code = create_invite(conn, condition_id=p["condition_id"], role="owner")
        owner = start_session(conn, owner_code)
        ctx = participant.context(conn, owner["id"])
        participant.add_supplement(conn, ctx, item_id=item, body="私の場合は静かでした。")
        gain_after = analysis.rq3_gain(conn, item_ids=[item], corpus_key=corpus,
                                      before=0, after=1)
        assert ctx.corpus_key != corpus
        assert gain_before["supplements"] == 0 and gain_after["supplements"] == 1
        result["unrelated_corpus_post_changes_count"] = {
            "same_comparison_count_before": gain_before["supplements"],
            "same_comparison_count_after": gain_after["supplements"],
            "post_corpus_differs": ctx.corpus_key != corpus,
            "compared_corpus_revision": conn.execute(
                "SELECT revision FROM corpus WHERE key = ?", (corpus,)
            ).fetchone()[0],
        }
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
