"""研究1の画面：使用経験者（/o）と，当てはまりの判断（/j）.

JavaScript を使わないフォーム送信だけで最後まで進めることと，画面に出すものを確かめる．
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from review_study.demo import setup as demo
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.web.app import create_app

PROFILE = {"posted_review": "no", "usage_period": "1y_3y", "usage_frequency": "daily"}


@pytest.fixture
def setup(settings, conn):
    result = demo.setup(conn)
    return {
        "app": create_app(settings),
        "owner_exp": result["owner_experiment_id"],
        "code": result["owner_code"],
    }


def _helpful(conn, experiment_id: str) -> dict[str, int]:
    """試験用に全レビューの票数を明示する．欠測を0票とみなさない．"""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    return {r["external_id"]: 0 for r in page["reviews"]}


def _spans(conn, experiment_id: str) -> list[str]:
    plan = owner.owner_plan(conn, experiment_id)
    return list(owner._page_from_snapshot(conn, plan["snapshot_id"])["role_text"])


def _sentences(conn, experiment_id: str) -> list[str]:
    plan = owner.owner_plan(conn, experiment_id)
    return list(owner._page_from_snapshot(conn, plan["snapshot_id"])["sentence_text"])


def _open_topic(client, conn, experiment_id: str, mention_id: str) -> str:
    """その言及のレビューで，その言及のトピックを選ぶ（立場別の反応はトピックを選ぶと答えられる）."""
    page = owner._page_from_snapshot(
        conn, owner.owner_plan(conn, experiment_id)["snapshot_id"]
    )
    m = page["mentions"][mention_id]
    return client.post(
        "/o/task/review-topic", data={"review": m["document_id"], "topic": m["topic"]}
    ).text


def _conditions(scene: str = "寝室（大人）") -> dict[str, str]:
    return {"period": "1年以上", "scene": scene, "usage": "音を大きめにしている"}


def test_an_owner_goes_from_conditions_to_the_end_with_the_demo_code(setup, conn):
    client = TestClient(setup["app"])
    first = client.post("/o", data={"code": setup["code"]})
    assert "あなたの使い方" in first.text and 'name="scene"' in first.text
    client.post("/o/conditions", data={**_conditions(), **PROFILE})
    task = client.post("/o/task/brief")
    span = _spans(conn, setup["owner_exp"])[0]
    assert "q1-" not in task.text  # トピックを選ぶまで答える欄はない
    task = _open_topic(client, conn, setup["owner_exp"], span)
    mention = owner._page_from_snapshot(
        conn, owner.owner_plan(conn, setup["owner_exp"])["snapshot_id"]
    )["mentions"][span]
    assert (
        study1_design.CHOICE_STEM in task
        and mention["content"] in task
        and mention["opposite"] in task
    )
    assert (
        "問1" not in task
        and "問2" not in task
        and "一致しますか" not in task
        and 'name="depends"' not in task
    )
    assert (
        "思い浮かべた使い方" not in task and "あなたの使い方：" not in task
    )  # 記述ごとに使用条件を変える欄は出さない（使用条件を尋ねる以前の案の計画でも）
    missing = client.post(
        "/o/task/reaction", data={"span_id": span}, follow_redirects=False
    )
    assert "error=" in missing.headers["location"]
    saved = client.post(
        "/o/task/reaction",
        data={"span_id": span, "choice": "opposite", **_conditions("旅行先")},
    )
    assert (
        mention["opposite"] in saved.text.split('id="input"')[1]
        and "使い方：旅行先" not in saved.text
    )  # 画面から送らなくなった記述ごとの使用条件も，送られれば記録する（以前の記録との互換）
    session_id = client.cookies.get("osid")
    reaction = owner.current_reactions(conn, session_id)[span]
    assert (
        reaction["condition"]["scene"] == "旅行先"
        and reaction["consistency"] == "inconsistent"
    )
    assert reaction["choice_order"] == ",".join(owner.choice_order(session_id, span))
    reflection = client.post("/o/task/confirm")
    assert (
        "答えたことについて" in reflection.text and 'name="burden"' in reflection.text
    )
    done = client.post(
        "/o/reflection",
        data={
            "burden": "2",
            "expressible": "4",
            "use": "4",
            "comment": "音の高さの違いは選べなかった",
        },
    )
    assert "入力は以上です" in done.text
    # デモのコードは使い回せる
    again = TestClient(setup["app"]).post("/o", data={"code": setup["code"]})
    assert "あなたの使い方" in again.text


def test_the_owner_page_does_not_show_other_owners_reactions(setup, conn):
    first = TestClient(setup["app"])
    first.post("/o", data={"code": setup["code"]})
    first.post("/o/conditions", data={**_conditions(), **PROFILE})
    first.post("/o/task/brief")
    span = _spans(conn, setup["owner_exp"])[0]
    first.post("/o/task/reaction", data={"span_id": span, "choice": "content"})
    other = TestClient(setup["app"])
    code = owner.create_owner_invite(conn, setup["owner_exp"])
    other.post("/o", data={"code": code})
    other.post("/o/conditions", data={**_conditions(), **PROFILE})
    page = other.post("/o/task/brief").text
    assert "reaction-tag" not in page and "まだ答えていません" in page


def test_a_buyer_judges_every_sentence_with_the_assigned_display(setup, conn):
    spans = _spans(conn, setup["owner_exp"])[:2]
    for i in range(10):
        code = owner.create_owner_invite(conn, setup["owner_exp"])
        sid = owner.start_owner_session(conn, code)["id"]
        owner.save_conditions(conn, sid, _conditions(), profile=PROFILE)
        owner.save_reaction(
            conn, sid, spans[0], "consistent", ["scene"] if i % 2 else []
        )
        owner.confirm_owner_task(conn, sid)
        owner.save_owner_reflection(
            conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
        )
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="画面の試験",
        owner_experiment_id=setup["owner_exp"],
        situations=[
            {
                "key": "s1",
                "text": "寝室で夜に使うつもりの人です．",
                "condition": "寝室（大人）",
            }
        ],
        helpful=_helpful(conn, setup["owner_exp"]),
    )
    code = legacy_owner_judging.create_judge_invite(
        conn, exp, display="D3", situation="s1"
    )
    client = TestClient(setup["app"])
    intro = client.post("/j", data={"code": code})
    assert "説明" in intro.text and "実際に使っている人たち" in intro.text
    task = client.post("/j/intro")
    assert (
        "寝室で夜に使うつもりの人です" in task.text
        and "主な使用場面と環境" in task.text
    )
    incomplete = client.post("/j/task", data={}, follow_redirects=False)
    assert "error=" in incomplete.headers["location"]
    target = spans[0]
    done = client.post(
        "/j/task", data={f"answer:{target}": "holds", f"confidence:{target}": "4"}
    )
    assert "入力は以上です" in done.text
    research = TestClient(setup["app"])
    assert (
        "基準との一致率" not in research.get(f"/research/judge/{exp}").text
    )  # 締め切るまで比較を見せない
    research.post(f"/research/judge/{exp}/close", data={"confirm": "1"})
    summary = research.get(f"/research/judge/{exp}")
    assert "基準一致率" in summary.text and "基準との一致率" in summary.text
    csv_text = (
        TestClient(setup["app"]).get(f"/research/judge/{exp}/judgements.csv").text
    )
    assert "agree" in csv_text and target in csv_text


def test_the_d1_display_shows_only_the_helpful_count(setup, conn):
    span = _spans(conn, setup["owner_exp"])[0]
    code = owner.create_owner_invite(conn, setup["owner_exp"])
    sid = owner.start_owner_session(conn, code)["id"]
    owner.save_conditions(conn, sid, _conditions(), profile=PROFILE)
    owner.save_reaction(conn, sid, span, "consistent", [])
    owner.confirm_owner_task(conn, sid)
    owner.save_owner_reflection(
        conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
    )
    grp = owner.get_owner_session(conn, sid)["grp"]
    if grp != "display":  # 表示群の反応がなければ第二段階を作れない
        code = owner.create_owner_invite(conn, setup["owner_exp"])
        sid = owner.start_owner_session(conn, code)["id"]
        owner.save_conditions(conn, sid, _conditions(), profile=PROFILE)
        owner.save_reaction(conn, sid, span, "consistent", [])
        owner.confirm_owner_task(conn, sid)
        owner.save_owner_reflection(
            conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
        )
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="D1の試験",
        owner_experiment_id=setup["owner_exp"],
        situations=[
            {"key": "s1", "text": "寝室で使う人です．", "condition": "寝室（大人）"}
        ],
        helpful=_helpful(conn, setup["owner_exp"]),
    )
    client = TestClient(setup["app"])
    client.post(
        "/j",
        data={
            "code": legacy_owner_judging.create_judge_invite(
                conn, exp, display="D1", situation="s1"
            )
        },
    )
    page = client.post("/j/intro").text
    assert (
        "「役に立った」と答えた人" in page
        and "この商品を使っている人の答え" not in page
    )


def test_the_research_page_shows_groups_and_h1(setup, conn):
    page = TestClient(setup["app"]).get(f"/research/owner/{setup['owner_exp']}").text
    assert "条件の値ごと・群ごとの人数" in page and "仮説1" in page
    index = TestClient(setup["app"]).get("/research").text
    assert "研究1" in index and f"/research/owner/{setup['owner_exp']}" in index


def test_invalid_reaction_post_preserves_previous_conditions(setup, conn):
    client = TestClient(setup["app"])
    client.post("/o", data={"code": setup["code"]})
    client.post("/o/conditions", data={**_conditions(), **PROFILE})
    client.post("/o/task/brief")
    span = _spans(conn, setup["owner_exp"])[0]
    client.post("/o/task/reaction", data={"span_id": span, "choice": "content"})
    bad = client.post(
        "/o/task/reaction",
        data={"span_id": span, "choice": "invalid", **_conditions("旅行先")},
    )
    assert "選んだ答えが不正" in bad.text
    reaction = owner.current_reactions(conn, client.cookies.get("osid"))[span]
    assert reaction["condition"]["scene"] == "寝室（大人）"
    csv_text = client.get(f"/research/owner/{setup['owner_exp']}/sessions.csv").text
    assert "task_sec" in csv_text and client.cookies.get("osid") in csv_text


def test_usage_question_answers_survive_validation_and_are_visible_to_researchers(
    setup, conn
):
    plan = owner.owner_plan(conn, setup["owner_exp"])
    exp = owner.create_owner_plan(
        conn,
        name="使用確認画面",
        material_id=plan["material_id"],
        conditions=plan["conditions"],
        usage_questions=[
            {"key": "power", "text": "電源を入れる操作を説明してください"},
            {"key": "setting", "text": "設定を変える操作を説明してください"},
        ],
    )
    client = TestClient(setup["app"])
    first = client.post("/o", data={"code": owner.create_owner_invite(conn, exp)})
    assert "電源を入れる操作" in first.text
    incomplete = client.post(
        "/o/conditions",
        data={**_conditions(), **PROFILE, "usage:power": "正面のボタン"},
    )
    assert "正面のボタン" in incomplete.text and "確認の質問" in incomplete.text
    assert owner.get_owner_session(conn, client.cookies.get("osid"))["grp"] is None
    complete = client.post(
        "/o/conditions",
        data={
            **_conditions(),
            **PROFILE,
            "usage:power": "正面のボタン",
            "usage:setting": "上部のダイヤル",
        },
    )
    assert "あなたの経験に近いもの" in complete.text
    research = client.get(f"/research/owner/{exp}").text
    assert "正面のボタン" in research and "課題時間，参加者の記録，使用確認" in research
    assert (
        "1年以上3年未満" in research and "ほぼ毎日" in research
    )  # 参加者の記録は選択肢の名前で示す


def test_the_owner_page_uses_the_same_topic_buttons_and_cards_as_the_buyer_page(
    setup, conn, monkeypatch
):
    # 以前の画面（トピックを選んで強調する，レビューにない経験を書く）を設定で出した場合
    monkeypatch.setattr(study1_design, "HIGHLIGHT_ALL_TARGETS", False)
    monkeypatch.setattr(study1_design, "SHOW_UNWRITTEN", True)
    client = TestClient(setup["app"])
    client.post("/o", data={"code": setup["code"]})
    client.post("/o/conditions", data={**_conditions(), **PROFILE})
    page = client.post("/o/task/brief").text
    span = _spans(conn, setup["owner_exp"])[0]
    assert (
        'id="rtopic-' in page and 'class="mention-mark' not in page
    )  # トピックを選ぶまで強調しない
    page = _open_topic(client, conn, setup["owner_exp"], span)
    assert f'data-open="m-{span}"' in page and 'class="mention-mark' in page
    assert (
        f'id="m-{span}"' in page
        and 'class="react-card"' in page
        and 'class="chip-toggle"' in page
    )
    assert (
        'details class="sentence"' not in page
    )  # 以前の文ごとの開閉メニューは使わない
    assert (
        '<ol class="how-steps"' in page and 'class="sample"' in page
    )  # 指示は手順と部品の見本で示す
    saved = client.post(
        "/o/task/reaction",
        data={"span_id": span, "choice": "content", **_conditions()},
        follow_redirects=False,
    )
    assert saved.headers["location"].endswith(
        f"#m-{span}"
    )  # 送信後は答えたカードの位置へ戻す


def test_the_owner_sees_the_product_information_after_the_instructions(setup, conn):
    client = TestClient(setup["app"])
    client.post("/o", data={"code": setup["code"]})
    page = client.post("/o/conditions", data={**_conditions(), **PROFILE}).text
    assert 'id="brief-go"' in page and "カスタマーレビュー" not in page
    page = client.post("/o/task/brief").text
    assert (
        'id="product"' in page
        and "仕様" in page
        and "商品の説明" in page
        and "カスタマーレビュー" in page
    )


def test_the_owner_can_use_generic_reactions_in_the_pilot(conn, settings, monkeypatch):
    # 以前の画面（トピックを選んで強調する，レビューにない経験を書く）を設定で出した場合
    monkeypatch.setattr(study1_design, "HIGHLIGHT_ALL_TARGETS", False)
    monkeypatch.setattr(study1_design, "SHOW_UNWRITTEN", True)
    from review_study.demo import setup as demo
    from review_study.web.app import create_app

    result = demo.setup(conn)
    app = create_app(settings)
    span = None
    for method, code in result["owner_codes"].items():
        client = TestClient(app)
        client.post("/o", data={"code": code})
        client.post("/o/conditions", data={**_conditions(), **PROFILE})
        page = client.post("/o/task/brief").text
        session = owner.get_owner_session(conn, client.cookies.get("osid"))
        assert session["method"] == method
        span = span or _sentences(conn, result["owner_experiment_id"])[0]
        if method == "reactions":
            assert f'id="react-{span}-empathy"' in page and "問1" not in page
            page = client.post(
                "/o/task/generic",
                data={"span_id": span, "reaction": "empathy", "on": 1},
            ).text
            assert owner.current_notes(conn, session["id"])["reactions"][span] == {
                "empathy"
            }
            assert "共感できる" in page
            client.post(
                "/o/task/generic",
                data={"span_id": span, "reaction": "empathy", "on": 0},
            )
            assert owner.current_notes(conn, session["id"])["reactions"] == {}
            with pytest.raises(owner.TrialError, match="使えない"):
                owner.save_reaction(conn, session["id"], span, "consistent", [])
        else:
            assert 'id="rtopic-' in page and 'id="unwritten"' in page
        assert (session["grp"] is not None) == (
            method == "role"
        )  # 群は立場別の反応の参加者だけに割り付ける


def test_the_owner_can_report_experience_on_topics_not_in_the_reviews(
    setup, conn, monkeypatch
):
    # 以前の画面（トピックを選んで強調する，レビューにない経験を書く）を設定で出した場合
    monkeypatch.setattr(study1_design, "HIGHLIGHT_ALL_TARGETS", False)
    monkeypatch.setattr(study1_design, "SHOW_UNWRITTEN", True)
    client = TestClient(setup["app"])
    client.post("/o", data={"code": setup["code"]})
    client.post("/o/conditions", data={**_conditions(), **PROFILE})
    page = client.post("/o/task/brief").text
    page_data = owner._page_from_snapshot(
        conn, owner.owner_plan(conn, setup["owner_exp"])["snapshot_id"]
    )
    absent = page_data["absent_topics"][0]
    assert (
        f'>{absent}<span class="chip-sub">レビューに記述なし' in page
        and 'id="otopic-other"' in page
    )
    page = client.post("/o/task/unwritten-topic", data={"topic": absent}).text
    assert 'id="unwritten-text"' in page
    page = client.post(
        "/o/task/unwritten",
        data={"topic": absent, "text": "月に一度，外側を拭いている"},
    ).text
    session_id = client.cookies.get("osid")
    (note,) = owner.current_notes(conn, session_id)["unwritten"]
    assert note["topic"] == absent and "レビューに書かれていない経験" in page
    with pytest.raises(owner.TrialError, match="記述のないトピック"):
        owner.add_unwritten(
            conn, session_id, "雑音を消す効果", "書かれているトピックには書けない"
        )
    client.post("/o/task/unwritten/remove", data={"record_id": note["id"]})
    assert owner.current_notes(conn, session_id)["unwritten"] == []


def test_the_owner_page_highlights_every_target_element_by_default(setup, conn):
    client = TestClient(setup["app"])
    client.post("/o", data={"code": setup["code"]})
    client.post("/o/conditions", data={**_conditions(), **PROFILE})
    page = client.post("/o/task/brief").text
    spans = _spans(conn, setup["owner_exp"])
    assert 'id="rtopic-' not in page and 'id="unwritten"' not in page
    assert all(
        f'data-span="{s}"' in page for s in spans
    )  # 対象のレビュー要素をすべて強調する
