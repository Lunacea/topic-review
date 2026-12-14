"""研究2の参加者内比較（design = within．提案の方式と自由記述）と，研究1の A1.

割り付け（四通りの均衡化，回答枠の事前の登録（全件），方式と独立な回答者への割り付け），生成の入力，
失敗と欠測の扱い（生成失敗，質問なし，回答不能，割り付け漏れ・回収漏れ），以前の第二の群（g2）の
記録を読み込めることを確かめる．
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from support.common import legacy_plan, map_questions
from support.within import OWNER_PROFILE, _owner, _owner_session

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.demo import setup as demo
from review_study.llm import prompts, requests
from review_study.llm.adapters.offline import ScriptedChat
from review_study.llm.client import StructuredCaller
from review_study.studies.study1 import posted as study1_posted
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

GOOD = json.dumps(
    {
        "candidates": [
            {"text": "寝室で寝ているとき，この音は気になるか", "options": []},
            {"text": "音はどのくらいの大きさか", "options": []},
        ]
    },
    ensure_ascii=False,
)


def _within_plan(conn, name: str = "参加者内", **ui) -> str:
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


def _start(conn, exp: str, conditions, first_slot: int = 0) -> str:
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=first_slot, conditions=conditions
    )
    session_id = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, session_id)
    return session_id


def _mention(conn, session_id: str, phase: int, phrase: str) -> str:
    view = study2_pages.page(
        conn, study2_invitations.get_session(conn, session_id), phase
    )
    return next(
        mid for mid, m in view["mentions"].items() if phrase in m["target_text"]
    )


def _next_phase(conn, session_id: str) -> None:
    trial.confirm_task(conn, session_id, 1)
    trial.save_ratings(conn, session_id, {q: 3 for q in study2_design.RATING_QUESTIONS})


def _finish(conn, session_id: str) -> None:
    trial.confirm_task(conn, session_id, 2)
    trial.save_ratings(
        conn, session_id, {q: 4 for q in study2_design.RATING_QUESTIONS}, phase=2
    )
    questions = trial.profile_questions(conn, session_id)
    trial.save_profile(
        conn, session_id, {k: (o[0] if o else "30") for k, (_, o) in questions.items()}
    )


# --- 計画と割り付け -------------------------------------------------------------


def test_within_plan_accepts_only_the_primary_methods_and_the_mention_unit(conn):
    base = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])
    slots = [
        study2_scenarios.SlotSpec(
            s["material_id"], s["item_set_id"], s["scenario_id"], s["digest_id"]
        )
        for s in base["slots"]
    ]
    with pytest.raises(core_errors.TrialError, match="立場別の反応と自由記述だけ"):
        study2_planning.create_plan(
            conn,
            name="x",
            slots=slots,
            methods=study2_design.DEFAULT_METHODS,
            ui={**demo.DEMO_UI, "design": "within"},
        )
    with pytest.raises(core_errors.TrialError, match="言及"):
        study2_planning.create_plan(
            conn,
            name="y",
            slots=slots,
            methods=study2_design.PRIMARY_CONTRAST,
            ui={**demo.DEMO_UI, "design": "within", "target_unit": "sentence"},
        )
    with pytest.raises(core_errors.TrialError, match="整数"):
        study2_design.normalize_ui({"candidates": 9})


def test_invites_balance_the_four_orders_and_register_every_need_as_a_frame(conn):
    exp = _within_plan(conn)
    created = study2_invitations.create_invites(conn, exp, blocks=2, seed=1)
    pair = study2_design.WITHIN_PAIR
    cells = Counter((row["conditions"], row["first_slot"]) for row in created)
    assert set(cells) == {("→".join(o), f) for o in (pair, pair[::-1]) for f in (0, 1)}
    assert set(cells.values()) == {2}
    for block in (created[:4], created[4:]):  # どこで打ち切っても偏りは1まとまり分まで
        assert len({(r["conditions"], r["first_slot"]) for r in block}) == 4
    assert {
        r["grp"]
        for r in conn.execute(
            "SELECT grp FROM trial_invite WHERE experiment_id = ?", (exp,)
        )
    } == {study2_design.WITHIN_GROUP}
    # 回答枠は抽出せず，各相の知りたい情報（不足・記述なし）をすべて登録する（D84）
    per_slot = {
        s["ord"]: Counter(
            n["kind"]
            for n in s["scenario"]["needs"]
            if n["kind"] in study2_design.FRAME_KINDS
        )
        for s in study2_planning.plan(conn, exp)["slots"]
    }
    kinds = Counter(
        conn.execute(
            "SELECT kind FROM scenario_need WHERE id = ?", (f["need_id"],)
        ).fetchone()["kind"]
        for f in conn.execute(
            "SELECT need_id FROM answer_frame WHERE experiment_id = ?", (exp,)
        )
    )
    assert kinds == Counter(
        {k: 8 * (per_slot[0][k] + per_slot[1][k]) for k in study2_design.FRAME_KINDS}
    )  # 8招待 × 両商品
    with pytest.raises(core_errors.TrialError, match="条件"):
        study2_invitations.create_invite(
            conn, exp, method="role", first_slot=0, conditions=["role", "role_blind"]
        )
    with pytest.raises(core_errors.TrialError, match="条件"):
        study2_invitations.create_invite(conn, exp, method="role", first_slot=0)
    with pytest.raises(core_errors.TrialError, match="使わなくなった"):
        _within_plan(conn, name="抽出", frame_per_kind=1)
    between = demo.setup(conn)["experiment_id"]
    with pytest.raises(core_errors.TrialError, match="条件"):
        study2_invitations.create_invite(
            conn, between, method="role", first_slot=0, conditions=["role", "free_text"]
        )


def test_each_phase_uses_its_own_condition_and_both_phases_show_the_task(conn):
    exp = _within_plan(conn)
    sid = _start(conn, exp, ["free_text", "role"], first_slot=1)
    session = study2_invitations.get_session(conn, sid)
    assert [study2_invitations.method_of(session, p) for p in (1, 2)] == [
        "free_text",
        "role",
    ]
    assert (
        study2_pages.page(conn, session, 1)["scenario"]
        and study2_pages.page(conn, session, 2)["scenario"]
    )
    assert study2_invitations.slot_for_phase(conn, session, 1)["ord"] == 1
    mention = _mention(conn, sid, 2, "モーターのうなり")
    with pytest.raises(core_errors.TrialError, match="この方式では使えない"):
        trial.set_buyer_detail(conn, sid, 1, mention, [], cases={}, forms=[])
    trial.add_free_text(conn, sid, 1, "タイマーはありますか")
    assert trial.current_step(conn, sid) == "task1"
    _next_phase(conn, sid)
    with pytest.raises(core_errors.TrialError, match="この方式では使えない"):
        trial.add_comment(conn, sid, 2, "x", "y")
    trial.set_buyer_detail(conn, sid, 2, mention, [], cases={}, forms=[])
    trial.confirm_task(conn, sid, 2)
    assert (
        trial.current_step(conn, sid) == "rating2"
    )  # 後半も同じ負担の評価を尋ね，書き出し・振り返りはしない
    trial.save_ratings(
        conn, sid, {q: 4 for q in study2_design.RATING_QUESTIONS}, phase=2
    )
    assert trial.current_step(conn, sid) == "profile"
    assert trial.rating_values(conn, sid, 1) == {
        q: 3 for q in study2_design.RATING_QUESTIONS
    }
    assert trial.rating_values(conn, sid, 2) == {
        q: 4 for q in study2_design.RATING_QUESTIONS
    }


# --- 生成の入力 ----------------------------------------------------------------


def test_the_input_without_the_passage_differs_only_in_the_quoted_passage(conn):
    # 指定情報を加えない入力は，補助分析（D76）と以前の第二の群の記録で使う
    exp = _within_plan(conn)
    sid = _start(conn, exp, ["role", "free_text"])
    session = study2_invitations.get_session(conn, sid)
    view = study2_pages.page(conn, session, 1)
    mention = _mention(conn, sid, 1, "モーターのうなり")
    spec = {
        "kind": "detail",
        "product": view["material"]["name"],
        "target_id": view["mentions"][mention]["key"],
        "target_text": view["mentions"][mention]["target_text"],
        "context_text": "",
        "topic": "モーターの音",
        "cases": {"scene": "寝室（大人）"},
        "forms": ["result"],
        "lack_types": [],
    }
    given = prompts.request_user(
        spec=study2_pages.generation_input(view, spec, "role"), forms=requests.FORMS
    )
    blind = prompts.request_user(
        spec=study2_pages.generation_input(view, spec, "role_blind"),
        forms=requests.FORMS,
    )
    differ = [
        (a, b)
        for a, b in zip(given.splitlines(), blind.splitlines(), strict=True)
        if a != b
    ]
    assert differ == [
        (
            f"指定した記述: {view['mentions'][mention]['key']}：{view['mentions'][mention]['target_text']}",
            "指定した記述: 指定なし",
        )
    ]
    # 指定情報を加えない入力でも，指定した記述のトピックは入力する（D57）
    assert (
        "指定したトピック: モーターの音" in given
        and "指定したトピック: モーターの音" in blind
    )
    # 共通入力：全レビュー・全言及・トピック一覧．本人の入力（どの場合について）は両条件で渡す
    assert all(f"[{r['external_id']}]" in blind for r in view["reviews"])
    assert all(m["key"] in blind for m in view["mentions"].values())
    assert "知りたい場合: 場面・環境：寝室（大人）" in blind
    # 採点用の課題・質問内容は渡さない
    assert all(n["text"] not in given for n in view["scenario"]["needs"])
    assert "判断材料になった" not in given  # 閲覧の記録は生成の入力にしない


def test_generation_records_the_wait_for_each_call(conn, settings):
    exp = _within_plan(conn, inference="model")
    sid = _start(conn, exp, ["role", "free_text"])
    chat = ScriptedChat(lambda system, user: GOOD)
    caller = StructuredCaller(conn, settings, chat)
    trial.set_buyer_detail(
        conn,
        sid,
        1,
        _mention(conn, sid, 1, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    trial.set_buyer_detail(
        conn,
        sid,
        1,
        _mention(conn, sid, 1, "カタカタ"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    assert len(chat.calls) == 2 and "指定した記述: p1m" in chat.calls[0][1]
    events = [
        db.jload(r["payload"])
        for r in conn.execute(
            "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'generation'",
            (sid,),
        )
    ]
    assert len(events) == 2 and all(
        e["condition"] == "role" and e["wait_ms"] >= 0 for e in events
    )


def test_generation_failure_is_kept_as_a_request_without_candidates(conn, settings):
    exp = _within_plan(conn, inference="model", attempts=2)
    sid = _start(conn, exp, ["role", "free_text"])
    chat = ScriptedChat([])  # 応答がない＝接続の失敗
    caller = StructuredCaller(conn, settings, chat)
    record = trial.set_buyer_detail(
        conn,
        sid,
        1,
        _mention(conn, sid, 1, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    assert len(chat.calls) == 2  # 試行回数の設定どおりに呼び直す
    request = trial.requests_of(conn, sid, 1)[record]
    assert (
        request["candidates"] == []
        and request["inference"] == "failed:error"
        and request["origin"] == "pending"
    )
    trial.confirm_task(conn, sid, 1)
    final = trial.requests_of(conn, sid, 1)[record]
    assert (
        final["origin"] == "pending" and final["text"] == ""
    )  # 規則の候補に切り替えず，質問なしとして残す
    unit = next(
        u for u in scoring.question_units(conn, exp) if u["record_id"] == record
    )
    assert unit["failed"] and unit["final_qid"] == "" and unit["first_qid"] == ""


def test_template_fallback_is_still_available_as_an_explicit_setting(conn, settings):
    spec = {"kind": "detail", "target_text": "", "topic": "", "cases": {}, "forms": []}
    broken = StructuredCaller(conn, settings, ScriptedChat([], model="broken"))
    candidates, used, _ = requests.candidates_for(
        spec, "model", caller=broken, on_failure="template", n=2
    )
    assert used == "fallback:error" and len(candidates) == 2
    assert all(
        "この記述" not in c["text"] for c in candidates
    )  # 指定情報のない入力では記述を指さない


# --- 採点 ----------------------------------------------------------------------


def _score_all(conn, exp: str, rule, coders=("A", "B")) -> None:
    sheet = scoring.question_sheet(conn, exp, seed=0)
    for coder in coders:
        rows = [{**r, "level": rule(coder, r)} for r in sheet]
        scoring.import_scores(conn, exp, coder=coder, unit="question", rows=rows)


def test_question_sheet_is_blind_and_scores_are_consolidated_in_a_legacy_plan(conn):
    exp = _within_plan(conn)
    legacy_plan(
        conn, exp
    )  # 以前の計画は，採点で一致とされた質問を枠に結びつける規則で読む
    assert study2_planning.plan(conn, exp)["ui"][
        "frame_link"
    ] == "score" and not scoring.uses_mapping(conn, exp)
    sid = _start(conn, exp, ["role", "free_text"])
    record = trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, sid, 1, record, 0)
    _next_phase(conn, sid)
    trial.add_free_text(conn, sid, 2, "起動したときのポンプの音は何dBくらいか")
    _finish(conn, sid)
    sheet = scoring.question_sheet(conn, exp, seed=0)
    assert set(sheet[0]) == {
        "question_id",
        "product",
        "question",
        "need_id",
        "need",
        "key_points",
        "condition_value",
        "level",
    }
    joined = json.dumps(sheet, ensure_ascii=False)
    assert (
        "free_text" not in joined
        and "own_text" not in joined
        and "unconfirmed" not in joined
    )
    with pytest.raises(core_errors.TrialError, match="level"):
        scoring.import_scores(
            conn, exp, coder="A", unit="question", rows=[{**sheet[0], "level": "yes"}]
        )
    with pytest.raises(core_errors.TrialError, match="採点対象"):
        scoring.import_scores(
            conn,
            exp,
            coder="A",
            unit="question",
            rows=[{**sheet[0], "question_id": "q_x", "level": "none"}],
        )

    def rule(coder, row):
        if "モーター" in row["question"] or "この記述" in row["question"]:
            return "match" if "うなり" in row["need"] else "none"
        if "dB" in row["question"] and "ポンプ" in row["need"]:
            return "match" if coder == "A" else "partial"
        return "none"

    _score_all(conn, exp, rule)
    pending = [
        c
        for c in scoring.consolidated(conn, exp, "question").values()
        if c["status"] == "disagree"
    ]
    assert len(pending) == 1
    frames = {(f["phase"], f["need_key"]): f for f in scoring.frame_rows(conn, exp)}
    assert (
        frames[(1, "n2")]["status"] == "not_assigned"
    )  # 一致した質問があり，回答者はまだいない
    assert (
        frames[(2, "n2")]["status"] == "question_unscored"
    )  # 協議待ちは未確定（成功にも失敗にも数えない）
    assert (
        frames[(1, "n3")]["status"] == "no_question"
    )  # 質問のない知りたい情報も分母に残る
    qid = next(
        u["final_qid"] for u in scoring.question_units(conn, exp) if u["phase"] == 2
    )
    scoring.import_scores(
        conn,
        exp,
        coder=scoring.CONSENSUS,
        unit="question",
        rows=[
            {
                "question_id": qid,
                "need_id": frames[(2, "n2")]["need_id"],
                "level": "match",
            }
        ],
    )
    frames = {(f["phase"], f["need_key"]): f for f in scoring.frame_rows(conn, exp)}
    assert (
        frames[(2, "n2")]["status"] == "not_assigned"
        and frames[(2, "n2")]["condition"] == "free_text"
    )
    assert scoring.agreement(conn, exp, "question")["pending"] == 0


# --- H3：回答枠，回答者の割り付け，欠測 -------------------------------------------


def _answer_all(conn, session_id: str, gate: str = "can") -> list[dict]:
    done = []
    for item in answer.queue(conn, session_id):
        answer.save_answer(
            conn, session_id, item["id"], gate=gate, text="だいたい30分です"
        )
        done.append(item)
    return done


def test_a_legacy_plan_links_scored_questions_and_owners_get_balanced_independent_assignments(
    conn,
):
    exp = _within_plan(conn)  # 不足・記述なしの全件が枠
    legacy_plan(conn, exp)
    a = _start(conn, exp, ["role", "free_text"], first_slot=0)
    rec = trial.set_buyer_detail(
        conn, a, 1, _mention(conn, a, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, a, 1, rec, 0)  # 送る質問は本人が確認して決める（D65）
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
    trial.confirm_request(conn, c, 1, rec, 0)  # 送る質問は本人が確認して決める（D65）
    _next_phase(conn, c)
    _finish(conn, c)
    unused = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=["role", "free_text"]
    )
    assert unused

    def rule(coder, row):
        q, need = row["question"], row["need"]
        if "モーター" in q or ("この記述" in q and "うなり" in need):
            return "match" if "うなり" in need else "none"
        if "充電" in q:
            return "match" if "充電" in need else "none"
        if ("起動" in q or "この記述" in q) and "ポンプ" in need:
            return "match"
        return "none"

    _score_all(conn, exp, rule)
    frames = scoring.frame_rows(conn, exp)
    statuses = Counter(f["status"] for f in frames)
    assert (
        statuses["not_started"] == 7
    )  # 使われていない招待の枠は分母に入れず件数を示す
    linked = scoring.linked_requests(conn, exp)
    assert len(linked) == 4
    assert Counter(
        link["condition"] for link in linked.values() if link["slot_ord"] == 1
    ) == {"role": 1, "free_text": 2}

    owner1 = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=1)
    )["id"]
    owner2 = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=1)
    )["id"]
    assert answer.answer_step(conn, owner1) == "task"  # 使用条件を尋ねない
    first = answer.queue(conn, owner1)
    needs_first = [linked[r["id"]]["need_ids"] for r in first]
    assert len(first) == 2 and not (
        needs_first[0] & needs_first[1]
    )  # 同じ質問内容を別の方式から同じ人に割り付けない
    second = answer.queue(conn, owner2)
    assert {r["id"] for r in first} | {r["id"] for r in second} == {
        rid for rid, link in linked.items() if link["slot_ord"] == 1
    }
    assert not {r["id"] for r in first} & {
        r["id"] for r in second
    }  # 一つの質問に答えるのは一人
    _answer_all(conn, owner1)
    answer.save_answer(conn, owner2, second[0]["id"], gate="unknown")
    answer.finish(conn, owner2)

    sheet = scoring.answer_sheet(conn, exp, seed=0)
    assert sheet and "condition" not in sheet[0] and "method" not in sheet[0]
    for coder in ("A", "B"):
        rows = [
            {**r, "level": "match" if "ポンプ" in r["need"] else "partial"}
            for r in sheet
        ]
        scoring.import_scores(conn, exp, coder=coder, unit="answer", rows=rows)
    frames = {
        (f["session_id"], f["phase"], f["need_key"]): f
        for f in scoring.frame_rows(conn, exp)
    }
    assert (
        frames[(a, 1, "n2")]["status"] == "not_assigned"
    )  # 商品1の使用経験者がいない：欠測
    assert (
        frames[(a, 1, "n2")]["success"] == ""
        and frames[(a, 1, "n2")]["success_missing_as_fail"] == 0
    )
    assert (
        frames[(a, 1, "n3")]["status"] == "no_question"
        and frames[(a, 1, "n3")]["success"] == 0
    )
    assert frames[(b, 2, "n2")]["status"] == "no_question"  # 後半に何も記録しなかった
    statuses = {
        (k[0], k[2]): f["status"]
        for k, f in frames.items()
        if f["slot_ord"] == 1 and f["status"] not in ("no_question",)
    }
    assert sorted(statuses.values()) == sorted(["success", "partial", "unable"])
    partial = next(f for f in frames.values() if f["status"] == "partial")
    assert partial["success"] == 0 and partial["success_partial_ok"] == 1
    summary = scoring.summary(conn, exp)
    assert summary["h3"]["role"]["frames"] + summary["h3"]["free_text"]["frames"] == 21


def test_an_owner_session_that_ends_without_answering_is_counted_as_not_collected(conn):
    exp = _within_plan(conn)
    a = _start(conn, exp, ["free_text", "role"], first_slot=0)
    trial.add_free_text(conn, a, 1, "タイマーで自動で止められますか")
    _next_phase(conn, a)
    _finish(conn, a)
    map_questions(
        conn, exp, lambda row: "n5" if "タイマー" in row["question"] else "none"
    )
    owner_session = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=0)
    )["id"]
    assert len(answer.queue(conn, owner_session)) == 1
    answer.finish(conn, owner_session)
    frame = next(
        f
        for f in scoring.frame_rows(conn, exp)
        if f["need_key"] == "n5" and f["slot_ord"] == 0
    )
    assert frame["status"] == "not_collected" and frame["success"] == ""


def test_phase_rows_include_generation_wait_and_unconfirmed_phases(conn, settings):
    exp = _within_plan(conn, inference="model")
    sid = _start(conn, exp, ["role", "free_text"])
    caller = StructuredCaller(conn, settings, ScriptedChat(lambda s, u: GOOD))
    trial.mark_shown(conn, sid, 1)
    trial.set_buyer_detail(
        conn,
        sid,
        1,
        _mention(conn, sid, 1, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    _next_phase(conn, sid)
    rows = {r["phase"]: r for r in scoring.phase_rows(conn, exp)}
    assert (
        rows[1]["confirmed"] == 1
        and rows[1]["task_sec"] is not None
        and rows[1]["generations"] == 1
    )
    assert (
        rows[1]["unconfirmed"] == 1
        and rows[1]["questions"] == 0
        and rows[1]["rating_burden"] == 3
    )  # 確認しない候補は質問にしない
    assert (
        rows[2]["confirmed"] == 0 and rows[2]["task_sec"] is None
    )  # 未確定の相も行に残す


# --- 研究1：A1 ---------------------------------------------------------------


def test_a1_counts_reports_and_judgments_per_mention_with_fixed_denominators(conn):
    material_id = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])[
        "slots"
    ][0]["material_id"]
    exp = owner.create_owner_plan(
        conn, name="A1試験", material_id=material_id, conditions={}
    )
    page = owner._page_from_snapshot(conn, owner.owner_plan(conn, exp)["snapshot_id"])
    target = next(mid for mid, m in page["mentions"].items() if m["key"] == "p1m4")
    with pytest.raises(core_errors.TrialError, match="尋ねない"):
        owner.set_sentence_condition(
            conn, _owner_session(conn, exp), target, {"scene": "x"}
        )
    for value in ("content", "content", "opposite", "not_experienced"):
        _owner(conn, exp, {target: value})
    assert (
        conn.execute("SELECT COUNT(*) AS n FROM owner_condition").fetchone()["n"] == 0
    )

    with pytest.raises(core_errors.TrialError, match="レビュー自身"):
        study1_posted.import_posted(
            conn,
            material_id,
            [{"mention": "p1m4", "review": "レビュー3", "label": "same"}],
            coder="A",
        )
    study1_posted.import_posted(
        conn,
        material_id,
        [
            {"mention": "p1m4", "review": "レビュー2", "label": "same"},
            {"mention": "p1m4", "review": "レビュー4", "label": "different"},
        ],
        coder="A",
    )
    study1_posted.import_posted(
        conn,
        material_id,
        [{"mention": "p1m4", "review": "レビュー2", "label": "same"}],
        coder="B",
    )
    agreement = study1_posted.posted_agreement(conn, material_id)
    assert (
        agreement["extraction_agreement"] == 0.5
        and agreement["label_agreement"] == 1.0
        and agreement["pending"] == 1
    )
    pending = owner.a1_analysis(conn, exp)
    assert (
        pending["mentions"][
            [m["mention_key"] for m in pending["mentions"]].index("p1m4")
        ]["posted_pending"]
        == 1
    )
    study1_posted.import_posted(
        conn,
        material_id,
        [{"mention": "p1m4", "review": "レビュー4", "label": "different"}],
        coder=study1_posted.POSTED_CONSENSUS,
    )
    result = owner.a1_analysis(conn, exp)
    row = next(m for m in result["mentions"] if m["mention_key"] == "p1m4")
    assert (
        row["reports"] == 3 and row["not_experienced"] == 1
    )  # 経験していない回答は分母から外す
    assert row["consistent"] == 2 and row["inconsistent"] == 1
    assert row["posted_share"] == 0.5
    # 一人を除いた照合（予測の誤差）は出さない（D77，D79）
    assert (
        "rows" not in result
        and "error" not in result
        and not any("error" in k for k in row)
    )
    assert result["mentions_total"] == len(
        page["mentions"]
    )  # 事前に固定した全記述（採用した言及）を分母にする
    assert result["mentions_excluded"] == len(page["excluded_mentions"]) > 0
    assert result["coverage"] == {
        "direct": 1,
        "posted": 1,
        "both": 1,
        "posted_no_mention": len(page["mentions"]) - 1,
    }
    strict = owner.a1_analysis(conn, exp, min_posted=3)
    assert (
        strict["coverage"]["posted"] == 0 and strict["coverage"]["both"] == 0
    )  # 判定が足りなければ得られないとする


# --- 版12からの移行 -------------------------------------------------------------


def test_a_version_12_database_is_migrated_by_adding_columns_without_rewriting_rows(
    tmp_path,
):
    path = tmp_path / "v12.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA
    for table in ("trial_invite", "trial_session"):
        body = re.search(
            rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", schema, re.S
        ).group(1)
        stripped = re.sub(
            r",\n  grp +TEXT NOT NULL DEFAULT '',\n  conditions +TEXT NOT NULL DEFAULT ''",
            "",
            body,
        )
        schema = schema.replace(body, stripped)
    old.executescript(schema)
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '12')")
    old.execute(
        "INSERT INTO experiment(id, name, note, created_at) VALUES('exp_old', '旧', '', 'now')"
    )
    old.commit()
    assert "grp" not in [r[1] for r in old.execute("PRAGMA table_info(trial_session)")]
    old.close()
    conn = db.open_db(path)
    assert (
        conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[
            0
        ]
        == db.SCHEMA_VERSION
    )
    assert {"grp", "conditions"} <= {
        r[1] for r in conn.execute("PRAGMA table_info(trial_session)")
    }
    assert (
        conn.execute("SELECT name FROM experiment WHERE id = 'exp_old'").fetchone()[0]
        == "旧"
    )
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM score")  # 新しい表も書き換え不可
        conn.execute("INSERT INTO score(id) VALUES('x')")


# --- 画面の経路 ----------------------------------------------------------------


def test_demo_within_codes_walk_through_both_orders_and_the_research_tables(
    settings, conn
):
    result = demo.setup(conn)
    app = create_app(settings)
    assert set(result["within_codes"]) == set(
        study2_design.WITHIN_PAIR
    )  # 前半の方式ごとに一つ
    for first, code in result["within_codes"].items():
        client = TestClient(app)
        client.post("/p", data={"code": code})
        intro = client.get("/p/intro").text
        assert "記録のしかたが変わることがあります" in intro
        client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
        page = client.post("/p/task/1/brief").text
        assert "この人の状況と気にしていること" in page
        sid = client.cookies.get("tsid")
        if first == "role":
            client.post(
                "/p/task/1/buyer-detail",
                data={"target": _mention(conn, sid, 1, "モーターのうなり")},
            )
        else:
            assert "この商品について質問する" in page
            client.post(
                "/p/task/1/free-text", data={"text": "音はどのくらいの大きさですか"}
            )
        client.post("/p/task/1/confirm")
        assert "最後の質問" not in client.get("/p/rating").text
        client.post("/p/rating", data={q: 3 for q in study2_design.RATING_QUESTIONS})
        page2 = client.post("/p/task/2/brief").text
        assert "この人の状況と気にしていること" in page2
        if first == "role":
            assert "この商品について質問する" in page2
            client.post("/p/task/2/free-text", data={"text": "充電は何分もちますか"})
        else:
            client.post(
                "/p/task/2/buyer-detail",
                data={"target": _mention(conn, sid, 2, "ポンプの音")},
            )
        client.post("/p/task/2/confirm")
        assert "最後の質問へ進む" in client.get("/p/rating/2").text
        client.post("/p/rating/2", data={q: 4 for q in study2_design.RATING_QUESTIONS})
        questions = trial.profile_questions(conn, sid)
        done = client.post(
            "/p/profile",
            data={k: (o[0] if o else "30") for k, (_, o) in questions.items()},
            follow_redirects=True,
        )
        assert "入力は以上です" in done.text
        assert trial.current_step(conn, sid) == "done"
    research = TestClient(app)
    exp = result["within_experiment_id"]
    page = research.get(f"/research/experiments/{exp}").text
    assert (
        "質問を知りたい情報に対応づける" in page
        and "mapping-sheet-1.csv" in page
        and "rubric.csv" in page
    )  # 回答の採点表は必須情報の固定の後
    assert (
        "κ係数" in page and "質問を採点する" not in page
    )  # 新しい計画は2名の採点で結びつけない
    assert (
        research.get(f"/research/experiments/{exp}/answer-sheet-1.csv").status_code
        == 404
    )  # 必須情報の固定の前
    scoring.freeze_rubric(conn, exp)  # デモは必須情報と採点の例を登録している
    for name in scoring.TABLES:
        response = research.get(f"/research/experiments/{exp}/{name}.csv")
        assert response.status_code == 200 and response.text.lstrip("﻿").startswith(
            scoring.TABLES[name][1][0]
        )
    assert (
        research.get(f"/research/experiments/{exp}/h2.csv").status_code == 404
    )  # 以前のH2の表はない
    owner_client = TestClient(app)
    landing = owner_client.post(
        "/o", data={"code": result["owner_a1_code"]}, follow_redirects=True
    )
    assert str(landing.url).endswith("/o/conditions")  # 最初に参加者の記録を尋ねる
    assert (
        "投稿したことがありますか" in landing.text
        and 'name="scene"' not in landing.text
    )
    task = owner_client.post("/o/conditions", data=OWNER_PROFILE, follow_redirects=True)
    assert str(task.url).endswith("/o/task")
    answer_client = TestClient(app)
    waiting = answer_client.post(
        "/a", data={"code": result["within_answer_code"]}, follow_redirects=True
    )
    # 対応づけの前は割り当てない．参加者には研究の用語を出さない
    assert (
        waiting.status_code == 503
        and "質問の準備中です" in waiting.text
        and "対応づけ" not in waiting.text
    )
    # 研究者の画面で1回目・2回目の判定表を書き出し，記入して取り込むと，回答に進める（デモで新しい流れを試せる）
    for pass_ in ("1", "2"):
        text = research.get(
            f"/research/experiments/{exp}/mapping-sheet-{pass_}.csv"
        ).text.lstrip("\ufeff")
        rows = list(csv.DictReader(io.StringIO(text)))
        assert {r["question"] for r in rows} == {
            "充電は何分もちますか",
            "音はどのくらいの大きさですか",
        }
        filled = [
            {
                **r,
                "need_key": "n3" if "充電" in r["question"] else "n2",
                "personal_info": "no",
            }
            for r in rows
        ]
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(filled)
        done = research.post(
            f"/research/experiments/{exp}/mapping",
            data={"pass": pass_},
            files={
                "file": ("m.csv", buffer.getvalue().encode("utf-8-sig"), "text/csv")
            },
            follow_redirects=False,
        )
        assert "done=" in done.headers["location"]
    assert (
        scoring.mapping_agreement(conn, exp)["ready"]
        and scoring.mapping_agreement(conn, exp)["kappa"] == 1.0
    )
    gated = answer_client.post(
        "/a", data={"code": result["within_answer_code"]}, follow_redirects=True
    )
    assert (
        "この画面ですること" in gated.text and 'id="brief-go"' in gated.text
    )  # 作業の前に指示を示す
    answered = answer_client.post("/a/brief", follow_redirects=True)
    assert (
        answered.status_code == 200 and "音はどのくらいの大きさですか" in answered.text
    )  # 商品1の質問だけ


def test_every_demo_review_has_a_topic_and_plans_refuse_reviews_without_mentions(conn):
    from review_study.materials import targets

    result = demo.setup(conn)
    for slot in study2_planning.plan(conn, result["experiment_id"])["slots"]:
        assert (
            targets.reviews_without_mentions(conn, slot["material_id"]) == []
        )  # どのレビューにも反応できる
    for first_slot in (0, 1):  # 両方の商品で，どのレビューにもトピックのボタンがある
        session = study2_invitations.get_session(
            conn,
            _start(
                conn, result["within_experiment_id"], ["role", "free_text"], first_slot
            ),
        )
        view = study2_pages.page(conn, session, 1)
        assert all(
            study2_pages.review_topics(view).get(r["id"]) for r in view["reviews"]
        )
    # 言及のないレビューを含む商品では，言及を対象にする計画を作らない
    from review_study.materials.ingest import import_material

    material = {
        **demo.demo_data()["materials"][0],
        "productId": "coverage-test",
        "version": 1,
    }
    material_id = import_material(conn, material, max_span_chars=120)
    targets.import_mentions(
        conn,
        {
            "material_id": material_id,
            "mentions": demo.demo_data()["mentions"][
                demo.demo_data()["materials"][0]["productId"]
            ][:2],
        },
    )
    missing = targets.reviews_without_mentions(conn, material_id)
    assert missing and "レビュー1" not in missing
    with pytest.raises(core_errors.TrialError, match="言及のないレビュー"):
        owner.create_owner_plan(
            conn, name="欠けた計画", material_id=material_id, conditions={}
        )


def test_the_task_text_lists_one_concern_per_line_and_stays_reachable_from_the_bar(
    settings, conn
):
    result = demo.setup(conn)
    scenario = study2_planning.plan(conn, result["experiment_id"])["slots"][0][
        "scenario"
    ]
    assert scenario["persona"] and len(scenario["concerns"]) == len(scenario["needs"])
    for need in scenario["needs"]:  # 知りたいことは1行に一つ
        assert sum(need["cue"] in line for line in scenario["concerns"]) == 1
    base = {
        "material_id": scenario["material_id"],
        "label": "x",
        "needs": scenario["needs"][:2],
    }
    two = scenario["needs"][0]["cue"] + "．" + scenario["needs"][1]["cue"]
    with pytest.raises(core_errors.TrialError, match="二つ以上"):
        study2_scenarios.import_scenario(conn, {**base, "text": f"ある人\n{two}"})
    with pytest.raises(core_errors.TrialError, match="1行目"):
        study2_scenarios.import_scenario(
            conn,
            {
                **base,
                "text": f"{scenario['needs'][0]['cue']}\n{scenario['needs'][1]['cue']}",
            },
        )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": "demo-g1"})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = client.post("/p/task/1/brief").text
    assert (
        'class="scenario-ref"' in page and page.count('<ul class="concerns">') == 3
    )  # 指示，記録の欄，画面の下
    sid = client.cookies.get("tsid")
    assert client.post(
        "/p/task/1/event", data={"name": "scenario_open", "target": ""}
    ).status_code in (200, 204)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM trial_event WHERE session_id = ? AND name = 'scenario_open'",
            (sid,),
        ).fetchone()[0]
        == 1
    )


# --- 受付の締め切りと研究者の画面 -------------------------------------------------


def test_closing_buyers_stops_new_invites_and_sessions_but_lets_started_sessions_finish(
    conn, settings
):
    exp = _within_plan(conn)
    started = _start(conn, exp, ["role", "free_text"])
    unused = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=["role", "free_text"]
    )
    research = TestClient(create_app(settings), follow_redirects=False)
    refused = research.post(
        f"/research/experiments/{exp}/close", data={"role": "buyer"}
    )
    assert (
        "error=" in refused.headers["location"]
        and core_recruitment.closed_at(conn, exp, "buyer") is None
    )  # 確認の印が要る
    research.post(
        f"/research/experiments/{exp}/close",
        data={"role": "buyer", "confirm": "1", "note": "予定の人数"},
    )
    assert core_recruitment.closed_at(conn, exp, "buyer")
    with pytest.raises(core_errors.TrialError, match="締め切りました"):
        study2_invitations.start_session(conn, unused)
    with pytest.raises(core_errors.TrialError, match="締め切りました"):
        study2_invitations.create_invites(conn, exp)
    with pytest.raises(core_errors.TrialError, match="すでに"):
        core_recruitment.close_recruitment(conn, exp, "buyer")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM recruitment_close")  # 取り消せない
    _next_phase(conn, started)  # 始めていた人は最後まで記録できる
    _finish(conn, started)
    assert trial.current_step(conn, started) == "done"
    page = research.get(f"/research/experiments/{exp}").text
    assert (
        "購入検討者の受付は" in page
        and 'action="/research/experiments/' + exp + '/invites"' not in page
    )
    assert (
        research.post(
            f"/research/experiments/{exp}/invites", data={"blocks": "1"}
        ).status_code
        == 303
    )
    client = TestClient(create_app(settings))
    assert "締め切りました" in client.post("/p", data={"code": unused}).text


def test_the_analysis_shows_the_comparison_only_after_closing(
    conn, settings, monkeypatch
):
    exp = _within_plan(conn)
    from datetime import UTC, datetime, timedelta

    clock = iter(
        range(10**6)
    )  # 課題時間が0秒にならないよう，記録の時刻を1回ごとに1秒進める
    start = datetime(2026, 11, 5, tzinfo=UTC)
    monkeypatch.setattr(
        db,
        "now",
        lambda: (
            (start + timedelta(seconds=next(clock)))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        ),
    )
    sid = _start(conn, exp, ["role", "free_text"])
    trial.mark_shown(conn, sid, 1)
    trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    _next_phase(conn, sid)
    trial.mark_shown(conn, sid, 2)
    trial.add_free_text(conn, sid, 2, "1回の充電で何分使えますか")
    _finish(conn, sid)
    research = TestClient(create_app(settings))
    before = research.get(f"/research/experiments/{exp}/analysis").text
    assert (
        "締め切ると，条件の比較を表示します" in before
        and "作成時間の中央値" not in before
    )
    assert (
        "分析の手順" in before
        and "phases.csv" in before
        and "analysis-time.csv" in before
    )
    assert (
        "h2.csv" not in before and "トピックだけ" not in before
    )  # 以前の第二の群の比較は出さない
    assert (
        "協議前の一致率" not in before and "1名だけ採点" not in before
    )  # 2名の採点の表示は新しい計画に出さない
    core_recruitment.close_recruitment(conn, exp, "buyer")
    after = research.get(f"/research/experiments/{exp}/analysis").text
    assert (
        "作成時間の中央値" in after
        and "購入検討者ごとの時間の比" in after
        and "完了した課題の割合" in after
    )
    # 必要な情報，回答時間，判断，補助指標は使用経験者を締め切るまで隠す
    assert after.count("締め切ると，条件の比較を表示します") == 4
    paired = scoring.paired(conn, exp)
    assert set(paired) == {"h4"} and paired["h4"]["n"] == 1


def test_scores_and_answer_invites_can_be_handled_from_the_screen(conn, settings):
    exp = _within_plan(conn)
    a = _start(conn, exp, ["role", "free_text"], first_slot=0)
    trial.set_buyer_detail(
        conn, a, 1, _mention(conn, a, 1, "モーターのうなり"), [], cases={}, forms=[]
    )
    _next_phase(conn, a)
    trial.add_free_text(conn, a, 2, "1回の充電で何分使えますか")
    _finish(conn, a)
    sheet = scoring.question_sheet(conn, exp, seed=0)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(sheet[0]))
    writer.writeheader()
    writer.writerows([{**r, "level": "none"} for r in sheet])
    research = TestClient(create_app(settings), follow_redirects=False)
    missing = research.post(
        f"/research/experiments/{exp}/scores",
        data={"unit": "question", "coder": ""},
        files={"file": ("a.csv", buffer.getvalue().encode("utf-8-sig"), "text/csv")},
    )
    assert "error=" in missing.headers["location"]
    done = research.post(
        f"/research/experiments/{exp}/scores",
        data={"unit": "question", "coder": "A"},
        files={"file": ("a.csv", buffer.getvalue().encode("utf-8-sig"), "text/csv")},
    )
    assert "done=" in done.headers["location"]
    assert scoring.progress(conn, exp, "question") == {
        "targets": len(sheet),
        "done": 0,
        "consensus": 0,
        "agreed": 0,
        "disagree": 0,
        "single": len(sheet),
        "unscored": 0,
        "coders": {"A": len(sheet)},
    }
    before = conn.execute("SELECT COUNT(*) AS n FROM answer_invite").fetchone()["n"]
    created = research.post(
        f"/research/experiments/{exp}/answer-invites", data={"slot": 0, "count": "2"}
    )
    assert created.status_code == 200 and created.text.count("<code>") == 2
    assert (
        conn.execute("SELECT COUNT(*) AS n FROM answer_invite").fetchone()["n"]
        == before + 2
    )
    bad = research.post(
        f"/research/experiments/{exp}/answer-invites", data={"slot": 0, "count": "x"}
    )
    assert "error=" in bad.headers["location"]
    core_recruitment.close_recruitment(conn, exp, "answer")
    with pytest.raises(core_errors.TrialError, match="締め切りました"):
        answer.create_answer_invite(conn, exp, slot_ord=0)


def test_owner_invites_closing_and_posted_judgments_from_the_screen(conn, settings):
    material_id = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])[
        "slots"
    ][0]["material_id"]
    exp = owner.create_owner_plan(
        conn, name="A1画面", material_id=material_id, conditions={}
    )
    research = TestClient(create_app(settings), follow_redirects=False)
    refused = research.post(
        f"/research/owner/{exp}/invites", data={"count": "1", "label": "大学"}
    )
    assert "error=" in refused.headers["location"]  # 募集の経路と筆者との関係は必須
    created = research.post(
        f"/research/owner/{exp}/invites",
        data={"count": "3", "label": "大学", "route": "学内の掲示", "relation": "no"},
    )
    assert created.text.count("<code>") == 3 and "学内の掲示" in created.text
    stored = conn.execute(
        "SELECT route, relation FROM owner_invite WHERE experiment_id = ?", (exp,)
    )
    assert {(r["route"], r["relation"]) for r in stored} == {("学内の掲示", "no")}
    code = re.search(r"<code>([^<]+)</code>", created.text).group(1)
    page = research.get(f"/research/owner/{exp}").text
    assert "A1を分析する" in page and "締め切ると，条件の比較を表示します" in page
    posted = "mention,review,label\np1m4,レビュー2,same\n"
    research.post(
        f"/research/owner/{exp}/posted",
        data={"coder": "A"},
        files={"file": ("p.csv", posted.encode("utf-8"), "text/csv")},
    )
    assert (
        conn.execute("SELECT COUNT(*) AS n FROM posted_judgment").fetchone()["n"] == 1
    )
    research.post(f"/research/owner/{exp}/close", data={"confirm": "1"})
    with pytest.raises(core_errors.TrialError, match="締め切りました"):
        owner.start_owner_session(conn, code)
    assert "情報が得られた記述" in research.get(f"/research/owner/{exp}").text


def test_the_logic_of_each_study_is_visible_beside_the_procedure(conn, settings):
    from review_study.web import logic

    exp = _within_plan(conn)
    research = TestClient(create_app(settings))
    design = research.get("/research/design").text
    for _, title in logic.COLUMNS:
        assert title in design
    assert (
        "docs/supplements/study2-analysis.md" in design
        and "docs/supplements/study1.md" in design
    )
    assert f"/research/experiments/{exp}" in design
    page = research.get(f"/research/experiments/{exp}").text
    assert (
        "研究の設計" in page and "購入検討者：完了 0人" in page and "回答枠：" in page
    )
    assert "購入検討者を締め切ると表示する" in page


# --- 以前の第二の群（g2）の記録 --------------------------------------------------


def test_legacy_second_group_records_still_open_but_are_left_out_of_the_analysis(
    conn, settings, tmp_path
):
    from review_study.privacy import export

    exp = _within_plan(conn, inference="model")
    arm = conn.execute(
        "SELECT id FROM arm WHERE experiment_id = ? AND method = 'role'", (exp,)
    ).fetchone()["id"]
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_invite",
            {
                "id": "tiv_legacy",
                "code_hash": study2_invitations._code_hash("legacy-g2"),
                "experiment_id": exp,
                "arm_id": arm,
                "first_slot": 0,
                "stratum": "g2",
                "seq": 1,
                "label": "g2-001",
                "reusable": 0,
                "created_at": db.now(),
                "grp": "g2",
                "conditions": db.jdump(["role_blind", "role"]),
            },
        )
    legacy = study2_invitations.start_session(conn, "legacy-g2")["id"]
    trial.complete_intro(conn, legacy)
    chat = ScriptedChat(lambda system, user: GOOD)
    caller = StructuredCaller(conn, settings, chat)
    trial.set_buyer_detail(
        conn,
        legacy,
        1,
        _mention(conn, legacy, 1, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    trial.set_buyer_detail(
        conn,
        legacy,
        1,
        _mention(conn, legacy, 1, "カタカタ"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    # 始めていた以前の相は，指定情報を加えない入力のまま続けられ，保存済みの出力を使い回さない
    assert (
        len(chat.calls) == 2
        and chat.calls[0][1] == chat.calls[1][1]
        and "指定した記述: 指定なし" in chat.calls[0][1]
    )
    _next_phase(conn, legacy)
    _finish(conn, legacy)
    current = _start(conn, exp, ["role", "free_text"])
    _next_phase(conn, current)
    _finish(conn, current)

    assert {r["id"] for r in scoring.within_sessions(conn, exp)} == {current}
    assert {r["session_id"] for r in scoring.phase_rows(conn, exp)} == {current}
    assert all(u["session_id"] == current for u in scoring.question_units(conn, exp))
    assert not conn.execute(
        "SELECT 1 FROM answer_frame WHERE invite_id = 'tiv_legacy'"
    ).fetchone()
    research = TestClient(create_app(settings))
    page = research.get(f"/research/experiments/{exp}")
    assert (
        page.status_code == 200
        and "指定箇所を入力しない（以前の第二の群）" in page.text
    )
    assert research.get(f"/research/sessions/{legacy}").status_code == 200
    core_recruitment.close_recruitment(conn, exp, "buyer")
    core_recruitment.close_recruitment(conn, exp, "answer")
    assert research.get(f"/research/experiments/{exp}/analysis").status_code == 200
    scoring.import_rubric(
        conn,
        exp,
        [
            {**r, "required": "必須情報", "examples": "例"}
            for r in scoring.rubric_rows(conn, exp)
        ],
    )
    scoring.freeze_rubric(
        conn, exp
    )  # 回答の採点表は必須情報と採点の例を固定した後に出す
    for name in scoring.TABLES:
        assert (
            research.get(f"/research/experiments/{exp}/{name}.csv").status_code == 200
        )
    bundle = export.export_bundle(conn, tmp_path / "bundle.zip")
    assert bundle.exists()
