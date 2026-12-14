"""第4回レビューで指摘された残存不具合の回帰試験."""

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
    start_session,
)
from review_study.llm.schemas import Assessment
from review_study.materials.ingest import base_corpus, import_material

ELEMENTS = [{"key": "e1", "text": "使用期間", "evidence": "conditional"}]


def _collect(states: list[str]) -> tuple[str, str, bool]:
    collector = assess._Collector(ELEMENTS)
    for state in states:
        collector.add(
            Assessment.model_validate({"elements": [{"key": "e1", "state": state}]}),
            {"S1": "span1"},
            {"S1": "doc1"},
        )
    outcomes = collector.finish()
    return (
        outcomes[0].state,
        db.derive_status([o.state for o in outcomes]),
        collector._fully_checked("e1"),
    )


# --- R6 明示的な「判断できない」を確認済みに数えない --------------------


@pytest.mark.parametrize("order", [["absent", "unverified"], ["unverified", "absent"]])
def test_an_explicit_cannot_tell_blocks_the_absence_conclusion(order):
    """「この資料だけでは判断できない」と返ったまとまりがあれば，不在と結論しない.

    順序によらない。判定を返したことと，不在と言い切れるまで確かめたことは
    別である。
    """
    state, overall, checked = _collect(order)
    assert state == "unverified"
    assert overall == "undetermined"
    assert checked is False


def test_a_clean_absence_is_still_concluded():
    state, overall, checked = _collect(["absent", "absent"])
    assert (state, overall, checked) == ("absent", "not_found", True)


def test_a_valid_positive_finding_survives_a_cannot_tell_batch():
    """肯定は一つのまとまりで示せれば足りる．否定だけが完全な確認を要する."""
    collector = assess._Collector(ELEMENTS)
    collector.add(
        Assessment.model_validate({"elements": [{"key": "e1", "state": "unverified"}]}),
        {"S1": "span1"},
        {"S1": "doc1"},
    )
    collector.add(
        Assessment.model_validate(
            {
                "elements": [
                    {"key": "e1", "state": "supported", "evidence": [{"span": "S1"}]}
                ]
            }
        ),
        {"S1": "span1"},
        {"S1": "doc1"},
    )
    outcomes = collector.finish()
    assert outcomes[0].state == "supported"
    assert db.derive_status([o.state for o in outcomes]) == "answerable"


def test_the_number_of_cannot_tell_batches_is_recorded(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("長期", [("半年後に異音は出ないか", "experience", ["使用期間"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    def cannot_tell(system: str, user: str) -> str:
        return '{"elements": [{"key": "e1", "state": "unverified"}], "conflicts": []}'

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, cannot_tell, model="cannot-tell"),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
    )
    assert outcome.status == "undetermined"
    coverage = db.jload(
        assess.latest_assessment(conn, item_id, base_corpus(material_id))["coverage"],
        {},
    )
    assert coverage["unchecked_per_element"]["e1"] >= 1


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
    return {
        "material_id": material_id,
        "item_set_id": result.item_set_id,
        "item_ids": item_ids,
        "experiment_id": create_experiment(conn, "第4回レビュー"),
    }


# --- R7 第一段階だけを取り出せる ---------------------------------------


# --- R8 投稿件数は対象集合と版の範囲に限る -----------------------------


def test_a_post_into_another_corpus_is_not_counted(conn, settings, setup, embed):
    corpus_key = base_corpus(setup["material_id"])
    before = analysis.rq3_gain(
        conn, item_ids=setup["item_ids"], corpus_key=corpus_key, before=1, after=2
    )
    assert before["supplements_into_corpus"] == 0

    live = create_condition(
        conn,
        setup["experiment_id"],
        ConditionSpec(
            name="別集合",
            material_id=setup["material_id"],
            item_set_id=setup["item_set_id"],
            display="live",
        ),
    )
    _, code = create_invite(conn, condition_id=live, role="owner")
    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])
    participant.add_supplement(
        conn, ctx, item_id=setup["item_ids"][0], body="別集合への投稿"
    )

    after = analysis.rq3_gain(
        conn, item_ids=setup["item_ids"], corpus_key=corpus_key, before=1, after=2
    )
    assert ctx.corpus_key != corpus_key
    assert after["supplements_into_corpus"] == 0
    assert after["supplements_without_corpus_record"] == 0


def test_a_post_outside_the_compared_window_is_not_counted(conn, setup, settings):
    live = create_condition(
        conn,
        setup["experiment_id"],
        ConditionSpec(
            name="窓の外",
            material_id=setup["material_id"],
            item_set_id=setup["item_set_id"],
            display="live",
        ),
    )
    _, code = create_invite(conn, condition_id=live, role="owner")
    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])
    participant.add_supplement(
        conn, ctx, item_id=setup["item_ids"][0], body="一件目"
    )  # 版2
    participant.add_supplement(
        conn, ctx, item_id=setup["item_ids"][0], body="二件目"
    )  # 版3

    window = analysis.rq3_gain(
        conn, item_ids=setup["item_ids"], corpus_key=ctx.corpus_key, before=1, after=2
    )
    assert window["supplements_into_corpus"] == 1  # 版2の一件だけ

    both = analysis.rq3_gain(
        conn, item_ids=setup["item_ids"], corpus_key=ctx.corpus_key, before=1, after=3
    )
    assert both["supplements_into_corpus"] == 2


def test_posts_addressed_to_the_items_are_counted_separately(conn, setup):
    live = create_condition(
        conn,
        setup["experiment_id"],
        ConditionSpec(
            name="宛先",
            material_id=setup["material_id"],
            item_set_id=setup["item_set_id"],
            display="live",
        ),
    )
    _, code = create_invite(conn, condition_id=live, role="owner")
    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])
    participant.add_supplement(conn, ctx, item_id=setup["item_ids"][0], body="一件目")

    gain = analysis.rq3_gain(
        conn,
        item_ids=[setup["item_ids"][1]],
        corpus_key=ctx.corpus_key,
        before=1,
        after=2,
    )
    # 対象集合には入ったが，この質問宛てではない
    assert gain["supplements_into_corpus"] == 1
    assert gain["supplements_addressed_to_these_items"] == 0


# --- D0/D1 で同じ引用が出ることを本文で確かめる -------------------------
