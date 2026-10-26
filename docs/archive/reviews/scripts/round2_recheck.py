"""第2回レビューで観測された振る舞いを，修正後の実装で確認し直す.

`round2_checks.py` と同じ項目を，同じ鍵で出力する。あちらは修正前の
実装を観測するもので，判定の出力形式が変わったため実行できなくなった。
比較できるよう，こちらは同じ鍵の並びを保っている。

実行：.venv/bin/python docs/archive/reviews/scripts/round2_recheck.py
一時DBだけを使う。モデルサーバにも、リポジトリの study.db にも触れない。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "study/tests"))

from conftest import SAMPLE, KeywordJudge, caller_for, generation_json  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from review_study import assess, db, generate  # noqa: E402
from review_study.adapters.offline import HashEmbed  # noqa: E402
from review_study.config import Settings  # noqa: E402
from review_study.experiment import (  # noqa: E402
    ConditionSpec,
    build_snapshot,
    create_condition,
    create_experiment,
    create_invite,
)
from review_study.ingest import base_corpus, import_material  # noqa: E402
from review_study.llm import StructuredCaller  # noqa: E402
from review_study.schemas import Assessment, NormalizedQuestion  # noqa: E402
from review_study.web.app import create_app  # noqa: E402

ELEMENTS = [
    {"key": "e1", "text": "使用期間", "evidence": "conditional"},
    {"key": "e2", "text": "異音の有無", "evidence": "general"},
]


def collect(states: dict[str, str], evidence: dict[str, str], conflicts=None):
    collector = assess._Collector(ELEMENTS)
    collector.add(
        Assessment.model_validate(
            {
                "elements": [
                    {
                        "key": key,
                        "state": state,
                        "evidence": (
                            [{"span": evidence[key], "condition": ""}] if key in evidence else []
                        ),
                    }
                    for key, state in states.items()
                ],
                "conflicts": conflicts or [],
            }
        ),
        {"S1": "span1", "S2": "span2"},
        {"S1": "doc1", "S2": "doc1"},
    )
    outcomes = collector.finish()
    return db.derive_status([o.state for o in outcomes]), outcomes


def main() -> None:
    result: dict[str, object] = {}

    # C1-a 一つの要素にしか根拠がないのに完了扱いになるか
    status, outcomes = collect({"e1": "supported", "e2": "absent"}, {"e1": "S1"})
    result["incomplete_answerable"] = {
        "status": status,
        "missing": [o.text for o in outcomes if o.state in ("absent", "unverified")],
        "note": "要素の状態から導くため，モデルが完了と主張する余地がない",
    }

    # C1-b 食い違う根拠があるのに完了扱いになるか
    status, _ = collect(
        {"e1": "supported", "e2": "contradicted"},
        {"e1": "S1", "e2": "S2"},
        conflicts=["same-condition contradictory evidence"],
    )
    result["full_sweep_conflict"] = {"status": status}

    # C1-c 要素名の部分一致による取り違え
    result["substring_match"] = {
        "removed": not hasattr(assess, "match_element"),
        "note": "要素は安定した符号（e1, e2, …）で照合する",
    }

    with tempfile.TemporaryDirectory(prefix="topic-review-recheck-") as directory:
        settings = Settings(db_path=Path(directory) / "test.db", daily_call_limit=10000)
        conn = db.open_db(settings.db_path)
        embed = HashEmbed()

        # C8 生成設定を変えたときにキャッシュを使い回すか
        from conftest import ScriptedChat

        chat = ScriptedChat(
            [
                json.dumps({"question": "最初の条件での質問です"}, ensure_ascii=False),
                json.dumps({"question": "別の条件での質問です"}, ensure_ascii=False),
            ]
        )
        caller = StructuredCaller(conn, settings, chat)
        args = {
            "kind": "recheck-cache",
            "prompt_version": "review-1",
            "schema_version": "1",
            "model_cls": NormalizedQuestion,
            "system": "same",
            "user": "same",
        }
        first = caller.call(**args, options={"seed": 1})
        second = caller.call(**args, options={"seed": 2})
        result["different_seed_reuses_cache"] = {
            "second_cached": second[2],
            "same_run_id": first[1] == second[1],
        }

        # 素材と質問項目を用意する
        material_id = import_material(conn, SAMPLE)
        gen = caller_for(
            conn,
            settings,
            [
                generation_json(
                    [
                        (
                            "動作音",
                            [
                                ("弱運転の音はどの程度か", "experience", ["音の大きさ"]),
                                ("半年後に異音は出ないか", "experience", ["使用期間"]),
                            ],
                        )
                    ]
                )
            ],
        )
        built = generate.build_items(conn, gen, material_id, source="product_info")
        item_ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM item WHERE item_set_id = ? ORDER BY ord", (built.item_set_id,)
            )
        ]
        generate.publish(conn, item_ids)
        judge = KeywordJudge({"弱運転": "静かです"})
        for item_id in item_ids:
            assess.assess_item(
                conn,
                caller_for(conn, settings, judge),
                embed,
                item_id=item_id,
                corpus_key=base_corpus(material_id),
            )

        experiment_id = create_experiment(conn, "recheck")
        condition_id = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="既定", material_id=material_id, item_set_id=built.item_set_id
            ),
        )
        build_snapshot(
            conn,
            experiment_id=experiment_id,
            condition_id=condition_id,
            demand_counts={item_ids[1]: 5},
        )
        app = create_app(settings)

        # C2 固定表示が参加者の途中で変わるか
        owner = TestClient(app)
        _, owner_code = create_invite(conn, condition_id=condition_id, role="owner")
        owner.post("/p", data={"code": owner_code})
        before = "5人が知りたいとしています" in owner.get("/p/task").text
        build_snapshot(
            conn,
            experiment_id=experiment_id,
            condition_id=condition_id,
            demand_counts={item_ids[1]: 99},
        )
        after = owner.get("/p/task").text
        result["frozen_session_changes"] = {
            "before_5": before,
            "after_99": "99人" in after,
            "still_5": "5人が知りたいとしています" in after,
        }

        # C7 誰も要求していない項目を依頼として出すか
        zero = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="人数なし", material_id=material_id, item_set_id=built.item_set_id
            ),
        )
        build_snapshot(conn, experiment_id=experiment_id, condition_id=zero)
        zero_client = TestClient(app)
        _, zero_code = create_invite(conn, condition_id=zero, role="owner")
        zero_client.post("/p", data={"code": zero_code})
        result["zero_demand_still_visible"] = (
            "半年後に異音は出ないか" in zero_client.get("/p/task").text
        )

        # C3 評定画面に資料があるか
        rate = TestClient(app).get(
            "/research/rate", params={"judge": "a", "item_set": built.item_set_id}
        ).text
        result["rating_without_material"] = {
            "asks_answerability": "回答が得られますか" in rate,
            "review_text_present": "弱運転はとても静かです。" in rate,
            "product_name_present": "卓上サーキュレーター" in rate,
        }

        # 研究者画面の入口
        result["anonymous_research_status"] = TestClient(app).get("/research").status_code

        # C4 条件名と実画面の一致
        free = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="F",
                material_id=material_id,
                item_set_id=built.item_set_id,
                request_input="free_text",
            ),
        )
        build_snapshot(conn, experiment_id=experiment_id, condition_id=free)
        free_client = TestClient(app)
        _, free_code = create_invite(conn, condition_id=free, role="buyer")
        free_client.post("/p", data={"code": free_code})
        free_page = free_client.get("/p/task").text
        result["free_condition_has_reaction_forms"] = "/p/reaction" in free_page

        items_client = TestClient(app)
        _, items_code = create_invite(conn, condition_id=condition_id, role="buyer")
        items_client.post("/p", data={"code": items_code})
        items_page = items_client.get("/p/task").text
        result["item_condition_free_text_form"] = "/p/free-text" in items_page
        result["item_condition_no_candidate_form"] = "/p/no-candidate" in items_page

        # C6 役割と終了状態の検証
        buyer = TestClient(app)
        _, buyer_code = create_invite(conn, condition_id=condition_id, role="buyer")
        buyer.post("/p", data={"code": buyer_code})
        posted = buyer.post("/p/supplement", data={"item_id": item_ids[1], "body": "本文"})
        result["buyer_can_post_owner_supplement"] = posted.status_code
        result["stored_supplements_from_buyer"] = conn.execute(
            "SELECT COUNT(*) AS n FROM supplement"
        ).fetchone()["n"]

        buyer.post("/p/end")
        buyer.post("/p", data={"code": buyer_code})
        again = buyer.post("/p/demand", data={"item_id": item_ids[0], "state": "pending"})
        result["ended_session_accepts_demand"] = again.status_code

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
