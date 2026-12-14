"""精度確認の判定の回と判定の記録.

判定者（rater）は名前で区別する．同じ判定者が1回目（pass = 1）を終えてから2週間以上あけて，1回目の判定を
見ずに2回目（pass = 2）を行う（評定者内の一致）．2回目を14日たつ前に始める場合は，始める操作で確認を求め，
経過日数と確認したことを記録する．別の判定者を加える場合は，その判定者の1回目を同じ項目で行う（評定者間の一致）．

並びは課題と回ごとに決まった種で無作為にする（同じ回は何度開いても同じ並び）．質問の候補はすべての候補を
混ぜて並べる．記述箇所の分類はレビューの順を無作為にし，レビューの中では提案された記述箇所を本文の順に
示したあと，そのレビューで抜けている記述箇所の数を尋ねる．

判定は行の追加で記録し，同じ回・判定者・対象の最後の行を使う．終えた回の判定は変えられない．
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from review_study.analysis.passes import rng
from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id

PASSES = ("1", "2")
MIN_DAYS = 14
RATER_MAX = 40
NOTE_MAX = 500
DEFAULT_RATER = "筆者"

YES_NO = {"yes": "はい", "no": "いいえ"}
QUESTION_VIEWPOINTS = (
    ("v1", "質問のきっかけとなるレビュー要素や商品属性について尋ねているか"),
    ("v2", "使用経験がないと答えられないか"),
    ("v3", "一つの意味に読めるか"),
    ("v4", "誤りや不適切な表現がないか"),
)
RANGE_LABELS = {
    "ok": "適切",
    "wide": "広すぎる",
    "narrow": "狭すぎる",
    "not_mention": "記述箇所ではない",
}
ATTRIBUTE_LABELS = {"ok": "適切", "wrong": "不適切"}
MISSED_MAX = 9999


class TooEarly(TrialError):
    """1回目を終えてから14日たっていない."""

    def __init__(self, days: float) -> None:
        super().__init__(
            f"1回目を終えてから{days:.1f}日です．2回目は14日以上あけて行います"
        )
        self.days = days


def _parse(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def days_between(earlier: str, later: str) -> float:
    return (_parse(later) - _parse(earlier)).total_seconds() / 86400


def check_rater(rater: str) -> str:
    rater = " ".join(str(rater or "").split())
    if not rater:
        raise TrialError("判定者の名前を入力する")
    if len(rater) > RATER_MAX:
        raise TrialError(f"判定者の名前は{RATER_MAX}文字以内にする")
    return rater


def check_pass(pass_: str) -> str:
    pass_ = str(pass_)
    if pass_ not in PASSES:
        raise TrialError("判定の回は1か2にする")
    return pass_


# --- 課題と項目 ----------------------------------------------------------------------


def get_task(conn: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT t.*, m.name AS material_name FROM accuracy_task t "
        "JOIN material m ON m.id = t.material_id WHERE t.id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        raise TrialError(f"精度確認の課題がない: {task_id}")
    return {**dict(row), "settings": db.jload(row["settings"], {})}


def list_tasks(
    conn: sqlite3.Connection, kind: str | None = None
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT t.*, m.name AS material_name, "
        "(SELECT COUNT(*) FROM accuracy_item i WHERE i.task_id = t.id) AS items, "
        "(SELECT COUNT(*) FROM accuracy_unit u WHERE u.task_id = t.id) AS units, "
        "(SELECT COUNT(*) FROM accuracy_unit u WHERE u.task_id = t.id AND u.status LIKE 'failed:%') AS failed "
        "FROM accuracy_task t JOIN material m ON m.id = t.material_id "
        + ("WHERE t.kind = ? " if kind else "")
        + "ORDER BY t.rowid",
        (kind,) if kind else (),
    )
    return [{**dict(r), "settings": db.jload(r["settings"], {})} for r in rows]


def units_of(conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    return [
        {**dict(r), "payload": db.jload(r["payload"], {})}
        for r in conn.execute(
            "SELECT * FROM accuracy_unit WHERE task_id = ? ORDER BY ord", (task_id,)
        )
    ]


def items_of(conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    return [
        {
            **dict(r),
            "ranges": db.jload(r["ranges"], []),
            "payload": db.jload(r["payload"], {}),
        }
        for r in conn.execute(
            "SELECT * FROM accuracy_item WHERE task_id = ? ORDER BY ord", (task_id,)
        )
    ]


def steps(conn: sqlite3.Connection, task_id: str, pass_: str) -> list[tuple[str, str]]:
    """判定の並び（対象の種類，識別子）．課題と回ごとに決まった種で無作為にする."""
    task = get_task(conn, task_id)
    random = rng("accuracy", task_id, check_pass(pass_))
    items = items_of(conn, task_id)
    if task["kind"] == "questions":
        out = [("item", i["id"]) for i in items]
        random.shuffle(out)
        return out
    by_unit: dict[str, list[dict[str, Any]]] = {}
    for i in items:
        by_unit.setdefault(i["unit_id"], []).append(i)
    units = [
        u for u in units_of(conn, task_id) if not u["status"].startswith("failed:")
    ]
    random.shuffle(units)
    out = []
    for u in units:
        spans = sorted(by_unit.get(u["id"], []), key=lambda i: i["ranges"][0][0])
        out += [("item", i["id"]) for i in spans]
        out.append(("unit", u["id"]))
    return out


# --- 回 ----------------------------------------------------------------------------


def pass_events(
    conn: sqlite3.Connection, task_id: str, rater: str, pass_: str
) -> dict[str, dict[str, Any] | None]:
    out: dict[str, dict[str, Any] | None] = {"start": None, "finish": None}
    for r in conn.execute(
        "SELECT * FROM accuracy_pass_event WHERE task_id = ? AND rater = ? AND pass = ? ORDER BY rowid",
        (task_id, rater, pass_),
    ):
        if out[r["event"]] is None:
            out[r["event"]] = {**dict(r), "payload": db.jload(r["payload"], {})}
    return out


def raters(conn: sqlite3.Connection, task_id: str) -> list[str]:
    return [
        r["rater"]
        for r in conn.execute(
            "SELECT rater, MIN(rowid) AS first FROM accuracy_pass_event WHERE task_id = ? "
            "GROUP BY rater ORDER BY first",
            (task_id,),
        )
    ]


def start_pass(
    conn: sqlite3.Connection,
    task_id: str,
    pass_: str,
    rater: str,
    *,
    override: bool = False,
) -> dict[str, Any]:
    """回を始める．始めた回をもう一度始めても何もしない.

    2回目は同じ判定者の1回目を終えてからにする．1回目を終えてから14日たっていなければ，override を
    付けたときだけ始め，経過日数と確認したことを残す．
    """
    pass_ = check_pass(pass_)
    rater = check_rater(rater)
    with db.transaction(conn):
        get_task(conn, task_id)
        events = pass_events(conn, task_id, rater, pass_)
        if events["start"] is not None:
            return events["start"]
        payload: dict[str, Any] = {}
        started_at = db.now()
        if pass_ == "2":
            first = pass_events(conn, task_id, rater, "1")
            if first["finish"] is None:
                raise TrialError("2回目は，同じ判定者の1回目を終えてから始める")
            days = days_between(first["finish"]["created_at"], started_at)
            if days < MIN_DAYS and not override:
                raise TooEarly(days)
            payload = {"days_after_pass1": round(days, 2), "override": days < MIN_DAYS}
        row = {
            "id": random_id("acp"),
            "task_id": task_id,
            "pass": pass_,
            "rater": rater,
            "event": "start",
            "payload": db.jdump(payload),
            "created_at": started_at,
        }
        db.insert(conn, "accuracy_pass_event", row)
    return {**row, "payload": payload}


def finish_pass(conn: sqlite3.Connection, task_id: str, pass_: str, rater: str) -> None:
    """回を終える．すべての対象の判定がそろっていなければ終えない．終えた回の判定は変えられない."""
    pass_ = check_pass(pass_)
    rater = check_rater(rater)
    with db.transaction(conn):
        events = pass_events(conn, task_id, rater, pass_)
        if events["start"] is None:
            raise TrialError("始めていない回である")
        if events["finish"] is not None:
            return
        state = progress(conn, task_id, pass_, rater)
        if state["done"] < state["total"]:
            raise TrialError(
                f"判定していない対象が{state['total'] - state['done']}件ある（すべて判定してから終える）"
            )
        db.insert(
            conn,
            "accuracy_pass_event",
            {
                "id": random_id("acp"),
                "task_id": task_id,
                "pass": pass_,
                "rater": rater,
                "event": "finish",
                "payload": "{}",
                "created_at": db.now(),
            },
        )


# --- 判定 --------------------------------------------------------------------------


def latest(
    conn: sqlite3.Connection, task_id: str, pass_: str, rater: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """その回・判定者の，対象ごとの最後の判定."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT * FROM accuracy_judgment WHERE task_id = ? AND pass = ? AND rater = ? ORDER BY rowid",
        (task_id, pass_, rater),
    ):
        out[(r["target_kind"], r["target_id"])] = {
            "answer": db.jload(r["answer"], {}),
            "note": r["note"],
            "created_at": r["created_at"],
        }
    return out


def complete(task_kind: str, target_kind: str, answer: dict[str, Any]) -> bool:
    """判定がそろっているか（そろっていない判定も保存できる．途中で閉じても続きから行える）."""
    if task_kind == "questions":
        return all(answer.get(key) in YES_NO for key, _ in QUESTION_VIEWPOINTS)
    if target_kind == "unit":
        return isinstance(answer.get("missed"), int)
    if answer.get("range") not in RANGE_LABELS:
        return False
    if answer["range"] == "not_mention":
        return True
    if answer.get("attribute") == "ok":
        return True
    return answer.get("attribute") == "wrong" and bool(answer.get("correct"))


def attribute_choices(task: dict[str, Any]) -> list[str]:
    """正しい商品属性として選べる名前．生成に使った商品属性の一覧と「その他」."""
    from review_study.accuracy.prepare import OTHER_ATTRIBUTE

    names = list(task["settings"].get("attributes") or [])
    return list(dict.fromkeys([*names, OTHER_ATTRIBUTE]))


def clean_answer(
    task: dict[str, Any],
    target_kind: str,
    raw: dict[str, Any],
) -> dict[str, Any]:
    """画面から受け取った判定を確認して整える．空の欄は未判定として残す."""
    out: dict[str, Any] = {}
    if task["kind"] == "questions":
        if target_kind != "item":
            raise TrialError("質問の候補の判定の対象ではない")
        for key, _ in QUESTION_VIEWPOINTS:
            value = str(raw.get(key) or "")
            if value and value not in YES_NO:
                raise TrialError("観点の判定は「はい」か「いいえ」にする")
            if value:
                out[key] = value
        return out
    if target_kind == "unit":
        missed = raw.get("missed")
        value = "" if missed is None else str(missed).strip()
        if value:
            if len(value) > len(str(MISSED_MAX)) or not value.isdecimal():
                raise TrialError(f"抜けている記述箇所の数は0〜{MISSED_MAX}の整数にする")
            out["missed"] = int(value)
        return out
    value = str(raw.get("range") or "")
    if value and value not in RANGE_LABELS:
        raise TrialError("範囲の判定が不正である")
    if value:
        out["range"] = value
    if value == "not_mention":
        return out
    attribute = str(raw.get("attribute") or "")
    if attribute and attribute not in ATTRIBUTE_LABELS:
        raise TrialError("商品属性の判定が不正である")
    if attribute:
        out["attribute"] = attribute
    if attribute == "wrong":
        correct = str(raw.get("correct") or "").strip()
        if correct:
            if correct not in attribute_choices(task):
                raise TrialError("正しい商品属性は一覧から選択する")
            out["correct"] = correct
    return out


def save(
    conn: sqlite3.Connection,
    task_id: str,
    pass_: str,
    rater: str,
    target_kind: str,
    target_id: str,
    raw: dict[str, Any],
    note: str = "",
    *,
    reference_used: bool = False,
) -> dict[str, Any]:
    """判定を記録する．前と同じなら記録しない．戻り値は記録した判定とそろっているか."""
    task = get_task(conn, task_id)
    pass_ = check_pass(pass_)
    rater = check_rater(rater)
    with db.transaction(conn):
        events = pass_events(conn, task_id, rater, pass_)
        if events["start"] is None:
            raise TrialError("この回をまだ始めていない")
        if events["finish"] is not None:
            raise TrialError("この回は終えたので，判定を変えられない")
        if (target_kind, target_id) not in set(steps(conn, task_id, pass_)):
            raise TrialError("この課題の判定の対象ではない")
        answer = clean_answer(task, target_kind, raw)
        note = str(note or "").strip()[:NOTE_MAX]
        current = latest(conn, task_id, pass_, rater).get((target_kind, target_id))
        if reference_used or (current and current["answer"].get("reference_used")):
            answer["reference_used"] = True
        if current is None or current["answer"] != answer or current["note"] != note:
            db.insert(
                conn,
                "accuracy_judgment",
                {
                    "id": random_id("acj"),
                    "task_id": task_id,
                    "pass": pass_,
                    "rater": rater,
                    "target_kind": target_kind,
                    "target_id": target_id,
                    "answer": db.jdump(answer),
                    "note": note,
                    "created_at": db.now(),
                },
            )
    return {"answer": answer, "complete": complete(task["kind"], target_kind, answer)}


def progress(
    conn: sqlite3.Connection, task_id: str, pass_: str, rater: str
) -> dict[str, Any]:
    task = get_task(conn, task_id)
    order = steps(conn, task_id, pass_)
    given = latest(conn, task_id, pass_, rater)
    flags = [
        key in given and complete(task["kind"], key[0], given[key]["answer"])
        for key in order
    ]
    return {
        "total": len(order),
        "done": sum(flags),
        "next": next((i for i, f in enumerate(flags) if not f), None),
        "flags": flags,
    }


def pass_overview(conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    """判定者ごとの1回目と2回目の状態．2回目を始められるか（何日たったか）も示す."""
    out = []
    now = db.now()
    for rater in raters(conn, task_id):
        row: dict[str, Any] = {"rater": rater, "passes": {}}
        for pass_ in PASSES:
            events = pass_events(conn, task_id, rater, pass_)
            state = progress(conn, task_id, pass_, rater) if events["start"] else None
            row["passes"][pass_] = {
                "started_at": events["start"]["created_at"] if events["start"] else "",
                "finished_at": events["finish"]["created_at"]
                if events["finish"]
                else "",
                "override": bool(
                    events["start"] and events["start"]["payload"].get("override")
                ),
                "done": state["done"] if state else 0,
                "total": state["total"] if state else len(steps(conn, task_id, pass_)),
            }
        finished = row["passes"]["1"]["finished_at"]
        row["days_since_pass1"] = days_between(finished, now) if finished else None
        row["pass2_ready"] = bool(finished) and row["days_since_pass1"] >= MIN_DAYS
        out.append(row)
    return out


def in_progress_pass2(conn: sqlite3.Connection, task_ids: list[str]) -> list[str]:
    """2回目を始めて終えていない判定者（集計を見せると1回目の判定を思い出す手がかりになる）."""
    out = []
    for task_id in task_ids:
        for rater in raters(conn, task_id):
            events = pass_events(conn, task_id, rater, "2")
            if events["start"] is not None and events["finish"] is None:
                out.append(rater)
    return list(dict.fromkeys(out))
