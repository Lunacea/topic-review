"""第3回レビューで指摘された残存不具合の回帰試験."""

from __future__ import annotations

import pytest
from support.common import SAMPLE, KeywordJudge, caller_for, generation_json

from review_study.core import db
from review_study.legacy import analysis
from review_study.legacy import assessment as assess
from review_study.legacy import generation as generate
from review_study.legacy import participants as participant
from review_study.legacy.experiments import (
    ConditionSpec,
    create_condition,
    create_experiment,
    create_invite,
)
from review_study.llm.schemas import Assessment
from review_study.materials.ingest import base_corpus, import_material

ELEMENTS = [
    {"key": "e1", "text": "使用期間", "evidence": "conditional"},
    {"key": "e2", "text": "異音の有無", "evidence": "general"},
]


def _collect(batches: list[dict], *, spans=("S1", "S2")) -> tuple[str, dict[str, str]]:
    """まとまりごとの判定を順に流し込み，導出された状態を返す."""
    collector = assess._Collector(ELEMENTS)
    span_of = {label: f"span{i}" for i, label in enumerate(spans, start=1)}
    doc_of = {label: "doc1" for label in spans}
    for batch in batches:
        collector.add(Assessment.model_validate(batch), span_of, doc_of)
    outcomes = collector.finish()
    return db.derive_status([o.state for o in outcomes]), {
        o.key: o.state for o in outcomes
    }


# --- R1 古い根拠を使った昇格 -------------------------------------------


def test_an_upgrade_needs_fresh_evidence_of_its_own():
    """「条件が合うか分からない」で付いた引用を使って昇格させない."""
    status, states = _collect(
        [
            {
                "elements": [
                    {"key": "e1", "state": "conditional", "evidence": [{"span": "S1"}]},
                    {"key": "e2", "state": "supported", "evidence": [{"span": "S2"}]},
                ]
            },
            # 引用を示さずに「根拠がある」と主張する
            {
                "elements": [
                    {"key": "e1", "state": "supported", "evidence": []},
                    {"key": "e2", "state": "supported", "evidence": [{"span": "S2"}]},
                ]
            },
        ]
    )
    assert states["e1"] == "conditional"
    assert status == "partial"


def test_an_upgrade_with_its_own_evidence_is_accepted():
    status, states = _collect(
        [
            {
                "elements": [
                    {"key": "e1", "state": "conditional", "evidence": [{"span": "S1"}]},
                    {"key": "e2", "state": "supported", "evidence": [{"span": "S2"}]},
                ]
            },
            {
                "elements": [
                    {
                        "key": "e1",
                        "state": "supported",
                        "evidence": [{"span": "S2", "condition": "半年使用"}],
                    },
                    {"key": "e2", "state": "supported", "evidence": [{"span": "S2"}]},
                ]
            },
        ]
    )
    assert states["e1"] == "supported"
    assert status == "answerable"


# --- R2 未検証を「ない」に落とさない -----------------------------------


def test_an_element_not_judged_in_every_batch_is_not_called_absent():
    status, states = _collect(
        [
            {
                "elements": [
                    {"key": "e1", "state": "absent"},
                    {"key": "e2", "state": "absent"},
                ]
            },
            # 二つ目は未知の符号しか返さない。e1・e2 はこの回では確かめていない。
            {
                "elements": [
                    {
                        "key": "unknown",
                        "state": "supported",
                        "evidence": [{"span": "S1"}],
                    }
                ]
            },
        ]
    )
    assert states["e1"] == "unverified"
    assert status == "undetermined"


def test_a_positive_claim_without_a_real_citation_is_not_absence():
    status, states = _collect(
        [
            {
                "elements": [
                    {"key": "e1", "state": "supported", "evidence": [{"span": "S999"}]},
                    {"key": "e2", "state": "absent"},
                ]
            },
        ]
    )
    assert states["e1"] == "unverified"
    assert status == "undetermined"


def test_a_clean_absence_is_still_reported_as_absence():
    status, states = _collect(
        [
            {
                "elements": [
                    {"key": "e1", "state": "absent"},
                    {"key": "e2", "state": "absent"},
                ]
            }
        ]
    )
    assert states == {"e1": "absent", "e2": "absent"}
    assert status == "not_found"


# --- 画面 ---------------------------------------------------------------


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
    for item_id in item_ids:
        assess.assess_item(
            conn,
            caller_for(conn, settings, KeywordJudge({"弱運転": "静かです"})),
            embed,
            item_id=item_id,
            corpus_key=base_corpus(material_id),
        )
    experiment_id = create_experiment(conn, "第3回レビュー")
    return {
        "material_id": material_id,
        "item_set_id": result.item_set_id,
        "item_ids": item_ids,
        "experiment_id": experiment_id,
    }


# --- R3 固定画面の項目は，途中で操作できなくならない -------------------


# --- R4 二段階化 --------------------------------------------------------


# --- 4.1 使用経験者にも同じ引用を見せる --------------------------------


# --- 4.2 判定できない項目は人に依頼しない ------------------------------


# --- R5 基準のない利得を数えない ---------------------------------------


def test_a_gain_is_not_counted_without_a_baseline(conn, setup):
    corpus_key = base_corpus(setup["material_id"])
    gain = analysis.rq3_gain(
        conn, item_ids=setup["item_ids"], corpus_key=corpus_key, before=0, after=1
    )
    assert gain["newly_supported_elements"] == 0
    assert gain["not_evaluable_elements"] > 0
    assert gain["supplements_into_corpus"] == 0


def test_a_real_gain_is_counted(conn, settings, setup, embed):
    """投稿で根拠が付いた要素だけを数える."""
    item_id = setup["item_ids"][1]
    condition_id = create_condition(
        conn,
        setup["experiment_id"],
        ConditionSpec(
            name="live",
            material_id=setup["material_id"],
            item_set_id=setup["item_set_id"],
            display="live",
        ),
    )
    _, code = create_invite(conn, condition_id=condition_id, role="owner")
    from review_study.legacy.experiments import start_session

    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])

    # 投稿前の判定（版1）
    from review_study.materials.ingest import ensure_corpus

    ensure_corpus(conn, ctx.corpus_key, setup["material_id"])
    assess.assess_item(
        conn,
        caller_for(conn, settings, KeywordJudge({}), model="before-judge"),
        embed,
        item_id=item_id,
        corpus_key=ctx.corpus_key,
    )
    assert (
        assess.latest_assessment(conn, item_id, ctx.corpus_key, revision=1)["status"]
        == "not_found"
    )

    # 投稿すると版が上がる
    participant.add_supplement(
        conn, ctx, item_id=item_id, body="半年使いましたが異音は出ていません。"
    )
    assess.assess_item(
        conn,
        caller_for(
            conn,
            settings,
            KeywordJudge({"半年": "半年使いました"}),
            model="after-judge",
        ),
        embed,
        item_id=item_id,
        corpus_key=ctx.corpus_key,
    )

    gain = analysis.rq3_gain(
        conn, item_ids=[item_id], corpus_key=ctx.corpus_key, before=1, after=2
    )
    assert gain["supplements_into_corpus"] == 1
    assert gain["supplements_addressed_to_these_items"] == 1
    assert gain["newly_supported_elements"] == 1
    assert gain["not_evaluable_elements"] == 0
    assert "投稿者や使用事例が独立であることは確かめていない" in gain["note"]


@pytest.mark.parametrize(("before", "after"), [(1, 1), (2, 1)])
def test_the_revisions_must_be_in_order(conn, setup, before, after):
    with pytest.raises(ValueError):
        analysis.rq3_gain(
            conn,
            item_ids=setup["item_ids"],
            corpus_key=base_corpus(setup["material_id"]),
            before=before,
            after=after,
        )
