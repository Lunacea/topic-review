"""予備調査（修士論文8.3）：書き出し，見ていたレビュー要素の選択，聞き取りと確認，同意，版24への移行."""

from __future__ import annotations

import csv
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.demo import setup as demo
from review_study.participants import consent
from review_study.studies.prestudy import service as prestudy
from review_study.web.app import create_app


def _materials(conn) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT m.id FROM material m JOIN mention x ON x.material_id = m.id ORDER BY m.id"
    ).fetchall()
    assert len(rows) >= 2
    return [rows[0]["id"], rows[1]["id"]]


@pytest.fixture
def setup(conn):
    demo.setup(conn)
    mats = _materials(conn)
    pid = prestudy.create(conn, "予備調査", mats)
    return pid, mats


def test_invites_balance_first_product(conn, setup):
    pid, _ = setup
    codes = prestudy.create_invites(conn, pid, 4)
    firsts = [c["first_ord"] for c in codes]
    assert sorted(firsts[:2]) == [0, 1] and sorted(firsts[2:]) == [0, 1]
    one = prestudy.create_invites(conn, pid, 1)
    two = prestudy.create_invites(conn, pid, 1)
    assert {one[0]["first_ord"], two[0]["first_ord"]} == {0, 1}
    stored = conn.execute("SELECT * FROM prestudy_invite").fetchall()
    assert all(c["code"] not in {r["code_hash"] for r in stored} for c in codes)


def test_create_needs_two_different_products(conn, setup):
    _, mats = setup
    with pytest.raises(TrialError):
        prestudy.create(conn, "x", [mats[0], mats[0]])
    with pytest.raises(TrialError):
        prestudy.create(conn, "x", [mats[0], "missing"])


def test_session_flow(conn, setup):
    pid, mats = setup
    code = prestudy.create_invites(conn, pid, 1)[0]["code"]
    session = prestudy.start(conn, code)
    assert prestudy.current_path(conn, session) == "/s/intro"
    prestudy.begin(conn, session)
    assert prestudy.current_path(conn, session) == "/s/page"
    first = prestudy.material_for(conn, session, 0)
    assert first == mats[session["first_ord"]]
    a = prestudy.add_need(conn, session, "  ペットの毛は\n取れるか  ")
    b = prestudy.add_need(conn, session, "音の大きさ")
    with pytest.raises(TrialError):
        prestudy.add_need(conn, session, "   ")
    with pytest.raises(TrialError):
        prestudy.add_need(conn, session, "あ" * (prestudy.MAX_NEED_CHARS + 1))
    mention = conn.execute(
        "SELECT id FROM mention WHERE material_id = ? LIMIT 1", (first,)
    ).fetchone()["id"]
    other = conn.execute(
        "SELECT id FROM mention WHERE material_id != ? LIMIT 1", (first,)
    ).fetchone()["id"]
    prestudy.pick(conn, session, a, mention)
    with pytest.raises(TrialError):
        prestudy.pick(conn, session, a, other)
    prestudy.remove_need(conn, session, b)
    rows = prestudy.needs(conn, session["id"], 0)
    assert [r["text"] for r in rows] == ["ペットの毛は 取れるか"]
    assert rows[0]["mention_id"] == mention and rows[0]["mention_text"]
    prestudy.advance(conn, session)
    session = prestudy.get_session(conn, session["id"])
    assert session["step"] == 1
    # 前の商品の知りたいことは，次の商品の画面では変えられない
    with pytest.raises(TrialError):
        prestudy.remove_need(conn, session, a)
    prestudy.add_need(conn, session, "電池の持ち")
    prestudy.advance(conn, session)
    session = prestudy.get_session(conn, session["id"])
    assert prestudy.current_path(conn, session) == "/s/done"
    with pytest.raises(TrialError):
        prestudy.add_need(conn, session, "まだ書く")
    with pytest.raises(TrialError):
        prestudy.start(conn, code)
    kinds = [
        r["kind"]
        for r in conn.execute(
            "SELECT kind FROM prestudy_event WHERE session_id = ? ORDER BY rowid",
            (session["id"],),
        )
    ]
    assert kinds == ["start", "add", "add", "pick", "remove", "next", "add", "end"]


def test_check_history_and_candidates(conn, setup):
    pid, _ = setup
    code = prestudy.create_invites(conn, pid, 1)[0]["code"]
    session = prestudy.start(conn, code)
    prestudy.begin(conn, session)
    need = prestudy.add_need(conn, session, "毛が取れるか")
    base = {
        "what": "毛の取れ具合",
        "conditions": "長毛の猫",
        "influence": "hesitate",
        "usual": "動画を見る",
        "written": "insufficient",
        "experience": "needed",
        "rubric": "取れる割合と毛の長さ",
        "rubric_ok": "1",
    }
    with pytest.raises(TrialError):
        prestudy.save_check(conn, need, {**base, "adopted": "yes"})
    with pytest.raises(TrialError):
        prestudy.save_check(conn, need, {**base, "written": "somewhere"})
    prestudy.save_check(conn, need, {**base, "influence": "none"})
    assert not prestudy.need_rows(conn, pid)[0]["candidate"]
    prestudy.save_check(
        conn, need, {**base, "adopted": "yes", "reason": "条件を満たす"}
    )
    assert conn.execute("SELECT COUNT(*) FROM prestudy_check").fetchone()[0] == 2
    row = prestudy.need_rows(conn, pid)[0]
    assert row["candidate"] and row["check"]["adopted"] == "yes"
    summary = {s["name"]: s for s in prestudy.summary(conn, pid)}
    assert sum(s["insufficient"] for s in summary.values()) == 1
    assert sum(s["adopted"] for s in summary.values()) == 1
    csv_row = prestudy.csv_rows(conn, pid)[0]
    assert csv_row["candidate"] == 1 and csv_row["rubric_ok"] == 1
    # 確認の記録は書き換えられない
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE prestudy_check SET reason = 'x'")


def test_participant_screens(settings, conn, setup, monkeypatch):
    monkeypatch.delenv("STUDY_CONSENT", raising=False)
    pid, _ = setup
    code = prestudy.create_invites(conn, pid, 1)[0]["code"]
    client = TestClient(create_app(settings))
    assert client.get("/s/page", follow_redirects=False).status_code == 403
    bad = client.post("/s", data={"code": "wrong"}, follow_redirects=False)
    assert bad.headers["location"].startswith("/s?error=")
    res = client.post("/s", data={"code": code}, follow_redirects=False)
    assert res.headers["location"] == "/s/intro"
    assert (
        client.get("/s/page", follow_redirects=False).headers["location"] == "/s/intro"
    )
    assert "この調査ですること" in client.get("/s/intro").text
    client.post("/s/intro")
    page = client.get("/s/page").text
    session = conn.execute("SELECT * FROM prestudy_session").fetchone()
    first = prestudy.material_for(conn, session, 0)
    name = conn.execute("SELECT name FROM material WHERE id = ?", (first,)).fetchone()[
        0
    ]
    assert name in page and "商品 1／2" in page
    # 書く前の商品ページには，レビュー要素の印を付けない
    assert "s-pick-mark" not in page and "mention-mark" not in page
    client.post("/s/need", data={"text": "吸引力は落ちないか"})
    need = conn.execute("SELECT id FROM prestudy_need").fetchone()["id"]
    page = client.get("/s/page").text
    assert "吸引力は落ちないか" in page and f"/s/pick/{need}" in page
    pick = client.get(f"/s/pick/{need}").text
    assert "s-pick-mark" in pick
    mention = conn.execute(
        "SELECT id FROM mention WHERE material_id = ? LIMIT 1", (first,)
    ).fetchone()["id"]
    res = client.post(
        f"/s/pick/{need}", data={"mention_id": mention}, follow_redirects=False
    )
    assert res.headers["location"] == f"/s/page#need-{need}"
    assert "見ていた部分：" in client.get("/s/page").text
    empty = client.post("/s/need", data={"text": " "}, follow_redirects=False)
    assert "error=" in empty.headers["location"]
    client.post("/s/advance")
    assert "商品 2／2" in client.get("/s/page").text
    res = client.post("/s/advance", follow_redirects=False)
    assert res.headers["location"] == "/s/done"
    assert "ありがとうございました" in client.get("/s/done").text
    assert (
        client.get("/s/page", follow_redirects=False).headers["location"] == "/s/done"
    )


def test_screen_consent_for_prestudy(settings, conn, setup, monkeypatch):
    monkeypatch.setenv("STUDY_CONSENT", "screen")
    pid, _ = setup
    code = prestudy.create_invites(conn, pid, 1)[0]["code"]
    client = TestClient(create_app(settings))
    res = client.post("/s", data={"code": code}, follow_redirects=False)
    assert res.headers["location"] == "/s/consent"
    assert (
        client.get("/s/intro", follow_redirects=False).headers["location"]
        == "/s/consent"
    )
    assert consent.SURVEY.heading in client.get("/s/consent").text
    res = client.post("/s/consent", data={"agree": "yes"}, follow_redirects=False)
    assert res.headers["location"] == "/s/intro"
    assert [r["kind"] for r in conn.execute("SELECT kind FROM consent")] == ["prestudy"]


def test_research_screens(settings, conn, monkeypatch):
    demo.setup(conn)
    mats = _materials(conn)
    client = TestClient(create_app(settings))
    res = client.post(
        "/research/prestudy",
        data={"name": "予備", "material_a": mats[0], "material_b": mats[1]},
        follow_redirects=False,
    )
    assert "done=" in res.headers["location"]
    pid = conn.execute("SELECT id FROM prestudy").fetchone()["id"]
    page = client.post(f"/research/prestudy/{pid}/invites", data={"count": 2}).text
    assert "作成した招待コード" in page
    stored = conn.execute("SELECT COUNT(*) FROM prestudy_invite").fetchone()[0]
    assert stored == 2
    code = prestudy.create_invites(conn, pid, 1)[0]["code"]
    session = prestudy.start(conn, code)
    prestudy.begin(conn, session)
    need = prestudy.add_need(conn, session, "掃除の音")
    detail = client.get(f"/research/prestudy/{pid}").text
    assert "掃除の音" in detail and f"/research/prestudy/need/{need}" in detail
    form = client.get(f"/research/prestudy/need/{need}").text
    assert "表14" in form
    # 理由がないと記録せず，書いた内容は残して示す
    res = client.post(
        f"/research/prestudy/need/{need}",
        data={"what": "音の大きさを知りたい", "adopted": "no"},
    )
    assert "理由を書く" in res.text and "音の大きさを知りたい" in res.text
    res = client.post(
        f"/research/prestudy/need/{need}",
        data={
            "what": "音の大きさ",
            "adopted": "no",
            "reason": "仕様に書かれている",
            "written": "info",
        },
        follow_redirects=False,
    )
    assert "done=" in res.headers["location"]
    body = client.get(f"/research/prestudy/{pid}/needs.csv").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(body)))
    assert rows[0]["text"] == "掃除の音" and rows[0]["adopted"] == "no"


def test_research_screens_need_token(settings, conn, monkeypatch):
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "a-long-enough-research-token")
    client = TestClient(create_app(settings))
    assert client.get("/research/prestudy", follow_redirects=False).status_code == 303
    assert client.post("/research/prestudy", data={"name": "x"}).status_code == 403


def test_migration_from_23_keeps_consent(settings, conn):
    conn.execute(
        "INSERT INTO consent (id, kind, subject_id, version, created_at) "
        "VALUES ('c1', 'buyer', 's1', 'consent-1', 'now')"
    )
    # 版23のファイルを作る：予備調査の表がなく，同意の対象は buyer と participation だけ
    for table in (
        "prestudy_check",
        "prestudy_event",
        "prestudy_need",
        "prestudy_session",
        "prestudy_invite",
        "prestudy_product",
        "prestudy",
    ):
        conn.execute(f"DROP TABLE {table}")
    conn.execute(
        "CREATE TABLE consent_old (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('buyer','participation')), "
        "subject_id TEXT NOT NULL, version TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (kind, subject_id))"
    )
    conn.execute("INSERT INTO consent_old SELECT * FROM consent")
    conn.execute("DROP TABLE consent")
    conn.execute("ALTER TABLE consent_old RENAME TO consent")
    conn.execute("UPDATE schema_meta SET value = '23' WHERE key = 'version'")
    conn.close()
    migrated = db.open_db(settings.db_path)
    try:
        assert (
            migrated.execute(
                "SELECT value FROM schema_meta WHERE key = 'version'"
            ).fetchone()[0]
            == "24"
        )
        assert [
            tuple(r)
            for r in migrated.execute("SELECT id, kind, subject_id FROM consent")
        ] == [("c1", "buyer", "s1")]
        migrated.execute(
            "INSERT INTO consent (id, kind, subject_id, version, created_at) "
            "VALUES ('c2', 'prestudy', 's2', 'consent-1', 'now')"
        )
        with pytest.raises(sqlite3.DatabaseError):
            migrated.execute("DELETE FROM consent")
        assert migrated.execute("SELECT COUNT(*) FROM prestudy").fetchone()[0] == 0
    finally:
        migrated.close()


def test_design_page_follows_the_thesis(settings, conn):
    from review_study.web import logic

    client = TestClient(create_app(settings))
    page = client.get("/research/design").text
    for study in logic.ORDER:
        assert study["title"] in page and f'id="logic-{study["key"]}"' in page
    assert "研究1" not in page and "研究2" not in page
    assert "/research/accuracy" in page and "/research/prestudy" in page
