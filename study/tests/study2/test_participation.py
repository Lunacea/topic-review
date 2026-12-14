"""使用経験者の1回の参加（B1）と，質問への回答画面（D4）.

一つの招待コードで，参加者の記録を一度だけ回答し，研究1の記述への回答（両商品）と研究2の質問への回答を
続けて行うこと，研究1と研究2の順を半数ずつ割り付けて記録すること，研究2の割り付けの規則（一つの質問は
一人，方式の間で偏らない，同じ知りたい情報の両方式の質問を同じ人に回さない，上限は計画の設定で既定8），
質問の起点による示し方，回答した・回答できない・回答しないの記録と時間を確かめる．
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from support.common import map_questions
from support.participation import _owner_plans

from review_study import cli
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.participants import participation
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app

PROFILE = {"posted_review": "no", "usage_period": "6m_1y", "usage_frequency": "weekly"}


def _within_plan(conn, name: str = "まとめた参加", **ui) -> str:
    base = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])
    slots = [
        study2_scenarios.SlotSpec(
            s["material_id"], s["item_set_id"], s["scenario_id"], s["digest_id"]
        )
        for s in base["slots"]
    ]
    return study2_planning.create_plan(
        conn,
        name=name,
        slots=slots,
        methods=study2_design.PRIMARY_CONTRAST,
        ui={**demo.DEMO_UI, "design": "within", **ui},
    )


def _start(conn, exp: str, conditions, first_slot: int) -> str:
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=first_slot, conditions=conditions
    )
    sid = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, sid)
    return sid


def _mention(conn, sid: str, phase: int, phrase: str) -> str:
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), phase)
    return next(
        mid for mid, m in view["mentions"].items() if phrase in m["target_text"]
    )


def _next_phase(conn, sid: str) -> None:
    trial.confirm_task(conn, sid, 1)
    trial.save_ratings(conn, sid, {q: 3 for q in study2_design.RATING_QUESTIONS})


def _finish(conn, sid: str) -> None:
    trial.confirm_task(conn, sid, 2)
    trial.save_ratings(
        conn, sid, {q: 4 for q in study2_design.RATING_QUESTIONS}, phase=2
    )
    questions = trial.profile_questions(conn, sid)
    trial.save_profile(
        conn, sid, {k: (o[0] if o else "30") for k, (_, o) in questions.items()}
    )


def _questions_ready(conn, exp: str) -> dict[str, dict]:
    """両商品・両方式の質問を作り，知りたい情報に対応づける．商品2の「ポンプ」の知りたい情報には両方式の質問がある."""
    a = _start(conn, exp, ["role", "free_text"], first_slot=0)
    rec = trial.set_buyer_detail(
        conn, a, 1, _mention(conn, a, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, a, 1, rec, 0)
    _next_phase(conn, a)
    trial.add_free_text(conn, a, 2, "1回の充電で何分使えますか")
    _finish(conn, a)
    b = _start(conn, exp, ["free_text", "role"], first_slot=1)
    trial.add_free_text(conn, b, 1, "起動したときの音はどのくらいの大きさですか")
    _next_phase(conn, b)
    _finish(conn, b)
    c = _start(conn, exp, ["role", "free_text"], first_slot=1)
    rec = trial.set_buyer_detail(
        conn, c, 1, _mention(conn, c, 1, "ポンプの音"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, c, 1, rec, 0)
    _next_phase(conn, c)
    _finish(conn, c)

    def rule(
        row,
    ):  # 質問が尋ねている商品属性で対応づける（商品1の n2 はモーターの音，商品2の n2 は音の大きさ，n3 は電池）
        q = row["question"]
        if "充電" in q:
            return "n3"
        if "モーター" in q or "起動" in q or "この記述" in q:
            return "n2"
        return "none"

    map_questions(conn, exp, rule)
    linked = scoring.linked_requests(conn, exp)
    assert len(linked) == 4 and Counter(
        link["slot_ord"] for link in linked.values()
    ) == {0: 1, 1: 3}
    return linked


def _profile_form(conn, pid: str) -> dict[str, str]:
    values = {"gender": "female", "age": "24"}
    for s in participation.owner_sessions(conn, pid):
        values |= {
            f"posted_review:{s['id']}": PROFILE["posted_review"],
            f"usage_period:{s['id']}": PROFILE["usage_period"],
            f"usage_frequency:{s['id']}": PROFILE["usage_frequency"],
        }
    return values


def _finish_owner(conn, sid: str) -> None:
    owner.complete_brief(conn, sid)
    page = owner.owner_page(conn, owner.get_owner_session(conn, sid))
    owner.save_choice(conn, sid, next(iter(page["mentions"])), "content")
    owner.confirm_owner_task(conn, sid)
    owner.save_owner_reflection(
        conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
    )


# --- 招待と順 ----------------------------------------------------------------


def test_invites_alternate_the_order_in_pairs_and_the_participation_records_it(conn):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    created = participation.create_invites(
        conn, exp, plans, 6, route="大学の掲示", relation="no"
    )
    orders = [c["study_order"] for c in created]
    assert Counter(orders) == {"owner_first": 3, "answer_first": 3}
    assert all(
        set(orders[i : i + 2]) == set(participation.ORDERS) for i in range(0, 6, 2)
    )  # 2件ごとに一つずつ
    started = participation.start(conn, created[0]["code"])
    assert started["study_order"] == orders[0]
    assert (
        participation.start(conn, created[0]["code"])["id"] == started["id"]
    )  # 同じコードなら同じ参加に戻る
    owners = participation.owner_sessions(conn, started["id"])
    answers = participation.answer_sessions(conn, started["id"])
    assert [
        owner.owner_plan(conn, s["experiment_id"])["experiment_id"] for s in owners
    ] == plans  # 商品の順
    assert [s["slot_ord"] for s in answers] == [0, 1] and {
        s["experiment_id"] for s in answers
    } == {exp}
    rows = {r["session_id"]: r for r in owner.owner_session_rows(conn, plans[0])}
    assert (
        rows[owners[0]["id"]]["study_order"] == orders[0]
        and rows[owners[0]["id"]]["route"] == "大学の掲示"
    )
    # 一方の商品だけの使用経験者（D88(3)）も招待できる．順は計画の中で数えて続ける
    single = participation.create_invite(conn, exp, [plans[1]])
    assert len(db.jload(participation.invite_of(conn, single)["parts"])) == 1
    with pytest.raises(core_errors.TrialError, match="同じ商品"):
        participation.create_invite(
            conn, exp, [plans[0], _owner_plans_again(conn, exp)]
        )
    legacy = owner.create_owner_plan(
        conn,
        name="旧案",
        material_id=study2_planning.plan(conn, exp)["slots"][0]["material_id"],
        conditions={"period": ["a"], "scene": ["b"], "usage": ["c"]},
    )
    with pytest.raises(core_errors.TrialError, match="以前の案"):
        participation.create_invite(conn, exp, [legacy])
    between = demo.setup(conn)["experiment_id"]
    with pytest.raises(core_errors.TrialError, match="参加者内比較"):
        participation.create_invite(conn, between, plans)


def _owner_plans_again(conn, exp: str) -> str:
    material_id = study2_planning.plan(conn, exp)["slots"][0]["material_id"]
    return owner.create_owner_plan(
        conn, name=f"同じ商品の二つ目・{exp}", material_id=material_id, conditions={}
    )


def test_the_profile_is_asked_once_and_shared_by_both_products(settings, conn):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    code = participation.create_invite(conn, exp, plans, study_order="owner_first")
    client = TestClient(create_app(settings))
    page = client.post("/u", data={"code": code}, follow_redirects=True)
    assert str(page.url).endswith("/u/profile")
    assert (
        page.text.count(study1_design.PERSON_QUESTIONS["gender"][0]) == 1
    )  # 性別と年齢は一度だけ
    assert (
        page.text.count(study1_design.PROFILE_QUESTIONS["posted_review"][0]) == 2
    )  # 投稿経験は商品ごと（潜在的レビュアーを商品ごとに定める）
    assert (
        page.text.count(study1_design.PROFILE_QUESTIONS["usage_period"][0]) == 2
    )  # 使用期間と頻度は商品ごと
    assert "記述箇所" not in page.text and "商品属性" not in page.text
    pid = client.cookies.get("usid")
    missing = client.post("/u/profile", data={"gender": "female", "age": "24"})
    assert "選んでください" in missing.text  # どれかが欠けたら，どの商品も保存しない
    assert all(
        owner.owner_profile(conn, s["id"]) is None
        for s in participation.owner_sessions(conn, pid)
    )
    task = client.post(
        "/u/profile", data=_profile_form(conn, pid), follow_redirects=True
    )
    assert str(task.url).endswith("/o/task")  # 研究1が先：使用条件や記録を尋ね直さない
    profiles = [
        owner.owner_profile(conn, s["id"])
        for s in participation.owner_sessions(conn, pid)
    ]
    assert profiles == [PROFILE, PROFILE]
    assert (
        client.get("/u/profile", follow_redirects=True).url.path == "/o/task"
    )  # 記録の画面には戻らない


# --- まとめた参加の流れ ------------------------------------------------------------


def test_owner_first_walks_both_products_then_the_questions_in_one_session(
    settings, conn
):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    linked = _questions_ready(conn, exp)
    code = participation.create_invite(conn, exp, plans, study_order="owner_first")
    client = TestClient(create_app(settings))
    client.post("/u", data={"code": code})
    pid = client.cookies.get("usid")
    client.post("/u/profile", data=_profile_form(conn, pid))
    for product, s in enumerate(participation.owner_sessions(conn, pid)):
        assert participation.step(conn, pid) == {"step": "owner", "session_id": s["id"]}
        client.get("/u/next")
        assert client.cookies.get("osid") == s["id"]
        client.post("/o/task/brief")
        mention = next(iter(owner.owner_page(conn, s)["mentions"]))
        client.post("/o/task/reaction", data={"span_id": mention, "choice": "opposite"})
        client.post("/o/task/confirm")
        done = client.post(
            "/o/reflection",
            data={"burden": "2", "expressible": "4", "use": "4"},
            follow_redirects=True,
        )
        if product == 0:
            assert done.url.path == "/o/task"  # 2件目の商品へ続く
    assert not answer.brief_done(
        conn, participation.answer_sessions(conn, pid)[0]["id"]
    )
    gated = client.get("/u/next", follow_redirects=True)
    assert gated.url.path == "/a/task" and 'id="brief-go"' in gated.text
    page = client.post("/a/brief", follow_redirects=True).text
    assert "商品：" in page  # 両商品の質問を続けて示すので，商品の名前を添える
    asid = client.cookies.get("asid")
    items = answer.queue(conn, asid)
    assert len(items) == 3 and {linked[i["id"]]["slot_ord"] for i in items} == {
        0,
        1,
    }  # 両商品の質問
    for outcome in ("answer", "cannot", "decline"):
        current = answer.queue(conn, asid)[0]
        data = {"request_id": current["id"], "outcome": outcome}
        if outcome == "answer":
            data["text"] = "寝室では気になりません"
        page = client.post("/a/answer", data=data, follow_redirects=True).text
    assert "質問は以上です" in page and "次へ進む" in page
    done = client.post("/a/finish", follow_redirects=True)
    assert done.url.path == "/u/done" and "入力は以上です" in done.text
    assert participation.get(conn, pid)["ended_at"]
    order = [
        r["name"]
        for r in conn.execute(
            "SELECT 'owner' AS name, created_at FROM owner_event WHERE name = 'reflection_done' AND session_id IN "
            "(SELECT id FROM owner_session WHERE participation_id = ?) "
            "UNION ALL SELECT 'answer', created_at FROM answer_event WHERE name = 'brief_done' AND session_id IN "
            "(SELECT id FROM answer_session WHERE participation_id = ?) ORDER BY created_at",
            (pid, pid),
        )
    ]
    assert order == ["owner", "owner", "answer"]
    rows = [r for r in answer.answer_rows(conn, exp) if r["participation_id"] == pid]
    assert Counter(r["outcome"] for r in rows) == {
        "answered": 1,
        "cannot_answer": 1,
        "declined": 1,
    }
    assert all(
        r["seconds"] is not None and r["study_order"] == "owner_first" for r in rows
    )  # どの結果も時間を残す
    declined = next(r for r in rows if r["outcome"] == "declined")
    assert (
        declined["answer_id"] == "" and declined["gate"] == ""
    )  # 回答しないは採点の対象にしない
    statuses = Counter(
        f["status"] for f in scoring.frame_rows(conn, exp) if f["owner_session_id"]
    )
    assert (
        statuses["declined"] >= 1 and statuses["unable"] >= 1
    )  # 辞退と回答不能を区別する
    assert (
        scoring.FRAME_SUCCESS["declined"] == 0
        and "declined" not in scoring.FRAME_MISSING
    )
    csv_text = client.get(f"/research/experiments/{exp}/answers.csv").text
    assert (
        "outcome" in csv_text and "declined" in csv_text and "cannot_answer" in csv_text
    )


def test_answer_first_assigns_both_products_then_walks_study1(conn):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    linked = _questions_ready(conn, exp)
    first = participation.start(
        conn, participation.create_invite(conn, exp, plans, study_order="answer_first")
    )
    second = participation.start(
        conn, participation.create_invite(conn, exp, plans, study_order="answer_first")
    )
    for p in (first, second):
        assert participation.step(conn, p["id"]) == {"step": "profile"}
        participation.save_profile(conn, p["id"], _profile_form(conn, p["id"]))
    step = participation.step(conn, first["id"])
    assert step["step"] == "answer"
    mine = answer.queue(conn, step["session_id"])
    # 同じ知りたい情報（商品2のポンプ）の両方式の質問は同じ人に回さない．一つの質問は一人に回す
    needs = [linked[r["id"]]["need_ids"] for r in mine]
    assert len(mine) == 3 and all(
        not (x & y) for i, x in enumerate(needs) for y in needs[i + 1 :]
    )
    counts = Counter(r["method"] for r in mine)
    assert (
        set(counts) == {"role", "free_text"}
        and abs(counts["role"] - counts["free_text"]) == 1
    )  # 方式の間で偏らない
    assert {r["answer_session_id"] for r in mine} == {
        s["id"] for s in participation.answer_sessions(conn, first["id"])
    }
    rest = answer.queue(conn, participation.step(conn, second["id"])["session_id"])
    assert [r["id"] for r in rest] == sorted(set(linked) - {r["id"] for r in mine})
    for r in mine:
        answer.mark_shown(conn, step["session_id"], r["id"])
        answer.save_answer(
            conn, step["session_id"], r["id"], gate="can", text="30分くらい"
        )
    assert {a["session_id"] for a in conn.execute("SELECT session_id FROM answer")} == {
        r["answer_session_id"] for r in mine
    }
    answer.finish(conn, step["session_id"])
    owners = participation.owner_sessions(conn, first["id"])
    for s in owners:
        assert participation.step(conn, first["id"]) == {
            "step": "owner",
            "session_id": s["id"],
        }
        _finish_owner(conn, s["id"])
    assert participation.step(conn, first["id"]) == {"step": "done"}
    rows = [
        r
        for r in owner.owner_session_rows(conn, plans[1])
        if r["participation_id"] == first["id"]
    ]
    assert rows[0]["study_order"] == "answer_first" and rows[0]["finished"]


def test_without_assignable_questions_the_study2_part_is_skipped_and_recorded(conn):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    p = participation.start(
        conn, participation.create_invite(conn, exp, plans, study_order="answer_first")
    )
    participation.save_profile(conn, p["id"], _profile_form(conn, p["id"]))
    owners = participation.owner_sessions(conn, p["id"])
    assert participation.step(conn, p["id"]) == {
        "step": "owner",
        "session_id": owners[0]["id"],
    }  # 質問がないので飛ばす
    for s in participation.answer_sessions(conn, p["id"]):
        assert s["ended_at"]
        event = conn.execute(
            "SELECT payload FROM answer_event WHERE session_id = ? AND name = 'skipped'",
            (s["id"],),
        ).fetchone()
        assert db.jload(event["payload"]) == {"reason": "no_questions"}
    for s in owners:
        _finish_owner(conn, s["id"])
    assert participation.step(conn, p["id"]) == {"step": "done"}


# --- 上限 ----------------------------------------------------------------------


def test_the_cap_is_a_plan_setting_with_default_8_and_counts_both_products(conn):
    exp = _within_plan(conn)
    assert (
        study2_planning.plan(conn, exp)["ui"]["answer_max"]
        == 8
        == answer.answer_limit(conn, exp)
    )
    assert not hasattr(answer, "ANSWER_MAX")
    with pytest.raises(core_errors.TrialError, match="answer_max"):
        study2_design.normalize_ui({"answer_max": 0})
    small = _within_plan(conn, name="上限2", answer_max=2)
    plans = _owner_plans(conn, small)
    linked = _questions_ready(conn, small)
    p = participation.start(conn, participation.create_invite(conn, small, plans))
    participation.save_profile(conn, p["id"], _profile_form(conn, p["id"]))
    first = participation.answer_sessions(conn, p["id"])[0]["id"]
    got = answer.queue(conn, first)
    assert len(got) == 2 and {r["method"] for r in got} == {
        "role",
        "free_text",
    }  # 方式の間で偏らない
    assert not (linked[got[0]["id"]]["need_ids"] & linked[got[1]["id"]]["need_ids"])


# --- 回答画面：質問の起点による示し方 ---------------------------------------------------


def test_the_answer_screen_highlights_the_passage_or_names_the_attribute(
    settings, conn
):
    exp = _within_plan(conn)
    sid = _start(conn, exp, ["role", "free_text"], first_slot=0)
    rec = trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, sid, 1, rec, 0)
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), 1)
    topic = study2_pages.topic_names(view)[0]
    trial.set_topic_want(conn, sid, 1, topic, True)
    topic_record = next(
        r for r in trial.current_records(conn, sid, 1) if r["kind"] == "topic"
    )
    trial.confirm_request(conn, sid, 1, topic_record["id"], 0)
    _next_phase(conn, sid)
    trial.add_free_text(conn, sid, 2, "1回の充電で何分使えますか")
    _finish(conn, sid)
    records = {
        **{r["id"]: r for r in trial.confirmed_records(conn, sid, 1)},
        **{r["id"]: r for r in trial.confirmed_records(conn, sid, 2)},
    }
    views = {}
    for phase in (1, 2):
        for record_id, request in trial.requests_of(conn, sid, phase).items():
            views[records[record_id]["kind"]] = answer.request_view(
                conn, {**request, "record": records[record_id]}, None
            )
    assert views["buyer"]["start"] == "passage" and any(
        p["kind"] == "target" for p in views["buyer"]["pieces"]
    )
    assert (
        views["topic"]["start"] == "attribute"
        and views["topic"]["attribute"] == topic
        and not views["topic"]["pieces"]
    )
    assert (
        views["free_text"]["start"] == "none" and views["free_text"]["attribute"] == ""
    )

    # 画面：研究2の質問への回答で，起点ごとの示し方を確かめる（商品属性を起点にした質問を知りたい情報に対応づける）
    topic_question = trial.requests_of(conn, sid, 1)[topic_record["id"]]["text"]

    def rule(
        row,
    ):  # 一つの知りたい情報には最初の質問だけを回すので，二つの質問を別の知りたい情報に対応づける
        if row["question"] == topic_question:
            return "n3"
        if "この記述" in row["question"] or "モーター" in row["question"]:
            return "n2"
        return "none"

    map_questions(conn, exp, rule)
    client = TestClient(create_app(settings))
    plans = _owner_plans(conn, exp)
    client.post(
        "/u",
        data={
            "code": participation.create_invite(
                conn, exp, plans, study_order="answer_first"
            )
        },
    )
    client.post("/u/profile", data=_profile_form(conn, client.cookies.get("usid")))
    client.post("/a/brief")
    seen = {}
    for _ in range(len(answer.queue(conn, client.cookies.get("asid")))):
        current = answer.queue(conn, client.cookies.get("asid"))[0]
        page = client.get("/a/task").text
        assert (
            "記述箇所" not in page and "商品属性" not in page
        )  # 研究の用語は画面に出さない
        seen[answer.request_view(conn, current, None)["start"]] = page
        client.post(
            "/a/answer", data={"request_id": current["id"], "outcome": "cannot"}
        )
    assert (
        "レビューのこの部分についての質問です" in seen["passage"]
        and "<mark>" in seen["passage"]
    )
    assert (
        f'「<span class="ask-attribute">{topic}</span>」についての質問です'
        in seen["attribute"]
    )
    assert (
        "<mark>" not in seen["attribute"]
        and "レビューのこの部分" not in seen["attribute"]
    )


# --- 研究者の画面，CLI，以前の記録 ---------------------------------------------------


def test_the_research_screen_and_cli_create_combined_invites(settings, conn, capsys):
    exp = _within_plan(conn)
    plans = _owner_plans(conn, exp)
    client = TestClient(create_app(settings))
    page = client.get(f"/research/owner/{plans[0]}").text
    assert 'name="answer_experiment"' in page and 'name="other_owner"' in page
    made = client.post(
        f"/research/owner/{plans[0]}/invites",
        data={
            "count": "4",
            "route": "大学の掲示",
            "relation": "no",
            "answer_experiment": exp,
            "other_owner": plans[1],
        },
    ).text
    assert (
        made.count("研究1が先") == 2 and made.count("研究2が先") == 2 and "/u" in made
    )
    codes = re.findall(r"<code>([^<]+)</code>", made)
    assert (
        len(codes) == 4
        and participation.invite_of(conn, codes[0])["route"] == "大学の掲示"
    )
    alone = client.post(
        f"/research/owner/{plans[0]}/invites",
        data={"count": "1", "route": "掲示", "relation": "yes"},
    ).text
    assert "研究1だけ" in alone  # 研究1だけの招待（以前の形）も作成できる
    argv = [
        "--db",
        str(settings.db_path),
        "owner",
        "invites",
        "--experiment",
        plans[0],
        "--with",
        plans[1],
        "--answer-experiment",
        exp,
        "--count",
        "2",
        "--route",
        "SNS",
        "--relation",
        "no",
    ]
    assert cli.main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["entry"] == "/u" and Counter(
        i["study_order"] for i in out["invites"]
    ) == {"owner_first": 1, "answer_first": 1}
    assert participation.invite_counts(conn, exp) == {
        "owner_first": 3,
        "answer_first": 3,
    }


def test_the_demo_offers_a_combined_participation_in_both_orders(settings, conn):
    result = demo.setup(conn)
    assert set(result["participation_codes"]) == set(participation.ORDERS)
    for order, code in result["participation_codes"].items():
        assert participation.invite_of(conn, code)["study_order"] == order
        client = TestClient(create_app(settings))
        page = client.post("/u", data={"code": code}, follow_redirects=True)
        assert page.url.path == "/u/profile"
        pid = client.cookies.get("usid")
        nxt = client.post(
            "/u/profile", data=_profile_form(conn, pid), follow_redirects=True
        )
        assert (
            nxt.url.path == "/o/task"
        )  # デモは採点前なので，研究2が先でも質問がなく研究1へ進む


def test_a_version_15_database_is_migrated_and_old_sessions_stay_single(tmp_path):
    path = tmp_path / "v15.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA.replace(",\n  participation_id TEXT NOT NULL DEFAULT ''", "")
    for table in ("participation_invite", "participation", "answer_decline"):
        schema = re.sub(
            rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", "", schema, flags=re.S
        )
        schema = re.sub(
            rf"CREATE INDEX IF NOT EXISTS {table}_\w+ ON {table}\(.*?\);", "", schema
        )
    old.executescript(schema)
    assert "participation_id" not in [
        r[1] for r in old.execute("PRAGMA table_info(answer_session)")
    ]
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '15')")
    old.execute(
        "INSERT INTO answer_session(id, invite_id, experiment_id, slot_ord, started_at) "
        "VALUES('ass_old', 'aiv_old', 'exp_old', 0, 'now')"
    )
    old.commit()
    old.close()
    conn = db.open_db(path)
    assert (
        conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[
            0
        ]
        == db.SCHEMA_VERSION
        == db.SCHEMA_VERSION
    )
    assert dict(
        conn.execute("SELECT id, participation_id FROM answer_session").fetchone()
    ) == {"id": "ass_old", "participation_id": ""}
    assert [s["id"] for s in answer.group(conn, "ass_old")] == [
        "ass_old"
    ]  # 以前のセッションは単独のまま
    assert "participation_id" in {
        r[1] for r in conn.execute("PRAGMA table_info(owner_session)")
    }
    triggers = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    assert {
        "answer_decline_no_delete",
        "participation_invite_no_update",
    } <= triggers  # 新しい表も書き換え不可
    conn.close()
