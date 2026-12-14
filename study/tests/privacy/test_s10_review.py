"""S10の照合で見つけた，データの扱いと負担の計算の回帰試験．"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from support.analysis import _frame
from support.common import map_questions
from support.judging import _two_buyers
from support.mapping import _rule, _within_plan
from support.participation import _owner_plans
from support.privacy import _zip_tables

from review_study.core import db, ids
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.participants import participation
from review_study.privacy import export, withdrawal
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import scoring, survey
from review_study.studies.study2 import tasks as trial


def test_unchecked_questions_block_assignment_and_are_not_exported(conn, tmp_path):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    for pass_ in ("1", "2"):
        scoring.import_mapping(
            conn,
            exp,
            pass_,
            [
                {**r, "need_key": _rule(made)(r)}
                for r in scoring.mapping_sheet(conn, exp, pass_)
            ],
        )
    assert scoring.mapping_agreement(conn, exp)["ready"]
    sid = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=0)
    )["id"]
    with pytest.raises(scoring.MappingNotReady, match="個人の情報の確認"):
        answer.assign(conn, sid)
    _, tables = _zip_tables(export.analysis_bundle(conn, tmp_path / "analysis.zip"))
    assert all(not r["text"] for r in tables["request"])
    assert any(r["text_checked"] == "unchecked" for r in tables["request"])
    map_questions(conn, exp, _rule(made))
    assert answer.assign(conn, sid)


def test_analysis_export_removes_event_text_and_options_and_notes(conn, tmp_path):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    secret = "佐藤の連絡先09012345678"
    trial.log(
        conn,
        made["a"],
        "compose_start",
        phase=1,
        payload={"target": secret, "future_field": secret},
    )
    trial.log(
        conn,
        made["a"],
        "generation",
        phase=1,
        payload={"wait_ms": 321, "future_field": secret},
    )
    request = dict(conn.execute("SELECT * FROM request LIMIT 1").fetchone())
    db.insert(
        conn,
        "request",
        {**request, "id": "req_private_options", "options": db.jdump([secret])},
    )
    choice = dict(conn.execute("SELECT * FROM mention_choice LIMIT 1").fetchone())
    db.insert(
        conn, "mention_choice", {**choice, "id": "choice_private_note", "note": secret}
    )
    zf, tables = _zip_tables(export.analysis_bundle(conn, tmp_path / "analysis.zip"))
    assert secret not in b"".join(zf.read(n) for n in zf.namelist()).decode()
    events = [json.loads(r["payload"]) for r in tables["trial_event"]]
    assert {"wait_ms": 321} in events
    assert "options" not in tables["request"][0]
    assert "note" not in tables["mention_choice"][0]


def test_withdrawal_stops_open_tasks_and_excludes_combined_child_invites(
    conn, tmp_path
):
    exp = _within_plan(conn)
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=["role", "free_text"]
    )
    buyer = study2_invitations.start_session(conn, code)["id"]
    withdrawal.withdraw(conn, "buyer", buyer, "participant_request")
    assert trial.current_step(conn, buyer) == "done"
    with pytest.raises(core_errors.TrialError):
        trial.complete_intro(conn, buyer)

    code = participation.create_invite(conn, exp, _owner_plans(conn, exp))
    person = participation.start(conn, code)["id"]
    owners = participation.owner_sessions(conn, person)
    answers = participation.answer_sessions(conn, person)
    child_invites = {s["invite_id"] for s in [*owners, *answers]}
    withdrawal.withdraw(conn, "participation", person, "participant_request")
    assert all(owner.owner_step(conn, s["id"]) == "done" for s in owners)
    _, tables = _zip_tables(export.analysis_bundle(conn, tmp_path / "analysis.zip"))
    assert not child_invites & {
        r["id"] for t in ("owner_invite", "answer_invite") for r in tables[t]
    }


def test_unscored_answers_keep_their_observed_time_and_owner(conn, clock):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    sid = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=0)
    )["id"]
    item = answer.queue(conn, sid)[0]
    answer.mark_shown(conn, sid, item["id"])
    clock["offset"] += 50
    answer.save_answer(conn, sid, item["id"], gate="can", text="音は気にならない")
    row = next(
        f
        for f in study2.frame_analysis_rows(conn, exp)
        if f["request_id"] == item["id"]
    )
    assert (
        row["status"] == "answer_unscored"
        and row["owner"] == sid
        and row["seconds"] >= 50
    )
    result = study2.burden_analysis([row])
    assert result["frames"][0]["contribution"] == row["seconds"]
    assert not result["frames"][0]["imputed"]


def test_no_questions_means_zero_observed_burden():
    frames = [
        _frame(f"{i}-{m}", f"b{i}", p, m, "unwritten", "no_question")
        for i in range(4)
        for p, m in ((1, "role"), (2, "free_text"))
    ]
    result = study2.burden_analysis(frames)
    assert result["role"] == result["free_text"] == result["difference"] == 0
    assert result["high"] == 0 and result["condition"] is True
    assert all(not f["imputed"] for f in result["frames"])


def test_survey_waits_for_answer_collection_after_recruitment_closes(conn):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    sid = answer.start_answer_session(
        conn, answer.create_answer_invite(conn, exp, slot_ord=0)
    )["id"]
    assert answer.assign(conn, sid)
    core_recruitment.close_recruitment(conn, exp, "answer")
    with pytest.raises(core_errors.TrialError, match="回収が終わってから"):
        survey.open_survey(conn, exp)
    answer.finish(conn, sid)  # 未回答で終了した分は回収漏れとして確定する．
    survey.open_survey(conn, exp)


def test_invitation_codes_cannot_be_mistaken_for_cli_options(monkeypatch):
    values = iter(["-unusable", "goodCode"])
    monkeypatch.setattr(ids.secrets, "token_urlsafe", lambda n: next(values))
    assert ids.invitation_code() == "goodCode"


def test_concurrent_owner_visits_do_not_assign_a_question_twice(
    conn, settings, monkeypatch
):
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    sessions = [
        answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=0)
        )["id"]
        for _ in range(2)
    ]
    barrier = threading.Barrier(2)
    load = answer._load

    def slow_load(*args):
        result = load(*args)
        time.sleep(0.05)  # 同じ未割り付けの状態を別々の接続が読む状況を再現する．
        return result

    monkeypatch.setattr(answer, "_load", slow_load)

    def visit(sid):
        connection = db.open_db(settings.db_path)
        try:
            barrier.wait(timeout=5)
            return set(answer.assign(connection, sid))
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(visit, sessions))
    assert first and not first & second


def test_survey_requires_answer_review_and_only_shows_the_checked_text(
    conn, clock, settings, tmp_path, capsys
):
    import csv
    import sqlite3

    from fastapi.testclient import TestClient

    from review_study.cli import main
    from review_study.privacy import answer_review
    from review_study.web.app import create_app

    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    for slot in (0, 1):
        sid = answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=slot)
        )["id"]
        for item in answer.queue(conn, sid):
            answer.mark_shown(conn, sid, item["id"])
            answer.save_answer(
                conn,
                sid,
                item["id"],
                gate="can",
                text="個人情報：山田さんの部屋でも音が気になる",
            )
        answer.finish(conn, sid)
    core_recruitment.close_recruitment(conn, exp, "answer")
    with pytest.raises(core_errors.TrialError, match="回答の個人情報"):
        survey.open_survey(conn, exp)
    rows = answer_review.sheet(conn, exp)
    assert len(rows) >= 2
    assert (
        main(
            [
                "--db",
                str(settings.db_path),
                "survey",
                "review-table",
                "--experiment",
                exp,
                "--out",
                str(tmp_path / "review.csv"),
            ]
        )
        == 0
    )
    assert len(
        list(csv.DictReader((tmp_path / "review.csv").open(encoding="utf-8-sig")))
    ) == len(rows)
    rows = [
        {**r, "personal_info": "redact", "presentation_text": "部屋でも音が気になる"}
        for r in rows
    ]
    rows[0]["personal_info"] = "withhold"
    with (tmp_path / "filled.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=answer_review.COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    assert (
        main(
            [
                "--db",
                str(settings.db_path),
                "survey",
                "review-import",
                "--experiment",
                exp,
                str(tmp_path / "filled.csv"),
            ]
        )
        == 0
    )
    survey.open_survey(conn, exp)
    shown = []
    client = TestClient(create_app(settings))
    for key in ("code_a", "code_b"):
        session = survey.session_by_code(conn, made[key])
        shown.extend(survey.show(conn, session))
        page = client.post("/f", data={"code": made[key]}).text
        assert "山田さん" not in page
    assert len(shown) == len(rows) - 1
    assert all(item["answer_text"] == "部屋でも音が気になる" for item in shown)
    assert answer_review.counts(conn, exp) == {
        "as_is": 0,
        "redact": len(rows) - 1,
        "withhold": 1,
        "unchecked": 0,
    }
    with pytest.raises(core_errors.TrialError, match="閉じてから"):
        answer_review.import_rows(conn, exp, rows)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM answer_presentation")
    bundle = export.analysis_bundle(conn, tmp_path / "checked.zip")
    import zipfile

    with zipfile.ZipFile(bundle) as zf:
        assert "山田さん" not in b"".join(zf.read(n) for n in zf.namelist()).decode()
    aid = rows[1]["answer_id"]
    owner_session = conn.execute(
        "SELECT session_id FROM answer WHERE id = ?", (aid,)
    ).fetchone()[0]
    withdrawal.withdraw(conn, "answer_session", owner_session, "participant_request")
    assert aid not in answer_review.candidates(conn, exp)
