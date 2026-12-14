"""実験の説明と同意．既定（紙）では画面で同意を求めず，STUDY_CONSENT=screen では同意を記録してから進める."""

from __future__ import annotations

from fastapi.testclient import TestClient
from support.mapping import _within_plan
from support.participation import _owner_plans

from review_study.demo import setup as demo
from review_study.participants import consent, participation
from review_study.web.app import create_app


def _consents(conn) -> list[tuple[str, str]]:
    return [(r["kind"], r["version"]) for r in conn.execute("SELECT * FROM consent")]


def test_paper_mode_does_not_ask_on_screen(settings, conn, monkeypatch):
    monkeypatch.delenv("STUDY_CONSENT", raising=False)
    demo.setup(conn)
    client = TestClient(create_app(settings))
    res = client.post("/p", data={"code": "demo-role"}, follow_redirects=False)
    assert res.headers["location"] == "/p/intro"
    assert "同意書" not in client.get("/p/intro").text and _consents(conn) == []


def test_screen_mode_records_consent_before_the_buyer_task(settings, conn, monkeypatch):
    monkeypatch.setenv("STUDY_CONSENT", "screen")
    demo.setup(conn)
    client = TestClient(create_app(settings))
    res = client.post("/p", data={"code": "demo-role"}, follow_redirects=False)
    assert res.headers["location"] == "/p/consent"
    # 同意する前は，どの画面を開いても同意の画面へ戻る
    assert (
        client.get("/p/intro", follow_redirects=False).headers["location"]
        == "/p/consent"
    )
    page = client.get("/p/consent").text
    assert consent.BUYER.heading in page and "言語モデル" in page and "○○" in page
    again = client.post("/p/consent", data={})
    assert "印を付けてください" in again.text and _consents(conn) == []
    res = client.post("/p/consent", data={"agree": "yes"}, follow_redirects=False)
    assert res.headers["location"] == "/p/intro"
    assert _consents(conn) == [("buyer", consent.VERSION)]


def test_screen_mode_records_consent_before_the_owner_profile(
    settings, conn, monkeypatch
):
    monkeypatch.setenv("STUDY_CONSENT", "screen")
    exp = _within_plan(conn)
    code = participation.create_invite(
        conn, exp, _owner_plans(conn, exp), study_order="owner_first"
    )
    client = TestClient(create_app(settings))
    client.post("/u", data={"code": code})
    assert (
        client.get("/u/profile", follow_redirects=False).headers["location"]
        == "/u/next"
    )
    page = client.get("/u/next").text
    assert consent.OWNER.form_title in page and "経験していない・覚えていない" in page
    res = client.post("/u/consent", data={"agree": "yes"}, follow_redirects=True)
    assert "性別" in res.text
    assert _consents(conn) == [("participation", consent.VERSION)]


def test_contact_is_read_from_a_local_file(tmp_path, monkeypatch):
    monkeypatch.delenv("STUDY_CONSENT_CONTACT", raising=False)
    assert "説明書" in consent.contact_text()
    f = tmp_path / "contact.txt"
    f.write_text("（実験者）\n研究室\n", encoding="utf-8")
    monkeypatch.setenv("STUDY_CONSENT_CONTACT", str(f))
    assert consent.contact_text() == "（実験者）\n研究室"


def test_documents_list_the_same_items_as_the_form():
    for doc in consent.DOCUMENTS.values():
        headings = [h for h, _ in doc.sections]
        assert headings == list(doc.consent_items[:6])
    assert consent.SURVEY.form_title == "調査参加同意書"
    assert all("実験" not in t + b for t, b in consent.SURVEY.notes)
