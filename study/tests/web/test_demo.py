"""デモ一式.

決まった招待コードで，三つの方式の参加者の画面をいつでも開けることを確かめる．
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from review_study.demo import setup as demo
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app


def _finish_web(client, conn, session_id: str) -> str:
    """書き出しを終え，振り返りと属性に答える．最後の画面の HTML を返す."""
    client.post("/p/recall/done")
    form = {}
    for t in trial.reflection_targets(conn, session_id):
        form[f"reason:{t['id']}"] = "気になったから"
        if t["ask_use"]:
            form[f"origin:{t['id']}"] = "覚えていない"
            form[f"importance:{t['id']}"] = "大事"
    client.post("/p/reflection", data=form)
    questions = trial.profile_questions(conn, session_id)
    return client.post(
        "/p/profile", data={k: (o[0] if o else "30") for k, (_, o) in questions.items()}
    ).text


def test_setup_is_idempotent(conn):
    first = demo.setup(conn)
    second = demo.setup(conn)
    assert first == second
    assert (
        conn.execute("SELECT COUNT(*) AS n FROM product_slot").fetchone()["n"] == 4
    )  # 旧設計と二群の計画


def test_demo_products_are_marked_as_translated_and_items_as_hand_written(conn):
    demo.setup(conn)
    rows = list(conn.execute("SELECT * FROM material"))
    assert len(rows) == 2
    for row in rows:
        assert row["edited"] == 1
        assert "Amazon Reviews 2023" in row["source"] and "翻訳" in row["source"]
    for row in conn.execute("SELECT * FROM item_set"):
        assert "デモ用" in row["label"]


def test_the_scenario_states_its_needs_without_copying_the_question_items(conn):
    data = demo.demo_data()
    items = {
        i["text"]
        for topics in data["topics"].values()
        for t in topics
        for i in t["items"]
    }
    for scenario in data["scenarios"].values():
        assert not any(n["text"] in items for n in scenario["needs"])
        kinds = {n["kind"] for n in scenario["needs"]}
        assert kinds == {"answered", "insufficient", "unwritten"}
        unwritten = [n for n in scenario["needs"] if n["kind"] == "unwritten"]
        assert any(not n["in_items"] for n in unwritten) and any(
            n["in_items"] for n in unwritten
        )
        assert all(
            n["answered"] == (n["kind"] == "answered") for n in scenario["needs"]
        )  # 対照
        for n in scenario["needs"]:
            if n["kind"] == "insufficient":
                assert n["lack_type"] and n["related_text"]
        # 指定要求は状況の文に書き込み，質問の形にはしない
        assert all(
            n["cue"] in scenario["text"] and not n["cue"].endswith("か")
            for n in scenario["needs"]
        )


def test_each_demo_code_opens_its_own_method_and_can_be_used_again(settings, conn):
    result = demo.setup(conn)
    app = create_app(settings)
    for method, code in result["codes"].items():
        client = TestClient(app)
        client.post("/p", data={"code": code})
        client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
        page = client.post("/p/task/1/brief").text
        first = client.cookies.get("tsid")
        view = study2_pages.page(conn, study2_invitations.get_session(conn, first), 1)
        assert all(
            sent in page
            for sent in study2_design.method_instruction(
                method, view["ui"], bool(view["digest"])
            ).split("．")
            if sent
        )
        client.post("/p/task/1/confirm")
        client.post("/p/rating", data={"expressive": 3, "burden": 3, "use": 3})
        client.post("/p/task/2/confirm")
        _finish_web(client, conn, first)
        again = TestClient(app)
        again.post("/p", data={"code": code})
        assert again.cookies.get("tsid") != first
