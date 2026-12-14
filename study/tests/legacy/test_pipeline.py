from __future__ import annotations

import json
import sqlite3

import pytest
from support.common import (
    SAMPLE,
    KeywordJudge,
    caller_for,
    element_keys,
    generation_json,
    judgement,
    spans_in,
)

from review_study.legacy import assessment as assess
from review_study.legacy import generation as generate
from review_study.llm.client import OutputRejected
from review_study.materials.ingest import base_corpus, corpus_spans, import_material


def test_import_keeps_offsets_and_creates_corpus(conn, settings):
    material_id = import_material(conn, SAMPLE, max_span_chars=settings.max_span_chars)
    docs = list(
        conn.execute("SELECT * FROM document WHERE material_id = ?", (material_id,))
    )
    assert {d["kind"] for d in docs} == {"product_info", "review"}

    for doc in docs:
        spans = list(
            conn.execute(
                "SELECT * FROM span WHERE document_id = ? ORDER BY ord", (doc["id"],)
            )
        )
        assert spans
        for span in spans:
            assert doc["text"][span["start"] : span["end"]] == span["text"]

    revision = conn.execute(
        "SELECT revision FROM corpus WHERE key = ?", (base_corpus(material_id),)
    ).fetchone()["revision"]
    assert revision == 1


def test_material_and_span_cannot_be_changed(conn):
    material_id = import_material(conn, SAMPLE)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE material SET name = 'x' WHERE id = ?", (material_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM span")


def test_generation_records_attribute_type(conn, settings):
    material_id = import_material(conn, SAMPLE)
    response = generation_json(
        [
            (
                "動作音",
                [
                    (
                        "弱運転の動作音はどの程度か",
                        "experience",
                        ["運転モード", "音の大きさ"],
                    ),
                    ("消費電力は何ワットか", "search", ["消費電力"]),
                ],
            ),
            (
                "長期使用",
                [
                    (
                        "半年使用した後に異音が出ないか",
                        "experience",
                        ["使用期間", "異音の有無"],
                    )
                ],
            ),
        ]
    )
    caller = caller_for(conn, settings, [response])
    result = generate.build_items(conn, caller, material_id, source="product_info")

    assert result.item_count == 3
    assert result.experience_count == 2
    rows = list(
        conn.execute("SELECT * FROM item WHERE item_set_id = ?", (result.item_set_id,))
    )
    assert {r["attribute_type"] for r in rows} == {"experience", "search"}
    assert all(json.loads(r["required_elements"]) for r in rows)


def test_generation_flags_numbers_absent_from_the_source(conn, settings):
    material_id = import_material(conn, SAMPLE)
    response = generation_json(
        [("電池", [("連続使用12時間は本当に持つか", "experience", ["連続使用時間"])])]
    )
    caller = caller_for(conn, settings, [response])
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item = conn.execute(
        "SELECT * FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()
    flags = json.loads(item["flags"])
    assert flags and flags[0]["kind"] == "unsupported_number"
    assert "12" in flags[0]["values"]


def test_generation_output_is_rejected_when_elements_are_missing(conn, settings):
    material_id = import_material(conn, SAMPLE)
    broken = json.dumps(
        {
            "aspects": [
                {
                    "name": "動作音",
                    "description": "",
                    "items": [
                        {
                            "text": "弱運転の動作音はどの程度か",
                            "required_elements": [],
                            "attribute_type": "experience",
                            "rationale": "",
                        }
                    ],
                }
            ]
        },
        ensure_ascii=False,
    )
    caller = caller_for(conn, settings, [broken])
    with pytest.raises(OutputRejected):
        generate.build_items(conn, caller, material_id, source="product_info")

    run = conn.execute("SELECT * FROM llm_run ORDER BY rowid DESC LIMIT 1").fetchone()
    assert run["valid"] == 0
    assert run["error"]
    assert not list(conn.execute("SELECT 1 FROM item_set"))


def test_items_from_reviews_see_only_review_text(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    captured: list[str] = []

    def handler(system: str, user: str) -> str:
        captured.append(user)
        return generation_json(
            [
                (
                    "動作音",
                    [
                        (
                            "強運転の音はどの程度か",
                            "experience",
                            ["運転モード", "音の大きさ"],
                        )
                    ],
                )
            ]
        )

    caller = caller_for(conn, settings, handler)
    result = generate.build_items(
        conn, caller, material_id, source="reviews", embed=embed, aspect_count=2
    )

    assert result.item_count == 1
    prompt = captured[0]
    assert "静かです" in prompt
    assert "消費電力" not in prompt  # 商品情報を渡していない

    item_set = conn.execute(
        "SELECT * FROM item_set WHERE id = ?", (result.item_set_id,)
    ).fetchone()
    assert item_set["origin"] == "review_derived"
    item = conn.execute(
        "SELECT * FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()
    assert json.loads(item["source_spans"])


def test_assessment_finds_evidence_and_records_coverage(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    judge = KeywordJudge({"弱運転": "静かです"})
    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, judge),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
    )

    assert outcome.status == "answerable"
    assert outcome.evidence
    span = conn.execute(
        "SELECT * FROM span WHERE id = ?", (outcome.evidence[0]["span_id"],)
    ).fetchone()
    assert "静か" in span["text"]

    stored = assess.latest_assessment(conn, item_id, base_corpus(material_id))
    assert stored["evidence_source"] == "review"
    coverage = json.loads(stored["coverage"])
    # 根拠が揃った時点で打ち切ったので，全区間は見ていない．そのことを記録する．
    assert coverage["complete"] is False
    assert coverage["stopped_early"] is True
    assert outcome.stopped_early is True


def test_assessment_examines_every_span_before_saying_not_found(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("電池", [("半年後の劣化はどの程度か", "experience", ["使用期間"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    judge = KeywordJudge({})
    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, judge),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
        top_k=3,
        sweep_batch=4,
    )

    total = len(corpus_spans(conn, material_id, base_corpus(material_id)))
    assert outcome.status == "not_found"
    assert outcome.examined == total
    assert "sweep" in outcome.stages


def test_failure_during_the_sweep_is_not_reported_as_not_found(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("電池", [("半年後の劣化はどの程度か", "experience", ["使用期間"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    state = {"n": 0}

    def flaky(system: str, user: str) -> str:
        state["n"] += 1
        if state["n"] == 2:
            return "これはJSONではない"
        return json.dumps(
            {
                "status": "not_found",
                "evidence": [],
                "missing": ["使用期間"],
                "conflicts": [],
                "explanation": "",
            },
            ensure_ascii=False,
        )

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, flaky),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
        top_k=2,
        sweep_batch=3,
    )

    assert outcome.status == "undetermined"
    assert outcome.failure


def test_a_citation_that_does_not_exist_is_not_treated_as_absence(
    conn, settings, embed
):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    def ghost(system: str, user: str) -> str:
        # 実在しない区間を指して「根拠がある」と主張する
        return judgement({k: "supported" for k in element_keys(user)}, {"e1": "S999"})

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, ghost),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
    )
    # 引用が実在しないことは，資料に根拠がないことの証明ではない。
    # 使えなかった出力として扱い，「確かめられていない」にする。
    assert outcome.status == "undetermined"
    assert outcome.evidence == []
    coverage = json.loads(
        assess.latest_assessment(conn, item_id, base_corpus(material_id))["coverage"]
    )
    assert coverage["unusable_per_element"]


def test_stored_output_is_reused_for_the_same_input(conn, settings):
    material_id = import_material(conn, SAMPLE)
    response = generation_json(
        [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
    )
    chat_caller = caller_for(conn, settings, [response])
    generate.build_items(conn, chat_caller, material_id, source="product_info")

    second = caller_for(conn, settings, [])  # 応答を用意しない
    result = generate.build_items(conn, second, material_id, source="product_info")
    assert result.cached is True


def test_publication_is_recorded_as_events(conn, settings):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    assert (
        conn.execute(
            "SELECT published FROM item_current WHERE id = ?", (item_id,)
        ).fetchone()["published"]
        == 0
    )
    generate.publish(conn, [item_id])
    assert (
        conn.execute(
            "SELECT published FROM item_current WHERE id = ?", (item_id,)
        ).fetchone()["published"]
        == 1
    )
    generate.unpublish(conn, [item_id])
    assert (
        conn.execute(
            "SELECT published FROM item_current WHERE id = ?", (item_id,)
        ).fetchone()["published"]
        == 0
    )
    assert len(list(conn.execute("SELECT 1 FROM item_publication"))) == 2


def test_a_conflicting_element_is_not_reported_as_answerable(conn, settings, embed):
    """食い違う根拠がある要素を含む項目は「全部回答できる」にしない.

    以前は，項目全体の可否をモデルに答えさせていたため，食い違いを検出して
    いても完了扱いになる経路が残っていた。いまは要素の状態から導く。
    """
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
                            (
                                "強運転は静かか",
                                "experience",
                                ["音の大きさ", "運転モード"],
                            )
                        ],
                    )
                ]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    def held(system: str, user: str) -> str:
        spans = spans_in(user)
        first = spans[0][0] if spans else None
        keys = element_keys(user)
        states = {keys[0]: "contradicted", keys[1]: "supported"}
        return judgement(
            states,
            {keys[0]: first, keys[1]: first} if first else {},
            conflicts=["静かという記述と、音が大きいという記述がある"],
        )

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, held),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
        top_k=3,
        sweep_batch=5,
    )
    assert outcome.status == "undetermined"
    assert outcome.conflicts
    coverage = json.loads(
        assess.latest_assessment(conn, item_id, base_corpus(material_id))["coverage"]
    )
    assert "contradicted" in coverage["element_states"].values()


def test_an_element_without_evidence_is_not_counted_as_supported(conn, settings, embed):
    """必要な要素が欠けたまま「全部回答できる」にならない."""
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [
                    (
                        "長期",
                        [
                            (
                                "半年後に異音は出ないか",
                                "experience",
                                ["使用期間", "異音の有無"],
                            )
                        ],
                    )
                ]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    def partial(system: str, user: str) -> str:
        spans = spans_in(user)
        keys = element_keys(user)
        if not spans:
            return judgement({k: "absent" for k in keys})
        # 一つ目の要素にだけ根拠を返す
        return judgement(
            {keys[0]: "supported", keys[1]: "absent"}, {keys[0]: spans[0][0]}
        )

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, partial),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
    )
    assert outcome.status == "partial"
    assert outcome.missing == ["異音の有無"]


def test_partial_answers_from_different_batches_are_combined(conn, settings, embed):
    """まとまりごとに別々の要素が満たされた場合，要素を集め直して判定する."""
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
                            (
                                "弱運転の音と本体の重さはどうか",
                                "experience",
                                ["音の大きさ", "本体質量"],
                            )
                        ],
                    )
                ]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    state = {"n": 0}

    def piecemeal(system: str, user: str) -> str:
        state["n"] += 1
        spans = spans_in(user)
        keys = element_keys(user)
        if not spans:
            return judgement({k: "absent" for k in keys})
        target = keys[0] if state["n"] == 1 else keys[1]
        states = {k: ("supported" if k == target else "absent") for k in keys}
        return judgement(states, {target: spans[0][0]})

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, piecemeal),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
        top_k=2,
        sweep_batch=40,
    )
    coverage = json.loads(
        assess.latest_assessment(conn, item_id, base_corpus(material_id))["coverage"]
    )
    assert set(coverage["element_states"].values()) == {"supported"}
    assert outcome.status == "answerable"
    assert outcome.missing == []


def test_full_sweep_keeps_looking_after_the_answer_is_found(conn, settings, embed):
    material_id = import_material(conn, SAMPLE)
    caller = caller_for(
        conn,
        settings,
        [
            generation_json(
                [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
            )
        ],
    )
    result = generate.build_items(conn, caller, material_id, source="product_info")
    item_id = conn.execute(
        "SELECT id FROM item WHERE item_set_id = ?", (result.item_set_id,)
    ).fetchone()["id"]

    outcome = assess.assess_item(
        conn,
        caller_for(conn, settings, KeywordJudge({"弱運転": "静かです"})),
        embed,
        item_id=item_id,
        corpus_key=base_corpus(material_id),
        top_k=3,
        sweep_batch=5,
        stop_on_answerable=False,
    )
    total = len(corpus_spans(conn, material_id, base_corpus(material_id)))
    assert outcome.status == "answerable"
    assert outcome.examined == total
    assert outcome.stopped_early is False


def test_the_three_sources_differ_only_in_the_material(conn, settings, embed):
    """実験1の三条件で，指示文が同じであることを確かめる."""
    material_id = import_material(conn, SAMPLE)
    prompts_seen: dict[str, tuple[str, str]] = {}

    for source in ("product_info", "reviews", "both"):

        def handler(system: str, user: str, source=source) -> str:
            prompts_seen[source] = (system, user)
            return generation_json(
                [("側面", [("確かめたいこと", "experience", ["要素"])])]
            )

        generate.build_items(
            conn,
            caller_for(conn, settings, handler),
            material_id,
            source=source,
            embed=embed,
            aspect_count=2,
        )

    systems = {s for s, _ in prompts_seen.values()}
    assert len(systems) == 1  # 指示文は三条件で同じ

    product_user = prompts_seen["product_info"][1]
    reviews_user = prompts_seen["reviews"][1]
    both_user = prompts_seen["both"][1]
    assert "消費電力" in product_user and "静かです" not in product_user
    assert "静かです" in reviews_user and "消費電力" not in reviews_user
    assert "消費電力" in both_user and "静かです" in both_user

    origins = {
        r["origin"] for r in conn.execute("SELECT DISTINCT origin FROM item_set")
    }
    assert origins == {"product_info", "review_derived", "both"}
