"""Round-2 review observations; uses a temporary DB and existing test fixtures.

Run from repository root: .venv/bin/python docs/archive/reviews/scripts/round2_checks.py
These reproduce current behavior, not acceptance tests for the desired behavior.
No network/model server or repository study.db is used.
"""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "study/tests"))

from conftest import caller_for  # noqa: E402
from test_web import prepared  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from review_study import assess, db  # noqa: E402
from review_study.adapters.offline import HashEmbed  # noqa: E402
from review_study.config import Settings  # noqa: E402
from review_study.experiment import (  # noqa: E402
    ConditionSpec, build_snapshot, create_condition, create_invite,
)
from review_study.ingest import base_corpus  # noqa: E402
from review_study.schemas import Assessment, Evidence, NormalizedQuestion  # noqa: E402
from review_study.web.app import create_app  # noqa: E402


def main():
    result = {}
    collector = assess._Collector(["使用期間", "異音"])
    collector.add(Assessment(status="answerable", evidence=[
        Evidence(span_id="S1", element="使用期間")
    ]), {"S1": "span1"})
    result["incomplete_answerable"] = {
        "status": collector.status(), "missing": collector.missing(),
        "unmatched_claim": collector.unmatched_claim(),
    }
    result["substring_match"] = assess.match_element("音", ["静音モード", "音の大きさ"])

    with tempfile.TemporaryDirectory(prefix="topic-review-round2-") as directory:
        settings = Settings(db_path=Path(directory) / "test.db", daily_call_limit=10000)
        conn = db.open_db(settings.db_path)
        embed = HashEmbed()
        cache_caller = caller_for(conn, settings, [
            json.dumps({"question": "最初の条件での質問です"}),
            json.dumps({"question": "別の条件での質問です"}),
        ])
        cache_args = dict(kind="round2-cache", prompt_version="review-1", schema_version="1",
                          model_cls=NormalizedQuestion, system="same", user="same")
        first = cache_caller.call(**cache_args, options={"seed": 1})
        second = cache_caller.call(**cache_args, options={"seed": 2})
        result["different_seed_reuses_cache"] = {
            "second_cached": second[2], "same_run_id": first[1] == second[1],
        }
        p = prepared.__wrapped__(conn, settings, embed)
        app = create_app(settings)
        owner = TestClient(app)
        _, owner_code = create_invite(conn, condition_id=p["condition_id"], role="owner")
        owner.post("/p", data={"code": owner_code})
        before = owner.get("/p/task").text
        build_snapshot(conn, experiment_id=p["experiment_id"], condition_id=p["condition_id"],
                       demand_counts={p["item_ids"][1]: 99}, demand_counts_note="review test")
        after = owner.get("/p/task").text
        result["frozen_session_changes"] = {
            "before_5": "5人が知りたい" in before,
            "after_99": "99人が知りたい" in after,
        }
        build_snapshot(conn, experiment_id=p["experiment_id"], condition_id=p["condition_id"])
        zero = owner.get("/p/task").text
        result["zero_demand_still_visible"] = "半年使った後に異音は出ないか" in zero

        anonymous = TestClient(app)
        rate = anonymous.get("/research/rate", params={"judge": "reviewer", "item_set": p["proposed"]})
        result["rating_without_material"] = {
            "asks_answerability": "対象のレビュー群で回答が得られますか" in rate.text,
            "review_text_present": "弱運転はとても静かです。" in rate.text,
            "product_name_present": "卓上サーキュレーター AirCalm X1" in rate.text,
        }
        result["anonymous_research_status"] = anonymous.get("/research").status_code

        free_id = create_condition(conn, p["experiment_id"], ConditionSpec(
            name="round2-free", material_id=p["material_id"], item_set_id=p["proposed"],
            request_input="free_text"))
        build_snapshot(conn, experiment_id=p["experiment_id"], condition_id=free_id)
        buyer = TestClient(app)
        _, buyer_code = create_invite(conn, condition_id=free_id, role="buyer")
        buyer.post("/p", data={"code": buyer_code})
        free = buyer.get("/p/task").text
        result["free_condition_has_reaction_forms"] = 'action="/p/reaction"' in free
        result["buyer_can_post_owner_supplement"] = buyer.post("/p/supplement", data={
            "item_id": p["item_ids"][1], "body": "review test body"
        }, follow_redirects=False).status_code
        result["stored_supplements_from_buyer"] = conn.execute(
            "SELECT COUNT(*) FROM supplement x JOIN session s ON s.id=x.session_id WHERE s.role='buyer'"
        ).fetchone()[0]
        buyer.post("/p/end")
        buyer.post("/p", data={"code": buyer_code})
        result["ended_session_accepts_demand"] = buyer.post("/p/demand", data={
            "item_id": p["item_ids"][1], "state": "pending"
        }, follow_redirects=False).status_code

        item_client = TestClient(app)
        _, item_code = create_invite(conn, condition_id=p["condition_id"], role="buyer")
        item_client.post("/p", data={"code": item_code})
        items = item_client.get("/p/task").text
        result["item_condition_free_text_form"] = 'action="/p/free-text"' in items

        def conflicting(system, user):
            return json.dumps({"status": "undetermined", "evidence": [
                {"span_id": "S1", "element": "運転モード"},
                {"span_id": "S1", "element": "音"},
            ], "conflicts": ["same-condition contradictory evidence"], "missing": []})

        outcome = assess.assess_item(conn, caller_for(conn, settings, conflicting), embed,
            item_id=p["item_ids"][0], corpus_key=base_corpus(p["material_id"]),
            stop_on_answerable=False)
        result["full_sweep_conflict"] = {"status": outcome.status, "conflicts": outcome.conflicts}
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
