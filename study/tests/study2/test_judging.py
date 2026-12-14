"""筆者1人の判定と採点，購入検討者への回答の提示（S10.7．表4のA3，E1，E2，F1，D88(4)，D90，D92）.

投稿済みのレビューの集計の判定表（原文を伏せない，回ごとに無作為な順，1回目を伏せた2回目，一致率とκ係数，
決め直し），回答の採点（必須情報と採点の例の固定より前は取り込まない，2回目と決め直し），質問の適切さ
（対応づけとは別の判定表，最初の質問と後から確定した質問の区別），購入検討者への回答の提示（研究者が開閉する，
示した件数と回収した件数，参加者に研究の用語を出さない）を確かめる．
"""

from __future__ import annotations

import csv
import json
import re

import pytest
from fastapi.testclient import TestClient
from support.common import map_questions
from support.judging import _fill, _two_buyers
from support.mapping import _rule, _within_plan

from review_study import cli
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.demo import setup as demo
from review_study.legacy import analysis
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scoring, survey
from review_study.web.app import create_app

# --- 共通 --------------------------------------------------------------------------


def _answered(conn, exp: str) -> dict[str, str]:
    """対応づけを終え，使用経験者が回答した状態．商品2の「ごみ捨て」の質問は回答しない（辞退）."""
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    for slot in (0, 0, 1):
        sid = answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=slot)
        )["id"]
        for item in answer.queue(conn, sid):
            if "ごみ捨て" in item["text"]:
                answer.decline(conn, sid, item["id"])
            else:
                answer.save_answer(
                    conn,
                    sid,
                    item["id"],
                    gate="can",
                    text=f"回答：{item['text'][:6]}は気にならない",
                )
        answer.finish(conn, sid)
    return made


# --- A3：投稿済みのレビューの集計 -------------------------------------------------------


def _material(conn) -> str:
    return study2_planning.plan(conn, demo.setup(conn)["experiment_id"])["slots"][0][
        "material_id"
    ]


def test_posted_sheet_lists_same_attribute_statements_of_other_reviews_unblinded_and_reshuffled(
    conn,
):
    material_id = _material(conn)
    units = study1_posted.posted_units(conn, material_id)
    target = [u for u in units if u["mention"] == "p1m4"]  # モーターの音（レビュー3）
    assert sorted(u["review"] for u in target) == [
        "レビュー2",
        "レビュー4",
    ]  # 対象の言及を含むレビュー3は除く
    review4 = next(u for u in target if u["review"] == "レビュー4")
    assert review4["candidates"] == "p1m6" and "カタカタ" in review4["statements"]
    assert (
        "モーターのうなり" in review4["mention_text"] and review4["claim"]
    )  # 原文と記述の内容を表す文は伏せない
    adopted = {
        k
        for k, c in owner.mention_choices(conn, material_id).items()
        if c["decision"] == "adopted"
    }
    assert {u["mention_id"] for u in units} <= adopted  # 対象は採用した言及だけ
    first = study1_posted.posted_sheet(conn, material_id, "1")
    assert first == study1_posted.posted_sheet(conn, material_id, "1") and len(
        first
    ) == len(units)
    assert set(first[0]) == {
        "pass",
        "mention",
        "topic",
        "mention_text",
        "claim",
        "review",
        "candidates",
        "statements",
        "label",
    }
    second = study1_posted.posted_sheet(conn, material_id, "2")
    key = lambda r: (r["mention"], r["review"])  # noqa: E731
    assert sorted(map(key, first)) == sorted(map(key, second)) and list(
        map(key, first)
    ) != list(map(key, second))
    # 対象の言及ごとにまとめて並べる（判定者が一つの経験を続けて判定できる）
    order = [r["mention"] for r in first]
    assert all(
        order.index(m) + order.count(m) - 1 == len(order) - 1 - order[::-1].index(m)
        for m in set(order)
    )


def test_posted_passes_give_agreement_kappa_and_only_settled_labels_are_counted(
    conn, settings, tmp_path, capsys
):
    material_id = _material(conn)
    exp = owner.create_owner_plan(
        conn, name="A1判定", material_id=material_id, conditions={}
    )
    first = study1_posted.posted_sheet(conn, material_id, "1")

    def rule(row):
        if row["mention"] == "p1m4":
            return "same" if row["review"] == "レビュー2" else "different"
        return "unrelated"

    def second(row):  # 2回目はレビュー4だけ判定が異なる
        return (
            "undecidable"
            if (row["mention"], row["review"]) == ("p1m4", "レビュー4")
            else rule(row)
        )

    with pytest.raises(core_errors.TrialError, match="1回目の判定がない"):
        study1_posted.import_posted_pass(
            conn,
            material_id,
            "2",
            _fill(
                study1_posted.posted_sheet(conn, material_id, "2")[:1], "label", rule
            ),
        )
    with pytest.raises(core_errors.TrialError, match="判定の対象ではない組"):
        study1_posted.import_posted_pass(
            conn,
            material_id,
            "1",
            [{"mention": "p1m4", "review": "レビュー5", "label": "same"}],
        )
    with pytest.raises(core_errors.TrialError, match="label は"):
        study1_posted.import_posted_pass(
            conn, material_id, "1", [{**first[0], "label": "yes"}]
        )
    with pytest.raises(core_errors.TrialError, match="1回目の判定表の行を 2 として"):
        study1_posted.import_posted_pass(
            conn, material_id, "2", [{**first[0], "label": "same"}]
        )
    # CLI：判定表を書き出し，記入して取り込む
    out = tmp_path / "p1.csv"
    db_arg = ["--db", str(settings.db_path)]
    assert (
        cli.main(
            [
                *db_arg,
                "owner",
                "posted-table",
                "--material",
                material_id,
                "--name",
                "posted-sheet-1",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    filled = tmp_path / "p1-filled.csv"
    with open(filled, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(_fill(rows, "label", rule))
    capsys.readouterr()
    assert (
        cli.main([*db_arg, "owner", "posted", "--material", material_id, str(filled)])
        == 2
    )  # --pass か --coder が要る
    assert (
        cli.main(
            [
                *db_arg,
                "owner",
                "posted",
                "--material",
                material_id,
                "--pass",
                "1",
                str(filled),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["saved"] == len(first)
    pending = next(
        m
        for m in owner.a1_analysis(conn, exp)["mentions"]
        if m["mention_key"] == "p1m4"
    )
    assert (
        pending["posted_pending"] == 2 and pending["posted_same"] == 0
    )  # 2回目の前は数えない
    study1_posted.import_posted_pass(
        conn,
        material_id,
        "2",
        _fill(study1_posted.posted_sheet(conn, material_id, "2"), "label", second),
    )

    agreement = study1_posted.posted_agreement(conn, material_id)
    keys = sorted(first, key=lambda r: (r["mention"], r["review"]))
    a, b = [rule(r) for r in keys], [second(r) for r in keys]
    expected = analysis.cohen_kappa(a, b, labels=tuple(sorted(set(a) | set(b))))
    assert (
        agreement["mode"] == "single"
        and agreement["pairs"] == len(first)
        and agreement["agree"] == len(first) - 1
    )
    assert agreement["percent"] == round(
        (len(first) - 1) / len(first), 4
    ) and agreement["kappa"] == round(expected, 4)
    assert agreement["pending"] == 1 and agreement["unresolved"] == 1
    row = next(
        m
        for m in owner.a1_analysis(conn, exp)["mentions"]
        if m["mention_key"] == "p1m4"
    )
    assert (row["posted_same"], row["posted_different"], row["posted_pending"]) == (
        1,
        0,
        1,
    )
    final = study1_posted.posted_disagreements(conn, material_id)
    assert [(r["mention"], r["review"], r["pass1"], r["pass2"]) for r in final] == [
        ("p1m4", "レビュー4", "different", "undecidable")
    ]
    with pytest.raises(core_errors.TrialError, match="判定が異なった対象だけ"):
        study1_posted.import_posted_pass(
            conn, material_id, "final", [{**first[0], "pass": "final", "label": "same"}]
        )
    study1_posted.import_posted_pass(
        conn, material_id, "final", [{**final[0], "label": "異なる経験"}]
    )  # 日本語の名前も受け付ける
    assert study1_posted.posted_agreement(conn, material_id)["ready"]
    row = next(
        m
        for m in owner.a1_analysis(conn, exp)["mentions"]
        if m["mention_key"] == "p1m4"
    )
    assert (
        row["posted_same"],
        row["posted_different"],
        row["posted_pending"],
        row["posted_share"],
    ) == (1, 1, 0, 0.5)
    other = next(
        m
        for m in owner.a1_analysis(conn, exp)["mentions"]
        if m["mention_key"] == "p1m1"
    )
    assert (
        other["posted_unrelated"] > 0
        and other["posted_same"]
        + other["posted_different"]
        + other["posted_undecidable"]
        == 0
    )
    records = {
        (r["mention"], r["review"]): r
        for r in study1_posted.posted_records(conn, material_id)
    }
    assert (
        records[("p1m4", "レビュー4")]["status"] == "resolved"
        and records[("p1m4", "レビュー4")]["label"] == "different"
    )
    # 筆者1人の判定を取り込んだ商品に，以前の2名の判定は混ぜない
    with pytest.raises(core_errors.TrialError, match="筆者1人の判定"):
        study1_posted.import_posted(
            conn,
            material_id,
            [{"mention": "p1m4", "review": "レビュー2", "label": "same"}],
            coder="A",
        )


def test_the_owner_screen_offers_the_single_judge_sheets_and_imports_a_pass(
    conn, settings
):
    material_id = _material(conn)
    exp = owner.create_owner_plan(
        conn, name="A1画面の判定", material_id=material_id, conditions={}
    )
    research = TestClient(create_app(settings), follow_redirects=False)
    page = research.get(f"/research/owner/{exp}").text
    assert (
        "posted-sheet-1.csv" in page
        and "2回目の判定表" in page
        and "κ係数" in page
        and "2名が判定した対応" not in page
    )
    for name, (_, columns) in study1_posted.POSTED_TABLES.items():
        response = research.get(f"/research/owner/{exp}/{name}.csv")
        assert response.status_code == 200 and response.text.lstrip("﻿").startswith(
            columns[0]
        )
    sheet = research.get(f"/research/owner/{exp}/posted-sheet-1.csv").text.lstrip("﻿")
    rows = list(csv.DictReader(sheet.splitlines()))
    body = "\n".join(
        [
            ",".join(rows[0]),
            *[
                ",".join(f'"{v}"' for v in {**r, "label": "same"}.values())
                for r in rows
            ],
        ]
    )
    done = research.post(
        f"/research/owner/{exp}/posted",
        data={"pass": "1"},
        files={"file": ("p.csv", body.encode("utf-8"), "text/csv")},
    )
    assert "done=" in done.headers["location"]
    assert conn.execute("SELECT COUNT(*) AS n FROM posted_pass").fetchone()["n"] == len(
        rows
    )


# --- E1：回答の採点と必須情報の固定 ---------------------------------------------------------


def test_answer_scores_are_refused_until_the_rubric_is_frozen_and_the_freeze_is_recorded(
    conn, clock
):
    exp = _within_plan(conn)
    _answered(conn, exp)
    units = scoring.answer_units(conn, exp)
    assert len(units) == 3  # 回答した3件（辞退した質問は採点しない）
    row = {
        "answer_id": units[0]["answer_id"],
        "need_id": units[0]["need_id"],
        "level": "match",
    }
    with pytest.raises(scoring.RubricNotFrozen, match="固定していない"):
        scoring.import_answer_scores(conn, exp, "1", [row])
    with pytest.raises(scoring.RubricNotFrozen):
        scoring.answer_score_sheet(conn, exp, "1")
    with pytest.raises(core_errors.TrialError, match="2回採点する"):
        scoring.import_scores(
            conn, exp, coder="A", unit="answer", rows=[row]
        )  # 2名の採点は以前の計画だけ
    with pytest.raises(
        core_errors.TrialError, match="登録されていない知りたい情報がある：商品1のn2"
    ):
        scoring.freeze_rubric(conn, exp)
    template = scoring.rubric_rows(conn, exp)
    assert len(template) == 7 and all(
        r["required"] == "" and r["frozen_at"] == "" for r in template
    )
    with pytest.raises(core_errors.TrialError, match="両方を書く"):
        scoring.import_rubric(conn, exp, [{**template[0], "required": "寝室での音"}])
    filled = [
        {
            **r,
            "required": f"{r['need']}についての答え",
            "examples": "一致：…／一部：…／含まない：…",
        }
        for r in template
    ]
    assert scoring.import_rubric(conn, exp, filled) == 7
    assert scoring.import_rubric(conn, exp, filled) == 0  # 同じ内容は保存しない
    record = scoring.freeze_rubric(conn, exp, note="採点の前")
    assert record["needs"] == 7 and record["frozen_at"] and len(record["digest"]) > 10
    assert scoring.rubric_frozen(conn, exp)["frozen_at"] == record["frozen_at"]
    assert {r["frozen_at"] for r in scoring.rubric_rows(conn, exp)} == {
        record["frozen_at"]
    }
    with pytest.raises(core_errors.TrialError, match="固定した後は登録し直さない"):
        scoring.import_rubric(conn, exp, [{**filled[0], "required": "変更"}])
    with pytest.raises(core_errors.TrialError, match="すでに固定した"):
        scoring.freeze_rubric(conn, exp)
    assert (
        scoring.import_answer_scores(conn, exp, "1", [row]) == 1
    )  # 固定した後は取り込む
    assert scoring.answer_agreement(conn, exp)["frozen_at"] == record["frozen_at"]


def test_answer_scoring_uses_two_blind_passes_kappa_and_resolution(
    conn, clock, settings, tmp_path, capsys
):
    exp = _within_plan(conn)
    made = _answered(conn, exp)
    rows = [
        {**r, "required": "必須情報", "examples": "例"}
        for r in scoring.rubric_rows(conn, exp)
    ]
    scoring.import_rubric(conn, exp, rows)
    assert (
        cli.main(
            ["--db", str(settings.db_path), "score", "freeze", "--experiment", exp]
        )
        == 0
    )
    first = scoring.answer_score_sheet(conn, exp, "1")
    assert first == scoring.answer_score_sheet(conn, exp, "1")
    assert set(first[0]) == set(scoring.TABLES["answer-sheet-1"][1])
    joined = json.dumps(first, ensure_ascii=False)
    for hidden in ("free_text", "role", "confirmed", "own_text", made["a"], made["b"]):
        assert hidden not in joined  # 方式名，購入検討者，作成の履歴は出さない
    assert {r["required"] for r in first} == {"必須情報"} and {
        r["examples"] for r in first
    } == {"例"}
    second = scoring.answer_score_sheet(conn, exp, "2")
    assert sorted(r["answer_id"] for r in second) == sorted(
        r["answer_id"] for r in first
    )
    assert [r["answer_id"] for r in second] != [
        r["answer_id"] for r in first
    ]  # 順序を改める

    def rule(row):
        return "match" if "ポンプ" in row["need"] else "partial"

    def again(row):  # 2回目はモーターのうなりの一つだけ採点が異なる
        return (
            "none"
            if row["answer_id"]
            == sorted(r["answer_id"] for r in first if "うなり" in r["need"])[0]
            else rule(row)
        )

    with pytest.raises(
        core_errors.TrialError, match="1回目の採点がない|1回目の判定がない"
    ):
        scoring.import_answer_scores(conn, exp, "2", _fill(second[:1], "level", rule))
    with pytest.raises(core_errors.TrialError, match="採点の対象ではない"):
        scoring.import_answer_scores(
            conn, exp, "1", [{**first[0], "answer_id": "ans_x", "level": "match"}]
        )
    out = tmp_path / "a1.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(first[0]))
        writer.writeheader()
        writer.writerows(_fill(first, "level", rule))
    capsys.readouterr()
    assert (
        cli.main(
            [
                "--db",
                str(settings.db_path),
                "score",
                "answers",
                "--experiment",
                exp,
                "--pass",
                "1",
                str(out),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["saved"] == 3
    statuses = {
        f["status"]
        for f in scoring.frame_rows(conn, exp)
        if f["answer_id"] and f["gate"] == "can"
    }
    assert statuses == {"answer_unscored"}  # 1回目だけでは確定しない
    scoring.import_answer_scores(conn, exp, "2", _fill(second, "level", again))
    m = scoring.answer_agreement(conn, exp)
    keys = sorted(first, key=lambda r: (r["answer_id"], r["need_id"]))
    a, b = [rule(r) for r in keys], [again(r) for r in keys]
    expected = analysis.cohen_kappa(a, b, labels=tuple(sorted(set(a) | set(b))))
    assert (
        m["pairs"] == 3
        and m["agree"] == 2
        and m["percent"] == round(2 / 3, 4)
        and m["kappa"] == round(expected, 4)
    )
    assert (
        m["binary_percent"] == 1.0 and not m["ready"] and m["unresolved"] == 1
    )  # partial と none は二値では同じ
    assert scoring.summary(conn, exp)["answer_scores"] == m
    final = scoring.answer_score_disagreements(conn, exp)
    assert len(final) == 1 and (final[0]["pass1"], final[0]["pass2"]) == (
        "partial",
        "none",
    )
    scoring.import_answer_scores(conn, exp, "final", [{**final[0], "level": "none"}])
    assert scoring.answer_agreement(conn, exp)["ready"]
    frames = [
        f
        for f in scoring.frame_rows(conn, exp)
        if f["answer_id"] and f["gate"] == "can"
    ]
    assert sorted(f["status"] for f in frames) == ["answer_none", "partial", "success"]
    records = {r["answer_id"]: r for r in scoring.answer_score_rows(conn, exp)}
    assert (
        records[final[0]["answer_id"]]["status"] == "resolved"
        and records[final[0]["answer_id"]]["condition"] in study2_design.WITHIN_PAIR
    )


# --- E2：質問の適切さ -----------------------------------------------------------------


def test_adequacy_is_judged_on_a_separate_blind_sheet_and_distinguishes_first_and_later_questions(
    conn, clock, settings
):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    assert scoring.adequacy_sheet(conn, exp) == []  # 対応づけが確定するまで対象はない
    map_questions(conn, exp, _rule(made))
    sheet = scoring.adequacy_sheet(conn, exp)
    assert sheet == scoring.adequacy_sheet(conn, exp)
    assert len(sheet) == 5 and "色は何色ですか" not in {
        r["question"] for r in sheet
    }  # どれにも対応しない質問は除く
    assert set(sheet[0]) == set(scoring.TABLES["adequacy-sheet"][1])
    joined = json.dumps(sheet, ensure_ascii=False)
    for hidden in ("free_text", "role", "sent", made["a"], made["b"]):
        assert hidden not in joined  # 方式名，購入検討者，回したかどうかは出さない
    verdict = {
        "寝ているとき，モーターの音は気になりますか": "no",  # 最初に確定し，回した質問
        "モーターのうなりはどのくらいですか": "yes",  # 後から確定した質問
        made["motor"]: "はい",
        "ごみ捨てはどうですか": "no",
    }
    with pytest.raises(core_errors.TrialError, match="yes か no"):
        scoring.import_adequacy(conn, exp, [{**sheet[0], "adequate": "maybe"}])
    with pytest.raises(core_errors.TrialError, match="組ではない"):
        scoring.import_adequacy(
            conn, exp, [{**sheet[0], "need_id": "snd_x", "adequate": "yes"}]
        )
    assert (
        scoring.import_adequacy(
            conn,
            exp,
            _fill(sheet, "adequate", lambda r: verdict.get(r["question"], "")),
        )
        == 4
    )
    rows = {
        (r["session_id"], r["phase"], r["need_key"]): r
        for r in scoring.adequacy_rows(conn, exp)
    }
    a_n2 = rows[(made["a"], 1, "n2")]
    assert (
        a_n2["mapped_questions"],
        a_n2["first_adequate"],
        a_n2["later_adequate"],
        a_n2["adequacy_class"],
    ) == (2, 0, 1, "later_only")
    assert rows[(made["b"], 1, "n2")]["adequacy_class"] == "first"
    assert (
        rows[(made["b"], 2, "n4")]["adequacy_class"] == "none"
    )  # 対応づけた質問を「表していない」と判定してよい
    assert (
        rows[(made["a"], 2, "n2")]["adequacy_class"] == "pending"
        and rows[(made["a"], 2, "n2")]["unjudged"] == 1
    )
    assert rows[(made["a"], 1, "n3")]["adequacy_class"] == "no_question"
    # 適切さの判定は，対応づけと回す質問を変えない
    sent = {r["question"]: r["sent"] for r in scoring.mapping_rows(conn, exp)}
    assert (
        sent["寝ているとき，モーターの音は気になりますか"] == 1
        and sent["ごみ捨てはどうですか"] == 1
    )
    research = TestClient(create_app(settings))
    page = research.get(f"/research/experiments/{exp}").text
    assert "質問の適切さを判定する" in page and "adequacy-sheet.csv" in page
    assert (
        research.get(f"/research/experiments/{exp}/adequacy.csv")
        .text.lstrip("﻿")
        .startswith("session_id")
    )


# --- F1：購入検討者への回答の提示 ---------------------------------------------------------

RESEARCH_TERMS = (
    "知りたい情報",
    "商品属性",
    "記述箇所",
    "方式",
    "回答枠",
    "シナリオ",
    "採点",
    "free_text",
    "role",
    "frame",
)


def test_buyers_see_their_answers_only_while_the_survey_is_open_and_judgments_are_counted(
    conn, clock, settings
):
    exp = _within_plan(conn)
    made = _answered(conn, exp)
    app = create_app(settings)
    research = TestClient(app, follow_redirects=False)
    refused = research.post(
        f"/research/experiments/{exp}/survey", data={"action": "open"}
    )
    assert (
        "error=" in refused.headers["location"]
    )  # 使用経験者の受付を締め切る前は開けない
    with pytest.raises(core_errors.TrialError, match="締め切ってから"):
        survey.open_survey(conn, exp)
    buyer = TestClient(app)
    assert buyer.get("/f/survey").status_code == 403  # 招待コードで始める
    assert "招待コードが見つかりません" in buyer.post("/f", data={"code": "nope"}).text
    start = buyer.get("/f").text
    assert "実験に参加したときの招待コード" in start
    page = buyer.post("/f", data={"code": made["code_a"]}).text
    assert "現在は受け付けていません" in page  # 開く前
    assert (
        conn.execute("SELECT COUNT(*) AS n FROM buyer_feedback_event").fetchone()["n"]
        == 0
    )

    from review_study.privacy import answer_review

    answer_review.import_rows(
        conn,
        exp,
        [{**r, "personal_info": "no"} for r in answer_review.sheet(conn, exp)],
    )
    core_recruitment.close_recruitment(conn, exp, "answer")
    opened = research.post(
        f"/research/experiments/{exp}/survey", data={"action": "open"}
    )
    assert (
        "done=" in opened.headers["location"] and survey.survey_state(conn, exp)["open"]
    )
    page = buyer.get("/f/survey").text
    assert "質問への回答のご確認" in page and "全部で 2 件" in page
    assert "寝室で寝ているあいだつけたままにしたとき" in page  # 課題の文の行
    assert (
        "寝ているとき，モーターの音は気になりますか" in page and made["pump"] in page
    )  # 本人が送った質問
    assert "回答：" in page  # 使っている人の回答
    for label in survey.JUDGMENTS.values():
        assert label in page
    text = re.sub(r"<[^>]+>", " ", page)
    text = re.sub(r'name="j_[^"]+"', "", text)
    for term in RESEARCH_TERMS:
        assert term not in text, term
    assert "ごみ捨て" not in page  # 回答しなかった質問は示さない
    shown = conn.execute(
        "SELECT payload FROM buyer_feedback_event WHERE session_id = ? AND name = 'shown'",
        (made["a"],),
    ).fetchall()
    assert len(shown) == 1 and len(json.loads(shown[0]["payload"])["frames"]) == 2
    frames = list(
        dict.fromkeys(re.findall(r'name="j_([^"]+)"', page))
    )  # 選択肢は回答ごとに三つ
    assert len(frames) == 2
    partial = buyer.post(
        "/f/survey", data={f"j_{frames[0]}": "obtained"}, follow_redirects=True
    )
    assert (
        "すべての回答について" in partial.text
        and conn.execute("SELECT COUNT(*) AS n FROM buyer_feedback").fetchone()["n"]
        == 0
    )
    done = buyer.post(
        "/f/survey",
        data={f"j_{frames[0]}": "obtained", f"j_{frames[1]}": "partial"},
        follow_redirects=True,
    )
    assert "ご協力ありがとうございました" in done.text
    assert (
        "ご協力ありがとうございました"
        in buyer.get("/f/survey", follow_redirects=True).text
    )  # 送信した後はもう一度選ばない
    buyer.get("/f/survey")
    assert (
        conn.execute(
            "SELECT COUNT(*) AS n FROM buyer_feedback_event WHERE name = 'shown'"
        ).fetchone()["n"]
        == 1
    )

    summary = survey.feedback_summary(conn, exp)
    assert (
        summary["total"]["eligible"] == 3
        and summary["total"]["shown"] == 2
        and summary["total"]["judged"] == 2
    )
    assert summary["by_method"]["free_text"] == {
        "eligible": 1,
        "shown": 1,
        "judged": 1,
        "obtained": 1,
    }
    assert summary["by_method"]["role"] == {
        "eligible": 2,
        "shown": 1,
        "judged": 1,
        "partial": 1,
    }
    buyers = {b["session_id"]: b for b in summary["buyers"]}
    assert (buyers[made["a"]]["shown"], buyers[made["a"]]["judged"]) == (2, 2)
    assert (
        buyers[made["b"]]["eligible"],
        buyers[made["b"]]["shown"],
        buyers[made["b"]]["judged"],
    ) == (1, 0, 0)
    rows = scoring.table(conn, exp, "feedback")[1]
    assert {r["judgment"] for r in rows if r["session_id"] == made["a"]} == {
        "obtained",
        "partial",
    }
    assert all(r["judged_at"] for r in rows if r["judgment"])
    csv_text = research.get(f"/research/experiments/{exp}/feedback.csv").text
    assert csv_text.lstrip("﻿").startswith("session_id") and "obtained" in csv_text
    page = research.get(f"/research/experiments/{exp}").text
    assert "購入検討者に回答を示す" in page and "アンケートを閉じる" in page

    closed = research.post(
        f"/research/experiments/{exp}/survey", data={"action": "close"}
    )
    assert (
        "done=" in closed.headers["location"]
        and not survey.survey_state(conn, exp)["open"]
    )
    other = TestClient(app)
    assert (
        "現在は受け付けていません"
        in other.post("/f", data={"code": made["code_b"]}, follow_redirects=True).text
    )
    with pytest.raises(survey.SurveyClosed):
        survey.save(conn, study2_invitations.get_session(conn, made["b"]), {})


# --- 画面とデモ ----------------------------------------------------------------------


def test_the_research_screen_shows_the_single_judge_scoring_steps_and_the_demo_rubric(
    conn, settings
):
    result = demo.setup(conn)
    exp = result["within_experiment_id"]
    rubric = scoring.rubric_rows(conn, exp)
    assert (
        rubric
        and all(r["required"] and r["examples"] for r in rubric)
        and not scoring.rubric_frozen(conn, exp)
    )
    research = TestClient(create_app(settings), follow_redirects=False)
    page = research.get(f"/research/experiments/{exp}").text
    assert (
        "必須情報の登録表" in page
        and "固定する" in page
        and "answer-sheet-1.csv" not in page
    )
    assert (
        research.get(f"/research/experiments/{exp}/answer-sheet-1.csv").status_code
        == 404
    )  # 固定する前は出さない
    refused = research.post(f"/research/experiments/{exp}/rubric/freeze", data={})
    assert "error=" in refused.headers["location"]
    frozen = research.post(
        f"/research/experiments/{exp}/rubric/freeze", data={"confirm": "1"}
    )
    assert "done=" in frozen.headers["location"] and scoring.rubric_frozen(conn, exp)
    page = research.get(f"/research/experiments/{exp}").text
    assert "answer-sheet-1.csv" in page and "に固定しました" in page
    for name in (
        "rubric",
        "answer-sheet-1",
        "answer-sheet-2",
        "answer-final",
        "answer-scores",
        "adequacy-sheet",
        "adequacy",
        "feedback",
    ):
        response = research.get(f"/research/experiments/{exp}/{name}.csv")
        assert response.status_code == 200 and response.text.lstrip("﻿").startswith(
            scoring.TABLES[name][1][0]
        )
    demo.setup(conn)  # 作り直しても登録は増えない
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM need_rubric WHERE experiment_id = ?", (exp,)
    ).fetchone()["n"] == len(rubric)


# --- 版17からの移行 -----------------------------------------------------------------


NEW_TABLES = (
    "posted_pass",
    "need_rubric",
    "rubric_freeze",
    "answer_judgment",
    "question_adequacy",
    "buyer_survey",
    "buyer_feedback",
    "buyer_feedback_event",
)


def test_a_version_17_database_opens_with_the_new_tables_and_legacy_posted_judgments_keep_the_old_rule(
    tmp_path,
):
    import sqlite3

    from review_study.core import db

    path = tmp_path / "v17.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA
    for table in NEW_TABLES:
        schema = re.sub(
            rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", "", schema, flags=re.S
        )
        schema = re.sub(
            rf"CREATE INDEX IF NOT EXISTS {table}_\w+ ON {table}\(.*?\);", "", schema
        )
    old.executescript(schema)
    assert not {
        r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    } & set(NEW_TABLES)
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '17')")
    old.execute(
        "INSERT INTO experiment(id, name, note, created_at) VALUES('exp_old', '旧', '', 'now')"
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
    assert (
        conn.execute("SELECT name FROM experiment WHERE id = 'exp_old'").fetchone()[0]
        == "旧"
    )
    triggers = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    for table in NEW_TABLES:
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert {
            f"{table}_no_update",
            f"{table}_no_delete",
        } <= triggers  # 新しい表も書き換え不可
    # 2名の判定だけがある商品は以前の規則（協議）で読む
    material_id = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])[
        "slots"
    ][0]["material_id"]
    study1_posted.import_posted(
        conn,
        material_id,
        [{"mention": "p1m4", "review": "レビュー2", "label": "same"}],
        coder="A",
    )
    study1_posted.import_posted(
        conn,
        material_id,
        [{"mention": "p1m4", "review": "レビュー2", "label": "same"}],
        coder="B",
    )
    assert study1_posted.posted_mode(conn, material_id) == "legacy"
    assert study1_posted.posted_agreement(conn, material_id)["label_agreement"] == 1.0
    assert [
        p["label"]
        for p in study1_posted.posted_consolidated(conn, material_id).values()
    ] == ["same"]
    conn.close()
