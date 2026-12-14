"""研究2の購入検討者の課題（S10.5）：終了のボタンと制限時間，トピックを起点にした候補の生成，相ごとの質問紙.

制限時間はサーバで数え，時間を過ぎた最初の要求で相を終えて未完了（time_limit）として残す．
トピック（商品属性）を起点にした場合も，記述を起点にした場合と同じ生成の道具で候補を作り，
起点を記録する．質問紙は各相の直後に新しい文言と両端で尋ね，項目ごとに理由を任意で書ける.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from support.buyer_task import _later, _start, _within_plan

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import timing as core_timing
from review_study.demo import setup as demo
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.llm.adapters.offline import ScriptedChat
from review_study.llm.client import StructuredCaller
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app

GOOD = json.dumps(
    {
        "candidates": [
            {"text": "本体の掃除はどのくらいの頻度で必要か", "options": []},
            {"text": "掃除にかかる手間はどのくらいか", "options": []},
        ]
    },
    ensure_ascii=False,
)


def _mention(conn, session_id: str, phrase: str, phase: int = 1) -> str:
    view = study2_pages.page(
        conn, study2_invitations.get_session(conn, session_id), phase
    )
    return next(
        mid for mid, m in view["mentions"].items() if phrase in m["target_text"]
    )


def _generations(conn, session_id: str) -> list[dict]:
    return [
        db.jload(r["payload"], {})
        for r in conn.execute(
            "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'generation' ORDER BY rowid",
            (session_id,),
        )
    ]


# --- C1 終了のボタンと制限時間 ------------------------------------------------------


def test_the_time_limit_is_counted_from_the_product_page_and_ends_the_task_as_incomplete(
    conn, monkeypatch
):
    exp = _within_plan(conn)
    sid = _start(conn, exp)
    assert trial.remaining_seconds(conn, sid, 1) is None  # 指示を読む時間は数えない
    trial.complete_brief(conn, sid, 1)
    assert 8 * 60 - 5 <= trial.remaining_seconds(conn, sid, 1) <= 8 * 60
    kept = trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, "モーターのうなり"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, sid, 1, kept, 0)
    pending = trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, "カタカタ"), [], cases={}, forms=[]
    )

    _later(monkeypatch, 7)
    assert (
        trial.current_step(conn, sid) == "task1" and trial.task_end(conn, sid, 1) == ""
    )

    _later(monkeypatch, 8.5)
    with pytest.raises(core_errors.TrialError, match="いまはこの操作はできない"):
        trial.set_buyer_used(
            conn, sid, 1, _mention(conn, sid, "モーターのうなり"), True
        )
    assert trial.current_step(conn, sid) == "rating"
    assert trial.task_end(conn, sid, 1) == "time_limit"
    # 終わりの時刻は制限時間の終わりで残し，作成時間を制限時間で打ち切った値にする
    shown = trial._event_time(conn, sid, "task_shown", 1)
    ended = trial._event_time(conn, sid, "task_confirmed", 1)
    assert core_timing._seconds(shown, ended) == 8 * 60
    payload = db.jload(
        conn.execute(
            "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'task_confirmed'",
            (sid,),
        ).fetchone()["payload"]
    )
    assert payload["end"] == "time_limit" and payload["noticed_at"] > ended
    assert set(payload["records"]) == {kept, pending}
    # 制限時間までに確定した質問は残り，確認していない候補は送らない
    requests = trial.requests_of(conn, sid, 1)
    assert requests[kept]["origin"] == "confirmed" and requests[kept]["text"]
    assert requests[pending]["origin"] == "pending" and requests[pending]["text"] == ""
    row = next(
        r
        for r in scoring.phase_rows(conn, exp)
        if r["session_id"] == sid and r["phase"] == 1
    )
    assert row["end"] == "time_limit" and row["task_sec"] == 8 * 60
    assert legacy_trial_analysis.session_metrics(conn, sid)["end_1"] == "time_limit"


def test_the_finish_button_is_recorded_apart_from_the_time_limit(conn, monkeypatch):
    exp = _within_plan(conn)
    sid = _start(conn, exp)
    trial.complete_brief(conn, sid, 1)
    trial.confirm_task(conn, sid, 1)
    assert trial.task_end(conn, sid, 1) == "finished"
    _later(monkeypatch, 30)  # 終えた相は，あとで時間を過ぎても打ち切りにしない
    assert (
        trial.current_step(conn, sid) == "rating"
        and trial.task_end(conn, sid, 1) == "finished"
    )
    row = next(
        r
        for r in scoring.phase_rows(conn, exp)
        if r["session_id"] == sid and r["phase"] == 1
    )
    assert row["end"] == "finished" and row["confirmed"] == 1
    # 以前の行（end がない）は終了のボタンとして読む．まだ終えていない相は空
    legacy = _start(conn, exp)
    trial.log(conn, legacy, "task_confirmed", phase=1, payload={"records": []})
    assert (
        trial.task_end(conn, legacy, 1) == "finished"
        and trial.task_end(conn, legacy, 2) == ""
    )


def test_the_page_counts_down_and_the_server_ends_the_task_without_javascript(
    settings, conn, monkeypatch
):
    exp = _within_plan(conn)
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=["role", "free_text"]
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    intro = client.get("/p/intro").text
    assert "制限時間は8分" in intro and "目安" not in intro
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    brief = client.get("/p/task/1").text
    assert 'id="time-left"' not in brief and "「終了」を押す（制限時間は8分" in brief
    page = client.post("/p/task/1/brief").text
    assert (
        'id="time-left" data-remaining="4' in page and "残り時間" in page
    )  # 480秒から数える
    assert 'id="finish" class="primary">終了<' in page and "記録を確定" not in page
    assert 'id="scenario-ref"' in page  # 課題の間もシナリオを開ける
    _later(monkeypatch, 9)
    landed = client.post("/p/task/1/buyer-used", data={"target": "x", "on": 1})
    assert landed.url.path == "/p/rating"
    assert "制限時間になったので，商品ページを終了しました" in landed.text
    sid = client.cookies.get("tsid")
    assert trial.task_end(conn, sid, 1) == "time_limit"
    assert client.get("/p/task/1").url.path == "/p/rating"  # 終えた相には戻れない


# --- C2 トピックを起点にした候補の生成 ------------------------------------------------


def test_an_attribute_start_generates_candidates_with_the_model_and_records_the_start(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    sid = _start(conn, exp)
    chat = ScriptedChat(lambda system, user: GOOD)
    caller = StructuredCaller(conn, settings, chat)
    passage = trial.set_buyer_detail(
        conn,
        sid,
        1,
        _mention(conn, sid, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    trial.set_unwritten_topic(conn, sid, 1, "手入れ")
    record = trial.set_topic_want(conn, sid, 1, "手入れ", True, caller=caller)
    assert len(chat.calls) == 2
    prompt = chat.calls[1][1]
    assert (
        "起点: トピック" in prompt
        and "指定したトピック: 手入れ" in prompt
        and "指定した記述: 指定なし" in prompt
    )
    assert "起点: 記述" in chat.calls[0][1]
    # 共通入力（商品情報・レビュー・トピック一覧）は記述を起点にした場合と同じ
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), 1)
    assert view["material"]["name"] in prompt and all(
        f"[{r['external_id']}]" in prompt for r in view["reviews"]
    )
    assert [g["start"] for g in _generations(conn, sid)] == ["passage", "attribute"]
    request = trial.requests_of(conn, sid, 1)[record]
    assert (
        request["inference"] == "model"
        and request["origin"] == "pending"
        and request["text"] == ""
    )
    assert [c["text"] for c in request["candidates"]] == [
        "本体の掃除はどのくらいの頻度で必要か",
        "掃除にかかる手間はどのくらいか",
    ]
    # 確認していない候補は送らない（S10.2）．確認すると質問になる
    trial.confirm_request(conn, sid, 1, record, 1)
    final = trial.requests_of(conn, sid, 1)
    assert (
        final[record]["origin"] == "confirmed"
        and final[record]["text"] == "掃除にかかる手間はどのくらいか"
    )
    assert final[passage]["origin"] == "pending"
    trial.confirm_task(conn, sid, 1)
    assert trial.requests_of(conn, sid, 1)[passage]["text"] == ""


def test_the_buyer_can_add_a_note_to_an_attribute_start_and_the_candidates_are_made_again(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    sid = _start(conn, exp)
    chat = ScriptedChat(lambda system, user: GOOD)
    caller = StructuredCaller(conn, settings, chat)
    first = trial.set_topic_want(conn, sid, 1, "手入れ", True, caller=caller)
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), 1)
    field, values = next((f, v) for f, v in view["vocab"].items() if v)
    second = trial.set_topic_want(
        conn,
        sid,
        1,
        "手入れ",
        True,
        cases={field: values[0]},
        forms=["degree"],
        caller=caller,
    )
    assert second and second != first and len(chat.calls) == 2
    assert (
        values[0] in chat.calls[1][1] and "ほしい情報: どのくらいか" in chat.calls[1][1]
    )
    topics = [r for r in trial.current_records(conn, sid, 1) if r["kind"] == "topic"]
    assert [r["id"] for r in topics] == [second] and topics[0]["detail"]["forms"] == [
        "degree"
    ]
    assert (
        trial.set_topic_want(
            conn,
            sid,
            1,
            "手入れ",
            True,
            cases={field: values[0]},
            forms=["degree"],
            caller=caller,
        )
        is None
    )
    with pytest.raises(core_errors.TrialError, match="選択肢から"):
        trial.set_topic_want(
            conn,
            sid,
            1,
            "手入れ",
            True,
            cases={field: "書かれていない場合"},
            caller=caller,
        )


def test_an_unusable_model_output_for_an_attribute_start_leaves_no_candidates(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    sid = _start(conn, exp)
    caller = StructuredCaller(conn, settings, ScriptedChat(["{}"], model="broken"))
    record = trial.set_topic_want(conn, sid, 1, "手入れ", True, caller=caller)
    request = trial.requests_of(conn, sid, 1)[record]
    assert (
        request["candidates"] == []
        and request["inference"].startswith("failed:")
        and request["origin"] == "pending"
    )
    trial.confirm_request(
        conn, sid, 1, record, -1, "掃除の手間を知りたい"
    )  # 本人が自分で書ける
    assert trial.requests_of(conn, sid, 1)[record]["origin"] == "own_text"
    assert _generations(conn, sid)[0]["start"] == "attribute"


def test_the_attribute_start_offers_the_note_on_the_page(settings, conn):
    demo.setup(conn)
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": "demo-role"})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    client.post("/p/task/1/unwritten-topic", data={"topic": "手入れ"})
    page = client.post("/p/task/1/topic-want", data={"topic": "手入れ", "on": 1}).text
    assert (
        "この商品を使った人への質問" in page
        and "使用経験者" not in page
        and 'id="opt-topic-unwritten"' in page
        and 'id="note-topic-unwritten"' in page
    )
    assert "どの場合について知りたいか" not in page and 'name="case_' not in page
    page = client.post(
        "/p/task/1/topic-want",
        data={"topic": "手入れ", "on": 1, "note": "毎日使う場合に，掃除の手間"},
    ).text
    assert "毎日使う場合に，掃除の手間</textarea>" in page
    assert "この商品の手入れについて：毎日使う場合に，掃除の手間" in page


# --- C3 相ごとの質問紙 -------------------------------------------------------------


def test_the_questionnaire_uses_the_new_wording_and_anchors_after_each_task(
    settings, conn
):
    assert list(study2_design.RATING_QUESTIONS.values()) == [
        "知りたいことを質問として表しやすかった",
        "質問を作るのは負担だった",
        "実際のECサイトでも，この方法で質問を作りたい",
    ]
    assert (
        study2_design.RATING_SCALE[1] == "まったくそう思わない"
        and study2_design.RATING_SCALE[5] == "とてもそう思う"
    )
    exp = _within_plan(conn)
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=["role", "free_text"]
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    first = client.post("/p/task/1/confirm").text  # 各課題の直後に尋ねる
    for key, text in study2_design.RATING_QUESTIONS.items():
        assert text in first and f'name="reason:{key}"' in first
    assert (
        "まったくそう思わない" in first
        and "とてもそう思う" in first
        and "強くそう思う" not in first
    )
    assert "制限時間になったので" not in first
    sid = client.cookies.get("tsid")
    client.post(
        "/p/rating",
        data={
            "expressive": 4,
            "burden": 2,
            "use": 5,
            "reason:burden": "候補を読むのに時間がかかった",
        },
    )
    client.post("/p/task/2/brief")
    second = client.post("/p/task/2/confirm").text
    assert (
        trial.current_step(conn, sid) == "rating2"
        and study2_design.RATING_QUESTIONS["use"] in second
    )
    client.post(
        "/p/rating/2",
        data={
            "expressive": 3,
            "burden": 3,
            "use": 3,
            "reason:expressive": "書くだけなので",
        },
    )
    assert trial.rating_values(conn, sid, 1) == {"expressive": 4, "burden": 2, "use": 5}
    reasons = {
        r["question"]: r["reason"]
        for r in conn.execute("SELECT * FROM trial_rating WHERE session_id = ?", (sid,))
    }
    assert (
        reasons["burden"] == "候補を読むのに時間がかかった"
        and reasons["expressive@2"] == "書くだけなので"
    )
    assert reasons["use"] == ""
    assert (
        trial.rating_wording(conn, sid, 1)
        == trial.rating_wording(conn, sid, 2)
        == study2_design.RATING_WORDING
    )
    rows = {
        r["phase"]: r for r in scoring.phase_rows(conn, exp) if r["session_id"] == sid
    }
    assert (
        rows[1]["rating_wording"] == rows[2]["rating_wording"] == "d85"
        and rows[2]["rating_expressive"] == 3
    )


def test_answers_saved_with_the_old_wording_stay_readable(conn):
    exp = _within_plan(conn)
    sid = _start(conn, exp)
    trial.confirm_task(conn, sid, 1)
    # 以前の版は rating_saved を残さなかった
    for key in study2_design.RATING_QUESTIONS:
        db.insert(
            conn,
            "trial_rating",
            {
                "id": f"trt_{key}",
                "session_id": sid,
                "question": key,
                "value": 2,
                "reason": "",
                "created_at": db.now(),
            },
        )
    assert trial.rating_values(conn, sid, 1) == {
        q: 2 for q in study2_design.RATING_QUESTIONS
    }
    assert trial.rating_wording(conn, sid, 1) == "legacy"
    assert trial.current_step(conn, sid) == "task2"
