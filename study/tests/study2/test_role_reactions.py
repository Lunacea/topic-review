"""研究2の立場別の反応，自由記述の文へのコメント，時間の記録.

立場別の反応（判断材料になった，もっと詳しく知りたい＋欠けている情報の種類），
自由記述の方式の文へのコメント，要求の三種類を持つ模擬課題，画面を離れた時間と
記録の操作時間，対照への肯定の反応を確かめる．
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app


@pytest.fixture
def plan(conn):
    """文を反応の対象にし，欠けている情報の種類を使う計画（デモと同じ商品）."""
    demo_plan = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])
    slots = [
        study2_scenarios.SlotSpec(s["material_id"], s["item_set_id"], s["scenario_id"])
        for s in demo_plan["slots"]
    ]
    return study2_planning.plan(
        conn,
        study2_planning.create_plan(
            conn,
            name="文単位の試験",
            slots=slots,
            methods=(*study2_design.DEFAULT_METHODS, "comments"),
        ),
    )


def _session(conn, plan, method: str) -> str:
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method=method, first_slot=0
    )
    session_id = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, session_id)
    return session_id


def _span_with(conn, session_id: str, phrase: str) -> str:
    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    return next(sid for sid, text in view["sentence_text"].items() if phrase in text)


def _event(conn, session_id: str, name: str, at: str, phase: int = 1) -> None:
    db.insert(
        conn,
        "trial_event",
        {
            "id": f"tev_{name}_{at}",
            "session_id": session_id,
            "phase": phase,
            "name": name,
            "payload": "{}",
            "created_at": at,
        },
    )


# --- 模擬課題 ------------------------------------------------------------


def test_an_insufficient_need_must_name_the_related_statement_and_the_missing_type(
    conn, plan
):
    material_id = plan["slots"][0]["material_id"]
    text = "寝室で使う．夜は静かであってほしい．タイマーがほしい．"
    timer = {
        "key": "n2",
        "kind": "unwritten",
        "text": "タイマー",
        "cue": "タイマーがほしい",
        "answered": False,
        "in_items": False,
    }
    quiet = {
        "key": "n1",
        "kind": "insufficient",
        "text": "寝室で静かか",
        "cue": "夜は静かであってほしい",
        "answered": False,
        "in_items": False,
    }
    with pytest.raises(core_errors.TrialError, match="lack_type"):
        study2_scenarios.import_scenario(
            conn, {"material_id": material_id, "text": text, "needs": [quiet, timer]}
        )
    with pytest.raises(core_errors.TrialError, match="related_text"):
        study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "text": text,
                "needs": [{**quiet, "lack_type": "scene"}, timer],
            },
        )
    with pytest.raises(core_errors.TrialError, match="食い違って"):
        study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "text": text,
                "needs": [{**timer, "kind": "answered"}, quiet],
            },
        )
    with pytest.raises(core_errors.TrialError, match="condition_value"):
        study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "text": text,
                "needs": [{**timer, "condition_value": "寝室"}],
            },
        )
    ok = {
        **quiet,
        "lack_type": "scene",
        "related_text": "静か",
        "condition_value": "寝室",
    }
    scenario = study2_scenarios.load_scenario(
        conn,
        study2_scenarios.import_scenario(
            conn, {"material_id": material_id, "text": text, "needs": [ok, timer]}
        ),
    )
    assert [n["kind"] for n in scenario["needs"]] == ["insufficient", "unwritten"]
    assert scenario["needs"][0]["condition_value"] == "寝室"
    # 候補の網羅率は書かれていない要求だけで求める
    assert study2_scenarios.candidate_coverage(scenario) == 0.0


def test_an_old_style_scenario_without_kinds_is_still_read(conn, plan):
    material_id = plan["slots"][0]["material_id"]
    needs = [
        {
            "key": "n1",
            "text": "静かか",
            "cue": "静か",
            "answered": True,
            "in_items": True,
        },
        {
            "key": "n2",
            "text": "タイマー",
            "cue": "タイマー",
            "answered": False,
            "in_items": False,
        },
    ]
    scenario = study2_scenarios.load_scenario(
        conn,
        study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "text": "静かでタイマーがあるもの",
                "needs": needs,
            },
        ),
    )
    assert [n["kind"] for n in scenario["needs"]] == ["answered", "unwritten"]


# --- 立場別の反応 ------------------------------------------------------------


def test_a_sentence_can_carry_both_used_and_want_more_detail_with_several_types(
    conn, plan
):
    session_id = _session(conn, plan, "role")
    span = _span_with(conn, session_id, "モーターのうなり")
    trial.set_buyer_used(conn, session_id, 1, span, True)
    trial.set_buyer_detail(conn, session_id, 1, span, ["numbers", "scene"])
    records = trial.current_records(conn, session_id, 1)
    assert sorted((r["reaction"], r["text"]) for r in records) == [
        ("detail", "scene,numbers"),
        ("used", ""),
    ]

    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    described = {r["reaction"]: r for r in trial.describe_records(records, view)}
    assert (
        "もっと詳しく知りたい：使用した場面・条件，数値や具体例"
        in described["detail"]["display"]
    )
    # 「判断材料になった」は要求を表さないので，受け手には渡さない
    assert described["detail"]["counts"] and not described["used"]["counts"]

    trial.set_buyer_detail(conn, session_id, 1, span, ["period"])  # 種類を変える
    assert [
        r["text"]
        for r in trial.current_records(conn, session_id, 1)
        if r["reaction"] == "detail"
    ] == ["period"]
    with pytest.raises(core_errors.TrialError, match="1つ以上"):
        trial.set_buyer_detail(conn, session_id, 1, span, [])
    with pytest.raises(core_errors.TrialError, match="種類が不正"):
        trial.set_buyer_detail(conn, session_id, 1, span, ["color"])
    trial.set_buyer_detail(conn, session_id, 1, span, [], remove=True)
    trial.set_buyer_used(conn, session_id, 1, span, False)
    assert trial.current_records(conn, session_id, 1) == []


def test_role_reactions_are_only_for_the_role_method_and_role_can_also_pick_items(
    conn, plan
):
    generic = _session(conn, plan, "reactions")
    span = _span_with(conn, generic, "モーターのうなり")
    with pytest.raises(core_errors.TrialError, match="この方式では"):
        trial.set_buyer_used(conn, generic, 1, span, True)
    free = _session(conn, plan, "free_text")
    with pytest.raises(core_errors.TrialError, match="この方式では"):
        trial.set_buyer_detail(conn, free, 1, span, ["scene"])
    role = _session(conn, plan, "role")
    with pytest.raises(core_errors.TrialError, match="この方式では"):
        trial.add_comment(conn, role, 1, span, "寝室でも静かですか")
    item = study2_pages.page(conn, study2_invitations.get_session(conn, role), 1)[
        "topics"
    ][0]["items"][0]["id"]
    trial.set_item(conn, role, 1, item, True)
    trial.set_no_match(conn, role, 1, True)
    assert {r["kind"] for r in trial.current_records(conn, role, 1)} == {
        "item",
        "no_match",
    }


def test_only_want_more_detail_goes_to_the_receivers(conn, plan):
    session_id = _session(conn, plan, "role")
    span = _span_with(conn, session_id, "モーターのうなり")
    trial.set_buyer_used(conn, session_id, 1, span, True)
    trial.set_buyer_detail(conn, session_id, 1, span, ["scene"])
    trial.confirm_task(conn, session_id, 1)
    queue = legacy_trial_analysis.interpretation_queue(
        conn, plan["experiment"]["id"], "受け手R"
    )
    assert len(queue) == 1 and "使用した場面・条件" in queue[0]["display"]


def test_a_positive_reaction_on_the_control_statement_is_counted(conn, plan):
    session_id = _session(conn, plan, "role")
    trial.set_buyer_used(
        conn,
        session_id,
        1,
        _span_with(conn, session_id, "上の階の住人の大きな足音"),
        True,
    )
    trial.confirm_task(conn, session_id, 1)
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert m["control_affirmed"] == 1.0 and m["used_1"] == 1 and m["records_1"] == 0

    generic = _session(conn, plan, "reactions")
    trial.set_reaction(
        conn, generic, 1, _span_with(conn, generic, "モーターのうなり"), "clear"
    )
    trial.confirm_task(conn, generic, 1)
    assert (
        legacy_trial_analysis.session_metrics(conn, generic)["control_affirmed"] == 0.0
    )  # 対照の記述ではない文


# --- 自由記述の文へのコメント -------------------------------------------------------


def test_comments_are_attached_to_sentences_and_can_be_removed(conn, plan):
    session_id = _session(conn, plan, "comments")
    span = _span_with(conn, session_id, "モーターのうなり")
    first = trial.add_comment(conn, session_id, 1, span, "寝ているときも気になりますか")
    trial.add_comment(conn, session_id, 1, span, "何と比べてうるさいですか")
    trial.add_free_text(conn, session_id, 1, "タイマーはありますか")
    with pytest.raises(core_errors.TrialError, match="空"):
        trial.add_comment(conn, session_id, 1, span, "  ")
    records = trial.current_records(conn, session_id, 1)
    assert sorted(r["kind"] for r in records) == ["comment", "comment", "free_text"]
    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    shown = {r["id"]: r["display"] for r in trial.describe_records(records, view)}
    assert (
        shown[first].startswith("「")
        and "へのコメント「寝ているときも気になりますか」" in shown[first]
    )
    trial.remove_comment(conn, session_id, 1, first)
    assert len(trial.current_records(conn, session_id, 1)) == 2
    with pytest.raises(core_errors.TrialError, match="見つからない"):
        trial.remove_comment(conn, session_id, 1, first)


# --- 時間 ----------------------------------------------------------------


def test_time_away_from_the_page_and_the_operation_time_are_measured(conn, plan):
    session_id = _session(conn, plan, "free_text")
    _event(conn, session_id, "task_shown", "2026-01-01T00:00:00.000Z")
    _event(conn, session_id, "page_hidden", "2026-01-01T00:00:30.000Z")
    _event(conn, session_id, "page_visible", "2026-01-01T00:01:00.000Z")
    _event(conn, session_id, "compose_start", "2026-01-01T00:01:10.000Z")
    db.insert(
        conn,
        "trial_record",
        {
            "id": "trc_manual",
            "session_id": session_id,
            "phase": 1,
            "kind": "free_text",
            "action": "add",
            "text": "タイマーはありますか",
            "created_at": "2026-01-01T00:01:25.000Z",
        },
    )
    _event(conn, session_id, "task_confirmed", "2026-01-01T00:02:00.000Z")
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert m["time_1_sec"] == 120.0
    assert m["hidden_1_sec"] == 30.0 and m["time_1_active_sec"] == 90.0
    assert m["op_unwritten_1_sec"] == 15.0 and m["op_sentence_1_sec"] == 0.0


def test_new_screen_operations_are_accepted_during_the_task(conn, plan):
    session_id = _session(conn, plan, "role")
    for name in ("sentence_open", "compose_start", "page_hidden", "page_visible"):
        trial.log_ui_event(conn, session_id, 1, name, "x")
    names = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM trial_event WHERE session_id = ?", (session_id,)
        )
    ]
    assert {"sentence_open", "page_hidden"} <= set(names)


# --- 画面 ----------------------------------------------------------------


def test_the_role_page_offers_both_reactions_and_the_lack_types_without_javascript(
    settings, conn, plan
):
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method="role", first_slot=0
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    page = client.get("/p/task/1").text
    session_id = client.cookies.get("tsid")
    span = _span_with(conn, session_id, "モーターのうなり")
    assert f'id="used-{span}"' in page and f'id="lack-{span}-scene"' in page
    assert "レビューに書かれていないこと" in page

    client.post("/p/task/1/buyer-used", data={"span_id": span, "on": 1})
    after = client.post(
        "/p/task/1/buyer-detail", data={"span_id": span, "types": ["scene", "period"]}
    )
    assert "もっと詳しく知りたい：使用した場面・条件，使用した期間" in after.text
    refused = client.post(
        "/p/task/1/buyer-detail", data={"span_id": span}, follow_redirects=False
    )
    assert "error=" in refused.headers["location"]
    client.post("/p/task/1/buyer-detail", data={"span_id": span, "clear": 1})
    kinds = [r["reaction"] for r in trial.current_records(conn, session_id, 1)]
    assert kinds == ["used"]


def test_the_free_text_page_has_only_the_question_box_and_comments_are_a_pilot_method(
    settings, conn, plan
):
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method="free_text", first_slot=0
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    session_id = client.cookies.get("tsid")
    span = _span_with(conn, session_id, "モーターのうなり")
    page = client.get("/p/task/1").text
    assert 'id="free-text"' in page and f'id="comment-text-{span}"' not in page
    assert page.index('id="free-text"') < page.index(
        'class="review"'
    )  # 質問の欄はレビューより上
    assert "レビューの下" not in page  # 教示は画面の構成と食い違わない

    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method="comments", first_slot=0
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    session_id = client.cookies.get("tsid")
    span = _span_with(conn, session_id, "モーターのうなり")
    page = client.get("/p/task/1").text
    assert f'id="comment-text-{span}"' in page and 'id="free-text"' in page
    after = client.post(
        "/p/task/1/comment",
        data={"span_id": span, "text": "寝ているときも気になりますか"},
    ).text
    assert "へのコメント「寝ているときも気になりますか」" in after
    record = trial.current_records(conn, session_id, 1)[0]["id"]
    client.post("/p/task/1/comment/remove", data={"record_id": record})
    assert trial.current_records(conn, session_id, 1) == []


def test_the_coding_page_asks_the_condition_level_only_for_needs_with_a_condition(
    settings, conn, plan
):
    session_id = _session(conn, plan, "free_text")
    record = trial.add_free_text(conn, session_id, 1, "寝室でも静かですか")
    trial.confirm_task(conn, session_id, 1)
    legacy_trial_analysis.save_interpretation(
        conn, "受け手R", record, "寝室でも静かかを知りたい"
    )
    client = TestClient(create_app(settings))
    page = client.get(
        "/code", params={"coder": "A", "experiment": plan["experiment"]["id"]}
    ).text
    assert page.count('name="condition:') == 1 and "寝室，または就寝中" in page
    assert "書かれているが足りない" in page and "関連する記述" in page
