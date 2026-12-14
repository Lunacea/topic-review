"""研究2の第二段階：使用経験者が，購入検討者の記録から作った依頼に答える.

同じ商品の使用経験者が，三つの方式から作った依頼を，方式名と研究の仮説を知らせずに受け取る．
依頼の形から方式を推測できる可能性は残る．

割り付けは，使用経験者が最初に依頼を受け取る時点で一度だけ決め，以後は変えない（answer_assignment）．
回答済みの依頼を除いて，その順に示す．割り付けの規則は次のとおりである．

- 一つの依頼に答える人数をそろえる（ANSWERS_PER_REQUEST．原則一人）．割り付け済みで未回答の
  依頼と回答済みの依頼を数え，足りない依頼から割り付ける．終えたセッションの未回答の依頼は戻す
- 方式ごとに順に一件ずつ取り出して並べ，一人が答える依頼の数に上限を置く（計画の設定 answer_max．既定8）
- 同じトピックの依頼を，別の方式から同じ人に割り付けない．先に具体的な依頼を読むと，あとの
  曖昧な依頼の不足を補えてしまうためである．トピックは，言及のトピック，選んだトピック，文と重なる
  言及のトピックから求める．トピックを持たない依頼（商品への質問）は，この制約では防げないので，
  採点で指定要求との対応が分かったあとに，感度分析で確かめる

画面は二つの部分からなる．依頼の内容（質問の起点が記述箇所なら原文の中で強調し，商品属性なら
その名前を示し，知りたいことを文で示す）と，回答（依頼が選択式の答えを持てば選択，任意の数値と
短い記述）である．回答と別に「回答できない（経験していない・覚えていない）」と「回答しない」を
選べる．以前の画面は，回答の前に答えられるか（経験したので答えられる，自分の使い方は違う，
経験していない・分からない）を選んでもらい，使用条件を尋ねる計画では自分の使用条件の確認の欄を
出した．回答者の使用条件は，元のレビューの条件や，購入検討者が知りたい場合とは別の欄に持つ．

参加者内比較の計画（design = within）では，回答を求めるのは回答枠（answer_frame）に結びついた
質問だけである（scoring.linked_requests）．新しい計画では，筆者が商品属性で知りたい情報に対応づけた
質問のうち，知りたい情報ごとに最初に確定した質問を一つだけ回す（D84(4)，D92）．どれにも対応しない質問と，
同じ知りたい情報の2件目以降の質問は回さない．割り付けは，対応づけの2回の判定と食い違いの決め直しを
終えてから行う（scoring.require_mapping．終えていなければ割り付けずに止める）．以前の計画では，一致と
採点された最終質問を回す．前半・後半のどちらの質問も対象にし，方式（条件）ごとに順に一件ずつ取り出して
割り付ける．同じ知りたい情報に結びついた質問を，別の方式から同じ人に割り付けない．使用条件の入力は
求めない（D47．研究1の一致・不一致で回答者を選び分けない）．

研究1と研究2をまとめた1回の参加（participation.py）では，商品ごとの回答のセッションを同じ参加の
まとまりとして扱う．割り付けは両商品の質問を合わせて一度だけ行い，上限も両商品の合計に置く．質問は
まとまりの中で割り付けた順に示し，回答は質問の商品のセッションに記録する．

質問ごとの結果は，回答した（gate = can），回答できない（gate = unknown），回答しない（answer_decline）の
三つを区別する（D73）．回答時間は，どの結果も，質問を示した時刻から結果を保存した時刻までとする．

本実験では，知りたい人の数と，条件が一致した人への呼びかけを示さない．文面が定型の方式
ほど同じ文の依頼が増え，方式によって働きかけの強さが変わるためである．これらの効果は
研究3で確かめる．
"""

from __future__ import annotations

import random
import sqlite3
from typing import Any

from review_study.core import db
from review_study.core import recruitment as core_recruitment
from review_study.core import timing as core_timing
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, invitation_code, random_id
from review_study.materials.targets import CASE_FIELDS, OWNER_FIELDS
from review_study.privacy import presentation, withdrawal
from review_study.studies.study2 import allocation
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import tasks as trial

GATES = {
    "can": "経験したので答えられる",
    "differs": "自分の使い方は違う",
    "unknown": "経験していない・分からない",
}
"""答えられるかの確認の値．以前の画面は三つから選んでもらった．現在の画面は「答えて次へ」（can），
「回答できない」（unknown），「回答しない」（answer_decline）の三つの操作にし，differs は以前の記録にだけ残る."""
CANNOT_ANSWER_TEXT = "回答できない（経験していない・覚えていない）"
DECLINE_TEXT = "回答しない"
OUTCOMES = {
    "answered": "回答した",
    "cannot_answer": "回答できない",
    "declined": "回答しない",
}
"""質問ごとの結果．書き出しの outcome 列の値."""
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
    plan = study2_planning.plan(conn, experiment_id)
    if slot_ord not in {s["ord"] for s in plan["slots"]}:
        raise TrialError("商品の番号は 0 か 1")
    core_recruitment.require_open(conn, experiment_id, "answer")
    code = code or invitation_code(6)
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
        "SELECT * FROM answer_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    core_recruitment.require_open(conn, invite["experiment_id"], "answer")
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
    row = conn.execute(
        "SELECT * FROM answer_session WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def group(conn: sqlite3.Connection, session_id: str) -> list[sqlite3.Row]:
    """同じ参加のまとまりの回答のセッション（商品の順）．単独の招待のセッションは，そのセッションだけ."""
    session = get_answer_session(conn, session_id)
    if not session["participation_id"]:
        return [session]
    return list(
        conn.execute(
            "SELECT * FROM answer_session WHERE participation_id = ? ORDER BY slot_ord, rowid",
            (session["participation_id"],),
        )
    )


def answer_limit(conn: sqlite3.Connection, experiment_id: str) -> int:
    """一人に割り付ける質問の上限（計画の設定 answer_max．両商品の合計）."""
    return int(study2_planning.plan(conn, experiment_id)["ui"]["answer_max"])


def _log(
    conn: sqlite3.Connection,
    session_id: str,
    name: str,
    payload: dict[str, Any] | None = None,
) -> None:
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
    snap = conn.execute(
        "SELECT payload FROM snapshot WHERE id = ?",
        (_slot(conn, session)["snapshot_id"],),
    ).fetchone()
    vocab = db.jload(snap["payload"], {}).get("vocab") or {}
    if not all(vocab.get(f) for f in OWNER_FIELDS):
        raise TrialError(
            "この商品には使用条件の語彙がない（study vocab で取り込み，計画を作り直す）"
        )
    return vocab


def asks_conditions(conn: sqlite3.Connection, session: sqlite3.Row) -> bool:
    """最初に使用条件を尋ねるか．参加者内比較の計画では尋ねない."""
    return (
        study2_planning.plan(conn, session["experiment_id"])["ui"]["design"] != "within"
    )


def conditions_form(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    vocab = _vocab(conn, session)
    material = conn.execute(
        "SELECT name FROM material WHERE id = ?", (_slot(conn, session)["material_id"],)
    ).fetchone()
    return {
        "product": material["name"],
        "fields": {f: CASE_FIELDS[f] for f in OWNER_FIELDS},
        "options": {f: vocab[f] for f in OWNER_FIELDS},
        "current": db.jload(session["conditions"], {}) if session["conditions"] else {},
    }


def _check_conditions(
    vocab: dict[str, list[str]], values: dict[str, str]
) -> dict[str, str]:
    out = {}
    for field in OWNER_FIELDS:
        value = str(values.get(field, "")).strip()
        if value not in vocab[field]:
            raise TrialError(f"「{CASE_FIELDS[field]}」を選択肢から選んでください")
        out[field] = value
    return out


def save_conditions(
    conn: sqlite3.Connection, session_id: str, values: dict[str, str]
) -> None:
    session = get_answer_session(conn, session_id)
    if session["ended_at"]:
        raise TrialError("このセッションは終わっている")
    checked = _check_conditions(_vocab(conn, session), values)
    conn.execute(
        "UPDATE answer_session SET conditions = ? WHERE id = ?",
        (db.jdump(checked), session_id),
    )
    _log(conn, session_id, "conditions_saved", checked)


def _answered(conn: sqlite3.Connection, session_id: str) -> set[str]:
    """結果を保存した質問（回答した，回答できない，回答しない）."""
    return {
        r["request_id"]
        for r in conn.execute(
            "SELECT request_id FROM answer WHERE session_id = ? UNION SELECT request_id FROM answer_decline WHERE session_id = ?",
            (session_id, session_id),
        )
    }


def final_requests(
    conn: sqlite3.Connection, experiment_id: str, slot_ord: int
) -> list[dict[str, Any]]:
    """その商品を前半に見た購入検討者の，確定した記録の依頼（前半だけ）.

    参加者内比較の計画では，その商品の回答枠に結びついた依頼（前半・後半とも）である．
    """
    if study2_planning.plan(conn, experiment_id)["ui"]["design"] == "within":
        return _frame_requests(conn, experiment_id, slot_ord)
    out = []
    for s in conn.execute(
        f"SELECT * FROM trial_session s WHERE experiment_id = ? AND {withdrawal.buyer_clause('s.id')} ORDER BY started_at",
        (experiment_id,),
    ):
        if s["first_slot"] != slot_ord or not trial.confirmed_records(conn, s["id"], 1):
            continue
        records = {r["id"]: r for r in trial.confirmed_records(conn, s["id"], 1)}
        for record_id, request in trial.confirmed_requests(conn, s["id"], 1).items():
            if request["origin"] == "pending" or record_id not in records:
                continue
            out.append({**request, "method": s["method"], "record": records[record_id]})
    return out


def _frame_requests(
    conn: sqlite3.Connection, experiment_id: str, slot_ord: int
) -> list[dict[str, Any]]:
    from review_study.studies.study2.scoring import linked_requests

    out = []
    for link in linked_requests(conn, experiment_id).values():
        if link["slot_ord"] != slot_ord:
            continue
        row = conn.execute(
            "SELECT * FROM request WHERE id = ?", (link["request_id"],)
        ).fetchone()
        records = {
            r["id"]: r
            for r in trial.confirmed_records(conn, link["session_id"], link["phase"])
        }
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
    if topic and topic not in (
        study2_design.OTHER_TOPIC,
        study2_design.OTHER_TOPIC_LEGACY,
    ):
        keys.add(topic)
    if record.get("span_id") in view["sentence_offsets"]:
        doc, start, end = view["sentence_offsets"][record["span_id"]]
        for m in view["mentions"].values():
            if m["document_id"] == doc and any(
                r["start"] < end and start < r["end"] for r in m["targets"]
            ):
                keys.add(m["topic"])
    if record.get("item_id"):
        for topic_name, items in view["topic_items"].items():
            if any(i["id"] == record["item_id"] for i in items):
                keys.add(topic_name)
    return {k for k in keys if k}


def _load(
    conn: sqlite3.Connection, experiment_id: str, slot_ord: int
) -> dict[str, int]:
    """依頼ごとの，結果を保存した数（回答しないを含む）と，終えていないセッションで割り付け済みの未回答の数の合計.

    回答しないを選んだ質問は，ほかの人に割り付け直さない（一つの質問は一人に回し，辞退も結果として数える）．
    撤回した使用経験者の結果と割り付けは数えない（その質問は，ほかの人に割り付け直せる）．
    """
    live = withdrawal.answer_clause("s")
    load: dict[str, int] = {}
    for table in ("answer", "answer_decline"):
        for r in conn.execute(
            f"SELECT a.request_id FROM {table} a JOIN answer_session s ON s.id = a.session_id "
            f"WHERE s.experiment_id = ? AND s.slot_ord = ? AND {live}",
            (experiment_id, slot_ord),
        ):
            load[r["request_id"]] = load.get(r["request_id"], 0) + 1
    for r in conn.execute(
        "SELECT g.request_id FROM answer_assignment g JOIN answer_session s ON s.id = g.session_id "
        f"WHERE s.experiment_id = ? AND s.slot_ord = ? AND s.ended_at IS NULL AND {live} "
        "AND NOT EXISTS (SELECT 1 FROM answer a WHERE a.session_id = g.session_id AND a.request_id = g.request_id) "
        "AND NOT EXISTS (SELECT 1 FROM answer_decline d WHERE d.session_id = g.session_id AND d.request_id = g.request_id)",
        (experiment_id, slot_ord),
    ):
        load[r["request_id"]] = load.get(r["request_id"], 0) + 1
    return load


def _existing_assignment(
    conn: sqlite3.Connection, sessions: list[sqlite3.Row]
) -> list[str]:
    ids = [s["id"] for s in sessions]
    marks = ", ".join("?" for _ in ids)
    return [
        r["request_id"]
        for r in conn.execute(
            f"SELECT request_id FROM answer_assignment WHERE session_id IN ({marks}) ORDER BY ord, rowid",
            ids,
        )
    ]


def assign(
    conn: sqlite3.Connection, session_id: str, *, limit: int | None = None
) -> list[str]:
    """割り付けの確認から保存までを一つのトランザクションにし，同時の二重割り付けを防ぐ．"""
    with db.transaction(conn):
        return _assign_locked(conn, session_id, limit=limit)


def _assign_locked(
    conn: sqlite3.Connection, session_id: str, *, limit: int | None = None
) -> list[str]:
    """この使用経験者に依頼を割り付ける．すでに割り付けてあれば，それを返す（変えない）.

    同じ参加のまとまりでは，両商品の質問を合わせて割り付け，上限（limit．省くと計画の answer_max）も
    両商品の合計に置く．割り付けた質問は，その商品のセッションの行に，まとまりの中で通した順（ord）で残す．
    質問を商品属性で対応づける計画では，対応づけを終えるまで割り付けない（scoring.MappingNotReady）．
    """
    from review_study.studies.study2.scoring import require_mapping

    sessions = group(conn, session_id)
    if any(withdrawal.answer_session_withdrawn(conn, s["id"]) for s in sessions):
        return []  # 撤回した使用経験者には割り当てない（割り当て済みの質問も示さない）
    existing = _existing_assignment(conn, sessions)
    if existing:
        return existing
    experiment_id = sessions[0]["experiment_id"]
    if any(not s["ended_at"] for s in sessions):
        require_mapping(conn, experiment_id)
    limit = answer_limit(conn, experiment_id) if limit is None else limit
    pool: list[dict[str, Any]] = []
    load: dict[str, int] = {}
    for s in sessions:
        if s["ended_at"]:
            continue
        load |= _load(conn, experiment_id, s["slot_ord"])
        pool += [
            {**r, "answer_session_id": s["id"]}
            for r in final_requests(conn, experiment_id, s["slot_ord"])
        ]
    if not pool:
        return []
    views: dict[str, dict[str, Any]] = {}
    rng = random.Random(int(checksum(f"answer:{sessions[0]['id']}")[:12], 16))
    by_method: dict[str, list[tuple[dict[str, Any], set[str]]]] = {}
    for r in sorted(pool, key=lambda x: x["id"]):
        if load.get(r["id"], 0) >= ANSWERS_PER_REQUEST:
            continue
        if "need_ids" in r:
            # 参加者内比較：同じ知りたい情報に結びついた質問を，別の方式から同じ人に割り付けない．
            by_method.setdefault(r["method"], []).append((r, set(r["need_ids"])))
            continue
        if r["session_id"] not in views:
            views[r["session_id"]] = study2_pages.page(
                conn, study2_invitations.get_session(conn, r["session_id"]), r["phase"]
            )
        by_method.setdefault(r["method"], []).append(
            (r, _topic_keys(views[r["session_id"]], r["record"]))
        )
    chosen = allocation.select(by_method, load, limit, rng)
    for i, (request, keys) in enumerate(chosen):
        db.insert(
            conn,
            "answer_assignment",
            {
                "session_id": request["answer_session_id"],
                "ord": i,
                "request_id": request["id"],
                "topic_key": "|".join(sorted(keys)),
                "created_at": db.now(),
            },
        )
    for s in sessions:
        mine = [r["id"] for r, _ in chosen if r["answer_session_id"] == s["id"]]
        if mine:
            db.insert(
                conn,
                "answer_event",
                {
                    "id": random_id("aev"),
                    "session_id": s["id"],
                    "name": "assigned",
                    "payload": db.jdump({"requests": mine}),
                    "created_at": db.now(),
                },
            )
    return [r["id"] for r, _ in chosen]


def queue(
    conn: sqlite3.Connection, session_id: str, *, limit: int | None = None
) -> list[dict[str, Any]]:
    """この使用経験者がこれから答える依頼．割り付けた順から，結果を保存した依頼を除く.

    各依頼の answer_session_id は，その依頼の結果を記録するセッション（依頼の商品のセッション）である．
    """
    sessions = group(conn, session_id)
    order = assign(conn, session_id, limit=limit)
    done: set[str] = set()
    by_id: dict[str, dict[str, Any]] = {}
    for s in sessions:
        done |= _answered(conn, s["id"])
        for r in final_requests(conn, s["experiment_id"], s["slot_ord"]):
            by_id[r["id"]] = {**r, "answer_session_id": s["id"]}
    return [by_id[i] for i in order if i not in done and i in by_id]


def answer_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_answer_session(conn, session_id)
    if all(
        s["ended_at"] for s in group(conn, session_id)
    ) or withdrawal.answer_session_withdrawn(conn, session_id):
        return "done"
    if not session["conditions"] and asks_conditions(conn, session):
        return "conditions"
    return "task" if queue(conn, session_id) else "finish"


def _pieces(
    text: str, targets: list[tuple[int, int]], contexts: list[tuple[int, int]]
) -> list[dict[str, str]]:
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


def request_view(
    conn: sqlite3.Connection, request: dict[str, Any], session: sqlite3.Row
) -> dict[str, Any]:
    """依頼を示す画面の内容．方式は示さない.

    質問の起点（start）によって示すものを変える（D4，修士論文8.3.5）．記述箇所を起点にした質問（passage）は
    レビューを示して対象の記述を強調し，商品属性を起点にした質問（attribute）はその商品属性の名前を示す．
    起点のない質問（自由記述の方式の質問など．none）は質問だけを示す．
    """
    trial_session = study2_invitations.get_session(conn, request["session_id"])
    view = study2_pages.page(conn, trial_session, request["phase"])
    record = request["record"]
    review = None
    pieces: list[dict[str, str]] = []
    if record.get("mention_id"):
        m = view["mentions"][record["mention_id"]]
        review = next(r for r in view["reviews"] if r["id"] == m["document_id"])
        pieces = _pieces(
            review["text"],
            [(r["start"], r["end"]) for r in m["targets"]],
            [(r["start"], r["end"]) for r in m["contexts"]],
        )
    elif record.get("span_id"):
        for r in view["reviews"]:
            for s in r["sentences"]:
                if s["id"] == record["span_id"]:
                    review = r
                    start = r["text"].find(s["text"])
                    pieces = _pieces(
                        r["text"],
                        [(start, start + len(s["text"]))] if start >= 0 else [],
                        [],
                    )
    attribute = str((record.get("detail") or {}).get("topic") or "")
    if attribute in (study2_design.OTHER_TOPIC, study2_design.OTHER_TOPIC_LEGACY):
        attribute = ""
    start_kind = "passage" if pieces else ("attribute" if attribute else "none")
    # 使用経験者に示す前の個人の情報の確認で置き換えた質問は，置き換えた文を示す（元の文は記録に残す）．
    from review_study.studies.study2.scoring import question_id, uses_mapping

    text, shown_as = presentation.shown_text(
        conn,
        trial_session["experiment_id"],
        question_id(request["session_id"], request["phase"], request["text"] or ""),
        request["text"],
    )
    return {
        "request": request,
        "text": text,
        "presentation": shown_as,
        # 現在の実験は文章による回答（修士論文5.5）．モデルが付けた未確認の選択肢は示さない．
        "options": []
        if uses_mapping(conn, trial_session["experiment_id"])
        else request["options"],
        "pieces": pieces,
        "start": start_kind,
        "attribute": attribute if start_kind == "attribute" else "",
        "rating": review["rating"] if review else None,
        "product": view["material"]["name"],
    }


def _assigned_session(
    conn: sqlite3.Connection, session_id: str, request_id: str
) -> str:
    """まとまりの中で，その依頼を割り付けたセッション．見つからなければ渡されたセッション."""
    for s in group(conn, session_id):
        if conn.execute(
            "SELECT 1 FROM answer_assignment WHERE session_id = ? AND request_id = ?",
            (s["id"], request_id),
        ).fetchone():
            return s["id"]
    return session_id


def mark_shown(conn: sqlite3.Connection, session_id: str, request_id: str) -> None:
    """質問を初めて示した時刻を，その質問の商品のセッションに残す．回答時間の起点になる."""
    session_id = _assigned_session(conn, session_id, request_id)
    seen = conn.execute(
        "SELECT 1 FROM answer_event WHERE session_id = ? AND name = 'request_shown' AND payload = ?",
        (session_id, db.jdump({"request_id": request_id})),
    ).fetchone()
    if not seen:
        _log(conn, session_id, "request_shown", {"request_id": request_id})


def _target(
    conn: sqlite3.Connection, session_id: str, request_id: str
) -> dict[str, Any]:
    if answer_step(conn, session_id) != "task":
        raise TrialError("いまはこの操作はできない")
    target = next((r for r in queue(conn, session_id) if r["id"] == request_id), None)
    if target is None:
        raise TrialError("答える依頼が見つからない")
    return target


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
    """回答した（gate = can）か，回答できない（gate = unknown）を保存する．回答しないは decline で保存する."""
    target = _target(conn, session_id, request_id)
    session = get_answer_session(conn, target["answer_session_id"])
    if gate not in GATES:
        raise TrialError("答えられるかを選んでください")
    choice, number, text = choice.strip(), number.strip(), text.strip()
    if len(text) > ANSWER_TEXT_MAX or len(number) > ANSWER_NUMBER_MAX:
        raise TrialError(
            f"記述は{ANSWER_TEXT_MAX}文字，数値は{ANSWER_NUMBER_MAX}文字までにする"
        )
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
                "session_id": session["id"],
                "request_id": request_id,
                "gate": gate,
                "choice": choice if gate == "can" else "",
                "number": number if gate == "can" else "",
                "text": text,
                "conditions": db.jdump(own),
                "created_at": db.now(),
            },
        )


def decline(conn: sqlite3.Connection, session_id: str, request_id: str) -> None:
    """「回答しない」を保存する．回答できない（gate = unknown）とも，回収されなかったものとも区別する（D73）."""
    target = _target(conn, session_id, request_id)
    with db.transaction(conn):
        db.insert(
            conn,
            "answer_decline",
            {
                "id": random_id("adc"),
                "session_id": target["answer_session_id"],
                "request_id": request_id,
                "created_at": db.now(),
            },
        )


def brief_done(conn: sqlite3.Connection, session_id: str) -> bool:
    """作業の前の指示を読み終えたか．指示を読む時間を回答の時間に混ぜないため，出来事で残す.

    同じ参加のまとまりでは，どれかのセッションで読み終えていれば，読み終えたとする．
    """
    ids = [s["id"] for s in group(conn, session_id)]
    marks = ", ".join("?" for _ in ids)
    return (
        conn.execute(
            f"SELECT 1 FROM answer_event WHERE session_id IN ({marks}) AND name = 'brief_done' LIMIT 1",
            ids,
        ).fetchone()
        is not None
    )


def mark_brief_shown(conn: sqlite3.Connection, session_id: str) -> None:
    if not conn.execute(
        "SELECT 1 FROM answer_event WHERE session_id = ? AND name = 'brief_shown' LIMIT 1",
        (session_id,),
    ).fetchone():
        _log(conn, session_id, "brief_shown")


def complete_brief(conn: sqlite3.Connection, session_id: str) -> None:
    if not brief_done(conn, session_id):
        _log(conn, session_id, "brief_done")


def skip(conn: sqlite3.Connection, session_id: str, reason: str) -> None:
    """割り付けられる質問がないときに，回答の部分を飛ばして終える．理由を出来事で残す."""
    for s in group(conn, session_id):
        if not s["ended_at"]:
            _log(conn, s["id"], "skipped", {"reason": reason})
    finish(conn, session_id)


def finish(conn: sqlite3.Connection, session_id: str) -> None:
    """セッションを終える．同じ参加のまとまりは，まとめて終える."""
    for s in group(conn, session_id):
        conn.execute(
            "UPDATE answer_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
            (db.now(), s["id"]),
        )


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
                    "target": "mention"
                    if record.get("mention_id")
                    else ("sentence" if record.get("span_id") else "none"),
                    "lack_types": record.get("text", "")
                    if record["kind"] == "buyer"
                    else "",
                    "cases": " ".join(
                        f"{k}={v}" for k, v in (detail.get("cases") or {}).items()
                    ),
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


ANSWER_COLUMNS = [
    "answer_id",
    "answer_session_id",
    "participation_id",
    "study_order",
    "request_id",
    "method",
    "request_text",
    "asked_cases",
    "outcome",
    "gate",
    "choice",
    "number",
    "text",
    "owner_conditions",
    "seconds",
]
"""answer_rows の列．outcome は answered（回答した），cannot_answer（回答できない），declined（回答しない）."""


def outcome_of(gate: str) -> str:
    return "answered" if gate == "can" else "cannot_answer"


def answer_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """質問の結果1件ごとの行．採点（回答が指定要求を満たすか）と，答えやすさと回答時間の集計に使う.

    回答した，回答できない，回答しないを outcome で区別する．回答しないの行は answer_id を空にする（採点しない）．
    seconds は，どの結果も，質問を示した時刻から結果を保存した時刻まで．study_order は研究1と研究2の順
    （単独の招待では空）．
    """
    requests = {r["request_id"]: r for r in request_rows(conn, experiment_id)}
    # 撤回した購入検討者の質問への結果と，撤回した使用経験者の結果は含めない
    gone = {
        r[0]
        for r in conn.execute(
            "SELECT id FROM request WHERE session_id IN (SELECT subject_id FROM withdrawal WHERE kind = 'buyer')"
        )
    }
    out = []
    for s in conn.execute(
        "SELECT s.*, p.study_order FROM answer_session s LEFT JOIN participation p ON p.id = s.participation_id "
        f"WHERE s.experiment_id = ? AND {withdrawal.answer_clause('s')} ORDER BY s.started_at, s.slot_ord",
        (experiment_id,),
    ):
        shown = {}
        for e in conn.execute(
            "SELECT payload, created_at FROM answer_event WHERE session_id = ? AND name = 'request_shown' ORDER BY rowid",
            (s["id"],),
        ):
            shown.setdefault(
                db.jload(e["payload"], {}).get("request_id"), e["created_at"]
            )
        results = [
            dict(a)
            for a in conn.execute(
                "SELECT * FROM answer WHERE session_id = ? ORDER BY rowid", (s["id"],)
            )
        ]
        results += [
            {
                **dict(d),
                "id": "",
                "gate": "",
                "choice": "",
                "number": "",
                "text": "",
                "conditions": "{}",
                "declined": True,
            }
            for d in conn.execute(
                "SELECT * FROM answer_decline WHERE session_id = ? ORDER BY rowid",
                (s["id"],),
            )
        ]
        for a in sorted(results, key=lambda r: r["created_at"]):
            if a["request_id"] in gone:
                continue
            req = requests.get(a["request_id"], {})
            own = db.jload(a["conditions"], {})
            out.append(
                {
                    "answer_id": a["id"],
                    "answer_session_id": s["id"],
                    "participation_id": s["participation_id"],
                    "study_order": s["study_order"] or "",
                    "request_id": a["request_id"],
                    "method": req.get("method", ""),
                    "request_text": req.get("text", ""),
                    "asked_cases": req.get("cases", ""),
                    "outcome": "declined"
                    if a.get("declined")
                    else outcome_of(a["gate"]),
                    "gate": a["gate"],
                    "choice": a["choice"],
                    "number": a["number"],
                    "text": a["text"],
                    "owner_conditions": " ".join(f"{k}={v}" for k, v in own.items()),
                    "seconds": core_timing._seconds(
                        shown.get(a["request_id"]), a["created_at"]
                    ),
                }
            )
    return out
