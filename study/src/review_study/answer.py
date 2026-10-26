"""研究2の第二段階：使用経験者が，購入検討者の記録から作った依頼に答える.

同じ商品の使用経験者が，三つの方式から作った依頼を，方式名と研究の仮説を知らせずに受け取る．
依頼の形から方式を推測できる可能性は残る．

割り付けは，使用経験者が最初に依頼を受け取る時点で一度だけ決め，以後は変えない（answer_assignment）．
回答済みの依頼を除いて，その順に示す．割り付けの規則は次のとおりである．

- 一つの依頼に答える人数をそろえる（ANSWERS_PER_REQUEST．原則一人）．割り付け済みで未回答の
  依頼と回答済みの依頼を数え，足りない依頼から割り付ける．終えたセッションの未回答の依頼は戻す
- 方式ごとに順に一件ずつ取り出して並べ，一人が答える依頼の数に上限を置く（ANSWER_MAX）
- 同じトピックの依頼を，別の方式から同じ人に割り付けない．先に具体的な依頼を読むと，あとの
  曖昧な依頼の不足を補えてしまうためである．トピックは，言及のトピック，選んだトピック，文と重なる
  言及のトピックから求める．トピックを持たない依頼（商品への質問）は，この制約では防げないので，
  採点で指定要求との対応が分かったあとに，感度分析で確かめる

画面は三つの部分からなる．依頼の内容（反応した言及か文を原文の中で示し，知りたいことを
文で示す），答えられるかの確認（経験したので答えられる，自分の使い方は違う，経験して
いない・分からない），回答（依頼が選択式の答えを持てば選択，任意の数値と短い記述，自分の
使用条件の確認）である．答えられるかを先に尋ねるのは，条件が一致する人でも，その点を
経験・観察しているとは限らないためである．回答者の使用条件は，元のレビューの条件や，
購入検討者が知りたい場合とは別の欄に持つ．

二群の参加者内比較の計画（design = within）では，回答を求めるのは第一の群の回答枠
（answer_frame）に一致すると採点された最終質問だけである（scoring.linked_requests）．前半・
後半のどちらの質問も対象にし，方式（条件）ごとに順に一件ずつ取り出して割り付ける．同じ
質問内容に結びついた質問を，別の方式から同じ人に割り付けない．使用条件の入力は求めない
（D47．研究1の一致・不一致で回答者を選び分けない）．

本実験では，知りたい人の数と，条件が一致した人への呼びかけを示さない．文面が定型の方式
ほど同じ文の依頼が増え，方式によって働きかけの強さが変わるためである．これらの効果は
研究3で確かめる．
"""

from __future__ import annotations

import random
import secrets
import sqlite3
from typing import Any

from . import db, trial
from .ids import checksum, random_id
from .targets import CASE_FIELDS, OWNER_FIELDS
from .trial import TrialError

GATES = {
    "can": "経験したので答えられる",
    "differs": "自分の使い方は違う",
    "unknown": "経験していない・分からない",
}
ANSWER_MAX = 12
ANSWERS_PER_REQUEST = 1
ANSWER_TEXT_MAX = 400
ANSWER_NUMBER_MAX = 40


def _code_hash(code: str) -> str:
    return checksum(f"answer-invite:{code}")


def create_answer_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    slot_ord: int,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
) -> str:
    plan = trial.plan(conn, experiment_id)
    if slot_ord not in {s["ord"] for s in plan["slots"]}:
        raise TrialError("商品の番号は 0 か 1")
    trial.require_open(conn, experiment_id, "answer")
    code = code or secrets.token_urlsafe(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "answer_invite",
            {
                "id": random_id("aiv"),
                "code_hash": _code_hash(code),
                "experiment_id": experiment_id,
                "slot_ord": slot_ord,
                "label": label,
                "reusable": int(reusable),
                "created_at": db.now(),
            },
        )
    return code


def start_answer_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM answer_invite WHERE code_hash = ?", (_code_hash(code.strip()),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM answer_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1", (invite["id"],)
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    trial.require_open(conn, invite["experiment_id"], "answer")
    session_id = random_id("ass")
    with db.transaction(conn):
        db.insert(
            conn,
            "answer_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "slot_ord": invite["slot_ord"],
                "conditions": None,
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_answer_session(conn, session_id)


def get_answer_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM answer_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _log(conn: sqlite3.Connection, session_id: str, name: str, payload: dict[str, Any] | None = None) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "answer_event",
            {
                "id": random_id("aev"),
                "session_id": session_id,
                "name": name,
                "payload": db.jdump(payload or {}),
                "created_at": db.now(),
            },
        )


def _slot(conn: sqlite3.Connection, session: sqlite3.Row) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM product_slot WHERE experiment_id = ? AND ord = ?",
        (session["experiment_id"], session["slot_ord"]),
    ).fetchone()
    if row is None:
        raise TrialError("商品の割り付けがない")
    return row


def _vocab(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, list[str]]:
    snap = conn.execute("SELECT payload FROM snapshot WHERE id = ?", (_slot(conn, session)["snapshot_id"],)).fetchone()
    vocab = db.jload(snap["payload"], {}).get("vocab") or {}
    if not all(vocab.get(f) for f in OWNER_FIELDS):
        raise TrialError("この商品には使用条件の語彙がない（study vocab で取り込み，計画を作り直す）")
    return vocab


def asks_conditions(conn: sqlite3.Connection, session: sqlite3.Row) -> bool:
    """最初に使用条件を尋ねるか．二群の参加者内比較の計画では尋ねない."""
    return trial.plan(conn, session["experiment_id"])["ui"]["design"] != "within"


def conditions_form(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    vocab = _vocab(conn, session)
    material = conn.execute("SELECT name FROM material WHERE id = ?", (_slot(conn, session)["material_id"],)).fetchone()
    return {
        "product": material["name"],
        "fields": {f: CASE_FIELDS[f] for f in OWNER_FIELDS},
        "options": {f: vocab[f] for f in OWNER_FIELDS},
        "current": db.jload(session["conditions"], {}) if session["conditions"] else {},
    }


def _check_conditions(vocab: dict[str, list[str]], values: dict[str, str]) -> dict[str, str]:
    out = {}
    for field in OWNER_FIELDS:
        value = str(values.get(field, "")).strip()
        if value not in vocab[field]:
            raise TrialError(f"「{CASE_FIELDS[field]}」を選択肢から選んでください")
        out[field] = value
    return out


def save_conditions(conn: sqlite3.Connection, session_id: str, values: dict[str, str]) -> None:
    session = get_answer_session(conn, session_id)
    if session["ended_at"]:
        raise TrialError("このセッションは終わっている")
    checked = _check_conditions(_vocab(conn, session), values)
    conn.execute("UPDATE answer_session SET conditions = ? WHERE id = ?", (db.jdump(checked), session_id))
    _log(conn, session_id, "conditions_saved", checked)


def _answered(conn: sqlite3.Connection, session_id: str) -> set[str]:
    return {r["request_id"] for r in conn.execute("SELECT request_id FROM answer WHERE session_id = ?", (session_id,))}


def final_requests(conn: sqlite3.Connection, experiment_id: str, slot_ord: int) -> list[dict[str, Any]]:
    """その商品を前半に見た購入検討者の，確定した記録の依頼（前半だけ）.

    二群の参加者内比較の計画では，その商品の回答枠に結びついた依頼（前半・後半とも）である．
    """
    if trial.plan(conn, experiment_id)["ui"]["design"] == "within":
        return _frame_requests(conn, experiment_id, slot_ord)
    out = []
    for s in conn.execute(
        "SELECT * FROM trial_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        if s["first_slot"] != slot_ord or not trial.confirmed_records(conn, s["id"], 1):
            continue
        records = {r["id"]: r for r in trial.confirmed_records(conn, s["id"], 1)}
        for record_id, request in trial.requests_of(conn, s["id"], 1).items():
            if request["origin"] == "pending" or record_id not in records:
                continue
            out.append({**request, "method": s["method"], "record": records[record_id]})
    return out


def _frame_requests(conn: sqlite3.Connection, experiment_id: str, slot_ord: int) -> list[dict[str, Any]]:
    from .scoring import linked_requests

    out = []
    for link in linked_requests(conn, experiment_id).values():
        if link["slot_ord"] != slot_ord:
            continue
        row = conn.execute("SELECT * FROM request WHERE id = ?", (link["request_id"],)).fetchone()
        records = {r["id"]: r for r in trial.confirmed_records(conn, link["session_id"], link["phase"])}
        if row is None or row["record_id"] not in records:
            continue
        out.append(
            {
                **dict(row),
                "candidates": db.jload(row["candidates"], []),
                "options": db.jload(row["options"], []),
                "method": link["condition"],
                "record": records[row["record_id"]],
                "need_ids": link["need_ids"],
            }
        )
    return sorted(out, key=lambda r: r["id"])


def _topic_keys(view: dict[str, Any], record: dict[str, Any]) -> set[str]:
    """依頼のトピック．同じトピックの依頼を，別の方式から同じ人に割り付けないために使う."""
    keys: set[str] = set()
    if record.get("mention_id") and record["mention_id"] in view["mentions"]:
        keys.add(view["mentions"][record["mention_id"]]["topic"])
    topic = (record.get("detail") or {}).get("topic")
    if topic and topic not in (trial.OTHER_TOPIC, trial.OTHER_TOPIC_LEGACY):
        keys.add(topic)
    if record.get("span_id") in view["sentence_offsets"]:
        doc, start, end = view["sentence_offsets"][record["span_id"]]
        for m in view["mentions"].values():
            if m["document_id"] == doc and any(r["start"] < end and start < r["end"] for r in m["targets"]):
                keys.add(m["topic"])
    if record.get("item_id"):
        for topic_name, items in view["topic_items"].items():
            if any(i["id"] == record["item_id"] for i in items):
                keys.add(topic_name)
    return {k for k in keys if k}


def _load(conn: sqlite3.Connection, experiment_id: str, slot_ord: int) -> dict[str, int]:
    """依頼ごとの，回答済みの数と，終えていないセッションで割り付け済みの未回答の数の合計."""
    load: dict[str, int] = {}
    for r in conn.execute(
        "SELECT a.request_id FROM answer a JOIN answer_session s ON s.id = a.session_id "
        "WHERE s.experiment_id = ? AND s.slot_ord = ?",
        (experiment_id, slot_ord),
    ):
        load[r["request_id"]] = load.get(r["request_id"], 0) + 1
    for r in conn.execute(
        "SELECT g.request_id FROM answer_assignment g JOIN answer_session s ON s.id = g.session_id "
        "WHERE s.experiment_id = ? AND s.slot_ord = ? AND s.ended_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM answer a WHERE a.session_id = g.session_id AND a.request_id = g.request_id)",
        (experiment_id, slot_ord),
    ):
        load[r["request_id"]] = load.get(r["request_id"], 0) + 1
    return load


def assign(conn: sqlite3.Connection, session_id: str, *, limit: int = ANSWER_MAX) -> list[str]:
    """この使用経験者に依頼を割り付ける．すでに割り付けてあれば，それを返す（変えない）."""
    existing = [
        r["request_id"]
        for r in conn.execute("SELECT request_id FROM answer_assignment WHERE session_id = ? ORDER BY ord", (session_id,))
    ]
    if existing:
        return existing
    session = get_answer_session(conn, session_id)
    pool = final_requests(conn, session["experiment_id"], session["slot_ord"])
    if not pool:
        return []
    load = _load(conn, session["experiment_id"], session["slot_ord"])
    views: dict[str, dict[str, Any]] = {}
    rng = random.Random(int(checksum(f"answer:{session_id}")[:12], 16))
    by_method: dict[str, list[tuple[dict[str, Any], set[str]]]] = {}
    for r in sorted(pool, key=lambda x: x["id"]):
        if load.get(r["id"], 0) >= ANSWERS_PER_REQUEST:
            continue
        if "need_ids" in r:
            # 二群の参加者内比較：同じ質問内容に結びついた質問を，別の方式から同じ人に割り付けない．
            by_method.setdefault(r["method"], []).append((r, set(r["need_ids"])))
            continue
        if r["session_id"] not in views:
            views[r["session_id"]] = trial.page(conn, trial.get_session(conn, r["session_id"]), r["phase"])
        by_method.setdefault(r["method"], []).append((r, _topic_keys(views[r["session_id"]], r["record"])))
    for group in by_method.values():
        rng.shuffle(group)
        group.sort(key=lambda pair: load.get(pair[0]["id"], 0))
    methods = sorted(by_method)
    rng.shuffle(methods)
    chosen: list[tuple[dict[str, Any], set[str]]] = []
    keys_of: dict[str, set[str]] = {m: set() for m in methods}
    while len(chosen) < limit:
        progressed = False
        for m in methods:
            if len(chosen) >= limit:
                break
            others = set().union(*(keys_of[o] for o in methods if o != m))
            group = by_method[m]
            pick = next((i for i, (_, keys) in enumerate(group) if not keys & others), None)
            if pick is None:
                group.clear()
                continue
            request, keys = group.pop(pick)
            chosen.append((request, keys))
            keys_of[m] |= keys
            progressed = True
        if not progressed:
            break
    with db.transaction(conn):
        for i, (request, keys) in enumerate(chosen):
            db.insert(
                conn,
                "answer_assignment",
                {
                    "session_id": session_id,
                    "ord": i,
                    "request_id": request["id"],
                    "topic_key": "|".join(sorted(keys)),
                    "created_at": db.now(),
                },
            )
    if chosen:
        _log(conn, session_id, "assigned", {"requests": [r["id"] for r, _ in chosen]})
    return [r["id"] for r, _ in chosen]


def queue(conn: sqlite3.Connection, session_id: str, *, limit: int = ANSWER_MAX) -> list[dict[str, Any]]:
    """この使用経験者がこれから答える依頼．割り付けた順から，回答済みを除く."""
    session = get_answer_session(conn, session_id)
    order = assign(conn, session_id, limit=limit)
    done = _answered(conn, session_id)
    by_id = {r["id"]: r for r in final_requests(conn, session["experiment_id"], session["slot_ord"])}
    return [by_id[i] for i in order if i not in done and i in by_id]


def answer_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_answer_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not session["conditions"] and asks_conditions(conn, session):
        return "conditions"
    return "task" if queue(conn, session_id) else "finish"


def _pieces(text: str, targets: list[tuple[int, int]], contexts: list[tuple[int, int]]) -> list[dict[str, str]]:
    labels = ["plain"] * len(text)
    for start, end in contexts:
        for i in range(start, end):
            labels[i] = "context"
    for start, end in targets:
        for i in range(start, end):
            labels[i] = "target"
    pieces = []
    start = 0
    for i in range(1, len(text) + 1):
        if i == len(text) or labels[i] != labels[start]:
            pieces.append({"text": text[start:i], "kind": labels[start]})
            start = i
    return pieces


def request_view(conn: sqlite3.Connection, request: dict[str, Any], session: sqlite3.Row) -> dict[str, Any]:
    """依頼を示す画面の内容．方式は示さない."""
    trial_session = trial.get_session(conn, request["session_id"])
    view = trial.page(conn, trial_session, request["phase"])
    record = request["record"]
    review = None
    pieces: list[dict[str, str]] = []
    if record.get("mention_id"):
        m = view["mentions"][record["mention_id"]]
        review = next(r for r in view["reviews"] if r["id"] == m["document_id"])
        pieces = _pieces(review["text"], [(r["start"], r["end"]) for r in m["targets"]], [(r["start"], r["end"]) for r in m["contexts"]])
    elif record.get("span_id"):
        for r in view["reviews"]:
            for s in r["sentences"]:
                if s["id"] == record["span_id"]:
                    review = r
                    start = r["text"].find(s["text"])
                    pieces = _pieces(r["text"], [(start, start + len(s["text"]))] if start >= 0 else [], [])
    return {
        "request": request,
        "text": request["text"],
        "options": request["options"],
        "pieces": pieces,
        "rating": review["rating"] if review else None,
        "product": view["material"]["name"],
    }


def mark_shown(conn: sqlite3.Connection, session_id: str, request_id: str) -> None:
    seen = conn.execute(
        "SELECT 1 FROM answer_event WHERE session_id = ? AND name = 'request_shown' AND payload = ?",
        (session_id, db.jdump({"request_id": request_id})),
    ).fetchone()
    if not seen:
        _log(conn, session_id, "request_shown", {"request_id": request_id})


def save_answer(
    conn: sqlite3.Connection,
    session_id: str,
    request_id: str,
    *,
    gate: str,
    choice: str = "",
    number: str = "",
    text: str = "",
    conditions: dict[str, str] | None = None,
) -> None:
    session = get_answer_session(conn, session_id)
    if answer_step(conn, session_id) != "task":
        raise TrialError("いまはこの操作はできない")
    target = next((r for r in queue(conn, session_id) if r["id"] == request_id), None)
    if target is None:
        raise TrialError("答える依頼が見つからない")
    if gate not in GATES:
        raise TrialError("答えられるかを選んでください")
    choice, number, text = choice.strip(), number.strip(), text.strip()
    if len(text) > ANSWER_TEXT_MAX or len(number) > ANSWER_NUMBER_MAX:
        raise TrialError(f"記述は{ANSWER_TEXT_MAX}文字，数値は{ANSWER_NUMBER_MAX}文字までにする")
    if gate == "can":
        if choice and choice not in target["options"]:
            raise TrialError("選択肢から選んでください")
        if not (choice or number or text):
            raise TrialError("答えを選ぶか，書いてください")
    if conditions and any(conditions.values()):
        own = _check_conditions(_vocab(conn, session), conditions)
    else:
        own = db.jload(session["conditions"], {}) or {}
    with db.transaction(conn):
        db.insert(
            conn,
            "answer",
            {
                "id": random_id("ans"),
                "session_id": session_id,
                "request_id": request_id,
                "gate": gate,
                "choice": choice if gate == "can" else "",
                "number": number if gate == "can" else "",
                "text": text,
                "conditions": db.jdump(own),
                "created_at": db.now(),
            },
        )


def brief_done(conn: sqlite3.Connection, session_id: str) -> bool:
    """作業の前の指示を読み終えたか．指示を読む時間を回答の時間に混ぜないため，出来事で残す."""
    return conn.execute(
        "SELECT 1 FROM answer_event WHERE session_id = ? AND name = 'brief_done' LIMIT 1", (session_id,)
    ).fetchone() is not None


def mark_brief_shown(conn: sqlite3.Connection, session_id: str) -> None:
    if not conn.execute(
        "SELECT 1 FROM answer_event WHERE session_id = ? AND name = 'brief_shown' LIMIT 1", (session_id,)
    ).fetchone():
        _log(conn, session_id, "brief_shown")


def complete_brief(conn: sqlite3.Connection, session_id: str) -> None:
    if not brief_done(conn, session_id):
        _log(conn, session_id, "brief_done")


def finish(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute("UPDATE answer_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.now(), session_id))


# --- 書き出し --------------------------------------------------------------


def request_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """依頼1件ごとの行．採点（依頼が指定要求に一致するか）と，推定の環境の報告に使う."""
    out = []
    for slot_ord in (0, 1):
        for r in final_requests(conn, experiment_id, slot_ord):
            record = r["record"]
            detail = record.get("detail") or {}
            out.append(
                {
                    "request_id": r["id"],
                    "session_id": r["session_id"],
                    "method": r["method"],
                    "slot_ord": slot_ord,
                    "record_kind": record["kind"],
                    "reaction": record.get("reaction", ""),
                    "target": "mention" if record.get("mention_id") else ("sentence" if record.get("span_id") else "none"),
                    "lack_types": record.get("text", "") if record["kind"] == "buyer" else "",
                    "cases": " ".join(f"{k}={v}" for k, v in (detail.get("cases") or {}).items()),
                    "forms": " ".join(detail.get("forms") or []),
                    "origin": r["origin"],
                    "inference": r["inference"],
                    "candidates": len(r["candidates"]),
                    "chosen": r["chosen"],
                    "text": r["text"],
                    "options": " / ".join(r["options"]),
                }
            )
    return out


def answer_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答1件ごとの行．採点（回答が指定要求を満たすか）と，答えやすさの集計に使う."""
    requests = {r["request_id"]: r for r in request_rows(conn, experiment_id)}
    out = []
    for s in conn.execute("SELECT * FROM answer_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)):
        shown = {}
        for e in conn.execute(
            "SELECT payload, created_at FROM answer_event WHERE session_id = ? AND name = 'request_shown' ORDER BY rowid",
            (s["id"],),
        ):
            shown.setdefault(db.jload(e["payload"], {}).get("request_id"), e["created_at"])
        for a in conn.execute("SELECT * FROM answer WHERE session_id = ? ORDER BY rowid", (s["id"],)):
            req = requests.get(a["request_id"], {})
            own = db.jload(a["conditions"], {})
            out.append(
                {
                    "answer_id": a["id"],
                    "answer_session_id": s["id"],
                    "request_id": a["request_id"],
                    "method": req.get("method", ""),
                    "request_text": req.get("text", ""),
                    "asked_cases": req.get("cases", ""),
                    "gate": a["gate"],
                    "choice": a["choice"],
                    "number": a["number"],
                    "text": a["text"],
                    "owner_conditions": " ".join(f"{k}={v}" for k, v in own.items()),
                    "seconds": trial._seconds(shown.get(a["request_id"]), a["created_at"]),
                }
            )
    return out
