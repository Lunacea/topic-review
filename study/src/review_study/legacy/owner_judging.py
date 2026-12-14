"""以前の研究1の第二段階（当てはまりの判断）．"""

from __future__ import annotations

import random
import sqlite3
import statistics
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, content_id, invitation_code, random_id
from review_study.core.recruitment import require_open
from review_study.studies.study1.design import (
    CONDITION_FIELDS,
    CONFIDENCE,
    CONSISTENCY,
    DEPENDS,
)
from review_study.studies.study1.service import (
    _page_from_snapshot,
    aggregate,
    owner_plan,
    owner_rows,
)

DISPLAYS = ("D1", "D2", "D3")

DISPLAY_LABELS_JA = {
    "D1": "「役に立った」の件数",
    "D2": "使用経験者の反応の件数",
    "D3": "使用経験者の反応の件数と，使用条件ごとの内訳",
}

ANSWERS = {"holds": "成り立つ", "not_holds": "成り立たない", "unknown": "判断できない"}

REFERENCE_MIN_N = 5

REFERENCE_SHARE = 0.7


def create_judge_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    owner_experiment_id: str,
    situations: list[dict[str, str]],
    span_ids: list[str] | None = None,
    helpful: dict[str, int] | None = None,
    min_n: int = REFERENCE_MIN_N,
    share: float = REFERENCE_SHARE,
    note: str = "",
) -> str:
    """第二段階の計画を作る．表示群の集計と，基準群の回答を固定する.

    `situations` の各要素は key，text（状況の文），condition（照合に使う使用条件の値）を持つ．
    `helpful` はレビューの external_id ごとの「役に立った」の件数（データセットの値）．
    省くと D1 は使わない．D1を使う場合は対象レビューすべての票数が必要である．
    `span_ids` を省くと，表示群の反応がある文をすべて使う．
    """
    plan = owner_plan(conn, owner_experiment_id)
    options = plan["conditions"][plan["match_on"]]
    keys = [str(s.get("key", "")).strip() for s in situations]
    if not situations or any(not k for k in keys) or len(set(keys)) != len(keys):
        raise TrialError("状況の key は空にせず，重複させない")
    for s in situations:
        if not str(s.get("text", "")).strip():
            raise TrialError(f"{s.get('key')}：状況の文が空である")
        if s.get("condition") not in options:
            raise TrialError(
                f"{s.get('key')}：condition は照合に使う使用条件の選択肢から選ぶ（{', '.join(options)}）"
            )
    if not 1 <= int(min_n) or not 0.5 < float(share) <= 1:
        raise TrialError("min_n は1以上，share は0.5より大きく1以下にする")
    page = _page_from_snapshot(conn, plan["snapshot_id"])
    display_rows = owner_rows(conn, owner_experiment_id, group="display")
    display_sessions = sorted({r["session_id"] for r in display_rows})
    agg = aggregate(display_rows)
    targets = list(span_ids) if span_ids else [s for s in page["role_text"] if s in agg]
    if not targets:
        raise TrialError("判断してもらう文がない（表示群の反応がまだない）")
    unknown = [s for s in targets if s not in page["role_text"]]
    if unknown:
        raise TrialError(f"このページのレビューの文ではない: {unknown}")
    if len(set(targets)) != len(targets):
        raise TrialError("判断してもらう文を重複させない")
    if helpful is not None:
        required = {page["role_review"][s]["external_id"] for s in targets}
        if required - helpful.keys():
            raise TrialError(
                "D1の票数がないレビューがある．欠測を0件にせず，対象のレビューすべての票数を指定する"
            )
        if any(type(helpful[k]) is not int or helpful[k] < 0 for k in required):
            raise TrialError("D1の票数は0以上の整数で指定する")
    displays = list(DISPLAYS) if helpful is not None else ["D2", "D3"]
    empty = {
        "counts": dict.fromkeys(CONSISTENCY, 0),
        "depends": 0,
        "depends_types": {},
        "by_condition": {},
    }
    target_rows = []
    for span_id in targets:
        review = page["role_review"][span_id]
        target_rows.append(
            {
                "span_id": span_id,
                "text": page["role_text"][span_id],
                "review_id": review["id"],
                "review_text": review["text"],
                "helpful": helpful[review["external_id"]]
                if helpful is not None
                else None,
                "aggregate": agg.get(span_id, empty),
            }
        )
    payload = {
        "kind": "judge_page",
        "material": page["material"],
        "match_on": plan["match_on"],
        "targets": target_rows,
    }
    body = db.jdump(payload)
    experiment_id = content_id("exp", name)
    if conn.execute(
        "SELECT 1 FROM judge_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone():
        raise TrialError(f"同じ名前の計画がすでにある: {name}")
    snapshot_id = content_id("snp", experiment_id, plan["material_id"], checksum(body))
    settings = {
        "situations": [
            {"key": k, "text": str(s["text"]).strip(), "condition": s["condition"]}
            for k, s in zip(keys, situations, strict=True)
        ],
        "displays": displays,
        "min_n": int(min_n),
        "share": float(share),
        "display_sessions": display_sessions,
        # 表示だけでなく照合先も固定する．後から第一段階の回答が増えても得点を変えない．
        "reference_rows": owner_rows(conn, owner_experiment_id, group="reference"),
    }
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)
        ).fetchone():
            db.insert(
                conn,
                "experiment",
                {
                    "id": experiment_id,
                    "name": name,
                    "note": note,
                    "created_at": db.now(),
                },
            )
        db.insert(
            conn,
            "snapshot",
            {
                "id": snapshot_id,
                "experiment_id": experiment_id,
                "material_id": plan["material_id"],
                "label": f"{name}：判断してもらう文と表示する集計",
                "payload": body,
                "checksum": checksum(body),
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "judge_plan",
            {
                "experiment_id": experiment_id,
                "owner_experiment_id": owner_experiment_id,
                "snapshot_id": snapshot_id,
                "settings": db.jdump(settings),
                "created_at": db.now(),
            },
        )
    return experiment_id


def judge_plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM judge_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()
    if row is None:
        raise TrialError(f"研究1の第二段階の計画がない: {experiment_id}")
    snap = conn.execute(
        "SELECT * FROM snapshot WHERE id = ?", (row["snapshot_id"],)
    ).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定した集計が見つからないか，内容が保存時と一致しない")
    experiment = conn.execute(
        "SELECT * FROM experiment WHERE id = ?", (experiment_id,)
    ).fetchone()
    return {
        **dict(row),
        "name": experiment["name"],
        "settings": db.jload(row["settings"], {}),
        "page": db.jload(snap["payload"], {}),
    }


def judge_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.owner_experiment_id, "
            "(SELECT COUNT(*) FROM judge_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN judge_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


def _judge_code_hash(code: str) -> str:
    return checksum(f"judge-invite:{code}")


def create_judge_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    display: str,
    situation: str,
    seq: int = 0,
    code: str | None = None,
    reusable: bool = False,
) -> str:
    plan = judge_plan(conn, experiment_id)
    if display not in plan["settings"]["displays"]:
        raise TrialError(f"この計画で使わない表示条件: {display}")
    if situation not in {s["key"] for s in plan["settings"]["situations"]}:
        raise TrialError(f"この計画にない状況: {situation}")
    require_open(conn, experiment_id, "judge")
    code = code or invitation_code(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_invite",
            {
                "id": random_id("jiv"),
                "code_hash": _judge_code_hash(code),
                "experiment_id": experiment_id,
                "display": display,
                "situation": situation,
                "seq": seq,
                "reusable": int(reusable),
                "created_at": db.now(),
            },
        )
    return code


def create_judge_invites(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    blocks: int = 1,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """表示条件と状況の組をそろえた招待のまとまりを作る．まとまりの中の順は無作為."""
    plan = judge_plan(conn, experiment_id)
    if blocks < 1:
        raise TrialError("まとまりの数は1以上")
    start = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS n FROM judge_invite WHERE experiment_id = ?",
        (experiment_id,),
    ).fetchone()["n"]
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    out = []
    for _ in range(blocks):
        block = [
            (d, s["key"])
            for d in plan["settings"]["displays"]
            for s in plan["settings"]["situations"]
        ]
        rng.shuffle(block)
        for display, situation in block:
            start += 1
            code = create_judge_invite(
                conn, experiment_id, display=display, situation=situation, seq=start
            )
            out.append(
                {"seq": start, "code": code, "display": display, "situation": situation}
            )
    return out


def start_judge_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM judge_invite WHERE code_hash = ?",
        (_judge_code_hash(code.strip()),),
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM judge_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "judge")
    session_id = random_id("jss")
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "display": invite["display"],
                "situation": invite["situation"],
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_judge_session(conn, session_id)


def get_judge_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM judge_session WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _judge_log(conn: sqlite3.Connection, session_id: str, name: str) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_event",
            {
                "id": random_id("jev"),
                "session_id": session_id,
                "name": name,
                "payload": "{}",
                "created_at": db.now(),
            },
        )


def _judge_event_time(
    conn: sqlite3.Connection, session_id: str, name: str
) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM judge_event WHERE session_id = ? AND name = ? ORDER BY rowid LIMIT 1",
        (session_id, name),
    ).fetchone()
    return row["created_at"] if row else None


def judge_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_judge_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _judge_event_time(conn, session_id, "intro_done"):
        return "intro"
    return "task"


def complete_judge_intro(conn: sqlite3.Connection, session_id: str) -> None:
    if judge_step(conn, session_id) == "intro":
        _judge_log(conn, session_id, "intro_done")


def judge_view(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    """購入検討者に見せる内容．表示条件ごとに，示す情報を変える."""
    plan = judge_plan(conn, session["experiment_id"])
    situation = next(
        s for s in plan["settings"]["situations"] if s["key"] == session["situation"]
    )
    targets = []
    for t in plan["page"]["targets"]:
        a = t["aggregate"]
        info: dict[str, Any] = {"display": session["display"]}
        if session["display"] == "D1":
            info["helpful"] = t["helpful"]
        else:
            info["counts"] = a["counts"]
            info["depends"] = a["depends"]
            if session["display"] == "D3":
                info["by_condition"] = a["by_condition"]
                info["depends_types"] = {
                    DEPENDS[k]: v for k, v in a["depends_types"].items()
                }
        targets.append(
            {
                "span_id": t["span_id"],
                "text": t["text"],
                "review_text": t["review_text"],
                "info": info,
            }
        )
    return {
        "plan": plan,
        "situation": situation,
        "targets": targets,
        "material": plan["page"]["material"],
        "match_label": CONDITION_FIELDS[plan["page"]["match_on"]],
    }


def save_judgements(
    conn: sqlite3.Connection, session_id: str, answers: dict[str, tuple[str, int]]
) -> None:
    """すべての文の判断と確信度を保存し，セッションを終える."""
    if judge_step(conn, session_id) != "task":
        raise TrialError("いまはこの操作はできない")
    session = get_judge_session(conn, session_id)
    view = judge_view(conn, session)
    expected = {t["span_id"] for t in view["targets"]}
    if set(answers) != expected:
        raise TrialError("すべての文について判断してください")
    for answer, confidence in answers.values():
        if answer not in ANSWERS:
            raise TrialError(
                "判断は「成り立つ」「成り立たない」「判断できない」から選ぶ"
            )
        if int(confidence) not in CONFIDENCE:
            raise TrialError("確信度は1〜5で選ぶ")
    with db.transaction(conn):
        for span_id, (answer, confidence) in answers.items():
            db.insert(
                conn,
                "judgement",
                {
                    "id": random_id("jdg"),
                    "session_id": session_id,
                    "span_id": span_id,
                    "answer": answer,
                    "confidence": int(confidence),
                    "created_at": db.now(),
                },
            )
    _judge_log(conn, session_id, "task_confirmed")
    conn.execute(
        "UPDATE judge_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (db.now(), session_id),
    )


def reference_judgements(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """計画作成時の基準群の回答から，状況と同じ条件の文の基準を求める."""
    plan = judge_plan(conn, experiment_id)
    settings = plan["settings"]
    rows = settings.get("reference_rows")
    if rows is None:
        # 既存の版7の計画には保存されていない．作成時点で終了していた人に限定して復元する．
        eligible = {
            r["id"]
            for r in conn.execute(
                "SELECT id FROM owner_session WHERE experiment_id = ? AND ended_at <= ?",
                (plan["owner_experiment_id"], plan["created_at"]),
            )
        }
        rows = [
            r
            for r in owner_rows(conn, plan["owner_experiment_id"], group="reference")
            if r["session_id"] in eligible
        ]
    out = {}
    for situation in settings["situations"]:
        for t in plan["page"]["targets"]:
            relevant = [
                r
                for r in rows
                if r["span_id"] == t["span_id"]
                and r["match_value"] == situation["condition"]
                and r["consistency"] != "not_experienced"
            ]
            n = len(relevant)
            consistent = sum(1 for r in relevant if r["consistency"] == "consistent")
            reference = None
            if n >= settings["min_n"]:
                if consistent / n >= settings["share"]:
                    reference = "holds"
                elif (n - consistent) / n >= settings["share"]:
                    reference = "not_holds"
            out[(situation["key"], t["span_id"])] = {
                "n": n,
                "consistent_share": round(consistent / n, 4) if n else None,
                "reference": reference,
            }
    return out


def judge_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """判断1件ごとの行．混合モデル（表示条件，参加者と文の変量効果）の分析に書き出す."""
    references = reference_judgements(conn, experiment_id)
    out = []
    for session in conn.execute(
        "SELECT * FROM judge_session WHERE experiment_id = ? ORDER BY started_at",
        (experiment_id,),
    ):
        for j in conn.execute(
            "SELECT * FROM judgement WHERE session_id = ? ORDER BY rowid",
            (session["id"],),
        ):
            ref = references[(session["situation"], j["span_id"])]
            out.append(
                {
                    "session_id": session["id"],
                    "display": session["display"],
                    "situation": session["situation"],
                    "span_id": j["span_id"],
                    "answer": j["answer"],
                    "confidence": j["confidence"],
                    "reference": ref["reference"] or "",
                    "reference_n": ref["n"],
                    "reference_share": ref["consistent_share"],
                    # 「判断できない」は不一致に数える．基準を定めない文は主分析から除く
                    "agree": (
                        int(j["answer"] == ref["reference"])
                        if ref["reference"]
                        else None
                    ),
                }
            )
    return out


def judge_summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """表示条件ごとの記述統計．検定は judge_rows を書き出して行う."""
    plan = judge_plan(conn, experiment_id)
    rows = judge_rows(conn, experiment_id)
    references = reference_judgements(conn, experiment_id)
    by_display = {}
    for display in plan["settings"]["displays"]:
        mine = [r for r in rows if r["display"] == display]
        determined = [r for r in mine if r["agree"] is not None]
        undetermined = [r for r in mine if r["agree"] is None]

        def unknown_rate(group: list[dict[str, Any]]) -> float | None:
            return (
                round(sum(1 for r in group if r["answer"] == "unknown") / len(group), 4)
                if group
                else None
            )

        def mean_conf(group: list[dict[str, Any]]) -> float | None:
            return (
                round(statistics.mean(r["confidence"] for r in group), 3)
                if group
                else None
            )

        by_display[display] = {
            "label": DISPLAY_LABELS_JA[display],
            "sessions": len({r["session_id"] for r in mine}),
            "judgements": len(mine),
            "agreement": round(statistics.mean(r["agree"] for r in determined), 4)
            if determined
            else None,
            "unknown_rate_determined": unknown_rate(determined),
            "unknown_rate_undetermined": unknown_rate(undetermined),
            "confidence_agree": mean_conf([r for r in determined if r["agree"] == 1]),
            "confidence_disagree": mean_conf(
                [r for r in determined if r["agree"] == 0]
            ),
        }
    total = len(references)
    determined_n = sum(1 for v in references.values() if v["reference"])
    return {
        "experiment_id": experiment_id,
        "settings": {k: plan["settings"][k] for k in ("min_n", "share", "displays")},
        "reference_coverage": {
            "pairs": total,
            "determined": determined_n,
            "excluded": total - determined_n,
        },
        "by_display": by_display,
        "note": (
            "agreement は基準群の判断との一致率（基準を定めた文だけ．「判断できない」は不一致）．"
            "基準を定められない文は，「判断できない」の割合（unknown_rate_undetermined）の副次分析に使う．"
            "D1 との比較は表示する情報の単位と内容が同時に異なる総合的な比較である．"
        ),
    }
