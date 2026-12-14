"""言語モデルの接続先，提示前の個人の情報の確認，分析用の書き出し，撤回（S10.9．表4のH1，倫理の文書の表1と撤回）.

接続先は許可した先（既定は同じ計算機と研究室の中のアドレス）に限り，許可していない先には生成・補助分析の生成し直し・
埋め込みのどれも送らないこと，llm_run に接続先とモデル名を残すこと，`study llm check` が接続しないことを確かめる．
試験はどれもネットワークに接続しない（httpx の接続を差し替え，使われたら失敗にする）．
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from support.common import map_questions
from support.judging import _two_buyers
from support.mapping import _rule, _within_plan
from support.privacy import _zip_tables
from support.within import _owner

from review_study import cli
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.core.config import Settings
from review_study.demo import setup as demo
from review_study.llm import endpoint
from review_study.llm.adapters.offline import ScriptedChat
from review_study.llm.adapters.ollama import OllamaChat, OllamaEmbed
from review_study.llm.adapters.ollama import httpx as ollama_httpx
from review_study.llm.client import StructuredCaller
from review_study.llm.endpoint import EndpointNotAllowed
from review_study.llm.requests import RequestCandidates
from review_study.privacy import export
from review_study.privacy import withdrawal as wd
from review_study.studies.study1 import analysis as study1
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import regeneration, scoring, survey
from review_study.web.app import create_app


@pytest.fixture
def no_network(monkeypatch):
    """接続を試みたら失敗にする."""

    def refuse(*args, **kwargs):
        raise AssertionError("ネットワークに接続しようとした")

    monkeypatch.setattr(ollama_httpx, "Client", refuse)


class _Response:
    def __init__(self, body: dict) -> None:
        self.body = body

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.body


class _FakeClient:
    """許可した接続先への送信を受け取る代わりの接続．送った先を記録する."""

    sent: list[str] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def post(self, url: str, json: dict):  # noqa: A002 - httpx と同じ名前
        _FakeClient.sent.append(url)
        if url.endswith("/api/show"):
            return _Response({"digest": "sha256:lab"})
        content = '{"candidates": [{"text": "寝室で使うとき，モーターの音は気になりますか", "options": []}]}'
        return _Response({"model": json["model"], "message": {"content": content}})


# --- H1：接続先の許可 ---------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://10.2.3.4:11434",
        "http://172.20.0.5:8080",
        "http://192.168.1.10:11434",
        "http://gpu.local:11434",
        "http://[::1]:11434",
        "http://[fd00::5]:11434",
    ],
)
def test_default_policy_allows_only_the_same_computer_and_lab_addresses(url):
    assert endpoint.check(url).allowed


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1",
        "http://8.8.8.8:11434",
        "http://172.32.0.1:11434",
        "http://example.com",
        "http://labserver:11434",
        "ftp://10.0.0.1",
        "not a url",
        "http://local:11434",
    ],
)
def test_default_policy_refuses_external_and_unknown_hosts(url):
    result = endpoint.check(url)
    assert not result.allowed and result.reason


def test_configured_allowlist_replaces_the_default_and_supports_names_ranges_ports_and_urls():
    allowed = endpoint.parse_allowed(
        "gpu.lab.example.ac.jp:11434, *.cluster.example.ac.jp, 133.1.0.0/16, https://llm.example.ac.jp"
    )
    assert endpoint.check("http://gpu.lab.example.ac.jp:11434", allowed).allowed
    assert not endpoint.check(
        "http://gpu.lab.example.ac.jp:8080", allowed
    ).allowed  # ポートが違う
    assert endpoint.check("http://node3.cluster.example.ac.jp:11434", allowed).allowed
    assert not endpoint.check("http://cluster.example.ac.jp:11434", allowed).allowed
    assert endpoint.check("http://133.1.2.3:11434", allowed).allowed
    assert endpoint.check("https://llm.example.ac.jp/api", allowed).allowed
    assert not endpoint.check("http://llm.example.ac.jp", allowed).allowed  # 方式が違う
    assert not endpoint.check(
        "http://127.0.0.1:11434", allowed
    ).allowed  # 設定すると既定の範囲は含めない
    assert endpoint.check(
        "http://127.0.0.1:11434", ("private", "gpu.lab.example.ac.jp")
    ).allowed


def test_credentials_are_never_shown_or_recorded():
    url = "http://user:secret@10.0.0.5:11434/api"
    assert endpoint.sanitize(url) == "http://10.0.0.5:11434/api"
    assert endpoint.host_of(url) == "http://10.0.0.5:11434"
    assert "secret" not in endpoint.check(url).url


def test_generation_and_embeddings_refuse_a_non_allowed_endpoint_without_sending(
    no_network,
):
    chat = OllamaChat(base_url="https://api.openai.com", model="gpt")
    with pytest.raises(EndpointNotAllowed, match="送らない"):
        chat.chat(system="s", user="u", json_schema={})
    with pytest.raises(EndpointNotAllowed):
        chat.digest()
    embed = OllamaEmbed(base_url="https://api.example.com", model="e")
    with pytest.raises(EndpointNotAllowed, match="埋め込み"):
        embed.embed(["個人の情報を含むかもしれない文"])
    # 許可を設定すれば，研究室の外の名前でも許可した名前だけに送る（ここでは接続しないので許可の判断だけを見る）
    OllamaEmbed(
        base_url="http://gpu.lab.example.ac.jp:11434",
        model="e",
        allowed=("gpu.lab.example.ac.jp",),
    ).check_endpoint()


def test_llm_run_records_the_refusal_and_the_endpoint_and_model(
    conn, settings, no_network
):
    caller = StructuredCaller(
        conn,
        settings,
        OllamaChat(base_url="https://user:pw@api.openai.com", model="gpt-x"),
    )
    with pytest.raises(EndpointNotAllowed):
        caller.call(
            kind="request_candidates",
            prompt_version="v",
            schema_version="1",
            model_cls=RequestCandidates,
            system="s",
            user="購入検討者の入力",
        )
    row = conn.execute("SELECT * FROM llm_run ORDER BY rowid DESC LIMIT 1").fetchone()
    assert (row["valid"], row["model"], row["endpoint"], row["output"]) == (
        0,
        "gpt-x",
        "https://api.openai.com",
        None,
    )
    assert (
        "送らない" in row["error"]
        and "pw" not in row["error"]
        and "購入検討者の入力" not in (row["params"] + row["error"])
    )

    offline = StructuredCaller(
        conn,
        settings,
        ScriptedChat(
            ['{"candidates": [{"text": "寝室での音は気になりますか", "options": []}]}']
        ),
    )
    offline.call(
        kind="request_candidates",
        prompt_version="v",
        schema_version="1",
        model_cls=RequestCandidates,
        system="s",
        user="u",
    )
    row = conn.execute("SELECT * FROM llm_run ORDER BY rowid DESC LIMIT 1").fetchone()
    assert (row["valid"], row["endpoint"], row["model"]) == (
        1,
        "offline",
        "offline-scripted",
    )


def test_llm_run_records_the_lab_endpoint_host_without_credentials(
    conn, settings, monkeypatch
):
    _FakeClient.sent = []
    monkeypatch.setattr(ollama_httpx, "Client", _FakeClient)
    caller = StructuredCaller(
        conn,
        settings,
        OllamaChat(base_url="http://lab:pw@10.0.0.5:11434/v1", model="qwen3:8b"),
    )
    value, run_id, cached = caller.call(
        kind="request_candidates",
        prompt_version="v",
        schema_version="1",
        model_cls=RequestCandidates,
        system="s",
        user="u",
    )
    row = conn.execute("SELECT * FROM llm_run WHERE id = ?", (run_id,)).fetchone()
    assert (row["valid"], row["endpoint"], row["model"], row["model_digest"]) == (
        1,
        "http://10.0.0.5:11434",
        "qwen3:8b",
        "sha256:lab",
    )
    assert _FakeClient.sent and all(
        u.startswith("http://lab:pw@10.0.0.5:11434/api/") for u in _FakeClient.sent
    )


def test_llm_check_prints_endpoints_and_does_not_connect(
    monkeypatch, capsys, no_network
):
    monkeypatch.setenv("STUDY_BASE_URL", "http://10.0.0.5:11434")
    monkeypatch.setenv("STUDY_CHAT_MODEL", "lab-model")
    monkeypatch.setenv("STUDY_EMBED_PROVIDER", "hash")
    monkeypatch.delenv("STUDY_LLM_ALLOWED", raising=False)
    assert cli.main(["llm", "check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["chat"] == {
        **report["chat"],
        "base_url": "http://10.0.0.5:11434",
        "model": "lab-model",
        "allowed": True,
    }
    assert report["embed"]["allowed"] and "connection" not in report
    monkeypatch.setenv("STUDY_BASE_URL", "https://api.openai.com")
    assert cli.main(["llm", "check"]) == 2
    assert json.loads(capsys.readouterr().out)["chat"]["allowed"] is False
    assert (
        cli.main(["llm", "check", "--connect"]) == 2
    )  # 許可していない先には --connect でも接続しない
    assert "chat" not in json.loads(capsys.readouterr().out)["connection"]
    monkeypatch.setenv("STUDY_LLM_ALLOWED", "api.openai.com")
    assert cli.main(["llm", "check"]) == 0


def _model_plan(conn) -> tuple[str, dict]:
    exp = _within_plan(conn, "接続先", inference="template")
    made = _two_buyers(conn, exp)
    conn.execute("DROP TRIGGER trial_plan_no_update")
    ui = study2_planning.plan(conn, exp)["ui"]
    conn.execute(
        "UPDATE trial_plan SET ui = ? WHERE experiment_id = ?",
        (db.jdump({**ui, "inference": "model"}), exp),
    )
    return exp, made


def test_regeneration_refuses_a_non_allowed_endpoint(
    conn, settings, monkeypatch, capsys, no_network
):
    exp, _ = _model_plan(conn)
    caller = StructuredCaller(
        conn, settings, OllamaChat(base_url="https://api.example.com", model="m")
    )
    with pytest.raises(core_errors.TrialError, match="補助分析の生成を止めた"):
        regeneration.regenerate(conn, exp, caller)
    assert conn.execute("SELECT COUNT(*) FROM regeneration").fetchone()[0] == 0
    monkeypatch.setenv("STUDY_BASE_URL", "https://api.example.com")
    assert (
        cli.main(
            ["--db", str(settings.db_path), "score", "regenerate", "--experiment", exp]
        )
        == 2
    )
    assert "送らない" in capsys.readouterr().err


# --- 提示前の個人の情報の確認 ------------------------------------------------------------


def _mark(conn, exp: str, marks: dict[str, tuple[str, str]], pass_: str = "1") -> int:
    """判定表の personal_info と presentation_text だけを記入して取り込む（need_key は空のまま）."""
    rows = []
    for r in scoring.mapping_sheet(conn, exp, pass_):
        value, text = next(
            ((v, t) for key, (v, t) in marks.items() if key in r["question"]), ("", "")
        )
        rows.append(
            {**r, "need_key": "", "personal_info": value, "presentation_text": text}
        )
    before = conn.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0]
    scoring.import_mapping(conn, exp, pass_, rows)
    return (
        conn.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0]
        - before
    )


def _answer_all(conn, exp: str, slots=(0, 0, 1)) -> list[str]:
    sessions = []
    for slot in slots:
        sid = answer.start_answer_session(
            conn,
            answer.create_answer_invite(conn, exp, slot_ord=slot, label="知人の紹介"),
        )["id"]
        for item in answer.queue(conn, sid):
            answer.mark_shown(conn, sid, item["id"])
            answer.save_answer(
                conn, sid, item["id"], gate="can", text="山田です．寝室では気にならない"
            )
        answer.finish(conn, sid)
        sessions.append(sid)
    return sessions


def test_redacted_text_is_shown_to_owners_original_is_kept_and_withheld_is_not_assigned(
    conn,
):
    exp = _within_plan(conn, "提示前の確認")
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    sheet = scoring.mapping_sheet(conn, exp, "1")
    assert {"personal_info", "presentation_text"} <= set(sheet[0])
    with pytest.raises(core_errors.TrialError, match="presentation_text に示す文"):
        _mark(conn, exp, {made["motor"]: ("redact", "")})
    with pytest.raises(core_errors.TrialError, match="personal_info は"):
        _mark(conn, exp, {made["motor"]: ("maybe", "")})
    redacted = "寝るときに使う場合，モーターの音は気になりますか"
    assert (
        _mark(
            conn,
            exp,
            {
                made["motor"]: ("redact", redacted),
                "ごみ捨て": ("withhold", ""),
                "色は": ("no", ""),
            },
        )
        == 2
    )
    assert (
        _mark(
            conn,
            exp,
            {made["motor"]: ("redact", redacted), "ごみ捨て": ("withhold", "")},
        )
        == 0
    )  # 同じ値は追記しない
    assert (
        _mark(conn, exp, {}, pass_="2") == 0
    )  # 2回目の判定表に書き出した現在の値もそのまま
    second = {r["question"]: r for r in scoring.mapping_sheet(conn, exp, "2")}
    assert (
        second[made["motor"]]["personal_info"],
        second[made["motor"]]["presentation_text"],
    ) == ("redact", redacted)
    record = conn.execute(
        "SELECT * FROM question_presentation WHERE decision = 'redact'"
    ).fetchone()
    assert (record["original_text"], record["presentation_text"]) == (
        made["motor"],
        redacted,
    )
    counts = scoring.presentation_counts(conn, exp)
    assert counts["role"]["redact"] == 1 and counts["free_text"]["withhold"] == 1

    frames = {
        (f["session_id"], f["need_key"], f["phase"]): f
        for f in scoring.frame_rows(conn, exp)
    }
    withheld = frames[(made["b"], "n4", 2)]
    assert (
        withheld["status"] == "withheld" and withheld["status"] in scoring.FRAME_MISSING
    )
    seen: list[str] = []
    for slot in (0, 0, 1):
        sid = answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=slot)
        )["id"]
        for item in answer.queue(conn, sid):
            view = answer.request_view(conn, item, answer.get_answer_session(conn, sid))
            seen.append(view["text"])
            if item["text"] == made["motor"]:
                assert view["presentation"] == "redact"
            answer.mark_shown(conn, sid, item["id"])
            answer.save_answer(conn, sid, item["id"], gate="can", text="気にならない")
        answer.finish(conn, sid)
    assert redacted in seen and made["motor"] not in seen
    assert not any("ごみ捨て" in t for t in seen)  # 示さないとした質問は割り当てない
    rows = {
        (f["session_id"], f["need_key"], f["phase"]): f
        for f in scoring.frame_rows(conn, exp)
    }
    motor = rows[(made["b"], "n2", 1)]
    assert (
        motor["presentation"] == "redact" and motor["question"] == made["motor"]
    )  # 採点には元の文
    assert rows[(made["a"], "n2", 1)]["presentation"] == "as_is"
    assert all(r["question"] != redacted for r in scoring.answer_units(conn, exp))
    mapping = {r["question"]: r for r in scoring.mapping_rows(conn, exp)}
    assert (
        mapping[made["motor"]]["presentation"] == "redact"
        and mapping["ごみ捨てはどうですか"]["presentation"] == "withhold"
    )


# --- 分析用の書き出し -------------------------------------------------------------------


def test_analysis_export_excludes_identifiers_and_free_text_and_has_a_dictionary(
    conn, settings, tmp_path, capsys
):
    exp = _within_plan(conn, "分析用")
    made = _two_buyers(conn, exp)
    study2_invitations.create_invite(
        conn,
        exp,
        method="role",
        first_slot=0,
        label="佐藤さん（研究室の後輩）",
        conditions=["role", "free_text"],
    )
    map_questions(conn, exp, _rule(made))
    redacted = "寝るときに使う場合，モーターの音は気になりますか"
    _mark(conn, exp, {made["motor"]: ("redact", redacted)})
    conn.execute(
        "INSERT INTO experiment(id, name, note, created_at) VALUES('exp_note', 'メモ', '鈴木さんの連絡先', 'now')"
    )
    _answer_all(conn, exp)
    out = tmp_path / "analysis.zip"
    assert (
        cli.main(
            ["--db", str(settings.db_path), "export", "--analysis", "--out", str(out)]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["kind"] == "analysis"
    zf, tables = _zip_tables(out)
    raw = b"".join(zf.read(n) for n in zf.namelist()).decode("utf-8")
    for secret in (
        "佐藤さん",
        "知人の紹介",
        "山田です",
        "鈴木さんの連絡先",
        made["motor"],
    ):
        assert secret not in raw, secret
    assert (
        "label" not in tables["trial_invite"][0]
        and "code_hash" not in tables["trial_invite"][0]
    )
    assert "text" not in tables["answer"][0] and tables["answer"][0]["gate"] == "can"
    assert (
        "reason" not in tables["trial_rating"][0]
        and "note" not in tables["experiment"][0]
    )
    assert {"output", "error"} <= set(dictionary_dropped(zf, "llm_run"))
    requests = {r["id"]: r for r in tables["request"]}
    assert any(
        r["text"] == redacted and r["text_checked"] == "redact"
        for r in requests.values()
    )
    assert "original_text" not in tables["question_presentation"][0]
    assert {r["id"] for r in tables["trial_session"]} >= {
        made["a"],
        made["b"],
    }  # 仮名のIDは残す
    dictionary = json.loads(zf.read("data-dictionary.json"))
    assert (
        "label" in dictionary["tables"]["trial_invite"]["dropped"]
        and "owner_answer" in dictionary["excluded_tables"]
    )
    assert "request.text" in dictionary["tables"]["request"]["transformed"]
    assert json.loads(zf.read("manifest.json"))["kind"] == "analysis"
    # 全件の書き出し（研究者用）はそのまま残す
    full = export.export_bundle(conn, tmp_path / "full.zip")
    assert "佐藤さん" in zipfile.ZipFile(full).read("tables/trial_invite.csv").decode(
        "utf-8"
    )


def dictionary_dropped(zf: zipfile.ZipFile, table: str) -> list[str]:
    return json.loads(zf.read("data-dictionary.json"))["tables"][table]["dropped"]


# --- 撤回 -------------------------------------------------------------------------


def test_withdrawn_buyer_is_excluded_from_sheets_analysis_assignment_surveys_and_exports(
    conn, settings, tmp_path
):
    exp = _within_plan(conn, "撤回（購入検討者）")
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    with pytest.raises(core_errors.TrialError, match="理由の区分"):
        wd.withdraw(conn, "buyer", made["b"], "because")
    kind, subject = wd.resolve_code(conn, made["code_b"])
    assert (kind, subject) == ("buyer", made["b"])
    record = wd.withdraw(conn, kind, subject, "participant_request")
    assert record["sessions"] == {"trial_session": [made["b"]]}
    with pytest.raises(core_errors.TrialError, match="すでに記録"):
        wd.withdraw(conn, "buyer", made["b"], "other")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM withdrawal")  # 撤回の記録も取り消さない

    assert {s["id"] for s in scoring.within_sessions(conn, exp)} == {made["a"]}
    assert all(r["session_id"] != made["b"] for r in scoring.mapping_units(conn, exp))
    assert all(
        made["motor"] != r["question"] for r in scoring.mapping_sheet(conn, exp, "1")
    )
    assert all(f["session_id"] != made["b"] for f in scoring.frame_rows(conn, exp))
    assert all(p["session_id"] != made["b"] for p in scoring.phase_rows(conn, exp))
    seen = []
    for slot in (0, 1):
        sid = answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=slot)
        )["id"]
        seen += [i["text"] for i in answer.queue(conn, sid)]
        answer.finish(conn, sid)
    assert seen and made["motor"] not in seen and not any("ごみ捨て" in t for t in seen)
    core_recruitment.close_recruitment(conn, exp, "answer")
    from review_study.privacy import answer_review

    answer_review.import_rows(
        conn,
        exp,
        [{**r, "personal_info": "no"} for r in answer_review.sheet(conn, exp)],
    )
    survey.open_survey(conn, exp)
    with pytest.raises(core_errors.TrialError):
        survey.session_by_code(conn, made["code_b"])
    survey.session_by_code(conn, made["code_a"])
    full = zipfile.ZipFile(export.export_bundle(conn, tmp_path / "full.zip"))
    marked = list(
        csv.DictReader(io.StringIO(full.read("withdrawn.csv").decode("utf-8")))
    )
    assert [(r["kind"], r["subject_id"], r["reason"]) for r in marked] == [
        ("buyer", made["b"], "participant_request")
    ]
    assert made["b"] in full.read("tables/trial_session.csv").decode(
        "utf-8"
    )  # 全件の書き出しには行が残る
    assert json.loads(full.read("manifest.json"))["withdrawn"] == 1
    _, tables = _zip_tables(export.analysis_bundle(conn, tmp_path / "analysis.zip"))
    for table in (
        "trial_session",
        "trial_record",
        "request",
        "trial_rating",
        "trial_event",
    ):
        assert all(
            made["b"] not in (r.get("id"), r.get("session_id")) for r in tables[table]
        ), table
    assert all(
        r["question_id"] not in {u for u in wd_question_ids(conn, made["b"])}
        for r in tables["frame_mapping"]
    )


def wd_question_ids(conn, session_id: str) -> set[str]:
    return {
        scoring.question_id(r["session_id"], r["phase"], r["text"])
        for r in conn.execute(
            "SELECT * FROM request WHERE session_id = ?", (session_id,)
        )
        if r["text"]
    }


def test_withdrawn_owner_is_excluded_and_the_question_can_be_assigned_again(
    conn, tmp_path
):
    exp = _within_plan(conn, "撤回（使用経験者）")
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    first = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=1)
    )["id"]
    items = answer.queue(conn, first)
    pump = next(i for i in items if i["text"] == made["pump"])
    answer.mark_shown(conn, first, pump["id"])
    answer.save_answer(conn, first, pump["id"], gate="can", text="ポンプの音は小さい")

    def frame():
        return next(
            f for f in scoring.frame_rows(conn, exp) if f["request_id"] == pump["id"]
        )

    assert frame()["status"] == "answer_unscored" and frame()["presentation"] == "as_is"
    with pytest.raises(core_errors.TrialError, match="見つからない"):
        wd.withdraw(conn, "answer_session", "ass_missing", "other")
    wd.withdraw(conn, "answer_session", first, "consent_issue")
    assert (
        answer.answer_step(conn, first) == "done" and answer.assign(conn, first) == []
    )
    assert frame()["status"] == "not_assigned" and frame()["answer_id"] == ""
    assert all(a["answer_session_id"] != first for a in answer.answer_rows(conn, exp))
    assert all(
        u["answer_id"] == "" or u["owner_session_id"] != first
        for u in scoring.answer_units(conn, exp)
    )
    second = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=1)
    )["id"]
    assert pump["id"] in [
        i["id"] for i in answer.queue(conn, second)
    ]  # ほかの使用経験者に割り当て直せる
    answer.save_answer(conn, second, pump["id"], gate="can", text="静か")
    assert frame()["owner_session_id"] == second
    _, tables = _zip_tables(export.analysis_bundle(conn, tmp_path / "analysis.zip"))
    assert all(r["id"] != first for r in tables["answer_session"])
    assert all(
        r["session_id"] != first
        for r in tables["answer"] + tables["answer_assignment"] + tables["answer_event"]
    )


def test_withdrawn_owner_is_excluded_from_study1(conn):
    material_id = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])[
        "slots"
    ][0]["material_id"]
    exp = owner.create_owner_plan(
        conn, name="撤回（研究1）", material_id=material_id, conditions={}
    )
    page = owner._page_from_snapshot(conn, owner.owner_plan(conn, exp)["snapshot_id"])
    target = next(mid for mid, m in page["mentions"].items() if m["key"] == "p1m4")
    sessions = [_owner(conn, exp, {target: v}) for v in ("content", "opposite")]
    assert len(study1.responses(conn, exp)) == 2
    wd.withdraw(conn, "owner_session", sessions[1], "participant_request")
    assert [r["owner_session_id"] for r in study1.responses(conn, exp)] == [sessions[0]]
    assert [r["session_id"] for r in owner.owner_session_rows(conn, exp)] == [
        sessions[0]
    ]


def test_research_screen_records_a_withdrawal_and_offers_the_analysis_export(
    conn, settings
):
    exp = _within_plan(conn, "撤回の画面")
    made = _two_buyers(conn, exp)
    client = TestClient(create_app(settings))
    page = client.get("/research/withdrawals")
    assert (
        page.status_code == 200
        and "撤回を記録する" in page.text
        and "/research/export/analysis" in page.text
    )
    refused = client.post(
        "/research/withdrawals",
        data={"code": made["code_a"], "reason": "participant_request"},
        follow_redirects=True,
    )
    assert "確認の欄" in refused.text and not wd.rows(conn)
    done = client.post(
        "/research/withdrawals",
        data={"code": made["code_a"], "reason": "participant_request", "confirm": "1"},
        follow_redirects=True,
    )
    assert "撤回を記録しました" in done.text and made["a"] in done.text
    assert [r["subject_id"] for r in wd.rows(conn)] == [made["a"]]
    bundle = client.get("/research/export/analysis")
    assert bundle.status_code == 200
    assert (
        json.loads(zipfile.ZipFile(io.BytesIO(bundle.content)).read("manifest.json"))[
            "withdrawn"
        ]
        == 1
    )


def test_cli_withdraw_by_code_and_list(conn, settings, capsys):
    exp = _within_plan(conn, "撤回のCLI")
    made = _two_buyers(conn, exp)
    db_arg = ["--db", str(settings.db_path)]
    assert cli.main([*db_arg, "withdraw", "--reason", "other"]) == 2
    assert (
        cli.main(
            [*db_arg, "withdraw", "--code", made["code_b"], "--reason", "ineligible"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["subject_id"] == made["b"]
    assert cli.main([*db_arg, "withdrawals"]) == 0
    assert (
        json.loads(capsys.readouterr().out)[0]["reason_label"]
        == wd.REASONS["ineligible"]
    )


# --- 版19からの移行 -------------------------------------------------------------------


def test_a_version_19_database_gains_the_endpoint_column_and_new_tables_without_rewriting_rows(
    tmp_path,
):
    import re

    path = tmp_path / "v19.db"
    old = sqlite3.connect(path)
    schema = db._SCHEMA.replace("  endpoint          TEXT NOT NULL DEFAULT '',\n", "")
    for table in ("question_presentation", "withdrawal"):
        schema = re.sub(
            rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", "", schema, flags=re.S
        )
        schema = re.sub(
            rf"CREATE INDEX IF NOT EXISTS {table}_\w+ ON {table}\(.*?\);", "", schema
        )
    old.executescript(schema)
    assert "endpoint" not in {r[1] for r in old.execute("PRAGMA table_info(llm_run)")}
    old.execute("INSERT INTO schema_meta(key, value) VALUES('version', '19')")
    old.execute(
        "INSERT INTO llm_run(id, kind, input_hash, created_at) VALUES('run_old', 'x', 'h', 'now')"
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
        conn.execute("SELECT endpoint FROM llm_run WHERE id = 'run_old'").fetchone()[0]
        == ""
    )
    triggers = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    for table in ("question_presentation", "withdrawal"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert {f"{table}_no_update", f"{table}_no_delete"} <= triggers
    conn.close()


def test_settings_keep_the_allowlist_when_the_database_changes(tmp_path):
    settings = Settings(db_path=tmp_path / "a.db", llm_allowed=("gpu.lab",))
    assert settings.with_db(tmp_path / "b.db").llm_allowed == ("gpu.lab",)
    assert isinstance(httpx.Client, type)
