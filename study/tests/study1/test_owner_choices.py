"""研究1の回答画面（二つの文），記述箇所の採否の登録，使用経験者の参加者の記録（S10.4：A1，A2，A5）.

記述の内容を表す文と反対の内容を表す文を回答者ごとに無作為な順で示し，前者を一致，後者を不一致として
記録すること，採用した記述箇所だけを回答の対象にすること，参加者の記録を書き出せることを確かめる．
"""

from __future__ import annotations

import json
import re
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient

from review_study import cli
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.materials import targets
from review_study.materials.ingest import import_material
from review_study.privacy import export
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.web.app import create_app

PROFILE = {
    "posted_review": "yes",
    "usage_period": "1m_6m",
    "usage_frequency": "weekly_some",
}


@pytest.fixture
def demo_result(conn):
    return demo.setup(conn)


@pytest.fixture
def a1_exp(conn, demo_result):
    material_id = study2_planning.plan(conn, demo_result["experiment_id"])["slots"][0][
        "material_id"
    ]
    return owner.create_owner_plan(
        conn, name="二つの文の試験", material_id=material_id, conditions={}
    )


def _page(conn, exp):
    return owner._page_from_snapshot(conn, owner.owner_plan(conn, exp)["snapshot_id"])


def _session(conn, exp, **invite) -> str:
    sid = owner.start_owner_session(
        conn, owner.create_owner_invite(conn, exp, **invite)
    )["id"]
    owner.save_conditions(conn, sid, {}, profile=PROFILE)
    return sid


@pytest.fixture
def fresh_material(conn):
    """言及はあるが，二つの文と採否をまだ登録していない商品."""
    data = demo.demo_data()
    source = data["materials"][0]
    material_id = import_material(
        conn, {**source, "productId": "choices-test", "version": 1}, max_span_chars=120
    )
    targets.import_mentions(
        conn,
        {"material_id": material_id, "mentions": data["mentions"][source["productId"]]},
    )
    return material_id


def _rows(material_key: str = "amazon2023-B07FTK5DWF") -> list[dict[str, str]]:
    return [dict(r) for r in demo.demo_data()["mention_choices"][material_key]]


# --- A1：回答画面の二つの文と無作為な順 ------------------------------------------------


def test_the_order_of_the_two_sentences_is_random_across_respondents_but_stable_for_each(
    conn, a1_exp
):
    page = _page(conn, a1_exp)
    mention_id = next(iter(page["mentions"]))
    orders = {owner.choice_order(f"oss_{i}", mention_id) for i in range(40)}
    assert orders == {
        ("content", "opposite"),
        ("opposite", "content"),
    }  # 回答者によって順が変わる
    sid = _session(conn, a1_exp)
    assert owner.choice_order(sid, mention_id) == owner.choice_order(
        sid, mention_id
    )  # 開き直しても同じ
    options = owner.choice_options(page, sid, mention_id)
    assert [o["key"] for o in options[:2]] == list(owner.choice_order(sid, mention_id))
    assert options[2] == {
        "key": "not_experienced",
        "text": "経験していない・覚えていない",
    }
    m = page["mentions"][mention_id]
    assert {o["text"] for o in options[:2]} == {m["content"], m["opposite"]}


def test_the_screen_shows_the_sentences_in_the_recorded_order_and_keeps_it_on_reload(
    conn, settings, demo_result
):
    client = TestClient(create_app(settings))
    client.post("/o", data={"code": demo_result["owner_a1_code"]})
    client.post("/o/conditions", data=PROFILE)
    client.post("/o/task/brief")
    exp = demo_result["owner_a1_experiment_id"]
    page = _page(conn, exp)
    sid = client.cookies.get("osid")
    shown = []
    for mention_id, m in page["mentions"].items():
        html = client.post(
            "/o/task/review-topic",
            data={"review": m["document_id"], "topic": m["topic"]},
        ).text
        card = html.split(f'id="m-{mention_id}"')[1].split('class="react-card"')[0]
        positions = [
            card.index(f'id="choice-{mention_id}-{k}"')
            for k in ("content", "opposite", "not_experienced")
        ]
        first = "content" if positions[0] < positions[1] else "opposite"
        assert positions[2] > max(
            positions[:2]
        )  # 「経験していない・覚えていない」は最後
        assert first == owner.choice_order(sid, mention_id)[0]
        again = (
            client.get("/o/task")
            .text.split(f'id="m-{mention_id}"')[1]
            .split('class="react-card"')[0]
        )
        assert again == card  # 開き直しても順は変わらない
        assert (
            study1_design.CHOICE_STEM in card
            and "一致しますか" not in card
            and "問2" not in card
        )
        shown.append(first)
        if len(shown) >= 6:
            break
    client.post(
        "/o/task/reaction",
        data={"span_id": next(iter(page["mentions"])), "choice": "opposite"},
    )
    row = conn.execute(
        "SELECT * FROM owner_reaction WHERE session_id = ?", (sid,)
    ).fetchone()
    assert row["choice_order"] == ",".join(
        owner.choice_order(sid, row["span_id"])
    )  # 表示した順を記録する


def test_the_content_sentence_counts_as_consistent_and_the_opposite_as_inconsistent(
    conn, a1_exp
):
    a, b, c = list(_page(conn, a1_exp)["mentions"])[:3]
    sid = _session(conn, a1_exp)
    owner.save_choice(conn, sid, a, "content")
    owner.save_choice(conn, sid, b, "opposite")
    owner.save_choice(conn, sid, c, "not_experienced")
    with pytest.raises(core_errors.TrialError, match="選んだ答え"):
        owner.save_choice(conn, sid, c, "consistent")  # 一致の区分を直接は選べない
    current = owner.current_reactions(conn, sid)
    assert {k: current[k]["consistency"] for k in (a, b, c)} == {
        a: "consistent",
        b: "inconsistent",
        c: "not_experienced",
    }
    assert {k: current[k]["choice"] for k in (a, b, c)} == {
        a: "content",
        b: "opposite",
        c: "not_experienced",
    }
    owner.save_choice(conn, sid, c, "")  # 取り消す
    assert c not in owner.current_reactions(conn, sid)
    owner.confirm_owner_task(conn, sid)
    owner.save_owner_reflection(
        conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
    )
    rows = {r["span_id"]: r for r in owner.owner_rows(conn, a1_exp)}
    assert rows[a]["choice"] == "content" and rows[b]["choice"] == "opposite"
    result = {m["mention_id"]: m for m in owner.a1_analysis(conn, a1_exp)["mentions"]}
    assert (result[a]["consistent"], result[a]["inconsistent"]) == (1, 0)
    assert (result[b]["consistent"], result[b]["inconsistent"]) == (0, 1)


def _answered_session(conn, exp, mention_id: str, choice: str, *, finish: bool = True):
    sid = _session(conn, exp)
    owner.save_choice(conn, sid, mention_id, choice)
    if finish:
        owner.confirm_owner_task(conn, sid)
        owner.save_owner_reflection(
            conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
        )
    return sid


def _buyer_page_with_topic(settings, conn, code: str, mention: dict) -> str:
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    return client.post(
        "/p/task/1/review-topic",
        data={"review": mention["document_id"], "topic": mention["topic"]},
    ).text


def test_the_product_page_shows_answer_counts_near_the_mention_only_when_the_plan_allows(
    settings, conn, demo_result, a1_exp
):
    """機能A（修士論文5.4）：回答を記述箇所ごと・選択肢ごとの人数として，商品ページの記述箇所の近くに出す.

    研究2の実験の計画では出さない（agreement_display の既定．8.3.3 で商品ページを方式によらず同じにする）．
    回答を終えていない参加者は数えない．回答する画面（/o）には出さない．
    """
    page = _page(conn, a1_exp)
    mention_id = next(iter(page["mentions"]))
    mention = page["mentions"][mention_id]
    for choice in ("content", "content", "opposite", "not_experienced"):
        _answered_session(conn, a1_exp, mention_id, choice)
    _answered_session(conn, a1_exp, mention_id, "opposite", finish=False)
    counts = owner.agreement_counts(conn, owner.owner_plan(conn, a1_exp)["material_id"])
    assert counts[mention_id] == {
        "consistent": 2,
        "inconsistent": 1,
        "not_experienced": 1,
    }
    assert set(counts) == {mention_id}  # 回答のない記述箇所には出さない

    shown = _buyer_page_with_topic(settings, conn, "demo-role", mention)
    tally = shown.split(f'id="agree-{mention_id}"')[1].split("</span></span>")[0]
    assert (
        "同じ経験 <b>2</b>人" in tally
        and "違う経験 <b>1</b>人" in tally
        and "経験していない・覚えていない <b>1</b>人" in tally
    )
    # 集計は，その記述箇所の強調の直後に置く
    assert shown.index(f'data-span="{mention_id}"') < shown.index(
        f'id="agree-{mention_id}"'
    )

    plan = study2_planning.plan(conn, demo_result["experiment_id"])
    off = study2_planning.create_plan(
        conn,
        name="集計を出さない計画",
        slots=[
            study2_scenarios.SlotSpec(
                s["material_id"], s["item_set_id"], s["scenario_id"], s["digest_id"]
            )
            for s in plan["slots"]
        ],
        ui={k: v for k, v in demo.DEMO_UI.items() if k != "agreement_display"},
    )
    assert study2_planning.plan(conn, off)["ui"]["agreement_display"] is False
    code = study2_invitations.create_invite(conn, off, method="role", first_slot=0)
    hidden = _buyer_page_with_topic(settings, conn, code, mention)
    assert f'data-span="{mention_id}"' in hidden and "agree-tally" not in hidden

    owner_client = TestClient(create_app(settings))
    owner_client.post("/o", data={"code": demo_result["owner_a1_code"]})
    owner_client.post("/o/conditions", data=PROFILE)
    answering = owner_client.post("/o/task/brief").text
    answering = owner_client.post(
        "/o/task/review-topic",
        data={"review": mention["document_id"], "topic": mention["topic"]},
    ).text
    assert f'data-span="{mention_id}"' in answering and "agree-tally" not in answering


# --- A2：二つの文と採否の登録 ------------------------------------------------------------


def test_choices_are_validated_and_reimporting_the_same_table_adds_no_rows(
    conn, fresh_material
):
    rows = _rows()
    bad_cases = [
        ({**rows[0], "opposite": ""}, "両方"),
        ({**rows[0], "opposite": rows[0]["content"]}, "同じ"),
        ({**rows[0], "failed": "2"}, "書かない"),
        ({**rows[2], "failed": "", "note": ""}, "理由"),
        ({**rows[2], "failed": "5"}, "基準の番号"),
        ({**rows[0], "decision": "保留"}, "decision"),
        ({**rows[0], "mention": "zz"}, "言及ではない"),
    ]
    for row, message in bad_cases:
        with pytest.raises(core_errors.TrialError, match=message):
            owner.import_mention_choices(conn, fresh_material, [row])
    with pytest.raises(core_errors.TrialError, match="二度"):
        owner.import_mention_choices(conn, fresh_material, [rows[0], rows[0]])
    assert (
        conn.execute(
            "SELECT COUNT(*) AS n FROM mention_choice WHERE material_id = ?",
            (fresh_material,),
        ).fetchone()["n"]
        == 0
    )
    jp = [
        {
            **r,
            "decision": study1_design.DECISIONS[r["decision"]],
            "failed": r["failed"].replace(",", " "),
        }
        for r in rows
    ]
    assert owner.import_mention_choices(conn, fresh_material, jp) == len(
        rows
    )  # 「採用」「除外」とも書ける
    assert (
        owner.import_mention_choices(conn, fresh_material, rows) == 0
    )  # 同じ内容は増やさない
    fixed = {**rows[0], "opposite": "高いほうの設定でも，雑音は消えなかった"}
    assert (
        owner.import_mention_choices(conn, fresh_material, [fixed]) == 1
    )  # 訂正は行の追加
    current = owner.mention_choices(conn, fresh_material)
    first = conn.execute(
        "SELECT id FROM mention WHERE material_id = ? AND key = 'p1m1'",
        (fresh_material,),
    ).fetchone()["id"]
    assert current[first]["opposite"] == fixed["opposite"]
    excluded = next(c for c in current.values() if c["decision"] == "excluded")
    assert excluded["failed"] and set(excluded["failed"]) <= set(study1_design.CRITERIA)


def test_only_adopted_mentions_are_answered_and_plans_need_every_mention_decided(
    conn, fresh_material
):
    rows = _rows()
    owner.import_mention_choices(conn, fresh_material, rows[:-1])
    with pytest.raises(
        core_errors.TrialError, match="登録されていない言及がある: p1m20"
    ):
        owner.create_owner_plan(
            conn, name="未登録あり", material_id=fresh_material, conditions={}
        )
    owner.import_mention_choices(conn, fresh_material, rows[-1:])
    exp = owner.create_owner_plan(
        conn, name="採否の試験", material_id=fresh_material, conditions={}
    )
    page = _page(conn, exp)
    adopted = {r["mention"] for r in rows if r["decision"] == "adopted"}
    excluded = {r["mention"] for r in rows if r["decision"] == "excluded"}
    assert {m["key"] for m in page["mentions"].values()} == adopted
    assert {m["key"] for m in page["excluded_mentions"]} == excluded
    assert all(m["failed"] or m["note"] for m in page["excluded_mentions"])
    assert set(study2_pages.review_topics(page)) <= {
        m["document_id"] for m in page["mentions"].values()
    }
    sid = _session(conn, exp)
    excluded_id = page["excluded_mentions"][0]["id"]
    with pytest.raises(core_errors.TrialError, match="反応の対象ではない"):
        owner.save_choice(conn, sid, excluded_id, "content")
    # 計画は作成した時点の登録で固定する
    owner.import_mention_choices(
        conn, fresh_material, [{**rows[0], "content": "書き換えた文"}]
    )
    assert (
        _page(conn, exp)["mentions"][next(iter(page["mentions"]))]["content"]
        == rows[0]["content"]
    )
    # すべて除外した商品では計画を作らない
    owner.import_mention_choices(
        conn,
        fresh_material,
        [
            {"mention": r["mention"], "decision": "excluded", "failed": "1"}
            for r in rows
            if r["decision"] == "adopted"
        ],
    )
    with pytest.raises(core_errors.TrialError, match="採用した言及がない"):
        owner.create_owner_plan(
            conn, name="全部除外", material_id=fresh_material, conditions={}
        )


def test_plans_without_the_two_sentences_refuse_new_invites_and_sessions(conn, a1_exp):
    plan = owner.owner_plan(conn, a1_exp)
    code = owner.create_owner_invite(conn, a1_exp)
    snap = conn.execute(
        "SELECT * FROM snapshot WHERE id = ?", (plan["snapshot_id"],)
    ).fetchone()
    payload = json.loads(snap["payload"])
    for m in payload["mentions"]:  # 版14までの計画（二つの文のない固定）を再現する
        m.pop("content"), m.pop("opposite")
    body = db.jdump(payload)
    with db.transaction(conn):
        db.insert(
            conn,
            "snapshot",
            {
                **dict(snap),
                "id": "snp_old",
                "payload": body,
                "checksum": owner.checksum(body),
            },
        )
        db.insert(
            conn,
            "experiment",
            {"id": "exp_old", "name": "旧計画", "note": "", "created_at": db.now()},
        )
        db.insert(
            conn,
            "owner_plan",
            {
                **dict(
                    conn.execute(
                        "SELECT * FROM owner_plan WHERE experiment_id = ?", (a1_exp,)
                    ).fetchone()
                ),
                "experiment_id": "exp_old",
                "snapshot_id": "snp_old",
            },
        )
        db.insert(
            conn,
            "owner_invite",
            {
                **dict(
                    conn.execute(
                        "SELECT * FROM owner_invite WHERE experiment_id = ?", (a1_exp,)
                    ).fetchone()
                ),
                "id": "oiv_old",
                "code_hash": owner._code_hash("old-code"),
                "experiment_id": "exp_old",
            },
        )
    with pytest.raises(core_errors.TrialError, match="二つの文"):
        owner.create_owner_invite(conn, "exp_old")
    with pytest.raises(core_errors.TrialError, match="二つの文"):
        owner.start_owner_session(conn, "old-code")
    assert owner.create_owner_invite(
        conn, "exp_old", method="reactions"
    )  # 予備調査の汎用の反応は文が対象
    owner.start_owner_session(conn, code)  # 二つの文を固定した計画は始められる


def test_the_cli_imports_choices_and_the_research_page_shows_them(
    conn, settings, fresh_material, tmp_path, capsys
):
    path = tmp_path / "choices.csv"
    rows = _rows()
    lines = ["mention,decision,content,opposite,failed,note"] + [
        ",".join(
            [
                r["mention"],
                r["decision"],
                r["content"],
                r["opposite"],
                f'"{r["failed"]}"',
                r["note"],
            ]
        )
        for r in rows
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    argv = [
        "--db",
        str(settings.db_path),
        "owner",
        "choices",
        "--material",
        fresh_material,
        str(path),
    ]
    assert cli.main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    adopted = sum(r["decision"] == "adopted" for r in rows)
    assert out == {
        "saved": len(rows),
        "mentions": len(rows),
        "adopted": adopted,
        "excluded": len(rows) - adopted,
        "unregistered": 0,
    }
    exp = owner.create_owner_plan(
        conn, name="画面の試験", material_id=fresh_material, conditions={}
    )
    page = TestClient(create_app(settings)).get(f"/research/owner/{exp}").text
    assert rows[0]["content"] in page and rows[0]["opposite"] in page
    assert (
        "除外した言及と理由" in page
        and rows[2]["note"] in page
        and study1_design.CRITERIA["2"] in page
    )


# --- A5：参加者の記録 --------------------------------------------------------------------


def test_participant_records_are_required_saved_and_exported(
    conn, settings, a1_exp, tmp_path
):
    with pytest.raises(core_errors.TrialError, match="筆者との関係"):
        owner.create_owner_invite(conn, a1_exp, route="大学の掲示", relation="maybe")
    code = owner.create_owner_invite(conn, a1_exp, route="大学の掲示", relation="yes")
    sid = owner.start_owner_session(conn, code)["id"]
    assert owner.owner_step(conn, sid) == "conditions"
    with pytest.raises(core_errors.TrialError, match="レビューの投稿"):
        owner.save_conditions(conn, sid, {}, profile={**PROFILE, "usage_frequency": ""})
    assert (
        owner.owner_step(conn, sid) == "conditions"
        and owner.owner_profile(conn, sid) is None
    )
    owner.save_conditions(conn, sid, {}, profile=PROFILE)
    owner.save_conditions(
        conn, sid, {}
    )  # 省くと保存済みの回答を使い，同じ内容は増やさない
    assert (
        owner.owner_step(conn, sid) == "task"
        and owner.owner_profile(conn, sid) == PROFILE
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) AS n FROM owner_profile WHERE session_id = ?", (sid,)
        ).fetchone()["n"]
        == 1
    )
    row = next(
        r for r in owner.owner_session_rows(conn, a1_exp) if r["session_id"] == sid
    )
    assert {k: row[k] for k in ("route", "relation", *PROFILE)} == {
        "route": "大学の掲示",
        "relation": "yes",
        **PROFILE,
    }
    csv_text = (
        TestClient(create_app(settings))
        .get(f"/research/owner/{a1_exp}/sessions.csv")
        .text
    )
    header = csv_text.lstrip("﻿").splitlines()[0].split(",")
    assert {
        "route",
        "relation",
        "posted_review",
        "usage_period",
        "usage_frequency",
    } <= set(header)
    assert "大学の掲示" in csv_text and "1m_6m" in csv_text
    bundle = export.export_bundle(conn, tmp_path / "bundle.zip")
    with zipfile.ZipFile(bundle) as zf:
        assert "1m_6m" in zf.read("tables/owner_profile.csv").decode("utf-8")
        assert "大学の掲示" in zf.read("tables/owner_invite.csv").decode("utf-8")
        assert "adopted" in zf.read("tables/mention_choice.csv").decode("utf-8")
        assert "choice_order" in zf.read("tables/owner_reaction.csv").decode("utf-8")
        assert "owner_profile" in json.loads(zf.read("data-dictionary.json"))


def test_the_first_screen_asks_the_participant_record_in_plain_words(
    conn, settings, demo_result
):
    client = TestClient(create_app(settings))
    first = client.post("/o", data={"code": demo_result["owner_a1_code"]}).text
    for text, options in study1_design.PROFILE_QUESTIONS.values():
        assert text in first and all(label in first for label in options.values())
    assert not any(term in first for term in ("記述箇所", "商品属性", "言及"))
    kept = client.post("/o/conditions", data={**PROFILE, "usage_period": ""}).text
    assert "選んでください" in kept and re.search(
        r'value="yes"[^>]*checked', kept
    )  # 選んだものは残す


# --- 版14からの移行 ----------------------------------------------------------------------


def test_a_version_14_database_is_migrated_without_rewriting_rows(tmp_path):
    path = tmp_path / "v14.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA
    schema = schema.replace(
        ",\n  route         TEXT NOT NULL DEFAULT '',\n  relation      TEXT NOT NULL DEFAULT ''",
        "",
    )
    schema = schema.replace(",\n  choice_order TEXT NOT NULL DEFAULT ''", "")
    for table in ("mention_choice", "owner_profile"):
        schema = re.sub(
            rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", "", schema, flags=re.S
        )
        schema = re.sub(
            rf"CREATE INDEX IF NOT EXISTS {table}_\w+ ON {table}\(.*?\);", "", schema
        )
    old.executescript(schema)
    assert "route" not in [r[1] for r in old.execute("PRAGMA table_info(owner_invite)")]
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '14')")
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
    assert {"route", "relation"} <= {
        r[1] for r in conn.execute("PRAGMA table_info(owner_invite)")
    }
    assert "choice_order" in {
        r[1] for r in conn.execute("PRAGMA table_info(owner_reaction)")
    }
    assert (
        conn.execute("SELECT name FROM experiment WHERE id = 'exp_old'").fetchone()[0]
        == "旧"
    )
    conn.execute("SELECT * FROM mention_choice").fetchall()
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM owner_profile")  # 新しい表も書き換え不可
        conn.execute("INSERT INTO owner_profile(id) VALUES('x')")
    conn.close()
