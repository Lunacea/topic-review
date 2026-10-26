"""Review observations on element aggregation and frozen-session boundaries.

Run: .venv/bin/python docs/archive/reviews/scripts/round3_checks.py
Uses existing test fixtures, a temporary DB and scripted model responses only.
"""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "study/tests"))
from test_round2_fixes import setup  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from review_study import assess, analysis, db, generate  # noqa: E402
from review_study.adapters.offline import HashEmbed  # noqa: E402
from review_study.config import Settings  # noqa: E402
from review_study.experiment import create_invite  # noqa: E402
from review_study.ingest import base_corpus  # noqa: E402
from review_study.schemas import Assessment  # noqa: E402
from review_study.web.app import create_app  # noqa: E402

ELEMENTS = [{"key": "e1", "text": "半年使用時の異音", "evidence": "conditional"}]


def add(c, key, state, spans=()):
    c.add(Assessment.model_validate({"elements": [{
        "key": key, "state": state,
        "evidence": [{"span": s} for s in spans],
    }]}), {"S1": "span1"}, {"S1": "doc1"})


def state(c):
    return {"state": c.finish()[0].state,
            "overall": db.derive_status([e.state for e in c.finish()]),
            "unknown_keys": c.unknown_keys, "all_batches_ok": c.all_batches_ok}


def main():
    result = {}
    c = assess._Collector(ELEMENTS)
    add(c, "e1", "conditional", ["S1"])
    add(c, "e1", "supported")
    result["unsupported_upgrade_uses_old_evidence"] = state(c)
    c = assess._Collector(ELEMENTS)
    add(c, "e1", "absent")
    add(c, "unknown", "supported", ["S1"])
    result["unexamined_element_after_unknown_key"] = state(c)
    c = assess._Collector(ELEMENTS)
    add(c, "e1", "supported", ["nonexistent"])
    result["invalid_evidence_becomes_absence"] = state(c)

    with tempfile.TemporaryDirectory(prefix="topic-review-round3-") as directory:
        settings = Settings(db_path=Path(directory) / "test.db", daily_call_limit=10000)
        conn = db.open_db(settings.db_path)
        p = setup.__wrapped__(conn, settings, HashEmbed())
        client = TestClient(create_app(settings))
        _, code = create_invite(conn, condition_id=p["condition_id"], role="buyer")
        client.post("/p", data={"code": code})
        item = p["item_ids"][0]
        page = client.get("/p/task")
        result["evidence_available_before_expression"] = {
            "link_present": f'/p/item/{item}' in page.text,
            "evidence_page_status": client.get(f"/p/item/{item}").status_code,
            "demand_count": conn.execute("SELECT COUNT(*) FROM demand_event").fetchone()[0],
        }
        generate.unpublish(conn, [item])
        result["frozen_item_rejected_after_unpublish"] = {
            "still_displayed": f'/p/item/{item}' in client.get('/p/task').text,
            "submit_status": client.post('/p/demand', data={
                'item_id': item, 'state': 'pending'
            }, follow_redirects=False).status_code,
        }
        gain = analysis.rq3_gain(conn, item_ids=p["item_ids"],
            corpus_key=base_corpus(p["material_id"]), before=0, after=1)
        result["gain_without_baseline_or_post"] = {
            "newly_supported": gain["newly_supported_elements"],
            "supplements": conn.execute("SELECT COUNT(*) FROM supplement").fetchone()[0],
        }
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
