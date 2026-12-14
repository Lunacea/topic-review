from __future__ import annotations

import json
import sqlite3

import pytest
from support.common import SAMPLE, KeywordJudge, caller_for, generation_json

from review_study.core import db
from review_study.core.ids import checksum
from review_study.legacy import assessment as assess
from review_study.legacy import generation as generate
from review_study.legacy import participants as participant
from review_study.legacy.experiments import (
    ConditionSpec,
    ExperimentError,
    build_snapshot,
    create_condition,
    create_experiment,
    create_invite,
    load_snapshot,
    start_session,
)
from review_study.materials.ingest import base_corpus, corpus_revision, import_material


def _prepare(conn, settings, embed, *, items=None):
    material_id = import_material(conn, SAMPLE)
    items = items or [("動作音", [("弱運転は静かか", "experience", ["音の大きさ"])])]
    caller = caller_for(conn, settings, [generation_json(items)])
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
    return material_id, result.item_set_id, item_ids


def _condition(
    conn, material_id, item_set_id, *, display="frozen", request_view="unanswered"
):
    experiment_id = create_experiment(conn, "予備実験")
    condition_id = create_condition(
        conn,
        experiment_id,
        ConditionSpec(
            name=f"{display}-{request_view}",
            material_id=material_id,
            item_set_id=item_set_id,
            display=display,
            request_view=request_view,
        ),
    )
    return experiment_id, condition_id


def test_snapshot_requires_every_published_item_to_be_assessed(conn, settings, embed):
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
    generate.publish(conn, [item_id])
    experiment_id, condition_id = _condition(conn, material_id, result.item_set_id)

    with pytest.raises(ExperimentError, match="判定が終わっていない"):
        build_snapshot(conn, experiment_id=experiment_id, condition_id=condition_id)


def test_snapshot_records_the_source_of_the_demand_counts(conn, settings, embed):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    experiment_id, condition_id = _condition(conn, material_id, item_set_id)

    snapshot_id = build_snapshot(
        conn,
        experiment_id=experiment_id,
        condition_id=condition_id,
        demand_counts={item_ids[0]: 7},
        demand_counts_note="統制値（実験のために決めた値）",
    )
    payload = load_snapshot(conn, snapshot_id)
    assert payload["items"][0]["demand_count"] == 7
    assert "統制値" in payload["demand_counts_source"]


def test_snapshot_cannot_be_rewritten(conn, settings, embed):
    material_id, item_set_id, _ = _prepare(conn, settings, embed)
    experiment_id, condition_id = _condition(conn, material_id, item_set_id)
    snapshot_id = build_snapshot(
        conn, experiment_id=experiment_id, condition_id=condition_id
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE snapshot SET payload = '{}' WHERE id = ?", (snapshot_id,))

    row = conn.execute("SELECT * FROM snapshot WHERE id = ?", (snapshot_id,)).fetchone()
    assert checksum(row["payload"]) == row["checksum"]


def test_invite_code_is_not_stored_and_reopens_the_same_session(conn, settings, embed):
    material_id, item_set_id, _ = _prepare(conn, settings, embed)
    _, condition_id = _condition(conn, material_id, item_set_id)
    invite_id, code = create_invite(conn, condition_id=condition_id, role="buyer")

    stored = conn.execute("SELECT * FROM invite WHERE id = ?", (invite_id,)).fetchone()
    assert code not in json.dumps(dict(stored))

    first = start_session(conn, code)
    second = start_session(conn, code)
    assert first["id"] == second["id"]
    with pytest.raises(ExperimentError):
        start_session(conn, "存在しないコード")


def test_demand_is_not_resolved_by_the_automatic_judgement(conn, settings, embed):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    _, condition_id = _condition(conn, material_id, item_set_id)
    _, code = create_invite(conn, condition_id=condition_id, role="buyer")
    session = start_session(conn, code)

    participant.set_demand(
        conn, session_id=session["id"], item_id=item_ids[0], state="pending"
    )
    # 自動判定は「回答できる」だが，本人が操作していないので要求は残る．
    assessment = assess.latest_assessment(conn, item_ids[0], base_corpus(material_id))
    assert assessment["status"] == "answerable"
    assert participant.demand_counts(conn, condition_id=condition_id) == {
        item_ids[0]: 1
    }

    participant.set_demand(
        conn, session_id=session["id"], item_id=item_ids[0], state="resolved"
    )
    assert participant.demand_counts(conn, condition_id=condition_id) == {}
    assert len(list(conn.execute("SELECT 1 FROM demand_event"))) == 2


def test_demand_counts_do_not_mix_conditions(conn, settings, embed):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    experiment_id = create_experiment(conn, "予備実験")
    a = create_condition(
        conn,
        experiment_id,
        ConditionSpec(name="A", material_id=material_id, item_set_id=item_set_id),
    )
    b = create_condition(
        conn,
        experiment_id,
        ConditionSpec(name="B", material_id=material_id, item_set_id=item_set_id),
    )
    for condition_id in (a, b):
        _, code = create_invite(conn, condition_id=condition_id, role="buyer")
        session = start_session(conn, code)
        participant.set_demand(
            conn, session_id=session["id"], item_id=item_ids[0], state="pending"
        )

    assert participant.demand_counts(conn, condition_id=a) == {item_ids[0]: 1}
    assert participant.demand_counts(conn, condition_id=b) == {item_ids[0]: 1}
    assert participant.demand_counts(conn, experiment_id=experiment_id) == {
        item_ids[0]: 2
    }


def test_repeated_demand_from_one_session_counts_once(conn, settings, embed):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    _, condition_id = _condition(conn, material_id, item_set_id)
    _, code = create_invite(conn, condition_id=condition_id, role="buyer")
    session = start_session(conn, code)
    for _ in range(4):
        participant.set_demand(
            conn, session_id=session["id"], item_id=item_ids[0], state="pending"
        )
    assert participant.demand_counts(conn, condition_id=condition_id) == {
        item_ids[0]: 1
    }


def test_supplement_is_saved_even_though_the_model_is_unavailable(
    conn, settings, embed
):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    _, condition_id = _condition(conn, material_id, item_set_id)
    _, code = create_invite(conn, condition_id=condition_id, role="owner")
    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])

    before = corpus_revision(conn, base_corpus(material_id))
    _supplement_id, doc_id, revision = participant.add_supplement(
        conn,
        ctx,
        item_id=item_ids[0],
        body="半年使いましたが異音は出ていません。",
        conditions="毎日3時間",
    )

    assert revision == 2
    assert (
        corpus_revision(conn, base_corpus(material_id)) == before
    )  # 共通素材は変わらない
    doc = conn.execute("SELECT * FROM document WHERE id = ?", (doc_id,)).fetchone()
    assert doc["scope"] == ctx.corpus_key
    assert doc["kind"] == "supplement"
    assert "毎日3時間" in doc["text"]
    assert participant.pending_reassessments(conn, ctx.corpus_key) == item_ids


def test_frozen_display_is_unchanged_by_a_supplement(conn, settings, embed):
    material_id, item_set_id, item_ids = _prepare(conn, settings, embed)
    experiment_id, condition_id = _condition(conn, material_id, item_set_id)
    snapshot_id = build_snapshot(
        conn, experiment_id=experiment_id, condition_id=condition_id
    )
    before = load_snapshot(conn, snapshot_id)

    _, code = create_invite(conn, condition_id=condition_id, role="owner")
    session = start_session(conn, code)
    ctx = participant.context(conn, session["id"])
    participant.add_supplement(conn, ctx, item_id=item_ids[0], body="補足します。")

    assert load_snapshot(conn, snapshot_id) == before


def test_owner_reaction_kinds_are_limited_by_role(conn, settings, embed):
    material_id, item_set_id, _ = _prepare(conn, settings, embed)
    _, condition_id = _condition(conn, material_id, item_set_id)
    _, code = create_invite(conn, condition_id=condition_id, role="owner")
    session = start_session(conn, code)

    participant.add_reaction(
        conn, session_id=session["id"], role="owner", kind="depends"
    )
    with pytest.raises(participant.ParticipantError):
        participant.add_reaction(
            conn, session_id=session["id"], role="owner", kind="lacks_basis"
        )


def test_export_bundle_contains_tables_and_dictionary(conn, settings, embed, tmp_path):
    import zipfile

    from review_study.privacy.export import export_bundle

    _prepare(conn, settings, embed)
    path = export_bundle(conn, tmp_path / "export.zip")
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        assert "tables/assessment.csv" in names
        assert "data-dictionary.json" in names
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["row_counts"]["item"] >= 1
    assert db.jload(json.dumps({"a": 1})) == {"a": 1}
