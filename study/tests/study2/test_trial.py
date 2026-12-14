"""実験2（質問項目の選択と自由記述の比較）のバックエンド.

比べる方式の切り替え，招待の割り付け，参加者の進み具合，記録，採点，集計を
確かめる．画面を通す試験は test_trial_web.py にある．
"""

from __future__ import annotations

import sqlite3

import pytest

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.legacy import analysis
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial


@pytest.fixture
def demo_plan(conn):
    result = demo.setup(conn)
    return study2_planning.plan(conn, result["experiment_id"])


@pytest.fixture
def fresh_plan(conn, demo_plan):
    """デモの招待に触れずに試すための，同じ商品を使う別の実験."""

    def make(name: str = "試験", **kwargs) -> str:
        slots = [
            study2_scenarios.SlotSpec(
                s["material_id"], s["item_set_id"], s["scenario_id"]
            )
            for s in demo_plan["slots"]
        ]
        return study2_planning.create_plan(conn, name=name, slots=slots, **kwargs)

    return make


def _session(conn, experiment_id: str, method: str, first_slot: int = 0) -> str:
    code = study2_invitations.create_invite(
        conn, experiment_id, method=method, first_slot=first_slot
    )
    return study2_invitations.start_session(conn, code)["id"]


def _to_task1(conn, session_id: str) -> None:
    trial.complete_intro(conn, session_id)


def _to_task2(conn, session_id: str) -> None:
    _to_task1(conn, session_id)
    trial.confirm_task(conn, session_id, 1)
    trial.save_ratings(conn, session_id, {"expressive": 3, "burden": 3, "use": 3})


def _finish(conn, session_id: str) -> None:
    """書き出しのあと，振り返りと属性に答えて終える."""
    trial.finish_recall(conn, session_id)
    reasons = {
        t["id"]: {
            "reason": "気になったから",
            "origin": "覚えていない",
            "importance": "大事",
        }
        for t in trial.reflection_targets(conn, session_id)
    }
    trial.save_reflection(conn, session_id, reasons, {})
    questions = trial.profile_questions(conn, session_id)
    trial.save_profile(
        conn,
        session_id,
        {k: (options[0] if options else "30") for k, (_, options) in questions.items()},
    )


def _items(conn, session_id: str, phase: int) -> list[dict]:
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, phase)
    return [i for t in view["topics"] for i in t["items"]]


def _sentences(conn, session_id: str, phase: int) -> list[str]:
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, phase)
    return [s["id"] for r in view["reviews"] for s in r["sentences"]]


# --- 状況の文と計画 ------------------------------------------------------


def _scenario(
    material_id: str,
    needs: list[dict],
    text: str = "寝室で使う．夜は静かであってほしい．タイマーがほしい．",
) -> dict:
    return {"material_id": material_id, "text": text, "needs": needs}


def _need(key: str, cue: str, *, answered: bool, in_items: bool) -> dict:
    return {
        "key": key,
        "text": cue,
        "cue": cue,
        "answered": answered,
        "in_items": in_items,
    }


def test_a_scenario_must_state_each_need_and_include_an_open_need_outside_the_items(
    conn, demo_plan
):
    material_id = demo_plan["slots"][0]["material_id"]
    quiet = _need("n1", "夜は静かであってほしい", answered=False, in_items=True)
    timer = _need("n2", "タイマーがほしい", answered=False, in_items=False)
    with pytest.raises(core_errors.TrialError, match="質問項目にない"):
        study2_scenarios.import_scenario(conn, _scenario(material_id, [quiet]))
    with pytest.raises(core_errors.TrialError, match="質問項目にない"):
        # 答えの出る（対照の）要求は，候補にない事柄として数えない
        study2_scenarios.import_scenario(
            conn, _scenario(material_id, [quiet, {**timer, "answered": True}])
        )
    with pytest.raises(core_errors.TrialError, match="cue"):
        study2_scenarios.import_scenario(
            conn, _scenario(material_id, [quiet, {**timer, "cue": "書いていない言葉"}])
        )
    legacy = {
        "key": "n1",
        "text": "静かか",
        "cue": "夜は静かであってほしい",
        "in_reviews": True,
        "in_items": True,
    }
    with pytest.raises(core_errors.TrialError, match="answered"):
        study2_scenarios.import_scenario(conn, _scenario(material_id, [legacy, timer]))
    scenario = study2_scenarios.load_scenario(
        conn,
        study2_scenarios.import_scenario(conn, _scenario(material_id, [quiet, timer])),
    )
    assert study2_scenarios.candidate_coverage(scenario) == 0.5


def test_scenario_need_keys_must_be_unique(conn, demo_plan):
    material_id = demo_plan["slots"][0]["material_id"]
    with pytest.raises(core_errors.TrialError, match="重複"):
        study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "text": "寝室で使う",
                "needs": [
                    {"key": "n1", "text": "静かか", "in_items": True},
                    {"key": "n1", "text": "タイマー", "in_items": False},
                ],
            },
        )


def test_a_plan_needs_two_different_products_and_both_primary_methods(conn, demo_plan):
    slot = demo_plan["slots"][0]
    same = study2_scenarios.SlotSpec(
        slot["material_id"], slot["item_set_id"], slot["scenario_id"]
    )
    with pytest.raises(core_errors.TrialError, match="同じ商品"):
        study2_planning.create_plan(conn, name="同じ商品", slots=[same, same])
    other = demo_plan["slots"][1]
    slots = [
        same,
        study2_scenarios.SlotSpec(
            other["material_id"], other["item_set_id"], other["scenario_id"]
        ),
    ]
    with pytest.raises(core_errors.TrialError, match="主比較"):
        study2_planning.create_plan(
            conn, name="主比較なし", slots=slots, methods=["role", "reactions"]
        )


def test_the_page_is_frozen_when_the_plan_is_made(conn, demo_plan):
    slot = demo_plan["slots"][0]
    row = conn.execute(
        "SELECT * FROM snapshot WHERE id = ?", (slot["snapshot_id"],)
    ).fetchone()
    with pytest.raises(sqlite3.DatabaseError, match="書き換えられない"):
        conn.execute("UPDATE snapshot SET payload = '{}' WHERE id = ?", (row["id"],))


# --- 比べる方式の切り替え ------------------------------------------------------


def test_the_prior_work_method_can_be_switched_off_and_back_on(conn, fresh_plan):
    experiment_id = fresh_plan()
    assert study2_planning.enabled_methods(conn, experiment_id) == [
        "role",
        "free_text",
        "reactions",
    ]

    study2_planning.set_arm_enabled(conn, experiment_id, "reactions", False)
    assert study2_planning.enabled_methods(conn, experiment_id) == ["role", "free_text"]
    invites = study2_invitations.create_invites(conn, experiment_id, blocks=1)
    assert {i["method"] for i in invites} == {"role", "free_text"}
    summary = legacy_trial_analysis.comparison_summary(conn, experiment_id)
    assert summary["methods"] == ["role", "free_text"]
    assert summary["excluded_methods"] == ["reactions"]

    study2_planning.set_arm_enabled(conn, experiment_id, "reactions", True)
    assert "reactions" in study2_planning.enabled_methods(conn, experiment_id)
    logged = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM event WHERE name LIKE 'arm_%' ORDER BY rowid"
        )
    ]
    assert logged == ["arm_disabled", "arm_enabled"]


def test_the_prior_work_method_can_be_left_out_from_the_start(conn, fresh_plan):
    experiment_id = fresh_plan(disabled=["reactions"])
    assert study2_planning.enabled_methods(conn, experiment_id) == ["role", "free_text"]
    with pytest.raises(core_errors.TrialError, match="使わない設定"):
        study2_invitations.create_invite(
            conn, experiment_id, method="reactions", first_slot=0
        )


def test_switching_off_keeps_what_was_already_collected(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "reactions")
    _to_task1(conn, session_id)
    trial.set_reaction(
        conn, session_id, 1, _sentences(conn, session_id, 1)[0], "want_detail"
    )
    trial.confirm_task(conn, session_id, 1)
    study2_planning.set_arm_enabled(conn, experiment_id, "reactions", False)

    assert legacy_trial_analysis.comparison_summary(conn, experiment_id)[
        "by_method"
    ].keys() == {"role", "free_text"}
    everything = legacy_trial_analysis.comparison_summary(
        conn, experiment_id, methods=["role", "free_text", "reactions"]
    )
    assert everything["by_method"]["reactions"]["sessions"] == 1


def test_the_primary_methods_cannot_be_switched_off(conn, fresh_plan):
    experiment_id = fresh_plan()
    for method in study2_design.PRIMARY_CONTRAST:
        with pytest.raises(core_errors.TrialError, match="外せない"):
            study2_planning.set_arm_enabled(conn, experiment_id, method, False)


def test_invites_come_in_blocks_balanced_by_method_and_product_order(conn, fresh_plan):
    experiment_id = fresh_plan(disabled=["reactions"])
    first = study2_invitations.create_invites(
        conn, experiment_id, stratum="週1回以上", blocks=2, seed=3
    )
    assert len(first) == 8
    for block in (first[:4], first[4:]):
        assert sorted((i["method"], i["first_slot"]) for i in block) == [
            ("free_text", 0),
            ("free_text", 1),
            ("role", 0),
            ("role", 1),
        ]
    more = study2_invitations.create_invites(
        conn, experiment_id, stratum="週1回以上", blocks=1, seed=4
    )
    assert [i["seq"] for i in more] == [9, 10, 11, 12]
    other = study2_invitations.create_invites(
        conn, experiment_id, stratum="週1回未満", blocks=1, seed=5
    )
    assert [i["seq"] for i in other] == [1, 2, 3, 4]


# --- 参加者の進み具合と記録 ------------------------------------------------------


def test_a_session_moves_through_the_steps_in_order(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "role")
    assert trial.current_step(conn, session_id) == "intro"
    item = _items(conn, session_id, 1)[0]["id"]
    with pytest.raises(core_errors.TrialError, match="いまはこの操作はできない"):
        trial.set_item(conn, session_id, 1, item, True)

    _to_task1(conn, session_id)
    assert trial.current_step(conn, session_id) == "task1"
    trial.confirm_task(conn, session_id, 1)
    assert trial.current_step(conn, session_id) == "rating"
    with pytest.raises(core_errors.TrialError):
        trial.confirm_task(conn, session_id, 2)
    trial.save_ratings(conn, session_id, {"expressive": 5, "burden": 1, "use": 4})
    assert trial.current_step(conn, session_id) == "task2"
    trial.confirm_task(conn, session_id, 2)
    assert trial.current_step(conn, session_id) == "recall"
    trial.finish_recall(conn, session_id)
    assert trial.current_step(conn, session_id) == "reflection"
    trial.save_reflection(conn, session_id, {}, {})
    assert trial.current_step(conn, session_id) == "profile"
    questions = trial.profile_questions(conn, session_id)
    trial.save_profile(
        conn, session_id, {k: (o[0] if o else "30") for k, (_, o) in questions.items()}
    )
    assert trial.current_step(conn, session_id) == "done"


def test_the_two_halves_use_different_products_and_only_the_first_has_a_scenario(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    for first_slot in (0, 1):
        session = study2_invitations.get_session(
            conn, _session(conn, experiment_id, "role", first_slot)
        )
        one, two = (
            study2_pages.page(conn, session, 1),
            study2_pages.page(conn, session, 2),
        )
        assert one["material"]["id"] != two["material"]["id"]
        assert one["slot"]["ord"] == first_slot
        assert one["scenario"] is not None and two["scenario"] is None


def test_items_can_be_selected_and_deselected_and_only_shown_items_are_accepted(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "role")
    _to_task1(conn, session_id)
    first, second = _items(conn, session_id, 1)[:2]
    trial.set_item(conn, session_id, 1, first["id"], True)
    trial.set_item(conn, session_id, 1, second["id"], True)
    trial.set_item(conn, session_id, 1, first["id"], False)
    assert [r["item_id"] for r in trial.current_records(conn, session_id, 1)] == [
        second["id"]
    ]

    other_product_item = _items(conn, session_id, 2)[0]["id"]
    with pytest.raises(core_errors.TrialError, match="出していない"):
        trial.set_item(conn, session_id, 1, other_product_item, True)

    trial.set_no_match(conn, session_id, 1, True)
    kinds = [r["kind"] for r in trial.current_records(conn, session_id, 1)]
    assert kinds == ["item", "no_match"]


def test_free_text_can_be_withdrawn_and_long_text_is_refused_not_cut(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    keep = trial.add_free_text(conn, session_id, 1, "夜につけっぱなしでも静かですか")
    drop = trial.add_free_text(conn, session_id, 1, "タイマーはありますか")
    trial.remove_free_text(conn, session_id, 1, drop)
    assert [r["id"] for r in trial.current_records(conn, session_id, 1)] == [keep]
    with pytest.raises(core_errors.TrialError, match="文字まで"):
        trial.add_free_text(
            conn, session_id, 1, "あ" * (study2_design.FREE_TEXT_MAX_CHARS + 1)
        )
    with pytest.raises(core_errors.TrialError, match="空"):
        trial.add_free_text(conn, session_id, 1, "   ")


def test_a_sentence_takes_several_reactions_that_can_be_removed_one_by_one_or_cleared(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "reactions")
    _to_task1(conn, session_id)
    sentence = _sentences(conn, session_id, 1)[0]
    trial.set_reaction(conn, session_id, 1, sentence, "clear")
    trial.set_reaction(conn, session_id, 1, sentence, "want_detail")
    records = trial.current_records(conn, session_id, 1)
    assert sorted(r["reaction"] for r in records) == ["clear", "want_detail"]
    trial.set_reaction(conn, session_id, 1, sentence, "clear", on=False)
    assert [r["reaction"] for r in trial.current_records(conn, session_id, 1)] == [
        "want_detail"
    ]
    trial.set_reaction(conn, session_id, 1, sentence, "clear")
    trial.set_reaction(conn, session_id, 1, sentence, "")
    assert trial.current_records(conn, session_id, 1) == []
    with pytest.raises(core_errors.TrialError, match="反応の種類"):
        trial.set_reaction(conn, session_id, 1, sentence, "like")


def test_a_method_cannot_use_another_methods_operation(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "role")
    _to_task1(conn, session_id)
    with pytest.raises(core_errors.TrialError, match="この方式では"):
        trial.add_comment(
            conn, session_id, 1, _sentences(conn, session_id, 1)[0], "書き込み"
        )
    with pytest.raises(core_errors.TrialError, match="この方式では"):
        trial.set_reaction(
            conn, session_id, 1, _sentences(conn, session_id, 1)[0], "want_detail"
        )


def test_records_are_locked_after_confirmation_and_cannot_be_rewritten(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    record = trial.add_free_text(conn, session_id, 1, "静かですか")
    trial.confirm_task(conn, session_id, 1)
    with pytest.raises(core_errors.TrialError):
        trial.add_free_text(conn, session_id, 1, "あとから足す")
    with pytest.raises(sqlite3.DatabaseError, match="書き換えられない"):
        conn.execute("UPDATE trial_record SET text = 'x' WHERE id = ?", (record,))
    with pytest.raises(sqlite3.DatabaseError, match="削除できない"):
        conn.execute("DELETE FROM trial_record WHERE id = ?", (record,))


def test_the_time_starts_when_the_page_is_first_shown(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "role")
    _to_task1(conn, session_id)
    trial.mark_shown(conn, session_id, 1)
    trial.mark_shown(conn, session_id, 1)
    shown = conn.execute(
        "SELECT COUNT(*) AS n FROM trial_event WHERE session_id = ? AND name = 'task_shown'",
        (session_id,),
    ).fetchone()["n"]
    assert shown == 1
    trial.confirm_task(conn, session_id, 1)
    assert (
        legacy_trial_analysis.session_metrics(conn, session_id)["time_1_sec"]
        is not None
    )


def test_ratings_need_every_question_on_the_five_point_scale(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "role")
    _to_task1(conn, session_id)
    trial.confirm_task(conn, session_id, 1)
    with pytest.raises(core_errors.TrialError, match="すべての質問"):
        trial.save_ratings(conn, session_id, {"expressive": 3})
    with pytest.raises(core_errors.TrialError, match="1〜5"):
        trial.save_ratings(conn, session_id, {"expressive": 6, "burden": 3, "use": 3})


def test_recall_comes_only_after_the_second_half_and_is_capped(conn, fresh_plan):
    experiment_id = fresh_plan(name="書き出しの上限", recall_max=2)
    session_id = _session(conn, experiment_id, "role")
    _to_task2(conn, session_id)
    with pytest.raises(core_errors.TrialError):
        trial.add_recall(conn, session_id, "早すぎる")
    trial.confirm_task(conn, session_id, 2)
    trial.add_recall(conn, session_id, "音の大きさ")
    trial.add_recall(conn, session_id, "掃除の手間")
    with pytest.raises(core_errors.TrialError, match="2件まで"):
        trial.add_recall(conn, session_id, "三つめ")
    assert [r["ord"] for r in trial.recall_items(conn, session_id)] == [1, 2]


def test_a_regular_invite_returns_to_the_same_session_but_a_demo_invite_starts_over(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    code = study2_invitations.create_invite(
        conn, experiment_id, method="role", first_slot=0
    )
    first = study2_invitations.start_session(conn, code)["id"]
    assert study2_invitations.start_session(conn, code)["id"] == first
    _to_task2(conn, first)
    trial.confirm_task(conn, first, 2)
    _finish(conn, first)
    assert study2_invitations.start_session(conn, code)["id"] == first

    demo_code = study2_invitations.create_invite(
        conn, experiment_id, method="role", first_slot=0, code="try-me", reusable=True
    )
    one = study2_invitations.start_session(conn, demo_code)["id"]
    _to_task2(conn, one)
    trial.confirm_task(conn, one, 2)
    _finish(conn, one)
    assert study2_invitations.start_session(conn, demo_code)["id"] != one


# --- 採点と集計 ------------------------------------------------------------


def _needs(conn, session_id: str) -> dict[str, dict]:
    session = study2_invitations.get_session(conn, session_id)
    scenario = study2_pages.page(conn, session, 1)["scenario"]
    return {n["key"]: n for n in scenario["needs"]}


def _interpret(conn, record_id: str, receiver: str = "受け手R") -> str:
    """受け手の解釈を1件書く．試験では記録の文をそのまま解釈とする."""
    text = conn.execute(
        "SELECT text FROM trial_record WHERE id = ?", (record_id,)
    ).fetchone()[0]
    return legacy_trial_analysis.save_interpretation(
        conn, receiver, record_id, text or "（選択した記録）"
    )


def test_receivers_see_only_the_product_and_the_record_and_coders_see_only_interpretations(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    items_session = _session(conn, experiment_id, "role")
    _to_task1(conn, items_session)
    trial.set_item(
        conn, items_session, 1, _items(conn, items_session, 1)[0]["id"], True
    )
    trial.set_no_match(conn, items_session, 1, True)
    trial.confirm_task(conn, items_session, 1)

    reaction_session = _session(conn, experiment_id, "reactions")
    _to_task1(conn, reaction_session)
    sentences = _sentences(conn, reaction_session, 1)
    trial.set_reaction(conn, reaction_session, 1, sentences[0], "want_detail")
    trial.set_reaction(conn, reaction_session, 1, sentences[1], "empathy")
    trial.confirm_task(conn, reaction_session, 1)

    queue = legacy_trial_analysis.interpretation_queue(conn, experiment_id, "受け手R")
    assert (
        len(queue) == 2
    )  # 質問項目1件と「詳細希望」1件．「当てはまるものがない」と「共感できる」は除く
    for entry in queue:
        assert set(entry) == {"record_id", "display", "product"}
    assert (
        legacy_trial_analysis.coding_queue(conn, experiment_id, "採点者A") == []
    )  # 解釈がまだない

    for entry in queue:
        legacy_trial_analysis.save_interpretation(
            conn, "受け手R", entry["record_id"], "何かを知りたい"
        )
    assert (
        legacy_trial_analysis.interpretation_queue(conn, experiment_id, "受け手R") == []
    )
    coding = legacy_trial_analysis.coding_queue(conn, experiment_id, "採点者A")
    assert len(coding) == 2
    assert all(set(e) == {"interpretation_id", "text", "scenario_id"} for e in coding)
    assert (
        legacy_trial_analysis.coding_queue(conn, experiment_id, "受け手R") == []
    )  # 自分の解釈は採点しない
    with pytest.raises(core_errors.TrialError, match="自分の書いた解釈"):
        legacy_trial_analysis.save_coding(
            conn, "受け手R", coding[0]["interpretation_id"], {}, 0
        )


def test_coding_must_cover_every_need(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    record = trial.add_free_text(conn, session_id, 1, "静かですか")
    trial.confirm_task(conn, session_id, 1)
    itp = _interpret(conn, record)
    needs = _needs(conn, session_id)
    with pytest.raises(core_errors.TrialError, match="すべての知りたいこと"):
        legacy_trial_analysis.save_coding(
            conn, "A", itp, {needs["n1"]["id"]: "match"}, 0
        )
    with pytest.raises(core_errors.TrialError, match="から選ぶ"):
        legacy_trial_analysis.save_coding(
            conn, "A", itp, {n["id"]: "maybe" for n in needs.values()}, 0
        )
    with pytest.raises(core_errors.TrialError, match="0以上"):
        legacy_trial_analysis.save_coding(
            conn, "A", itp, {n["id"]: "none" for n in needs.values()}, -1
        )


def _code_all(
    conn, session_id: str, hits_by_record: dict[str, tuple], coders=("A", "B")
):
    """記録ごとに（指定要求の key → 判断，指定外の要求の数[，条件の値まで一致した key の集合]）で採点する."""
    needs = _needs(conn, session_id)
    for record, spec in hits_by_record.items():
        hits, extra = spec[0], spec[1]
        with_condition = spec[2] if len(spec) > 2 else set()
        itp = _interpret(conn, record)
        for coder in coders:
            legacy_trial_analysis.save_coding(
                conn,
                coder,
                itp,
                {n["id"]: hits.get(k, "none") for k, n in needs.items()},
                extra,
                {needs[k]["id"]: True for k in with_condition},
            )


def _span_with(conn, session_id: str, phrase: str) -> str:
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, 1)
    return next(sid for sid, text in view["sentence_text"].items() if phrase in text)


def test_precision_and_recall_use_the_open_needs_and_count_only_matches(
    conn, fresh_plan
):
    # デモの前半の商品：n1 は答えが書かれている（対照），n2・n3 は書かれているが足りない
    # （n2 は条件の値「寝室，または就寝中」を持つ），n4 は書かれていない（質問項目にある），
    # n5 は書かれていない（質問項目にない）
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    noise = trial.add_free_text(
        conn, session_id, 1, "寝ているときもモーターのうなりは気になりますか"
    )
    vague = trial.add_free_text(conn, session_id, 1, "手入れは大変ですか")
    timer = trial.add_free_text(conn, session_id, 1, "タイマーはありますか")
    known = trial.add_free_text(conn, session_id, 1, "足音は消えますか")
    trial.confirm_task(conn, session_id, 1)
    _code_all(
        conn,
        session_id,
        {
            noise: ({"n2": "match"}, 0, {"n2"}),
            vague: ({"n4": "partial"}, 0),
            timer: ({"n5": "match"}, 0),
            known: ({"n1": "match"}, 0),
        },
    )
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert (
        m["precision"] == 0.5
    )  # 4単位のうち答えの出ない指定要求に当たるのは2．対照と一部一致は数えない
    assert m["recall"] == 0.5  # 答えの出ない n2〜n5 のうち n2 と n5
    assert m["recall_insufficient"] == 0.5  # n2・n3 のうち n2（種類の水準）
    assert (
        m["recall_insufficient_condition"] == 1.0
    )  # 条件の値を持つ n2 は条件の値まで伝わった
    assert m["recall_unwritten"] == 0.5
    assert m["recall_in_items"] == 0.0  # n4 は一部一致だけ
    assert m["recall_not_in_items"] == 1.0
    assert m["answered_recorded"] == 1.0  # 対照の n1 を記録した
    assert m["control_affirmed"] is None  # 自由記述には肯定の反応の操作がない
    assert m["partial_records"] == 1
    assert (
        m["meets_required"]
        and m["coders"] == ["A", "B"]
        and m["receivers"] == ["受け手R"]
    )
    # n3 は書かれず，n4 は一部一致だけなので「あいまい」に分ける
    assert m["conveyed"] == 2
    assert m["losses"] == {
        "vague": 1,
        "not_in_candidates": 0,
        "not_selected": 0,
        "not_written": 1,
        "not_expressible": 0,
    }


def test_the_condition_level_needs_a_match_at_the_type_level(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    record = trial.add_free_text(conn, session_id, 1, "寝室でも静かですか")
    trial.confirm_task(conn, session_id, 1)
    itp = _interpret(conn, record)
    needs = _needs(conn, session_id)
    levels = {n["id"]: "none" for n in needs.values()}
    with pytest.raises(core_errors.TrialError, match="種類の水準でも"):
        legacy_trial_analysis.save_coding(
            conn,
            "A",
            itp,
            {**levels, needs["n2"]["id"]: "partial"},
            0,
            {needs["n2"]["id"]: True},
        )
    with pytest.raises(core_errors.TrialError, match="条件の値を持たない"):
        legacy_trial_analysis.save_coding(
            conn,
            "A",
            itp,
            {**levels, needs["n3"]["id"]: "match"},
            0,
            {needs["n3"]["id"]: True},
        )
    legacy_trial_analysis.save_coding(
        conn,
        "A",
        itp,
        {**levels, needs["n2"]["id"]: "match"},
        0,
        {needs["n2"]["id"]: True},
    )
    stored = {
        r["need_id"]: r["condition"]
        for r in conn.execute(
            "SELECT need_id, condition FROM coding WHERE interpretation_id = ?", (itp,)
        )
    }
    assert stored[needs["n2"]["id"]] == "match" and stored[needs["n3"]["id"]] == "na"


def test_precision_does_not_change_when_the_same_requests_are_split_or_combined(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    combined = _session(conn, experiment_id, "free_text")
    _to_task1(conn, combined)
    one = trial.add_free_text(
        conn, combined, 1, "機械の音はしますか．色は何色ありますか"
    )
    trial.confirm_task(conn, combined, 1)
    _code_all(conn, combined, {one: ({"n2": "match"}, 1)})

    split = _session(conn, experiment_id, "free_text")
    _to_task1(conn, split)
    noise = trial.add_free_text(conn, split, 1, "機械の音はしますか")
    color = trial.add_free_text(conn, split, 1, "色は何色ありますか")
    trial.confirm_task(conn, split, 1)
    _code_all(conn, split, {noise: ({"n2": "match"}, 0), color: ({}, 1)})

    a, b = (
        legacy_trial_analysis.session_metrics(conn, combined),
        legacy_trial_analysis.session_metrics(conn, split),
    )
    assert a["precision"] == b["precision"] == 0.5
    assert a["recall"] == b["recall"]


def test_confirming_with_no_record_gives_zero_recall_instead_of_a_missing_value(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    trial.confirm_task(conn, session_id, 1)
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert m["recall"] == 0.0 and m["precision"] is None and m["meets_required"]
    summary = legacy_trial_analysis.comparison_summary(conn, experiment_id)
    assert summary["by_method"]["free_text"]["recall"]["n"] == 1


def test_a_participant_without_enough_coders_is_marked_and_left_out_of_the_scored_summary(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    record = trial.add_free_text(conn, session_id, 1, "機械の音はしますか")
    trial.confirm_task(conn, session_id, 1)
    _code_all(conn, session_id, {record: ({"n2": "match"}, 0)}, coders=("A",))
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert m["recall"] is not None and not m["meets_required"]
    by_method = legacy_trial_analysis.comparison_summary(conn, experiment_id)[
        "by_method"
    ]["free_text"]
    assert by_method["recall"]["n"] == 0 and by_method["records_1"]["n"] == 1
    assert by_method["sessions"] == 1 and by_method["scored"] == 0


def test_each_method_loses_needs_in_its_own_way_and_the_required_coverage_is_reported(
    conn, fresh_plan
):
    experiment_id = fresh_plan()
    role = _session(conn, experiment_id, "role")
    _to_task1(conn, role)
    cleaning = next(i for i in _items(conn, role, 1) if "掃除" in i["text"])
    trial.set_item(conn, role, 1, cleaning["id"], True)
    trial.set_buyer_detail(
        conn, role, 1, _span_with(conn, role, "モーターのうなり"), ["scene"]
    )
    trial.confirm_task(conn, role, 1)
    records = {r["kind"]: r["id"] for r in trial.current_records(conn, role, 1)}
    _code_all(
        conn,
        role,
        {records["item"]: ({"n4": "match"}, 0), records["buyer"]: ({"n2": "match"}, 0)},
    )
    m = legacy_trial_analysis.session_metrics(conn, role)
    assert m["losses"] == {
        "vague": 0,
        "not_in_candidates": 1,
        "not_selected": 0,
        "not_written": 1,
        "not_expressible": 0,
    }
    assert m["recall_insufficient"] == 0.5 and m["recall_insufficient_condition"] == 0.0

    free = _session(conn, experiment_id, "free_text")
    _to_task1(conn, free)
    timer = trial.add_free_text(conn, free, 1, "タイマーはありますか")
    trial.confirm_task(conn, free, 1)
    _code_all(conn, free, {timer: ({"n5": "match"}, 0)})
    assert (
        legacy_trial_analysis.session_metrics(conn, free)["losses"]["not_written"] == 3
    )

    generic = _session(conn, experiment_id, "reactions")
    _to_task1(conn, generic)
    trial.confirm_task(conn, generic, 1)
    losses = legacy_trial_analysis.session_metrics(conn, generic)["losses"]
    assert (
        losses["not_written"] == 2 and losses["not_expressible"] == 2
    )  # 汎用の反応は書かれていない事柄を表せない

    rows = {
        (r["method"], r["need_key"]): r
        for r in legacy_trial_analysis.need_rows(conn, experiment_id)
    }
    assert (
        rows[("role", "n4")]["conveyed"] == 1.0
        and rows[("role", "n4")]["in_items"] == 1
    )
    assert (
        rows[("role", "n5")]["conveyed"] == 0.0
        and rows[("role", "n5")]["in_items"] == 0
    )
    assert (
        rows[("role", "n2")]["conveyed"] == 1.0
        and rows[("role", "n2")]["conveyed_condition"] == 0.0
    )
    assert (
        rows[("role", "n2")]["kind"] == "insufficient"
        and rows[("role", "n3")]["conveyed_condition"] is None
    )
    assert rows[("free_text", "n5")]["conveyed"] == 1.0

    pair_rows = [
        r
        for r in legacy_trial_analysis.need_pair_rows(conn, experiment_id)
        if r["method"] == "role"
    ]
    assert {r["receiver"] for r in pair_rows} == {"受け手R"} and {
        r["coder"] for r in pair_rows
    } == {"A", "B"}

    summary = legacy_trial_analysis.comparison_summary(conn, experiment_id)
    # 立場別の反応の一覧内の再現率 1，自由記述の再現率 1/4 → c* = 1/4
    assert summary["required_coverage"] == pytest.approx(0.25, abs=1e-3)
    assert (
        summary["h1_contrast"]["minuend"] == "role"
        and summary["h1_contrast"]["subtrahend"] == "reactions"
    )


def test_the_coders_agreement_is_reported_as_kappa(conn, fresh_plan):
    experiment_id = fresh_plan()
    session_id = _session(conn, experiment_id, "free_text")
    _to_task1(conn, session_id)
    noise = trial.add_free_text(conn, session_id, 1, "機械の音はしますか")
    timer = trial.add_free_text(conn, session_id, 1, "タイマーはありますか")
    trial.confirm_task(conn, session_id, 1)
    _code_all(
        conn, session_id, {noise: ({"n2": "match"}, 0), timer: ({"n4": "match"}, 0)}
    )
    agreement = legacy_trial_analysis.coder_agreement(conn, experiment_id, "A", "B")
    assert agreement["pairs"] == 10 and agreement["observed_agreement"] == 1.0
    assert agreement["kappa"] == 1.0
    assert agreement["extra_items"] == 2 and agreement["extra_agreement"] == 1.0


def test_the_rating_pool_takes_the_same_number_from_each_set(conn, demo_plan):
    sets = [s["item_set_id"] for s in demo_plan["slots"]]
    sizes = [
        conn.execute(
            "SELECT COUNT(*) AS n FROM item WHERE item_set_id = ?", (s,)
        ).fetchone()["n"]
        for s in sets
    ]
    pool = analysis.rating_pool(conn, sets)
    counts = [
        sum(
            1
            for i in pool
            if conn.execute(
                "SELECT item_set_id FROM item WHERE id = ?", (i,)
            ).fetchone()[0]
            == s
        )
        for s in sets
    ]
    assert counts == [min(sizes)] * 2
    assert analysis.rating_pool(conn, sets) == pool
    with pytest.raises(ValueError):
        analysis.rating_pool(conn, sets, max(sizes) + 1)


def test_an_old_database_is_refused(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    old.execute("INSERT INTO schema_meta VALUES ('version', '2')")
    old.commit()
    old.close()
    with pytest.raises(db.SchemaMismatch, match="既存ファイルは保持"):
        db.open_db(path)
    # 案内に従って別のDBを用意できるよう，旧版の内容は変更しない．
    with sqlite3.connect(path) as preserved:
        assert (
            preserved.execute(
                "SELECT value FROM schema_meta WHERE key = 'version'"
            ).fetchone()[0]
            == "2"
        )
