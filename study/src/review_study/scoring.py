"""研究2（二群の参加者内比較，design = within）の採点と主要な集計.

採点は書き出した表で行い，取り込んで保存する（score）．採点者には方式・条件・候補の履歴・
確認の有無を見せない．質問は，同じセッション・相の同じ文を一つの採点対象（question_id）にし，
最初の候補と最終質問が同じ文なら一度だけ採点する．

- 質問の採点：質問文が事前の質問内容（scenario_need）に一致するか（match，partial，none）
- 回答の採点：回答が質問内容の必須情報を含むか（match＝すべて含む，partial＝一部，none）

採点者2名の判定がそろえばその値を，食い違えば協議後の判定（coder = consensus）を使う．
どちらもなければ未確定とし，成功にも失敗にも数えない（件数を示す）．

集計は三つである．

- H2（第二の群）：事前の質問内容ごとに，最初の候補（本人の確認・修正の前．未確認なら
  そのまま使われる出力）が一致したか．主要指標は「関連する記述はあるが不足する」質問内容
  （insufficient）で，最終質問の一致と自作の割合を補助指標にする．質問なし・生成失敗は
  不一致に含める
- H3（第一の群）：招待を作る時点で抽出した枠（answer_frame）ごとに，一致する最終質問が
  作られ，回答が必須情報をすべて含んだか．質問なし・生成失敗・回答不能・一部だけの回答は
  不成功，割り付け漏れ・回収漏れは欠測として分ける
- H4（第一の群）：相ごとの課題時間（商品ページの表示から確定まで．生成待ちを含む）と内訳

検定とモデルは書き出した表を統計の道具に読み込んで行う．ここでは分母と分類を固定する．
"""

from __future__ import annotations

import math
import random
import sqlite3
import statistics
from collections import Counter
from typing import Any

from . import db, trial
from .ids import content_id, random_id
from .trial import TrialError

UNITS = ("question", "answer")
LEVELS = ("match", "partial", "none")
LEVEL_LABELS_JA = {"match": "一致（必須情報をすべて含む）", "partial": "一部", "none": "当たらない"}
CONSENSUS = "consensus"
REQUIRED_CODERS = 2
H2_PRIMARY_KIND = "insufficient"



UNCONFIRMED = ("pending", "unconfirmed")
"""本人が確認しないまま相を確定した依頼．pending は質問なし（D65），unconfirmed は以前の試作で先頭の候補を使った行."""

def question_id(session_id: str, phase: int, text: str) -> str:
    """採点する質問文の識別子．方式や記録の種類を含めない."""
    return content_id("q", session_id, phase, text.strip())


def within_sessions(conn: sqlite3.Connection, experiment_id: str, group: str = "") -> list[sqlite3.Row]:
    rows = conn.execute(
        "SELECT s.*, i.seq AS seq, i.stratum AS stratum FROM trial_session s "
        "JOIN trial_invite i ON i.id = s.invite_id "
        "WHERE s.experiment_id = ? AND s.grp != '' ORDER BY s.started_at",
        (experiment_id,),
    )
    return [r for r in rows if not group or r["grp"] == group]


def _confirmed(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    return bool(trial._event_time(conn, session_id, "task_confirmed", phase))


def _phase_base(conn: sqlite3.Connection, session: sqlite3.Row, phase: int) -> dict[str, Any]:
    slot = trial.slot_for_phase(conn, session, phase)
    product = conn.execute("SELECT name FROM material WHERE id = ?", (slot["material_id"],)).fetchone()
    return {
        "session_id": session["id"],
        "seq": session["seq"],
        "group": session["grp"],
        "order": "→".join(trial.session_conditions(session)),
        "first_slot": session["first_slot"],
        "condition": trial.condition_of(session, phase),
        "phase": phase,
        "slot_ord": slot["ord"],
        "product": product["name"] if product else "",
        "scenario_id": slot["scenario_id"],
    }


def question_units(conn: sqlite3.Connection, experiment_id: str, group: str = "") -> list[dict[str, Any]]:
    """確定した相の記録ごとの，最初の候補と最終質問.

    最初の候補は，その記録で最初に作った依頼の先頭の候補である（生成失敗なら空）．最終質問は
    確定時の依頼の文である（確認しなければ先頭の候補，空なら質問なし）．
    """
    out = []
    for s in within_sessions(conn, experiment_id, group):
        for phase in (1, 2):
            if not _confirmed(conn, s["id"], phase):
                continue
            base = _phase_base(conn, s, phase)
            records = {r["id"]: r for r in trial.confirmed_records(conn, s["id"], phase)}
            first_rows: dict[str, sqlite3.Row] = {}
            for r in conn.execute(
                "SELECT * FROM request WHERE session_id = ? AND phase = ? ORDER BY rowid", (s["id"], phase)
            ):
                first_rows.setdefault(r["record_id"], r)
            for record_id, req in trial.requests_of(conn, s["id"], phase).items():
                if record_id not in records:
                    continue
                candidates = db.jload(first_rows[record_id]["candidates"], [])
                first_text = (candidates[0]["text"] if candidates else "").strip()
                final_text = (req["text"] or "").strip()
                out.append(
                    {
                        **base,
                        "record_id": record_id,
                        "record_kind": records[record_id]["kind"],
                        "origin": req["origin"],
                        "inference": req["inference"],
                        "failed": req["inference"].startswith("failed"),
                        "created_at": first_rows[record_id]["created_at"],
                        "first_text": first_text,
                        "final_text": final_text,
                        "first_qid": question_id(s["id"], phase, first_text) if first_text else "",
                        "final_qid": question_id(s["id"], phase, final_text) if final_text else "",
                        "final_request_id": req["id"],
                    }
                )
    return out


def _needs(conn: sqlite3.Connection, scenario_id: str, kinds: tuple[str, ...] = trial.FRAME_KINDS) -> list[dict[str, Any]]:
    return [n for n in trial.load_scenario(conn, scenario_id)["needs"] if n["kind"] in kinds]


# --- 採点表 ----------------------------------------------------------------


def question_sheet(conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None) -> list[dict[str, Any]]:
    """質問の採点表．質問文ごとに，その商品の質問内容（不足・記述なし）を並べる.

    方式・条件・候補の履歴・確認の有無は出さない．質問の順は無作為にする．
    """
    texts: dict[str, dict[str, Any]] = {}
    for u in question_units(conn, experiment_id):
        for qid, text in ((u["first_qid"], u["first_text"]), (u["final_qid"], u["final_text"])):
            if qid and qid not in texts:
                texts[qid] = {"text": text, "product": u["product"], "scenario_id": u["scenario_id"]}
    order = sorted(texts)
    (random.Random(seed) if seed is not None else random.SystemRandom()).shuffle(order)
    rows = []
    for qid in order:
        q = texts[qid]
        for n in _needs(conn, q["scenario_id"]):
            rows.append(
                {
                    "question_id": qid,
                    "product": q["product"],
                    "question": q["text"],
                    "need_id": n["id"],
                    "need": n["text"],
                    "key_points": n["key_points"],
                    "condition_value": n["condition_value"],
                    "level": "",
                }
            )
    return rows


def answer_sheet(conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None) -> list[dict[str, Any]]:
    """回答の採点表．枠に結びついた回答ごとに，対象の質問内容を並べる．方式は出さない."""
    rows = []
    for f in frame_rows(conn, experiment_id):
        if not f["answer_id"] or f["gate"] != "can":
            continue
        rows.append(
            {
                "answer_id": f["answer_id"],
                "product": f["product"],
                "question": f["question"],
                "answer_choice": f["answer_choice"],
                "answer_number": f["answer_number"],
                "answer_text": f["answer_text"],
                "need_id": f["need_id"],
                "need": f["need"],
                "key_points": f["key_points"],
                "condition_value": f["condition_value"],
                "level": "",
            }
        )
    unique = list({(r["answer_id"], r["need_id"]): r for r in rows}.values())
    (random.Random(seed) if seed is not None else random.SystemRandom()).shuffle(unique)
    return unique


def import_scores(
    conn: sqlite3.Connection, experiment_id: str, *, coder: str, unit: str, rows: list[dict[str, Any]]
) -> int:
    """採点表を取り込む．level が空の行は飛ばす．戻り値は保存した行数."""
    coder = coder.strip()
    if not coder:
        raise TrialError("採点者の名前を指定する")
    if unit not in UNITS:
        raise TrialError(f"採点の対象は {', '.join(UNITS)} のいずれか")
    if unit == "question":
        valid = {u[k] for u in question_units(conn, experiment_id) for k in ("first_qid", "final_qid") if u[k]}
        key = "question_id"
    else:
        valid = {
            r["id"]
            for r in conn.execute(
                "SELECT a.id FROM answer a JOIN answer_session s ON s.id = a.session_id WHERE s.experiment_id = ?",
                (experiment_id,),
            )
        }
        key = "answer_id"
    needs = {
        r["id"]
        for r in conn.execute(
            "SELECT n.id FROM scenario_need n JOIN product_slot p ON p.scenario_id = n.scenario_id "
            "WHERE p.experiment_id = ?",
            (experiment_id,),
        )
    }
    out = []
    for i, row in enumerate(rows, start=2):
        level = str(row.get("level", "")).strip()
        if not level:
            continue
        if level not in LEVELS:
            raise TrialError(f"{i}行目：level は {', '.join(LEVELS)} のいずれか（{level}）")
        unit_id, need_id = str(row.get(key, "")).strip(), str(row.get("need_id", "")).strip()
        if unit_id not in valid:
            raise TrialError(f"{i}行目：この実験の採点対象ではない（{unit_id}）")
        if need_id not in needs:
            raise TrialError(f"{i}行目：この実験の質問内容ではない（{need_id}）")
        out.append(
            {
                "id": random_id("scr"),
                "experiment_id": experiment_id,
                "coder": coder,
                "unit": unit,
                "unit_id": unit_id,
                "need_id": need_id,
                "level": level,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "score", out)
    return len(out)


def consolidated(conn: sqlite3.Connection, experiment_id: str, unit: str) -> dict[tuple[str, str], dict[str, Any]]:
    """採点対象と質問内容の組ごとの判定.

    status は consensus（協議後），agreed（2名以上が一致），disagree（食い違い．協議待ち），
    single（1名だけ）のいずれか．level は consensus と agreed のときだけ値を持つ．
    """
    latest: dict[tuple[str, str], dict[str, str]] = {}
    for r in conn.execute(
        "SELECT * FROM score WHERE experiment_id = ? AND unit = ? ORDER BY rowid", (experiment_id, unit)
    ):
        latest.setdefault((r["unit_id"], r["need_id"]), {})[r["coder"]] = r["level"]
    out = {}
    for pair, coders in latest.items():
        independent = {c: v for c, v in coders.items() if c != CONSENSUS}
        if CONSENSUS in coders:
            status, level = "consensus", coders[CONSENSUS]
        elif len(independent) >= REQUIRED_CODERS and len(set(independent.values())) == 1:
            status, level = "agreed", next(iter(independent.values()))
        elif len(independent) >= REQUIRED_CODERS:
            status, level = "disagree", None
        else:
            status, level = "single", None
        out[pair] = {"status": status, "level": level, "coders": independent}
    return out


def agreement(conn: sqlite3.Connection, experiment_id: str, unit: str) -> dict[str, Any]:
    """協議前の一致．2名以上が採点した組で，判定が完全に一致した割合と，一致かどうかの二値の一致率."""
    pairs = [c for c in consolidated(conn, experiment_id, unit).values() if len(c["coders"]) >= REQUIRED_CODERS]
    if not pairs:
        return {"pairs": 0, "exact": None, "binary": None, "pending": 0}
    exact = sum(len(set(c["coders"].values())) == 1 for c in pairs)
    binary = sum(len({v == "match" for v in c["coders"].values()}) == 1 for c in pairs)
    pending = sum(c["status"] == "disagree" for c in pairs)
    return {"pairs": len(pairs), "exact": exact / len(pairs), "binary": binary / len(pairs), "pending": pending}


def _match_state(levels: list[str | None]) -> int | None:
    """複数の質問のうち一つでも一致すれば1．一致がなく未確定が残れば None（未確定）．質問がなければ0."""
    if "match" in levels:
        return 1
    if any(level is None for level in levels):
        return None
    return 0


# --- H2：第二の群の質問の一致 -------------------------------------------------


def h2_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """第二の群の，購入検討者・相・質問内容ごとの行.

    first_match（主要）は最初の候補，final_match（補助）は最終質問の一致である．質問なし・
    生成失敗は不一致に数える．どちらかの質問の採点が未確定なら空欄にする．
    """
    scores = consolidated(conn, experiment_id, "question")
    units: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for u in question_units(conn, experiment_id, "g2"):
        units.setdefault((u["session_id"], u["phase"]), []).append(u)
    out = []
    for s in within_sessions(conn, experiment_id, "g2"):
        for phase in (1, 2):
            if not _confirmed(conn, s["id"], phase):
                continue
            base = _phase_base(conn, s, phase)
            mine = units.get((s["id"], phase), [])
            for n in _needs(conn, base["scenario_id"]):

                def level(qid: str, need_id: str = n["id"]) -> str | None:
                    return (scores.get((qid, need_id)) or {}).get("level")

                firsts = [level(u["first_qid"]) for u in mine if u["first_qid"]]
                finals = [level(u["final_qid"]) for u in mine if u["final_qid"]]
                own = [level(u["final_qid"]) for u in mine if u["final_qid"] and u["origin"] == "own_text"]
                out.append(
                    {
                        **{k: v for k, v in base.items() if k != "scenario_id"},
                        "need_id": n["id"],
                        "need_key": n["key"],
                        "need_kind": n["kind"],
                        "primary": int(n["kind"] == H2_PRIMARY_KIND),
                        "first_match": _match_state(firsts),
                        "final_match": _match_state(finals),
                        "own_text_match": _match_state(own) if own else 0,
                        "records": len(mine),
                        "failed": sum(u["failed"] for u in mine),
                        "unconfirmed": sum(u["origin"] in UNCONFIRMED for u in mine),
                        "own_text": sum(u["origin"] == "own_text" for u in mine),
                    }
                )
    return out


# --- H3：第一の群の枠と回答 ---------------------------------------------------


FRAME_STATUS_JA = {
    "success": "成功（必須情報をすべて含む回答）",
    "partial": "不成功：一部だけの回答",
    "answer_none": "不成功：必須情報を含まない回答",
    "unable": "不成功：回答不能（経験していない・使い方が違う）",
    "no_question": "不成功：一致する質問なし（生成失敗・無関係の質問を含む）",
    "not_assigned": "欠測：回答者への割り付け漏れ",
    "not_collected": "欠測：回収漏れ（割り付け後に未回答で終了）",
    "pending": "未確定：回答待ち",
    "question_unscored": "未確定：質問の採点待ち",
    "answer_unscored": "未確定：回答の採点待ち",
    "incomplete": "対象外：購入検討者がその相を確定していない",
    "not_started": "対象外：招待が使われていない",
}
FRAME_SUCCESS = {"success": 1, "partial": 0, "answer_none": 0, "unable": 0, "no_question": 0}
FRAME_MISSING = ("not_assigned", "not_collected")


def frame_links(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答枠ごとの，一致する最終質問（依頼）．複数あれば最も早く作った記録を使う."""
    scores = consolidated(conn, experiment_id, "question")
    units: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for u in question_units(conn, experiment_id, "g1"):
        units.setdefault((u["session_id"], u["phase"]), []).append(u)
    out = []
    for f in conn.execute(
        "SELECT f.*, i.seq AS seq FROM answer_frame f JOIN trial_invite i ON i.id = f.invite_id "
        "WHERE f.experiment_id = ? ORDER BY i.seq, f.phase, f.rowid",
        (experiment_id,),
    ):
        # 実験の招待は1コード1セッションである．使い回せるデモの招待では最後のセッションを使う．
        session = conn.execute(
            "SELECT s.*, i.seq AS seq, i.stratum AS stratum FROM trial_session s "
            "JOIN trial_invite i ON i.id = s.invite_id WHERE s.invite_id = ? ORDER BY s.rowid DESC LIMIT 1",
            (f["invite_id"],),
        ).fetchone()
        row: dict[str, Any] = {"frame_id": f["id"], "need_id": f["need_id"], "phase": f["phase"], "seq": f["seq"]}
        if session is None:
            out.append({**row, "status": "not_started", "session": None, "request_id": "", "question": ""})
            continue
        if not _confirmed(conn, session["id"], f["phase"]):
            out.append({**row, "status": "incomplete", "session": session, "request_id": "", "question": ""})
            continue
        mine = sorted(units.get((session["id"], f["phase"]), []), key=lambda u: u["created_at"])
        levels = [(u, (scores.get((u["final_qid"], f["need_id"])) or {}).get("level")) for u in mine if u["final_qid"]]
        hit = next((u for u, level in levels if level == "match"), None)
        if hit is not None:
            status = "linked"
        elif any(level is None for _, level in levels):
            status = "question_unscored"
        else:
            status = "no_question"
        out.append(
            {
                **row,
                "status": status,
                "session": session,
                "request_id": hit["final_request_id"] if hit else "",
                "question": hit["final_text"] if hit else "",
            }
        )
    return out


def linked_requests(conn: sqlite3.Connection, experiment_id: str) -> dict[str, dict[str, Any]]:
    """回答を求める依頼と，その依頼に結びついた枠の質問内容・商品・条件．使用経験者への割り付けに使う."""
    out: dict[str, dict[str, Any]] = {}
    for link in frame_links(conn, experiment_id):
        if link["status"] != "linked":
            continue
        session = link["session"]
        entry = out.setdefault(
            link["request_id"],
            {
                "request_id": link["request_id"],
                "session_id": session["id"],
                "phase": link["phase"],
                "condition": trial.condition_of(session, link["phase"]),
                "slot_ord": trial.slot_for_phase(conn, session, link["phase"])["ord"],
                "need_ids": set(),
                "frame_ids": [],
            },
        )
        entry["need_ids"].add(link["need_id"])
        entry["frame_ids"].append(link["frame_id"])
    return out


def frame_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """第一の群の回答枠ごとの行．分母は抽出した枠のすべてであり，作られた質問から選び直さない."""
    answers = consolidated(conn, experiment_id, "answer")
    need_info = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT n.* FROM scenario_need n JOIN product_slot p ON p.scenario_id = n.scenario_id WHERE p.experiment_id = ?",
            (experiment_id,),
        )
    }
    out = []
    for link in frame_links(conn, experiment_id):
        need = need_info[link["need_id"]]
        session = link["session"]
        base = (
            _phase_base(conn, session, link["phase"])
            if session is not None
            else {"session_id": "", "seq": link["seq"], "group": "g1", "condition": "", "phase": link["phase"],
                  "slot_ord": "", "product": "", "order": "", "first_slot": ""}
        )
        row = {
            **{k: v for k, v in base.items() if k != "scenario_id"},
            "frame_id": link["frame_id"],
            "need_id": need["id"],
            "need_key": need["key"],
            "need_kind": need["kind"],
            "need": need["text"],
            "key_points": need["key_points"],
            "condition_value": need["condition_value"],
            "request_id": link["request_id"],
            "question": link["question"],
            "owner_session_id": "",
            "answer_id": "",
            "gate": "",
            "answer_choice": "",
            "answer_number": "",
            "answer_text": "",
            "answer_level": "",
        }
        status = link["status"]
        if status == "linked":
            assigned = conn.execute(
                "SELECT g.session_id, s.ended_at FROM answer_assignment g JOIN answer_session s ON s.id = g.session_id "
                "WHERE g.request_id = ? ORDER BY g.rowid",
                (link["request_id"],),
            ).fetchall()
            answered = conn.execute(
                "SELECT * FROM answer WHERE request_id = ? ORDER BY rowid LIMIT 1", (link["request_id"],)
            ).fetchone()
            if answered is not None:
                row |= {
                    "owner_session_id": answered["session_id"],
                    "answer_id": answered["id"],
                    "gate": answered["gate"],
                    "answer_choice": answered["choice"],
                    "answer_number": answered["number"],
                    "answer_text": answered["text"],
                }
                if answered["gate"] != "can":
                    status = "unable"
                else:
                    level = (answers.get((answered["id"], need["id"])) or {}).get("level")
                    row["answer_level"] = level or ""
                    status = {"match": "success", "partial": "partial", "none": "answer_none"}.get(level or "", "answer_unscored")
            elif not assigned:
                status = "not_assigned"
            elif all(a["ended_at"] for a in assigned):
                status = "not_collected"
                row["owner_session_id"] = assigned[-1]["session_id"]
            else:
                status = "pending"
                row["owner_session_id"] = assigned[-1]["session_id"]
        row["status"] = status
        row["success"] = FRAME_SUCCESS.get(status, "")
        # 感度分析：一部を含む回答を成功とする，欠測を不成功とする．
        row["success_partial_ok"] = 1 if status in ("success", "partial") else FRAME_SUCCESS.get(status, "")
        row["success_missing_as_fail"] = 0 if status in FRAME_MISSING else FRAME_SUCCESS.get(status, "")
        out.append(row)
    return out


# --- H4：相ごとの時間と内訳 ---------------------------------------------------


def phase_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """購入検討者・相ごとの課題時間と内訳．未確定の相も行に残し，task_sec を空にする."""
    units: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for u in question_units(conn, experiment_id):
        units.setdefault((u["session_id"], u["phase"]), []).append(u)
    out = []
    for s in within_sessions(conn, experiment_id):
        for phase in (1, 2):
            base = _phase_base(conn, s, phase)
            shown = trial._event_time(conn, s["id"], "task_shown", phase)
            confirmed = trial._event_time(conn, s["id"], "task_confirmed", phase)
            brief = trial._event_time(conn, s["id"], "brief_shown", phase)
            task_sec = trial._seconds(shown, confirmed)
            hidden = trial._hidden_seconds(conn, s["id"], phase)
            waits = [
                db.jload(r["payload"], {}).get("wait_ms", 0)
                for r in conn.execute(
                    "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'generation'",
                    (s["id"], phase),
                )
            ]
            mine = units.get((s["id"], phase), [])
            ratings = trial.rating_values(conn, s["id"], phase)
            out.append(
                {
                    **{k: v for k, v in base.items() if k != "scenario_id"},
                    "confirmed": int(bool(confirmed)),
                    "task_sec": task_sec,
                    "hidden_sec": hidden,
                    "active_sec": round(task_sec - (hidden or 0.0), 1) if task_sec is not None else None,
                    "brief_sec": trial._seconds(brief, trial._event_time(conn, s["id"], "brief_done", phase)),
                    "wait_sec": round(sum(waits) / 1000, 1),
                    "generations": len(waits),
                    "records": len(mine),
                    "questions": sum(bool(u["final_text"]) for u in mine),
                    "failed": sum(u["failed"] for u in mine),
                    "unconfirmed": sum(u["origin"] in UNCONFIRMED for u in mine),
                    "confirmed_choice": sum(u["origin"] == "confirmed" for u in mine),
                    "own_text": sum(u["origin"] == "own_text" for u in mine),
                    **{f"rating_{k}": ratings.get(k, "") for k in trial.RATING_QUESTIONS},
                }
            )
    return out


# --- 要約 ------------------------------------------------------------------


def _share(values: list[Any]) -> dict[str, Any]:
    known = [v for v in values if v in (0, 1)]
    return {"n": len(values), "known": len(known), "share": (sum(known) / len(known)) if known else None}


def summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """条件ごとの記述統計．検定は書き出した表で行う."""
    h2 = [r for r in h2_rows(conn, experiment_id) if r["primary"]]
    frames = frame_rows(conn, experiment_id)
    phases = phase_rows(conn, experiment_id)
    out: dict[str, Any] = {"h2": {}, "h3": {}, "h4": {}}
    for condition in ("role", "role_blind"):
        rows = [r for r in h2 if r["condition"] == condition]
        out["h2"][condition] = {
            "first": _share([r["first_match"] for r in rows]),
            "final": _share([r["final_match"] for r in rows]),
            "unscored": sum(r["first_match"] is None for r in rows),
        }
    for condition in ("role", "free_text"):
        rows = [r for r in frames if r["condition"] == condition]
        counted = [r for r in rows if r["status"] not in ("incomplete", "not_started")]
        out["h3"][condition] = {
            "frames": len(counted),
            "status": dict(Counter(r["status"] for r in rows)),
            "success": _share([r["success"] for r in counted]),
            "missing_as_fail": _share([r["success_missing_as_fail"] for r in counted]),
            "partial_ok": _share([r["success_partial_ok"] for r in counted]),
        }
        times = [r["task_sec"] for r in phases if r["condition"] == condition and r["group"] == "g1" and r["task_sec"] is not None]
        out["h4"][condition] = {
            "n": len(times),
            "median_sec": statistics.median(times) if times else None,
            "unconfirmed_phases": sum(1 for r in phases if r["condition"] == condition and r["group"] == "g1" and not r["confirmed"]),
        }
    out["agreement"] = {unit: agreement(conn, experiment_id, unit) for unit in UNITS}
    return out


def progress(conn: sqlite3.Connection, experiment_id: str, unit: str) -> dict[str, Any]:
    """採点の進み具合．採点表の組（採点対象と質問内容）ごとに，確定・協議待ち・1名だけ・未採点を数える."""
    if unit not in UNITS:
        raise TrialError(f"採点の対象は {', '.join(UNITS)} のいずれか")
    sheet = (question_sheet if unit == "question" else answer_sheet)(conn, experiment_id, seed=0)
    key = "question_id" if unit == "question" else "answer_id"
    targets = {(r[key], r["need_id"]) for r in sheet}
    pairs = consolidated(conn, experiment_id, unit)
    status = Counter(pairs[t]["status"] for t in targets if t in pairs)
    coders = Counter(c for t in targets if t in pairs for c in pairs[t]["coders"])
    return {
        "targets": len(targets),
        "done": status["consensus"] + status["agreed"],
        "consensus": status["consensus"],
        "agreed": status["agreed"],
        "disagree": status["disagree"],
        "single": status["single"],
        "unscored": len(targets) - sum(status.values()),
        "coders": dict(sorted(coders.items())),
    }


def _t_crit(df: int, level: float = 0.975) -> float:
    """t 分布の分位点（二分法）."""
    from .power import t_upper

    lo, hi = 0.0, 100.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if float(t_upper(mid, df)) > 1 - level:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _mean_ci(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "low": None, "high": None}
    mean = statistics.mean(values)
    if n < 2:
        return {"n": n, "mean": mean, "low": None, "high": None}
    half = _t_crit(n - 1) * statistics.stdev(values) / math.sqrt(n)
    return {"n": n, "mean": mean, "low": mean - half, "high": mean + half}


def paired(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """購入検討者ごとの対応のある比較（画面の確認用．本分析は書き出した表で混合モデルを使う）.

    H2：第二の群の購入検討者ごとに，最初の候補の一致の割合（未確定を除く）を条件ごとに求め，
    差（指定箇所を入力する − 入力しない）の平均と95%区間を示す．H4：第一の群の購入検討者ごとに，
    課題時間の対数の差（提案 − 自由記述）を求め，比（幾何平均の比）と95%区間に戻す．
    両方の相がそろった購入検討者だけを使い，使った人数を示す.
    """
    shares: dict[str, dict[str, list[int]]] = {}
    for r in h2_rows(conn, experiment_id):
        if r["primary"] and r["first_match"] in (0, 1):
            shares.setdefault(r["session_id"], {}).setdefault(r["condition"], []).append(r["first_match"])
    h2 = []
    for session_id, by in shares.items():
        if by.get("role") and by.get("role_blind"):
            a, b = statistics.mean(by["role"]), statistics.mean(by["role_blind"])
            h2.append({"session_id": session_id, "role": a, "role_blind": b, "diff": a - b})
    times: dict[str, dict[str, float]] = {}
    for r in phase_rows(conn, experiment_id):
        if r["group"] == "g1" and r["task_sec"]:
            times.setdefault(r["session_id"], {})[r["condition"]] = r["task_sec"]
    h4 = []
    for session_id, by in times.items():
        if by.get("role") and by.get("free_text"):
            h4.append({"session_id": session_id, "role": by["role"], "free_text": by["free_text"],
                       "log_ratio": math.log(by["role"] / by["free_text"])})
    log_ci = _mean_ci([r["log_ratio"] for r in h4])
    ratio = {k: (math.exp(v) if v is not None and k != "n" else v) for k, v in log_ci.items()}
    return {
        "h2": {"buyers": h2, **_mean_ci([r["diff"] for r in h2])},
        "h4": {"buyers": h4, **ratio, "log": log_ci},
    }


# --- 書き出し ----------------------------------------------------------------

_BASE = ["session_id", "seq", "group", "order", "first_slot", "condition", "phase", "slot_ord", "product"]
TABLES = {
    "question-sheet": (
        question_sheet,
        ["question_id", "product", "question", "need_id", "need", "key_points", "condition_value", "level"],
    ),
    "answer-sheet": (
        answer_sheet,
        ["answer_id", "product", "question", "answer_choice", "answer_number", "answer_text",
         "need_id", "need", "key_points", "condition_value", "level"],
    ),
    "h2": (
        h2_rows,
        [*_BASE, "need_id", "need_key", "need_kind", "primary", "first_match", "final_match", "own_text_match",
         "records", "failed", "unconfirmed", "own_text"],
    ),
    "frames": (
        frame_rows,
        [*_BASE, "frame_id", "need_id", "need_key", "need_kind", "status", "success", "success_partial_ok",
         "success_missing_as_fail", "request_id", "question", "owner_session_id", "answer_id", "gate",
         "answer_level"],
    ),
    "phases": (
        phase_rows,
        [*_BASE, "confirmed", "task_sec", "hidden_sec", "active_sec", "brief_sec", "wait_sec", "generations",
         "records", "questions", "failed", "unconfirmed", "confirmed_choice", "own_text",
         *(f"rating_{k}" for k in trial.RATING_QUESTIONS)],
    ),
}
"""書き出す表の名前，行を作る関数，列．画面（/research/experiments/<exp>/<名前>.csv）と CLI で共通に使う."""


def table(conn: sqlite3.Connection, experiment_id: str, name: str) -> tuple[list[str], list[dict[str, Any]]]:
    if name not in TABLES:
        raise TrialError(f"表の名前は {', '.join(TABLES)} のいずれか")
    if trial.plan(conn, experiment_id)["ui"]["design"] != "within":
        raise TrialError("二群の参加者内比較（design = within）の計画ではない")
    rows_of, columns = TABLES[name]
    return columns, rows_of(conn, experiment_id)
