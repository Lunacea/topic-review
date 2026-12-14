"""第2回レビューで指摘された経路の回帰試験.

いずれも「動かしてみたらそうなった」と報告された振る舞いである。直した
あとに戻らないよう，望ましい側を試験として固定する。
"""

from __future__ import annotations

import json

import pytest
from support.common import SAMPLE, KeywordJudge, caller_for, generation_json

from review_study.core import db
from review_study.legacy import assessment as assess
from review_study.legacy import generation as generate
from review_study.legacy.experiments import (
    ConditionSpec,
    build_snapshot,
    create_condition,
    create_experiment,
    create_invite,
)
from review_study.llm.client import StructuredCaller
from review_study.llm.schemas import NormalizedQuestion
from review_study.materials.ingest import base_corpus, import_material


@pytest.fixture
def setup(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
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
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM item WHERE item_set_id = ? ORDER BY ord",
            (result.item_set_id,),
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
    experiment_id = create_experiment(conn, "第2回レビュー")
    condition_id = create_condition(
        conn,
        experiment_id,
        ConditionSpec(
            name="既定", material_id=material_id, item_set_id=result.item_set_id
        ),
    )
    build_snapshot(
        conn,
        experiment_id=experiment_id,
        condition_id=condition_id,
        demand_counts={item_ids[1]: 5},
    )
    return {
        "material_id": material_id,
        "item_set_id": result.item_set_id,
        "item_ids": item_ids,
        "experiment_id": experiment_id,
        "condition_id": condition_id,
    }


# --- C2 固定表示をセッションに焼き付ける -------------------------------


def test_a_session_records_which_frozen_view_it_used(conn, setup):
    _, code = create_invite(conn, condition_id=setup["condition_id"], role="buyer")
    from review_study.legacy.experiments import start_session

    session = start_session(conn, code)
    assert session["snapshot_id"]
    assert (
        session["snapshot_id"]
        == conn.execute(
            "SELECT snapshot_id FROM condition WHERE id = ?", (setup["condition_id"],)
        ).fetchone()["snapshot_id"]
    )


# --- C3 評定画面に資料を出す -------------------------------------------


# --- C4 条件名と実画面を一致させる -------------------------------------


# --- C5 不足内容の可視性だけを切り替える -------------------------------


# --- C6 保存側で役割と終了状態を確かめる -------------------------------


# --- C7 要求のない項目を依頼として出さない -----------------------------


# --- C8 生成設定をキャッシュ鍵に含める ---------------------------------


def test_changing_the_generation_settings_does_not_reuse_the_old_output(conn, settings):
    from support.common import ScriptedChat

    chat = ScriptedChat(
        [
            json.dumps({"question": "最初の条件での質問です"}, ensure_ascii=False),
            json.dumps({"question": "別の条件での質問です"}, ensure_ascii=False),
        ]
    )
    caller = StructuredCaller(conn, settings, chat)
    args = {
        "kind": "round2-cache",
        "prompt_version": "review-1",
        "schema_version": "1",
        "model_cls": NormalizedQuestion,
        "system": "same",
        "user": "same",
    }
    first = caller.call(**args, options={"seed": 1})
    second = caller.call(**args, options={"seed": 2})
    third = caller.call(**args, options={"seed": 1})

    assert second[2] is False  # 設定が違えば作り直す
    assert first[1] != second[1]
    assert third[2] is True  # 同じ設定なら使い回す
    assert third[1] == first[1]

    params = json.loads(
        conn.execute("SELECT params FROM llm_run ORDER BY rowid LIMIT 1").fetchone()[
            "params"
        ]
    )
    assert params["seed"] == 1  # 実際に渡した設定が記録に残る


# --- 操作の取り消し ------------------------------------------------------


# --- 研究者画面の入口 ----------------------------------------------------


# --- 集計 ----------------------------------------------------------------


def test_the_accuracy_is_computed_on_one_corpus_revision(conn, setup, settings, embed):
    from review_study.legacy import analysis
    from review_study.legacy import participants as participant

    corpus_key = base_corpus(setup["material_id"])
    item_id = setup["item_ids"][0]
    # 版1に対する人手判定
    with db.transaction(conn):
        db.insert(
            conn,
            "reference_judgment",
            {
                "id": "ref1",
                "item_id": item_id,
                "corpus_key": corpus_key,
                "corpus_revision": 1,
                "judge": "r1",
                "status": "not_found",
                "evidence": db.jdump([]),
                "missing": db.jdump([]),
                "note": "",
                "duration_ms": None,
                "created_at": db.now(),
            },
        )
    summary = analysis.rq2_summary(conn, item_ids=[item_id], corpus_key=corpus_key)
    assert summary["corpus_revision"] == 1
    assert summary["items_compared"] == 1

    # 投稿で版が上がると，古い人手判定とは比べない
    _, code = create_invite(conn, condition_id=setup["condition_id"], role="owner")
    from review_study.legacy.experiments import start_session

    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])
    participant.add_supplement(conn, ctx, item_id=item_id, body="新しい情報です。")
    after = analysis.rq2_summary(conn, item_ids=[item_id], corpus_key=ctx.corpus_key)
    assert after["items_compared"] == 0
