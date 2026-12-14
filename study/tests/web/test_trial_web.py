"""実験2の画面.

参加者が最後まで進めること，段階を飛ばせないこと，確定のあとに書けないこと，
事後の書き出しで商品ページを伏せること，採点と評定で出所を伏せること，
研究者の画面から方式を切り替えられることを確かめる．
"""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from review_study.core import db
from review_study.core import recruitment as core_recruitment
from review_study.core.config import DEFAULT_RESEARCH_TOKEN
from review_study.demo import setup as demo
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def plan(conn):
    return study2_planning.plan(conn, demo.setup(conn)["experiment_id"])


def _join(app, conn, plan, method: str, first_slot: int = 0) -> tuple[TestClient, str]:
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method=method, first_slot=first_slot
    )
    client = TestClient(app)
    response = client.post("/p", data={"code": code})
    assert response.status_code == 200
    session_id = client.cookies.get("tsid")
    return client, session_id


def _finish_web_after_recall(client, conn, session_id: str) -> str:
    form = {}
    for t in trial.reflection_targets(conn, session_id):
        form[f"reason:{t['id']}"] = "気になったから"
        if t["ask_use"]:
            form[f"origin:{t['id']}"] = "覚えていない"
            form[f"importance:{t['id']}"] = "大事"
    assert "あなたについて" in client.post("/p/reflection", data=form).text
    questions = trial.profile_questions(conn, session_id)
    return client.post(
        "/p/profile", data={k: (o[0] if o else "30") for k, (_, o) in questions.items()}
    ).text


def _record_something(client, conn, session_id: str, phase: int) -> None:
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, phase)
    if session["method"] in study2_design.ITEM_METHODS:
        item = view["topics"][0]["items"][0]["id"]
        client.post(f"/p/task/{phase}/item", data={"item_id": item, "selected": 1})
    elif session["method"] == "free_text":
        client.post(
            f"/p/task/{phase}/free-text", data={"text": "夜に使っても静かですか"}
        )
    else:
        sentence = view["reviews"][0]["sentences"][0]["id"]
        client.post(
            f"/p/task/{phase}/reaction",
            data={"span_id": sentence, "reaction": "want_detail"},
        )


@pytest.mark.parametrize("method", study2_design.DEFAULT_METHODS)
def test_each_method_can_go_through_the_whole_session(app, conn, plan, method):
    client, session_id = _join(app, conn, plan, method)
    assert "この実験で行うこと" in client.get("/p/intro").text
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = client.post("/p/task/1/brief").text
    assert "カスタマーレビュー" in page
    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    assert all(
        sent in page
        for sent in study2_design.method_instruction(
            method, view["ui"], bool(view["digest"])
        ).split("．")
        if sent
    )

    _record_something(client, conn, session_id, 1)
    assert len(trial.current_records(conn, session_id, 1)) == 1
    assert "いま使った質問の作り方" in client.post("/p/task/1/confirm").text
    gated = client.post("/p/rating", data={"expressive": 4, "burden": 2, "use": 4}).text
    assert (
        "指示を読みました" in gated and "カスタマーレビュー" not in gated
    )  # 後半も指示を読んでから商品ページを出す
    assert "カスタマーレビュー" in client.post("/p/task/2/brief").text
    _record_something(client, conn, session_id, 2)
    assert "知りたかったことを書き出して" in client.post("/p/task/2/confirm").text
    client.post("/p/recall", data={"text": "音の大きさ"})
    assert "記録したことを振り返って" in client.post("/p/recall/done").text
    client.get("/p/next")
    assert "入力は以上です" in _finish_web_after_recall(client, conn, session_id)
    assert trial.current_step(conn, session_id) == "done"


def test_the_first_half_states_the_needs_in_the_situation_but_hides_the_scoring_criteria(
    app, conn, plan
):
    client, session_id = _join(app, conn, plan, "role")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = client.post("/p/task/1/brief").text
    session = study2_invitations.get_session(conn, session_id)
    scenario = study2_pages.page(conn, session, 1)["scenario"]
    assert scenario["persona"] in page and all(
        f"<li>{c}</li>" in page for c in scenario["concerns"]
    )  # 知りたいことは箇条で示す
    for need in scenario["needs"]:
        assert need["cue"] in page
        assert need["text"] not in page
        assert need["key_points"] not in page
    client.post("/p/task/1/confirm")
    client.post("/p/rating", data={"expressive": 3, "burden": 3, "use": 3})
    second = client.get("/p/task/2").text
    assert scenario["text"] not in second
    assert study2_design.PHASE_INSTRUCTIONS[2] in second


def test_a_participant_cannot_skip_ahead_or_go_back(app, conn, plan):
    client, _ = _join(app, conn, plan, "free_text")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    assert (
        client.get("/p/task/2", follow_redirects=False).headers["location"]
        == "/p/task/1"
    )
    assert (
        client.get("/p/recall", follow_redirects=False).headers["location"]
        == "/p/task/1"
    )
    client.post("/p/task/1/confirm")
    assert (
        client.get("/p/task/1", follow_redirects=False).headers["location"]
        == "/p/rating"
    )


def test_writes_after_confirmation_are_refused_and_not_saved(app, conn, plan):
    client, session_id = _join(app, conn, plan, "free_text")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    client.post("/p/task/1/free-text", data={"text": "静かですか"})
    client.post("/p/task/1/confirm")
    response = client.post(
        "/p/task/1/free-text", data={"text": "あとから足す"}, follow_redirects=False
    )
    assert response.status_code == 303 and "error=" in response.headers["location"]
    assert [r["text"] for r in trial.current_records(conn, session_id, 1)] == [
        "静かですか"
    ]


def test_a_participant_without_an_invite_is_refused(app):
    client = TestClient(app)
    assert client.get("/p/task/1").status_code == 403
    response = client.post("/p", data={"code": "存在しない"}, follow_redirects=False)
    assert "error=" in response.headers["location"]


def test_the_recall_page_hides_the_product_page_and_the_records(app, conn, plan):
    client, session_id = _join(app, conn, plan, "free_text")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    client.post("/p/task/1/confirm")
    client.post("/p/rating", data={"expressive": 3, "burden": 3, "use": 3})
    client.post("/p/task/2/free-text", data={"text": "会議で声が聞こえますか"})
    page = client.post("/p/task/2/confirm").text
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, 2)
    assert view["material"]["name"] in page
    assert "カスタマーレビュー" not in page
    assert view["reviews"][0]["text"] not in page
    assert "会議で声が聞こえますか" not in page


def test_the_research_area_can_be_closed_with_a_token(settings, monkeypatch, plan):
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "secret")
    client = TestClient(create_app(settings), follow_redirects=False)
    exp = plan["experiment"]["id"]
    for url in ("/research", "/rate", "/code", f"/research/experiments/{exp}"):
        response = client.get(url)
        assert response.status_code == 303 and response.headers["location"].startswith(
            "/research/login?next="
        )
    assert (
        client.post(
            f"/research/experiments/{exp}/close", data={"role": "buyer", "confirm": "1"}
        ).status_code
        == 403
    )
    assert (
        core_recruitment.closed_at(db.open_db(settings.db_path), exp, "buyer") is None
    )
    assert client.get("/research?token=secret").status_code == 200
    assert client.get("/rate").status_code == 200  # 合言葉は cookie に残る
    assert TestClient(create_app(settings)).get("/p").status_code == 200

    other = TestClient(create_app(settings), follow_redirects=False)
    page = other.post(
        "/research/login",
        data={"token": "wrong", "next": f"/research/experiments/{exp}"},
    )
    assert page.status_code == 200 and "合言葉が違います" in page.text
    response = other.post(
        "/research/login",
        data={"token": "secret", "next": f"/research/experiments/{exp}"},
    )
    assert (
        response.status_code == 303
        and response.headers["location"] == f"/research/experiments/{exp}"
    )
    assert other.get(f"/research/experiments/{exp}").status_code == 200
    assert (
        other.post(
            "/research/login", data={"token": "secret", "next": "//evil.example"}
        ).headers["location"]
        == "/research"
    )


def test_the_research_area_has_a_default_token_unless_it_is_set_empty(
    settings, monkeypatch
):
    monkeypatch.delenv("STUDY_RESEARCH_TOKEN")
    client = TestClient(create_app(settings), follow_redirects=False)
    assert client.get("/research").status_code == 303
    client.post(
        "/research/login", data={"token": DEFAULT_RESEARCH_TOKEN, "next": "/research"}
    )
    page = client.get("/research").text
    assert "既定の合言葉で動作しています" in page
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "")
    page = TestClient(create_app(settings)).get("/research").text
    assert "誰でもこの画面を開けます" in page


def test_the_rating_screen_hides_the_origin_shows_the_material_and_preselects_nothing(
    app, conn, plan
):
    item_set = plan["slots"][0]["item_set_id"]
    page = TestClient(app).get(f"/rate?judge=評価者A&sets={item_set}&n=0").text
    label = conn.execute(
        "SELECT label FROM item_set WHERE id = ?", (item_set,)
    ).fetchone()[0]
    assert label not in page
    assert "product_info" not in page
    assert "レビュー（" in page
    assert "checked" not in page


def test_receivers_and_coders_see_only_what_they_need_and_nothing_is_preselected(
    app, conn, plan
):
    client, _ = _join(app, conn, plan, "role")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    _record_something(client, conn, client.cookies.get("tsid"), 1)
    client.post("/p/task/1/confirm")
    session = study2_invitations.get_session(conn, client.cookies.get("tsid"))
    record = trial.current_records(conn, session["id"], 1)[0]
    display = trial.describe_records([record], study2_pages.page(conn, session, 1))[0][
        "display"
    ]
    receiver = (
        TestClient(app)
        .get(f"/interpret?receiver=受け手R&experiment={plan['experiment']['id']}")
        .text
    )
    assert display in receiver
    assert (
        study2_pages.page(conn, session, 1)["scenario"]["text"] not in receiver
    )  # 受け手には状況を見せない
    legacy_trial_analysis.save_interpretation(
        conn, "受け手R", record["id"], "枕元での音の大きさを知りたい"
    )
    page = (
        TestClient(app)
        .get(f"/code?coder=採点者A&experiment={plan['experiment']['id']}")
        .text
    )
    assert "状況の文" in page and "枕元での音の大きさを知りたい" in page
    assert display not in page  # 採点者には元の記録を見せない
    for label in study2_design.METHOD_LABELS_JA.values():
        assert label not in page
    assert "checked" not in page


def test_switching_off_the_prior_work_method_from_the_screen_changes_the_invites(
    app, conn, plan
):
    experiment_id = plan["experiment"]["id"]
    client = TestClient(app)
    before = client.post(
        f"/research/experiments/{experiment_id}/invites",
        data={"stratum": "層A", "blocks": 1},
    ).text
    assert (
        before.count("<code>") == 8
    )  # デモの計画は本実験の三つと，予備調査の文へのコメント
    client.post(
        f"/research/experiments/{experiment_id}/arms/reactions", data={"enabled": 0}
    )
    after = client.post(
        f"/research/experiments/{experiment_id}/invites",
        data={"stratum": "層B", "blocks": 1},
    ).text
    assert after.count("<code>") == 6
    assert (
        study2_design.METHOD_LABELS_JA["reactions"]
        not in after.split('<table class="r-codes">')[1]
    )
    refused = client.post(
        f"/research/experiments/{experiment_id}/arms/items",
        data={"enabled": 0},
        follow_redirects=False,
    )
    assert "error=" in refused.headers["location"]


def test_the_participants_csv_has_one_row_per_participant(app, conn, plan):
    for method in ("role", "free_text"):
        client, _ = _join(app, conn, plan, method)
        client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
        client.post("/p/task/1/brief")
        client.post("/p/task/1/confirm")
    body = (
        TestClient(app)
        .get(f"/research/experiments/{plan['experiment']['id']}/participants.csv")
        .text
    )
    rows = list(csv.DictReader(io.StringIO(body.lstrip("﻿"))))
    assert sorted(r["method"] for r in rows) == ["free_text", "role"]
    assert "rating_burden" in rows[0]


def test_the_interview_sheet_puts_the_records_next_to_the_recall(app, conn, plan):
    client, session_id = _join(app, conn, plan, "free_text")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    client.post("/p/task/1/confirm")
    client.post("/p/rating", data={"expressive": 3, "burden": 3, "use": 3})
    client.post("/p/task/2/free-text", data={"text": "会議で声が聞こえますか"})
    client.post("/p/task/2/confirm")
    client.post("/p/recall", data={"text": "複数の機器で使えるか"})
    research = TestClient(app)
    sheet = research.get(f"/research/sessions/{session_id}").text
    assert "会議で声が聞こえますか" in sheet and "複数の機器で使えるか" in sheet
    research.post(
        f"/research/sessions/{session_id}/notes", data={"text": "候補がなかったと発言"}
    )
    assert (
        "候補がなかったと発言" in research.get(f"/research/sessions/{session_id}").text
    )


def test_the_task_page_looks_like_a_product_page_and_works_without_javascript(
    app, conn, plan
):
    client, session_id = _join(app, conn, plan, "role")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = client.post("/p/task/1/brief").text
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, 1)
    assert "研究用ストア" in page and "/static/app.js" in page
    assert "カスタマーレビュー" in page and "5点中" in page
    assert f"{view['rating_count']}件のレビュー" in page
    for _, value in view["spec_rows"]:
        assert value in page
    # 操作はふつうのフォームであり，data-ajax はそれを読み込みなしで送るための印にすぎない
    assert 'method="post" action="/p/task/1/unwritten-topic" data-ajax' in page
    assert (
        'id="bar"' in page
        and 'id="finish" class="primary">終了<' in page
        and 'id="time-left"' in page
    )


def test_the_count_in_the_bar_leaves_out_no_match(app, conn, plan):
    client, session_id = _join(app, conn, plan, "role")
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    session = study2_invitations.get_session(conn, session_id)
    item = study2_pages.page(conn, session, 1)["topics"][0]["items"][0]["id"]
    client.post("/p/task/1/item", data={"item_id": item, "selected": 1})
    page = client.post("/p/task/1/no-match", data={"on": 1}).text
    bar = page.split('id="bar"')[1]
    assert '<span class="bar-num">1</span>' in bar


def test_the_intro_requires_correct_answers_to_the_check_and_records_mistakes(
    app, conn, plan
):
    client = TestClient(app)
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method="role", first_slot=0
    )
    client.post("/p", data={"code": code})
    session_id = client.cookies.get("tsid")
    page = client.get("/p/intro").text
    assert "説明の確認" in page and all(
        c["text"] in page for c in study2_design.INTRO_CHECKS
    )
    wrong = dict(study2_design.INTRO_CHECK_ANSWERS, first="あなた自身として")
    page = client.post("/p/intro", data=wrong).text
    assert "読み直してから" in page and "実験の流れの1" in page
    assert (
        trial.current_step(conn, session_id) == "intro"
    )  # 誤答のままでは課題に進めない
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = client.post("/p/task/1/brief").text
    assert (
        trial.current_step(conn, session_id) == "task1" and "この画面ですること" in page
    )
    checks = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'intro_check' ORDER BY rowid",
        (session_id,),
    ).fetchall()
    assert len(checks) == 2 and '"first"' in checks[0]["payload"]


def test_the_product_page_appears_only_after_the_instructions_are_acknowledged(
    app, conn, plan
):
    client, session_id = _join(app, conn, plan, "role")
    page = client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS).text
    assert "この画面ですること" in page and 'id="brief-go"' in page
    assert "カスタマーレビュー" not in page and 'id="product"' not in page
    assert trial.current_step(conn, session_id) == "task1"
    names = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM trial_event WHERE session_id = ? AND phase = 1 ORDER BY rowid",
            (session_id,),
        )
    ]
    assert (
        "brief_shown" in names and "task_shown" not in names
    )  # 課題時間は商品ページを出した時から数える
    page = client.post("/p/task/1/brief").text
    assert (
        'id="product"' in page
        and "カスタマーレビュー" in page
        and 'id="brief-go"' not in page
    )
    names = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM trial_event WHERE session_id = ? AND phase = 1 ORDER BY rowid",
            (session_id,),
        )
    ]
    assert names.index("brief_done") < names.index("task_shown")


def test_the_whole_site_can_be_closed_with_a_password(settings, monkeypatch):
    monkeypatch.setenv("STUDY_SITE_PASSWORD", "lab-only")
    client = TestClient(create_app(settings))
    assert (
        client.get("/healthz").status_code == 200
    )  # 監視のための確認は合言葉なしで開ける
    denied = client.get("/p")
    assert denied.status_code == 401 and "Basic" in denied.headers["www-authenticate"]
    assert client.get("/p", auth=("", "wrong")).status_code == 401
    assert client.get("/p", auth=("", "lab-only")).status_code == 200
    assert client.get("/static/style.css", auth=("", "lab-only")).status_code == 200
