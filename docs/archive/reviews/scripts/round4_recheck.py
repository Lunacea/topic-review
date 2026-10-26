"""第4回レビューで観測された振る舞いを，修正後の実装で確認し直す.

`round4_checks.py` と同じ鍵で出力する。あちらは修正前の振る舞いを断定
（assert）しているため，直したあとは実行できない。

実行：.venv/bin/python docs/archive/reviews/scripts/round4_recheck.py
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
from review_study import analysis, assess, db, generate, participant  # noqa: E402
from review_study.adapters.offline import HashEmbed  # noqa: E402
from review_study.config import Settings  # noqa: E402
from review_study.experiment import (  # noqa: E402
    ConditionSpec,
    build_snapshot,
    create_condition,
    create_experiment,
    create_invite,
    start_session,
)
from review_study.ingest import base_corpus, import_material  # noqa: E402
from review_study.schemas import Assessment  # noqa: E402
from review_study.web.app import create_app  # noqa: E402

ELEMENTS = [{"key": "e1", "text": "使用期間", "evidence": "conditional"}]


def collect(states: list[str]) -> dict[str, object]:
    """同じ要素について，与えた順に判定を流し込む."""
    collector = assess._Collector(ELEMENTS)
    for state in states:
        collector.add(
            Assessment.model_validate({"elements": [{"key": "e1", "state": state}]}),
            {"S1": "span1"},
            {"S1": "doc1"},
        )
    outcomes = collector.finish()
    return {
        "state": outcomes[0].state,
        "overall": db.derive_status([o.state for o in outcomes]),
        "fully_checked": collector._fully_checked("e1"),
    }


def main() -> None:
    result: dict[str, object] = {}

    # R6 明示的な「判断できない」を確認済みに数えない
    result["explicit_unknown_absent_then_unverified"] = collect(["absent", "unverified"])
    result["explicit_unknown_unverified_then_absent"] = collect(["unverified", "absent"])
    result["clean_absence_still_absent"] = collect(["absent", "absent"])

    with tempfile.TemporaryDirectory(prefix="topic-review-round4-") as directory:
        settings = Settings(db_path=Path(directory) / "test.db", daily_call_limit=10000)
        conn = db.open_db(settings.db_path)
        embed = HashEmbed()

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
        for item_id in item_ids:
            assess.assess_item(
                conn,
                caller_for(conn, settings, KeywordJudge({"弱運転": "静かです"})),
                embed,
                item_id=item_id,
                corpus_key=base_corpus(material_id),
            )

        experiment_id = create_experiment(conn, "round4")
        app = create_app(settings)

        # R7 段階ごとの記録
        two_stage = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="二段階",
                material_id=material_id,
                item_set_id=built.item_set_id,
                evidence_access="second_stage",
            ),
        )
        build_snapshot(conn, experiment_id=experiment_id, condition_id=two_stage)
        buyer = TestClient(app)
        _, code = create_invite(conn, condition_id=two_stage, role="buyer")
        buyer.post("/p", data={"code": code})
        buyer.post("/p/demand", data={"item_id": item_ids[0], "state": "pending"})
        buyer.post("/p/stage")
        page = buyer.get("/p/task").text
        withdraw = buyer.post(
            "/p/demand",
            data={"item_id": item_ids[0], "state": "withdrawn"},
            follow_redirects=False,
        )
        session_id = buyer.cookies.get("sid")
        stage1 = participant.records_at_stage(conn, session_id, stage=1)
        stage2 = participant.records_at_stage(conn, session_id, stage=2)
        result["stage_two_edits_stage_one_current_record"] = {
            "demand_form_present": "/p/demand" in page,
            "withdraw_status": withdraw.status_code,
            "current_state": conn.execute(
                "SELECT state FROM demand_current WHERE session_id = ?", (session_id,)
            ).fetchone()["state"],
            "historical_demand_rows": conn.execute(
                "SELECT COUNT(*) AS n FROM demand_event WHERE session_id = ?", (session_id,)
            ).fetchone()["n"],
            # ここが今回の修正点：第一段階だけを取り出せる
            "stage1_pending": stage1["pending_demands"],
            "stage2_pending": stage2["pending_demands"],
            "stage_advanced_at_recorded": bool(stage1["advanced_at"]),
        }

        # 第一段階だけを評価する条件では，そもそも段階が進まない
        off = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="第一段階のみ",
                material_id=material_id,
                item_set_id=built.item_set_id,
                evidence_access="off",
            ),
        )
        build_snapshot(conn, experiment_id=experiment_id, condition_id=off)
        only = TestClient(app)
        _, off_code = create_invite(conn, condition_id=off, role="buyer")
        only.post("/p", data={"code": off_code})
        result["first_stage_only_condition"] = {
            "evidence_page_status": only.get(f"/p/item/{item_ids[0]}").status_code,
            "advance_status": only.post("/p/stage").status_code,
        }

        # R8 投稿件数は，比較する対象集合と版の範囲に限る
        corpus_key = base_corpus(material_id)
        before = analysis.rq3_gain(
            conn, item_ids=item_ids, corpus_key=corpus_key, before=1, after=2
        )
        live = create_condition(
            conn,
            experiment_id,
            ConditionSpec(
                name="別の対象集合",
                material_id=material_id,
                item_set_id=built.item_set_id,
                display="live",
            ),
        )
        _, owner_code = create_invite(conn, condition_id=live, role="owner")
        session = start_session(conn, owner_code)
        ctx = participant.context(conn, session["id"])
        participant.add_supplement(conn, ctx, item_id=item_ids[0], body="別の集合への投稿です。")
        after = analysis.rq3_gain(
            conn, item_ids=item_ids, corpus_key=corpus_key, before=1, after=2
        )
        result["unrelated_corpus_post_changes_count"] = {
            "same_comparison_count_before": before["supplements_into_corpus"],
            "same_comparison_count_after": after["supplements_into_corpus"],
            "post_corpus_differs": ctx.corpus_key != corpus_key,
            "compared_corpus_revision": conn.execute(
                "SELECT revision FROM corpus WHERE key = ?", (corpus_key,)
            ).fetchone()["revision"],
            "untracked_supplements": after["supplements_without_corpus_record"],
        }

        conn.close()

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
