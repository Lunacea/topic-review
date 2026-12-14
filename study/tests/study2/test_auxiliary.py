"""研究2の補助分析（記述箇所を示したことが質問の候補に与えた影響．D76，D84(5)，D93）と，相を終えた時刻より後の
記録を分析・対応づけ・割り当てに使わないこと（S10.8後半）.

補助分析は，最初の生成の起点が記述箇所だった提案の方式の課題だけを対象にし（商品属性が起点の課題は除いて数える），
記述箇所の情報を入力する・入力しない入力で3回ずつ生成し直して記録し，条件を伏せて無作為に並べた判定表で1回判定し，
条件ごとの割合と対象ごとの差の平均と，対象のブートストラップの区間を求めることを，偽の生成の接続で確かめる．
"""

from __future__ import annotations

import csv
import json

import pytest
from fastapi.testclient import TestClient
from support.mapping import (
    _detail,
    _finish,
    _mention,
    _next_phase,
    _start,
    _within_plan,
)

from review_study import cli
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.llm import prompts
from review_study.llm.adapters.offline import ScriptedChat
from review_study.llm.client import StructuredCaller
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import regeneration, scoring
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app

# --- 相を終えた時刻より後の記録 ----------------------------------------------------------


def test_records_and_confirmations_written_after_the_deadline_are_left_out(
    conn, clock, monkeypatch
):
    exp = _within_plan(conn)
    a = _start(conn, exp, ["free_text", "role"])
    trial.complete_brief(conn, a, 1)
    trial.add_free_text(conn, a, 1, "寝ているとき，モーターの音は気になりますか")
    b = _start(conn, exp, ["role", "free_text"])
    trial.complete_brief(conn, b, 1)
    kept = _detail(conn, b, 1, "モーターのうなり")
    pending = trial.set_buyer_detail(
        conn, b, 1, _mention(conn, b, 1, "カタカタ"), [], cases={}, forms=[]
    )
    clock["offset"] += 10 * 60  # 制限時間（8分）を過ぎる
    # 制限時間で相を終える手順を通らない経路を模す（通常は次の要求でまず相を終える）
    monkeypatch.setattr(trial, "_expire_task", lambda *args, **kwargs: False)
    late = trial.add_free_text(conn, a, 1, "色は何色ですか")
    trial.confirm_request(conn, b, 1, pending, 0)
    monkeypatch.undo()
    assert late in {r["id"] for r in trial.current_records(conn, a, 1)}
    assert trial.effective_end(conn, a, 1) == "time_limit"
    assert late not in {r["id"] for r in trial.confirmed_records(conn, a, 1)}
    assert (
        trial.confirmed_requests(conn, b, 1)[pending]["origin"] == "pending"
    )  # 後の確定は使わない
    assert trial.requests_of(conn, b, 1)[pending]["origin"] == "confirmed"
    units = scoring.mapping_units(conn, exp)
    assert sorted(u["question"] for u in units) == sorted(
        [kept, "寝ているとき，モーターの音は気になりますか"]
    )


# --- 補助分析の対象 -------------------------------------------------------------------


def _reply(system: str, user: str) -> str:
    """指定した記述があればその記述の音を，なければ商品属性について尋ねる候補を返す偽の生成."""
    if "指定した記述: 指定なし" in user:
        texts = ["この商品の手入れの手間はどのくらいか", "長く使うと音は変わるか"]
    else:
        texts = ["長く使ううちにファンの音は変わるか", "音はどのくらい大きいか"]
    return json.dumps(
        {"candidates": [{"text": t, "options": []} for t in texts]}, ensure_ascii=False
    )


def _tasks(conn, exp: str, caller) -> dict[str, str]:
    """A：提案の方式で記述箇所（カタカタ）を先に示す．B：商品属性を先に指定する．C：生成しないまま終える."""
    a = _start(conn, exp, ["role", "free_text"])
    trial.set_buyer_detail(
        conn,
        a,
        1,
        _mention(conn, a, 1, "カタカタ"),
        [],
        cases={},
        forms=["degree"],
        caller=caller,
    )
    trial.set_topic_want(conn, a, 1, "手入れ", True, caller=caller)
    _next_phase(conn, a)
    trial.add_free_text(conn, a, 2, "電池はどのくらいもちますか")
    _finish(conn, a)
    b = _start(conn, exp, ["role", "free_text"])
    trial.set_unwritten_topic(conn, b, 1, "手入れ")
    trial.set_topic_want(conn, b, 1, "手入れ", True, caller=caller)
    trial.set_buyer_detail(
        conn,
        b,
        1,
        _mention(conn, b, 1, "モーターのうなり"),
        [],
        cases={},
        forms=[],
        caller=caller,
    )
    _next_phase(conn, b)
    _finish(conn, b)
    c = _start(conn, exp, ["free_text", "role"])
    _next_phase(conn, c)
    _finish(conn, c)
    return {"a": a, "b": b, "c": c}


def test_targets_are_first_passage_starts_and_attribute_first_tasks_are_excluded_and_counted(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    caller = StructuredCaller(conn, settings, ScriptedChat(_reply))
    made = _tasks(conn, exp, caller)
    found = regeneration.targets(conn, exp)
    assert found["role_tasks"] == 3
    assert found["excluded"] == {
        "attribute_first": 1,
        "no_generation": 1,
        "unfinished": 0,
        "no_item": 0,
    }
    [t] = found["targets"]
    assert (
        t["session_id"] == made["a"]
        and t["phase"] == 1
        and "カタカタ" in t["statement"]
    )
    # 記述箇所の商品属性は「モーターの音」だが，シナリオの作成時に関連する記述として対応づけた知りたい情報を使う
    assert t["attribute"] == "モーターの音" and (t["need_key"], t["link"]) == (
        "n3",
        "related_text",
    )


def test_regeneration_records_three_runs_per_condition_without_the_passage_in_the_blind_input(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    chat = ScriptedChat(_reply, model="fake-model")
    caller = StructuredCaller(conn, settings, chat)
    made = _tasks(conn, exp, caller)
    before = len(chat.calls)
    result = regeneration.regenerate(conn, exp, caller)
    assert (
        result["created"] == 6
        and result["targets"] == 1
        and len(chat.calls) - before == 6
    )
    rows = list(
        conn.execute(
            "SELECT * FROM regeneration WHERE experiment_id = ? ORDER BY rowid", (exp,)
        )
    )
    assert [(r["condition"], r["rep"]) for r in rows] == [
        (c, k) for k in (1, 2, 3) for c in ("with", "without")
    ]
    assert {r["model"] for r in rows} == {"fake-model"} and {
        r["prompt_version"] for r in rows
    } == {prompts.REQUEST_VERSION}
    assert all(
        r["run_id"] and r["created_at"] and r["inference"] == "model" for r in rows
    )
    assert len({r["input_hash"] for r in rows if r["condition"] == "with"}) == 1
    assert len({r["input_hash"] for r in rows}) == 2
    view = study2_pages.page(conn, study2_invitations.get_session(conn, made["a"]), 1)
    statement = view["mentions"][_mention(conn, made["a"], 1, "カタカタ")]
    for r in rows:
        spec = db.jload(r["spec"])
        assert (
            spec["topic"] == "モーターの音"
            and spec["forms"] == ["degree"]
            and spec["start"] == "passage"
        )
        if r["condition"] == "without":
            assert (
                spec["target_id"] == spec["target_text"] == spec["context_text"] == ""
            )
        else:
            assert (
                spec["target_id"] == statement["key"]
                and spec["target_text"] == statement["target_text"]
            )
    prompts_sent = chat.calls[before:]
    assert all("指定した記述: 指定なし" in user for _, user in prompts_sent[1::2])
    assert all(
        f"指定した記述: {statement['key']}：" not in user
        for _, user in prompts_sent[1::2]
    )
    assert all(
        f"指定した記述: {statement['key']}：{statement['target_text']}" in user
        for _, user in prompts_sent[0::2]
    )
    assert all(
        "ほしい情報: どのくらいか" in user for _, user in prompts_sent
    )  # 本人の補足は両方の入力に入れる
    again = regeneration.regenerate(conn, exp, caller)
    assert (
        again["created"] == 0
        and again["existing"] == 6
        and len(chat.calls) - before == 6
    )


def test_a_connection_failure_is_not_recorded_and_a_rerun_fills_the_gap(conn, settings):
    exp = _within_plan(conn, inference="model")
    _tasks(conn, exp, StructuredCaller(conn, settings, ScriptedChat(_reply)))

    def broken(system, user):
        from review_study.llm.adapters.base import AdapterError

        raise AdapterError("接続できない")

    with pytest.raises(core_errors.TrialError, match="接続に失敗"):
        regeneration.regenerate(
            conn, exp, StructuredCaller(conn, settings, ScriptedChat(broken))
        )
    assert conn.execute("SELECT COUNT(*) FROM regeneration").fetchone()[0] == 0
    unusable = regeneration.regenerate(
        conn, exp, StructuredCaller(conn, settings, ScriptedChat(lambda s, u: "{}"))
    )
    assert unusable["created"] == 6  # 使えない出力は候補のない生成として残す
    runs = regeneration.run_rows(conn, exp)
    assert {r["status"] for r in runs} == {"no_candidate"} and all(
        r["inference"] == "failed:rejected" for r in runs
    )


def test_the_sheet_hides_the_condition_is_shuffled_and_judgments_give_shares_and_a_paired_difference(
    conn, settings
):
    exp = _within_plan(conn, inference="model")
    caller = StructuredCaller(conn, settings, ScriptedChat(_reply))
    _tasks(conn, exp, caller)
    regeneration.regenerate(conn, exp, caller)
    columns = regeneration.TABLES["regeneration-sheet"][1]
    assert not {"condition", "rep", "seq", "session_id", "inference", "model"} & set(
        columns
    )
    sheet = regeneration.sheet(conn, exp)
    assert (
        len(sheet) == 6
        and set(sheet[0]) == set(columns)
        and sheet == regeneration.sheet(conn, exp)
    )
    assert (
        sheet[0]["need"]
        and sheet[0]["required"]
        and "カタカタ" in sheet[0]["statement"]
    )
    orders = {
        tuple(r["run_id"] for r in regeneration.sheet(conn, exp, seed=s))
        for s in range(6)
    }
    assert len(orders) > 1  # 並びは乱数の種で変わる
    with pytest.raises(core_errors.TrialError, match="yes か no"):
        regeneration.import_judgments(conn, exp, [{**sheet[0], "asks": "たぶん"}])
    with pytest.raises(core_errors.TrialError, match="判定表の生成ではない"):
        regeneration.import_judgments(
            conn, exp, [{**sheet[0], "run_id": "rgn_x", "asks": "yes"}]
        )
    filled = [
        {**r, "asks": "yes" if "ファン" in r["candidate"] else "no"} for r in sheet
    ]
    assert regeneration.import_judgments(conn, exp, filled[:5]) == 5
    partial = regeneration.analyze(conn, exp, replicates=200)
    assert (
        partial["pending"] == 1
        and partial["paired"]["targets"] == 0
        and partial["paired"]["incomplete"] == 1
    )
    regeneration.import_judgments(conn, exp, filled[5:])
    result = regeneration.analyze(conn, exp, replicates=200)
    assert result["by_condition"]["with"] | {} == {
        **result["by_condition"]["with"],
        "k": 3,
        "n": 3,
        "share": 1.0,
    }
    assert (
        result["by_condition"]["without"]["k"],
        result["by_condition"]["without"]["n"],
    ) == (0, 3)
    assert result["paired"]["difference"] == 1.0 and result["paired"]["targets"] == 1
    assert "独立な標本とは扱わない" in result["note"]
    runs = {r["run_id"]: r for r in regeneration.run_rows(conn, exp)}
    assert all(
        runs[r["run_id"]]["status"] == ("asks" if r["asks"] == "yes" else "not_asks")
        for r in filled
    )


def _run(target: str, condition: str, status: str) -> dict:
    return {"target_id": target, "condition": condition, "status": status}


def test_shares_count_runs_without_candidates_and_the_target_interval_is_deterministic():
    runs = []
    pattern = {  # 対象ごとの (with の3回, without の3回)
        "t1": (["asks", "asks", "asks"], ["not_asks", "asks", "not_asks"]),
        "t2": (["asks", "not_asks", "asks"], ["not_asks", "not_asks", "no_candidate"]),
        "t3": (
            ["not_asks", "not_asks", "not_asks"],
            ["not_asks", "not_asks", "not_asks"],
        ),
        "t4": (["asks", "asks", "asks"], ["asks", "asks", "asks"]),
        "t5": (["asks", "pending", "asks"], ["not_asks", "not_asks", "not_asks"]),
    }
    for t, (w, wo) in pattern.items():
        runs += [_run(t, "with", s) for s in w] + [_run(t, "without", s) for s in wo]
    result = regeneration.summarize(runs, replicates=500, seed=5)
    w, wo = result["by_condition"]["with"], result["by_condition"]["without"]
    assert (w["k"], w["n"], w["pending"]) == (10, 14, 1)
    assert (wo["k"], wo["n"], wo["no_candidate"]) == (
        4,
        15,
        1,
    )  # 候補のない生成は尋ねていないとして数える
    diffs = [1 - 1 / 3, 2 / 3 - 0, 0, 0]
    p = result["paired"]
    assert (
        p["targets"] == 4
        and p["incomplete"] == 1
        and p["difference"] == pytest.approx(sum(diffs) / 4)
    )
    assert p["low"] <= p["difference"] <= p["high"] and p["bootstrap"]["seed"] == 5
    assert regeneration.summarize(runs, replicates=500, seed=5)["paired"] == p
    assert p["bootstrap"]["units_a"] == 4 and p["bootstrap"]["units_b"] == 0


def test_the_commands_and_the_analysis_screen_handle_the_auxiliary_analysis(
    conn, settings, tmp_path, capsys
):
    exp = _within_plan(conn)  # 規則による候補（template）の計画なので，接続を使わない
    _tasks(conn, exp, None)
    base = ["--db", str(settings.db_path), "score"]
    assert cli.main([*base, "regenerate", "--experiment", exp, "--offline"]) == 0
    assert json.loads(capsys.readouterr().out)["created"] == 6
    sheet_path = tmp_path / "regen.csv"
    assert (
        cli.main(
            [
                *base,
                "table",
                "--experiment",
                exp,
                "--name",
                "regeneration-sheet",
                "--out",
                str(sheet_path),
            ]
        )
        == 0
    )
    capsys.readouterr()
    with open(sheet_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 6 and "condition" not in rows[0]
    with open(sheet_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(
            [
                {**r, "asks": "no" if r["candidate"].startswith("この商品") else "yes"}
                for r in rows
            ]
        )
    assert cli.main([*base, "regeneration", "--experiment", exp, str(sheet_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"saved": 6, "runs": 6, "pending": 0}
    assert (
        cli.main([*base, "auxiliary", "--experiment", exp, "--replicates", "100"]) == 0
    )
    printed = json.loads(capsys.readouterr().out)
    assert (
        printed["by_condition"]["with"]["share"] == 1.0
        and printed["by_condition"]["without"]["share"] == 0.0
    )
    assert (
        printed["excluded"]["attribute_first"] == 1
        and printed["settings"]["replicates"] == 100
    )
    research = TestClient(create_app(settings))
    for name, (_, columns) in regeneration.TABLES.items():
        response = research.get(f"/research/experiments/{exp}/{name}.csv")
        assert response.status_code == 200 and response.text.lstrip("﻿").startswith(
            columns[0]
        ), name
    core_recruitment.close_recruitment(conn, exp, "buyer")
    page = research.get(f"/research/experiments/{exp}/analysis").text
    for label in (
        "補助分析",
        "記述箇所の情報を入力する",
        "最初の生成の起点が商品属性だった課題",
        "補助分析の判定表",
    ):
        assert label in page, label
    upload = research.post(
        f"/research/experiments/{exp}/regeneration",
        files={"file": ("regen.csv", sheet_path.read_bytes(), "text/csv")},
        follow_redirects=False,
    )
    assert upload.status_code in (302, 303) and "analysis" in upload.headers["location"]


def test_a_version_18_database_opens_with_the_regeneration_tables_without_rewriting_rows(
    tmp_path,
):
    import re
    import sqlite3

    path = tmp_path / "v18.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA
    for table in ("regeneration", "regeneration_judgment"):
        schema = re.sub(
            rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", "", schema, flags=re.S
        )
        schema = re.sub(
            rf"CREATE INDEX IF NOT EXISTS {table}_\w+ ON {table}\(.*?\);", "", schema
        )
    old.executescript(schema)
    assert "regeneration" not in {
        r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '18')")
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
    for table in ("regeneration", "regeneration_judgment"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert {f"{table}_no_update", f"{table}_no_delete"} <= triggers
    conn.close()
