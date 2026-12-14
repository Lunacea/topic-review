"""質問と知りたい情報の対応づけ（S10.6．表4のD1〜D3，D84(4)，D90，D92）.

知りたい情報が商品属性を持ち，一つの商品の中で重ならないこと，方式名と履歴を伏せた判定表を回ごとに
異なる順で書き出すこと，1回目と2回目の一致率とκ係数，食い違いを決め直すまで割り当てないこと，
一つの知りたい情報には最初に確定した質問だけを回すこと，どれにも対応しない質問は回さないこと，
質問のない知りたい情報を分析に残すこと，制限時間で終えた相の確定した質問も対象にすることを確かめる．
"""

from __future__ import annotations

import csv
import json

import pytest
from support.common import map_questions
from support.mapping import (
    _detail,
    _finish,
    _mention,
    _next_phase,
    _rule,
    _slots,
    _start,
    _within_plan,
)

from review_study import cli
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.legacy import analysis
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial


def _buyers(conn, exp: str) -> dict[str, str]:
    """二人の購入検討者の質問．商品1（ホワイトノイズ）の n2 はモーターの音，商品2（口腔洗浄器）の n2 は音の大きさ，n3 は電池.

    A は前半（商品1）が自由記述で，同じ知りたい情報（n2）の質問を二つと，どれにも対応しない質問を書く．
    B は前半（商品1）が提案の方式で，同じ知りたい情報（n2）の質問を確定する．
    """
    a = _start(conn, exp, ["free_text", "role"])
    trial.add_free_text(conn, a, 1, "寝ているとき，モーターの音は気になりますか")
    trial.add_free_text(conn, a, 1, "モーターのうなりはどのくらいですか")
    trial.add_free_text(conn, a, 1, "色は何色ですか")
    _next_phase(conn, a)
    pump = _detail(conn, a, 2, "ポンプの音")
    _finish(conn, a)
    b = _start(conn, exp, ["role", "free_text"])
    motor = _detail(conn, b, 1, "モーターのうなり")
    _next_phase(conn, b)
    trial.add_free_text(
        conn, b, 2, "ごみ捨てはどうですか"
    )  # 必要な情報を十分に表していない質問も対応づける
    _finish(conn, b)
    return {"a": a, "b": b, "pump": pump, "motor": motor}


# --- D1：知りたい情報の商品属性 ------------------------------------------------------


def test_plans_require_an_attribute_per_item_and_different_attributes_within_a_product(
    conn,
):
    slots = _slots(conn)
    assert [
        n["topic"]
        for n in study2_scenarios.load_scenario(conn, slots[0].scenario_id)["needs"]
        if n["kind"] in study2_design.FRAME_KINDS
    ] == ["モーターの音", "長く使ったとき", "手入れ", "タイマー"]
    data = demo.demo_data()["scenarios"]["amazon2023-B08XQ8S6ZM"]

    def variant(**topics) -> study2_scenarios.SlotSpec:
        needs = [
            {**n, "topic": topics.get(n["key"], n.get("topic", ""))}
            for n in data["needs"]
        ]
        scenario = study2_scenarios.import_scenario(
            conn, {**data, "material_id": slots[1].material_id, "needs": needs}
        )
        return study2_scenarios.SlotSpec(
            slots[1].material_id, slots[1].item_set_id, scenario, slots[1].digest_id
        )

    ui = {**demo.DEMO_UI, "design": "within"}
    with pytest.raises(
        core_errors.TrialError,
        match=r"商品2の知りたい情報 n3 と n4 が同じ商品属性（電池）",
    ):
        study2_planning.create_plan(
            conn,
            name="重なり",
            slots=[slots[0], variant(n4="電池")],
            methods=study2_design.PRIMARY_CONTRAST,
            ui=ui,
        )
    with pytest.raises(
        core_errors.TrialError,
        match=r"商品2の知りたい情報（n2）に商品属性（topic）がない",
    ):
        study2_planning.create_plan(
            conn,
            name="なし",
            slots=[slots[0], variant(n2="")],
            methods=study2_design.PRIMARY_CONTRAST,
            ui=ui,
        )
    with pytest.raises(core_errors.TrialError, match="以前の計画を読むためだけ"):
        study2_planning.create_plan(
            conn,
            name="旧",
            slots=slots,
            methods=study2_design.PRIMARY_CONTRAST,
            ui={**ui, "frame_link": "score"},
        )
    # 対照（答えが書かれている）は回答枠ではないので，商品属性がなくてよい
    exp = study2_planning.create_plan(
        conn,
        name="対照",
        slots=[slots[0], variant(n1="")],
        methods=study2_design.PRIMARY_CONTRAST,
        ui=ui,
    )
    assert study2_planning.plan(conn, exp)["ui"][
        "frame_link"
    ] == "attribute" and scoring.uses_mapping(conn, exp)
    # 参加者間の旧設計の計画には求めない
    study2_planning.create_plan(
        conn,
        name="参加者間",
        slots=[slots[0], variant(n4="電池")],
        methods=study2_design.DEFAULT_METHODS,
        ui=demo.DEMO_UI,
    )


# --- D2：判定表 ------------------------------------------------------------------


def test_the_mapping_sheet_hides_method_and_history_and_is_reshuffled_for_the_second_pass(
    conn, clock
):
    exp = _within_plan(conn)
    made = _buyers(conn, exp)
    first = scoring.mapping_sheet(conn, exp, "1")
    assert first == scoring.mapping_sheet(
        conn, exp, "1"
    )  # 同じ回は何度書き出しても同じ並び
    assert set(first[0]) == {
        "pass",
        "question_id",
        "product",
        "question",
        "choices",
        "need_key",
        "personal_info",
        "presentation_text",
    }  # 後の二つは提示前の個人の情報の確認（任意．S10.9）
    assert (
        len(first) == 6
        and {r["pass"] for r in first} == {"1"}
        and all(r["need_key"] == "" for r in first)
    )
    joined = json.dumps(first, ensure_ascii=False)
    for hidden in (
        "free_text",
        "role",
        "confirmed",
        "own_text",
        "passage",
        made["a"],
        made["b"],
        "2026-11",
    ):
        assert hidden not in joined  # 方式名，購入検討者，作成の履歴は出さない
    motor = next(r for r in first if r["question"] == made["motor"])
    assert (
        "n2：［モーターの音］" in motor["choices"]
        and "n5：［タイマー］" in motor["choices"]
        and "none：" in motor["choices"]
    )
    assert (
        "音の大きさ" not in motor["choices"]
    )  # 選択肢はその質問の商品（相）の知りたい情報だけ
    second = scoring.mapping_sheet(conn, exp, "2")
    assert {r["pass"] for r in second} == {"2"}
    assert sorted(r["question_id"] for r in second) == sorted(
        r["question_id"] for r in first
    )
    assert [r["question_id"] for r in second] != [
        r["question_id"] for r in first
    ]  # 順序を改めて無作為化する
    # 2回目は1回目を判定した質問だけ．回の取り違えも止める
    with pytest.raises(core_errors.TrialError, match="1回目の判定がない"):
        scoring.import_mapping(conn, exp, "2", [{**second[0], "need_key": "none"}])
    with pytest.raises(core_errors.TrialError, match="1回目の判定表の行を 2 として"):
        scoring.import_mapping(conn, exp, "2", [{**first[0], "need_key": "none"}])
    with pytest.raises(
        core_errors.TrialError, match="need_key は n2，n3，n4，n5 か none"
    ):
        scoring.import_mapping(conn, exp, "1", [{**motor, "need_key": "n9"}])
    with pytest.raises(core_errors.TrialError, match="対応づけの対象ではない"):
        scoring.import_mapping(
            conn, exp, "1", [{**motor, "question_id": "q_x", "need_key": "n2"}]
        )
    assert (
        scoring.import_mapping(conn, exp, "1", [{**motor, "need_key": ""}]) == 0
    )  # 空の行は飛ばす


def test_pass_agreement_and_kappa_and_assignment_waits_for_the_resolution(
    conn, clock, settings, tmp_path, capsys
):
    exp = _within_plan(conn)
    made = _buyers(conn, exp)
    owner = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=0)
    )["id"]
    with pytest.raises(scoring.MappingNotReady, match="1回目の判定なし 6件"):
        answer.assign(conn, owner)  # 判定の前は割り当てない
    rule = _rule(made)

    def second(row):  # 2回目は「色は何色ですか」だけ判定が異なる
        return "n2" if row["question"] == "色は何色ですか" else rule(row)

    # CLI：判定表を書き出し，記入して取り込む
    out = tmp_path / "m1.csv"
    assert (
        cli.main(
            [
                "--db",
                str(settings.db_path),
                "score",
                "table",
                "--experiment",
                exp,
                "--name",
                "mapping-sheet-1",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    filled = tmp_path / "m1-filled.csv"
    with open(filled, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(
            [{**r, "need_key": rule(r), "personal_info": "no"} for r in rows]
        )
    capsys.readouterr()
    assert (
        cli.main(
            [
                "--db",
                str(settings.db_path),
                "score",
                "mapping",
                "--experiment",
                exp,
                "--pass",
                "1",
                str(filled),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["saved"] == 6
    with pytest.raises(scoring.MappingNotReady, match="2回目の判定なし 6件"):
        answer.assign(conn, owner)
    assert {
        f["status"]
        for f in scoring.frame_rows(conn, exp)
        if f["status"] not in ("not_started",)
    } == {"unmapped"}
    sheet = scoring.mapping_sheet(conn, exp, "2")
    scoring.import_mapping(
        conn, exp, "2", [{**r, "need_key": second(r)} for r in sheet]
    )

    m = scoring.mapping_agreement(conn, exp)
    units = scoring.mapping_units(conn, exp)
    first_rows, second_rows = scoring.mapping_sheet(conn, exp, "1"), sheet

    def label(
        row, judge
    ):  # カテゴリは知りたい情報ごと（商品が違えば同じ鍵でも別）とどれにも対応しない
        key = judge(row)
        return key if key == "none" else f"{row['product']}:{key}"

    a = [label(r, rule) for r in sorted(first_rows, key=lambda r: r["question_id"])]
    b = [label(r, second) for r in sorted(second_rows, key=lambda r: r["question_id"])]
    expected = analysis.cohen_kappa(a, b, labels=tuple(sorted(set(a) | set(b))))
    assert m["questions"] == len(units) == 6 and m["pairs"] == 6 and m["agree"] == 5
    assert (
        m["percent"] == round(5 / 6, 4)
        and m["kappa"] == round(expected, 4)
        and 0 < m["kappa"] < 1
    )
    assert m["disagree"] == 1 and m["unresolved"] == 1 and not m["ready"]
    assert scoring.summary(conn, exp)["mapping"] == m  # 集計と画面に出す
    with pytest.raises(scoring.MappingNotReady, match="決め直していない食い違い 1件"):
        answer.assign(conn, owner)

    final = scoring.mapping_disagreements(conn, exp)
    assert len(final) == 1 and final[0]["question"] == "色は何色ですか"
    assert (final[0]["pass1"], final[0]["pass2"], final[0]["need_key"]) == (
        "none",
        "n2",
        "",
    )
    agreed = next(r for r in sheet if r["question"] == made["motor"])
    with pytest.raises(core_errors.TrialError, match="判定が異なった質問だけ"):
        scoring.import_mapping(
            conn, exp, "final", [{**agreed, "pass": "final", "need_key": "n2"}]
        )
    scoring.import_mapping(conn, exp, "final", [{**final[0], "need_key": "none"}])
    m = scoring.mapping_agreement(conn, exp)
    assert (
        m["ready"] and m["resolved"] == 1 and m["percent"] == round(5 / 6, 4)
    )  # 一致率は決め直す前の2回で求める
    rows = {r["question"]: r for r in scoring.mapping_rows(conn, exp)}
    assert (
        rows["色は何色ですか"]["status"],
        rows["色は何色ですか"]["final"],
        rows["色は何色ですか"]["sent"],
    ) == ("resolved", "none", 0)
    assert answer.assign(conn, owner)  # 決め直した後は割り当てる


# --- D2：1枠1問，どれにも対応しない質問，質問なし --------------------------------------------


def test_only_the_first_confirmed_question_per_item_is_sent_and_unmatched_or_missing_items_stay(
    conn, clock
):
    exp = _within_plan(conn)
    made = _buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    frames = {
        (f["session_id"], f["phase"], f["need_key"]): f
        for f in scoring.frame_rows(conn, exp)
    }
    first = frames[(made["a"], 1, "n2")]
    assert first["status"] == "not_assigned" and first["mapped_questions"] == 2
    assert (
        first["question"] == "寝ているとき，モーターの音は気になりますか"
    )  # 最初に確定した質問だけを回す
    for key in (
        "n3",
        "n4",
        "n5",
    ):  # 質問のない知りたい情報も「質問なし」として分析に残す
        assert (
            frames[(made["a"], 1, key)]["status"] == "no_question"
            and frames[(made["a"], 1, key)]["success"] == 0
        )
    assert (
        frames[(made["b"], 2, "n4")]["question"] == "ごみ捨てはどうですか"
    )  # 不十分な質問も回す
    rows = {r["question"]: r for r in scoring.mapping_rows(conn, exp)}
    assert rows["寝ているとき，モーターの音は気になりますか"]["sent"] == 1
    assert (
        rows["モーターのうなりはどのくらいですか"]["sent"] == 0
    )  # 記録には残すが回さない
    assert (
        rows["色は何色ですか"]["sent"] == 0
        and rows["色は何色ですか"]["need_key"] == "none"
    )  # どれにも対応しない
    assert (
        rows["色は何色ですか"]["condition"] == "free_text"
        and rows[made["motor"]]["condition"] == "role"
    )  # 分析用の表は方式つき
    linked = scoring.linked_requests(conn, exp)
    questions = {rows[q]["request_id"] for q in rows if rows[q]["sent"] == 1}
    assert set(linked) == questions and len(linked) == 4
    assert all(
        len(link["need_ids"]) == 1 for link in linked.values()
    )  # 一つの質問は一つの知りたい情報に
    assert {r["id"] for r in answer.final_requests(conn, exp, 0)} == {
        rows["寝ているとき，モーターの音は気になりますか"]["request_id"],
        rows[made["motor"]]["request_id"],
    }


# --- D3：割り当て -------------------------------------------------------------------


def test_assignment_uses_the_selected_questions_and_keeps_both_methods_of_an_item_apart(
    conn, clock
):
    exp = _within_plan(conn)
    made = _buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    selected = scoring.linked_requests(conn, exp)
    owners = [
        answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=0)
        )["id"]
        for _ in range(3)
    ]
    got = [answer.queue(conn, o) for o in owners]
    # 商品1の n2 には両方式の質問が一つずつある．同じ人には回さず，一つの質問は一人に回す
    assert [len(g) for g in got] == [1, 1, 0]
    assert {got[0][0]["method"], got[1][0]["method"]} == {"role", "free_text"}
    assert {got[0][0]["id"], got[1][0]["id"]} == {
        rid for rid, link in selected.items() if link["slot_ord"] == 0
    }
    small = _within_plan(conn, name="上限1", answer_max=1)
    made = _buyers(conn, small)
    map_questions(conn, small, _rule(made))
    owner = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, small, slot_ord=1)
    )["id"]
    assert len(answer.queue(conn, owner)) == 1  # 上限（answer_max）は新しい入力にも効く


# --- 制限時間で終えた相 ----------------------------------------------------------------


def test_questions_confirmed_before_the_time_limit_are_mapped_and_unconfirmed_candidates_are_not(
    conn, clock
):
    exp = _within_plan(conn)
    sid = _start(conn, exp, ["role", "free_text"])
    trial.complete_brief(conn, sid, 1)
    kept = _detail(conn, sid, 1, "モーターのうなり")
    trial.set_buyer_detail(
        conn, sid, 1, _mention(conn, sid, 1, "カタカタ"), [], cases={}, forms=[]
    )  # 確認しない
    clock["offset"] += 10 * 60
    assert (
        trial.current_step(conn, sid) == "rating"
        and trial.task_end(conn, sid, 1) == "time_limit"
    )
    units = scoring.mapping_units(conn, exp)
    assert [(u["question"], u["end"], u["phase"]) for u in units] == [
        (kept, "time_limit", 1)
    ]
    map_questions(conn, exp, lambda row: "n2")
    frame = next(
        f
        for f in scoring.frame_rows(conn, exp)
        if f["session_id"] == sid and f["phase"] == 1 and f["need_key"] == "n2"
    )
    assert frame["status"] == "not_assigned" and frame["question"] == kept
    assert (
        next(
            f
            for f in scoring.frame_rows(conn, exp)
            if f["session_id"] == sid and f["phase"] == 2
        )["status"]
        == "incomplete"
    )


# --- 版16からの移行 ---------------------------------------------------------------


def test_a_version_16_database_opens_with_empty_attributes_and_old_plans_keep_the_scored_links(
    tmp_path,
):
    import re
    import sqlite3

    path = tmp_path / "v16.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA.replace(",\n  topic       TEXT NOT NULL DEFAULT ''", "")
    schema = re.sub(
        r"CREATE TABLE IF NOT EXISTS frame_mapping \(.*?\n\);", "", schema, flags=re.S
    )
    schema = re.sub(
        r"CREATE INDEX IF NOT EXISTS frame_mapping_\w+ ON frame_mapping\(.*?\);",
        "",
        schema,
    )
    old.executescript(schema)
    assert "topic" not in [
        r[1] for r in old.execute("PRAGMA table_info(scenario_need)")
    ]
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '16')")
    old.execute(
        "INSERT INTO material(id, product_id, version, name, category, checksum, created_at) "
        "VALUES('mat_old', 'p', 1, '旧', '', 'x', 'now')"
    )
    old.execute(
        "INSERT INTO scenario(id, material_id, label, text, author_note, created_at) VALUES('scn_old', 'mat_old', '', '旧', '', 'now')"
    )
    old.execute(
        "INSERT INTO scenario_need(id, scenario_id, ord, key, text, cue, answered, in_items, kind) "
        "VALUES('snd_old', 'scn_old', 0, 'n1', '旧', '旧', 0, 0, 'unwritten')"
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
        conn.execute("SELECT id, key, topic FROM scenario_need").fetchone()
    ) == {"id": "snd_old", "key": "n1", "topic": ""}
    assert conn.execute("SELECT COUNT(*) FROM frame_mapping").fetchone()[0] == 0
    triggers = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    assert {
        "frame_mapping_no_update",
        "frame_mapping_no_delete",
    } <= triggers  # 新しい表も書き換え不可
    # 設定 frame_link を持たない以前の計画は，採点による結びつけ（score）で読む
    assert (
        study2_design.normalize_ui({**study2_design.LEGACY_UI, **{"design": "within"}})[
            "frame_link"
        ]
        == "score"
    )
    assert study2_design.normalize_ui({"design": "within"})["frame_link"] == "attribute"
    conn.close()
