"""研究2：すべての回答が得られた後に，購入検討者に自分の質問への回答を示し，本人の判断を記録する（F1）.

D88(4)，D92(3)，修士論文8.3.6・8.5．研究者は，使用経験者の受付を締め切った後にアンケートを開く（open_survey）．
購入検討者は，実験のときの招待コードを入口（/f）で入力する．回答が得られた回答枠（回答した回答がある
知りたい情報）ごとに，課題の文の行（どんな人かと，その知りたいことの行），本人が送った質問，回答を示し，
「得られた」「一部だけ得られた」「得られなかった」から選んでもらう．示した回答枠は最初に画面を開いた時点で
記録し（buyer_feedback_event の shown），判断は時刻とともに記録する（buyer_feedback）．分母は，回答を示し
判断を回収できた回答枠である．示した件数と回収した件数を，購入検討者ごと・方式ごとに数える（feedback_summary）．

参加者に示す文には研究の用語（知りたい情報，回答枠，方式など）を使わない．
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

from review_study.core import db
from review_study.core import recruitment as core_recruitment
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.privacy import answer_review, withdrawal
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import scoring

JUDGMENTS = {
    "obtained": "得られた",
    "partial": "一部だけ得られた",
    "not_obtained": "得られなかった",
}
"""本人の判断の選択肢（画面の順）."""


class SurveyClosed(TrialError):
    """アンケートを開いていない（まだ開いていないか，閉じた）."""


def _require_within(conn: sqlite3.Connection, experiment_id: str) -> None:
    if study2_planning.plan(conn, experiment_id)["ui"]["design"] != "within":
        raise TrialError("参加者内比較（design = within）の計画ではない")


def survey_state(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """アンケートの状態．open は最後の操作が open か．opened_at と closed_at は最後の操作の時刻."""
    rows = list(
        conn.execute(
            "SELECT * FROM buyer_survey WHERE experiment_id = ? ORDER BY rowid",
            (experiment_id,),
        )
    )
    opened = [r["created_at"] for r in rows if r["action"] == "open"]
    closed = [r["created_at"] for r in rows if r["action"] == "close"]
    return {
        "open": bool(rows) and rows[-1]["action"] == "open",
        "opened_at": opened[-1] if opened else None,
        "closed_at": closed[-1] if closed else None,
        "answers_closed_at": core_recruitment.closed_at(conn, experiment_id, "answer"),
    }


def _set_state(conn: sqlite3.Connection, experiment_id: str, action: str) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "buyer_survey",
            {
                "id": random_id("bsv"),
                "experiment_id": experiment_id,
                "action": action,
                "created_at": db.now(),
            },
        )


def open_survey(conn: sqlite3.Connection, experiment_id: str) -> None:
    """アンケートを開く．すべての回答が得られた後（使用経験者の受付を締め切った後）だけ開ける."""
    _require_within(conn, experiment_id)
    state = survey_state(conn, experiment_id)
    if not state["answers_closed_at"]:
        raise TrialError(
            "使用経験者の受付を締め切ってから開く（すべての回答が得られた後に示す）"
        )
    if state["open"]:
        raise TrialError("アンケートはすでに開いている")
    if any(
        f["status"] in ("pending", "unmapped", "question_unscored")
        for f in scoring.frame_rows(conn, experiment_id)
    ):
        raise TrialError("対応づけと使用経験者の回答の回収が終わってから開く")
    answer_review.require_review(conn, experiment_id)
    _set_state(conn, experiment_id, "open")


def close_survey(conn: sqlite3.Connection, experiment_id: str) -> None:
    _require_within(conn, experiment_id)
    if not survey_state(conn, experiment_id)["open"]:
        raise TrialError("アンケートは開いていない")
    _set_state(conn, experiment_id, "close")


def session_by_code(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """実験のときの招待コードから購入検討者のセッションを探す．使い回せるデモの招待では最後のセッション."""
    invite = conn.execute(
        "SELECT * FROM trial_invite WHERE code_hash = ?",
        (study2_invitations._code_hash(code.strip()),),
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つかりません")
    session = conn.execute(
        "SELECT * FROM trial_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if session is None:
        raise TrialError("この招待コードの記録がありません")
    if withdrawal.buyer_withdrawn(conn, session["id"]):
        raise TrialError("この招待コードでは確認するものがありません")
    if study2_planning.plan(conn, session["experiment_id"])["ui"]["design"] != "within":
        raise TrialError("この招待コードでは確認するものがありません")
    return session


def _eligible(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答を示せる回答枠（回答した回答が結びついた枠）．回答できない・回答しないは示さない."""
    reviews = answer_review.latest(conn, experiment_id)
    return [
        f
        for aid, f in answer_review.candidates(conn, experiment_id).items()
        if aid in reviews and reviews[aid]["decision"] != "withhold"
    ]


def _shown_frames(conn: sqlite3.Connection, session_id: str) -> list[str] | None:
    row = conn.execute(
        "SELECT payload FROM buyer_feedback_event WHERE session_id = ? AND name = 'shown' ORDER BY rowid LIMIT 1",
        (session_id,),
    ).fetchone()
    return None if row is None else list(db.jload(row["payload"], {}).get("frames", []))


def _item(
    conn: sqlite3.Connection, session: sqlite3.Row, f: dict[str, Any]
) -> dict[str, Any]:
    slot = study2_invitations.slot_for_phase(conn, session, f["phase"])
    scenario = study2_scenarios.load_scenario(conn, slot["scenario_id"])
    need = next(n for n in scenario["needs"] if n["id"] == f["need_id"])
    review = answer_review.latest(conn, session["experiment_id"])[f["answer_id"]]
    redacted = review["decision"] == "redact"
    return {
        "frame_id": f["frame_id"],
        "phase": f["phase"],
        "product": f["product"],
        "persona": scenario["persona"],
        "line": need["cue"],
        "question": f["question"],
        "answer_choice": "" if redacted else f["answer_choice"],
        "answer_number": "" if redacted else f["answer_number"],
        "answer_text": review["presentation_text"] if redacted else f["answer_text"],
    }


def show(conn: sqlite3.Connection, session: sqlite3.Row) -> list[dict[str, Any]]:
    """購入検討者に示す回答．最初に開いた時点で示した回答枠を記録し，以後は同じ枠を示す."""
    if not survey_state(conn, session["experiment_id"])["open"]:
        raise SurveyClosed("現在は受け付けていません")
    frames = [
        f
        for f in _eligible(conn, session["experiment_id"])
        if f["session_id"] == session["id"]
    ]
    shown = _shown_frames(conn, session["id"])
    if shown is None:
        shown = [f["frame_id"] for f in frames]
        with db.transaction(conn):
            db.insert(
                conn,
                "buyer_feedback_event",
                {
                    "id": random_id("bfe"),
                    "experiment_id": session["experiment_id"],
                    "session_id": session["id"],
                    "name": "shown",
                    "payload": db.jdump({"frames": shown}),
                    "created_at": db.now(),
                },
            )
    keep = set(shown)
    items = [_item(conn, session, f) for f in frames if f["frame_id"] in keep]
    return sorted(items, key=lambda x: (x["phase"], shown.index(x["frame_id"])))


def submitted(conn: sqlite3.Connection, session_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM buyer_feedback_event WHERE session_id = ? AND name = 'submitted' LIMIT 1",
            (session_id,),
        ).fetchone()
        is not None
    )


def save(conn: sqlite3.Connection, session: sqlite3.Row, values: dict[str, str]) -> int:
    """示した回答ごとの判断を保存する．values は回答枠 → JUDGMENTS のキー．すべての回答について選んでもらう."""
    if not survey_state(conn, session["experiment_id"])["open"]:
        raise SurveyClosed("現在は受け付けていません")
    shown = _shown_frames(conn, session["id"])
    if shown is None:
        raise TrialError("先に回答を表示してください")
    frames = {
        f["frame_id"]: f
        for f in _eligible(conn, session["experiment_id"])
        if f["frame_id"] in set(shown)
    }
    unknown = [k for k in values if k not in frames]
    if unknown:
        raise TrialError("表示していない回答への選択があります")
    if any(values.get(k) not in JUDGMENTS for k in frames):
        raise TrialError("すべての回答について，どれか一つを選んでください")
    at = db.now()
    rows = [
        {
            "id": random_id("bfb"),
            "experiment_id": session["experiment_id"],
            "session_id": session["id"],
            "frame_id": k,
            "request_id": f["request_id"],
            "answer_id": f["answer_id"],
            "judgment": values[k],
            "created_at": at,
        }
        for k, f in frames.items()
    ]
    with db.transaction(conn):
        db.insert_many(conn, "buyer_feedback", rows)
        db.insert(
            conn,
            "buyer_feedback_event",
            {
                "id": random_id("bfe"),
                "experiment_id": session["experiment_id"],
                "session_id": session["id"],
                "name": "submitted",
                "payload": db.jdump({"judged": len(rows)}),
                "created_at": at,
            },
        )
    return len(rows)


def _latest(conn: sqlite3.Connection, experiment_id: str) -> dict[str, sqlite3.Row]:
    out: dict[str, sqlite3.Row] = {}
    for r in conn.execute(
        "SELECT * FROM buyer_feedback WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        out[r["frame_id"]] = r
    return out


def feedback_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答を示せる回答枠ごとの行（方式つき）．shown は示したか，judgment と judged_at は最後の判断.

    answer_level は筆者の採点（確定していなければ空）．比較は本人の「一部だけ」と「得られなかった」を
    まとめて行う（D92(3)．S10.8）．
    """
    _require_within(conn, experiment_id)
    latest = _latest(conn, experiment_id)
    shown_by: dict[str, set[str]] = {}
    out = []
    for f in _eligible(conn, experiment_id):
        if f["session_id"] not in shown_by:
            shown_by[f["session_id"]] = set(_shown_frames(conn, f["session_id"]) or [])
        judged = latest.get(f["frame_id"])
        if judged is not None and judged["answer_id"] != f["answer_id"]:
            judged = None  # 判断した回答が，撤回した使用経験者の回答として除かれた
        out.append(
            {
                **{
                    k: f[k]
                    for k in (
                        *scoring._BASE,
                        "frame_id",
                        "need_id",
                        "need_key",
                        "need_kind",
                        "request_id",
                        "answer_id",
                        "answer_level",
                    )
                },
                "shown": int(f["frame_id"] in shown_by[f["session_id"]]),
                "judgment": judged["judgment"] if judged else "",
                "judged_at": judged["created_at"] if judged else "",
            }
        )
    return out


def feedback_summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """示せる件数（eligible），示した件数（shown），回収した件数（judged）と判断の内訳を，方式ごと・購入検討者ごとに数える."""
    rows = feedback_rows(conn, experiment_id)

    def count(subset: list[dict[str, Any]]) -> dict[str, Any]:
        judged = [r for r in subset if r["judgment"]]
        return {
            "eligible": len(subset),
            "shown": sum(r["shown"] for r in subset),
            "judged": len(judged),
            **{k: v for k, v in Counter(r["judgment"] for r in judged).items()},
        }

    buyers: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        buyers.setdefault(r["session_id"], []).append(r)
    return {
        "state": survey_state(conn, experiment_id),
        "total": count(rows),
        "answer_presentation": answer_review.counts(conn, experiment_id),
        "by_method": {
            c: count([r for r in rows if r["condition"] == c])
            for c in study2_design.WITHIN_PAIR
        },
        "buyers": [
            {
                "session_id": sid,
                "seq": rs[0]["seq"],
                **count(rs),
                "by_method": {
                    c: count([r for r in rs if r["condition"] == c])
                    for c in study2_design.WITHIN_PAIR
                },
            }
            for sid, rs in buyers.items()
        ],
    }
