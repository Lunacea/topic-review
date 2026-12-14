"""参加者の操作.

購入検討者の要求，立場ごとの反応，使用経験者の投稿，操作の記録を扱う．

要求の状態は行の追加で表す．自動判定が「回答できる」に変わっても，
本人が解決したと答えるまで要求は残す．システムの判定で要求を消すと，
不足が減ったように見えるだけになる．

投稿は保存を先に確定させる．判定のやり直しは別の操作として行う．モデル
サーバが止まっていても投稿を受け取れるようにするためである．
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from review_study.core import db
from review_study.core.ids import random_id
from review_study.materials.ingest import (
    add_document,
    bump_corpus,
    ensure_corpus,
    session_corpus,
)

BUYER_REACTIONS = {
    "helpful": "判断材料になった",
    "want_detail": "もっと具体的に知りたい",
    "lacks_basis": "使用条件や根拠が足りない",
}
OWNER_REACTIONS = {
    "matches": "自分の使用経験と一致する",
    "depends": "使用条件によって異なる",
    "differs": "自分の使用経験とは異なる",
}
COMMON_REACTIONS = {
    "helpful": "役に立った",
    "want_detail": "もっと詳しく知りたい",
}
CLEAR_REACTION = "clear"
"""反応の取り消し．記録は消さず，取り消したことを追記する.

同じ対象への最後の行が現在の状態になる．押し間違いを直せないと，操作の
回数と最終的な意思表示が区別できなくなる．
"""
DEMAND_STATES = ("pending", "resolved", "withdrawn")

ASK_PEOPLE = ("partial", "not_found")
"""使用経験者に依頼する状態．追加の報告で埋まるもの."""

NEEDS_RECHECK = ("undetermined",)
"""人ではなく，処理のやり直しか研究者の確認に回す状態.

「判定できない」には，処理が最後まで終わらなかった場合と，資料が食い違って
いる場合がある。前者は再処理，後者は条件の確認であり，どちらも追加の報告で
埋まるものではない。使用経験者には依頼しない。
"""

SKIP_REASONS = {
    "not_used": "その使い方をしていない",
    "different_condition": "自分の使用条件とは違う",
    "forgot": "覚えていない・記録がない",
    "skip": "今回は答えない",
}
"""答えない理由．押すことは求めない.

書かれなかった理由が分からないと，依頼の提示が効かなかったのか，そもそも
答えられる人がいなかったのかを区別できない．「覚えていない」を正直に選べる
ようにしておくことで，思い出せない数値を推測で書かせない．
"""


class ParticipantError(ValueError):
    pass


@dataclass
class SessionContext:
    session: sqlite3.Row
    condition: sqlite3.Row

    @property
    def role(self) -> str:
        return self.session["role"]

    @property
    def corpus_key(self) -> str:
        """投稿を書き込む対象集合.

        固定表示では参加者ごとに分ける．そうしないと，一人の投稿が他の
        参加者の画面を変えてしまい，条件が揃わなくなる．
        """
        if self.condition["display"] == "live":
            return f"condition:{self.condition['id']}"
        return session_corpus(self.session["id"])


def context(conn: sqlite3.Connection, session_id: str) -> SessionContext:
    session = conn.execute(
        "SELECT * FROM session WHERE id = ?", (session_id,)
    ).fetchone()
    if session is None:
        raise ParticipantError(f"セッションがない: {session_id}")
    condition = conn.execute(
        "SELECT * FROM condition WHERE id = ?", (session["condition_id"],)
    ).fetchone()
    return SessionContext(session=session, condition=condition)


def current_stage(conn: sqlite3.Connection, session_id: str) -> int:
    """いまの段階．1＝表明のみ，2＝根拠を見たあと.

    記録には段階を必ず書き込む。根拠を見たあとの変更を，表明そのものの
    測定に混ぜないためである。第二段階での変更を禁じるのではなく，
    分けて分析できるようにする。
    """
    row = conn.execute(
        "SELECT 1 FROM event WHERE session_id = ? AND name = 'stage_advanced' LIMIT 1",
        (session_id,),
    ).fetchone()
    return 2 if row else 1


def log_event(
    conn: sqlite3.Connection,
    session_id: str | None,
    name: str,
    *,
    target: str = "",
    payload: dict[str, Any] | None = None,
    client_ms: int | None = None,
) -> str:
    event_id = random_id("evt")
    with db.transaction(conn):
        db.insert(
            conn,
            "event",
            {
                "id": event_id,
                "session_id": session_id,
                "name": name,
                "target": target,
                "payload": db.jdump(payload or {}),
                "client_ms": client_ms,
                "created_at": db.now(),
            },
        )
    return event_id


def set_demand(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    item_id: str,
    state: str,
    source: str = "suggested",
    free_text: str = "",
) -> str:
    """知りたいことの表明・解決・取り下げを記録する.

    候補を見ただけでは呼ばない．確定の操作があったときだけ呼ぶ．
    """
    if state not in DEMAND_STATES:
        raise ParticipantError(f"状態が不正: {state}")
    if source not in ("suggested", "free_text"):
        raise ParticipantError(f"入力元が不正: {source}")
    event_id = random_id("dmd")
    stage = current_stage(conn, session_id)
    with db.transaction(conn):
        db.insert(
            conn,
            "demand_event",
            {
                "id": event_id,
                "session_id": session_id,
                "item_id": item_id,
                "state": state,
                "source": source,
                "free_text": free_text,
                "stage": stage,
                "created_at": db.now(),
            },
        )
    return event_id


def demand_counts(
    conn: sqlite3.Connection,
    *,
    condition_id: str | None = None,
    experiment_id: str | None = None,
) -> dict[str, int]:
    """質問項目ごとに，まだ知りたいとしている参加者の数を数える.

    同じ参加者が何度押しても1と数える．範囲を指定しないと，別の条件の
    参加者を混ぜてしまうため，条件または実験を必ず指定する．
    """
    if not condition_id and not experiment_id:
        raise ParticipantError("集計する範囲を指定する")
    where = "s.condition_id = ?" if condition_id else "s.experiment_id = ?"
    key = condition_id or experiment_id
    rows = conn.execute(
        "SELECT d.item_id AS item_id, COUNT(DISTINCT d.session_id) AS n "
        "FROM demand_current d JOIN session s ON s.id = d.session_id "
        f"WHERE d.state = 'pending' AND {where} GROUP BY d.item_id",
        (key,),
    )
    return {r["item_id"]: int(r["n"]) for r in rows}


def add_reaction(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    role: str,
    kind: str,
    document_id: str | None = None,
    span_id: str | None = None,
    aspect_id: str | None = None,
    detail: str = "",
) -> str:
    allowed = BUYER_REACTIONS if role == "buyer" else OWNER_REACTIONS
    if kind != CLEAR_REACTION and kind not in allowed and kind not in COMMON_REACTIONS:
        raise ParticipantError(f"この立場では選べない反応: {kind}")
    event_id = random_id("rct")
    stage = current_stage(conn, session_id)
    with db.transaction(conn):
        db.insert(
            conn,
            "reaction_event",
            {
                "id": event_id,
                "session_id": session_id,
                "role": role,
                "document_id": document_id,
                "span_id": span_id,
                "aspect_id": aspect_id,
                "kind": kind,
                "detail": detail,
                "stage": stage,
                "created_at": db.now(),
            },
        )
    return event_id


def add_supplement(
    conn: sqlite3.Connection,
    ctx: SessionContext,
    *,
    item_id: str,
    body: str,
    conditions: str = "",
    max_span_chars: int = 120,
) -> tuple[str, str, int]:
    """使用経験者の投稿を保存する.

    本文の保存，原文としての登録，対象集合の版上げを一つの処理でまとめて
    行う．途中で失敗した場合は何も残さない．戻り値は（投稿の識別子，
    原文の識別子，新しい版）である．

    判定のやり直しはここでは行わない．モデルが止まっていても投稿できる
    ようにするためで，やり直しは `reassess_after_supplement` で行う．
    """
    if not body.strip():
        raise ParticipantError("投稿の本文が空である")
    material_id = ctx.condition["material_id"]
    corpus_key = ctx.corpus_key
    scope = "" if corpus_key.startswith("base:") else corpus_key
    text = body.strip()
    if conditions.strip():
        text = f"{text}\n使用条件: {conditions.strip()}"

    supplement_id = random_id("sup")
    with db.transaction(conn):
        ensure_corpus(conn, corpus_key, material_id)
        doc_id, _ = add_document(
            conn,
            material_id=material_id,
            kind="supplement",
            text=text,
            external_id=supplement_id,
            source=f"session:{ctx.session['id']}",
            author_kind="owner",
            scope=scope,
            ord_=0,
            max_span_chars=max_span_chars,
        )
        # 版を先に上げてから投稿を保存する。投稿の行は書き換えられないため，
        # 「どの版から現れる投稿か」を最初から入れておく必要がある。
        revision = bump_corpus(conn, corpus_key)
        db.insert(
            conn,
            "supplement",
            {
                "id": supplement_id,
                "session_id": ctx.session["id"],
                "item_id": item_id,
                "document_id": doc_id,
                "body": body.strip(),
                "conditions": conditions.strip(),
                "corpus_key": corpus_key,
                "corpus_revision": revision,
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "event",
            {
                "id": random_id("evt"),
                "session_id": ctx.session["id"],
                "name": "supplement_posted",
                "target": item_id,
                "payload": db.jdump({"corpus_key": corpus_key, "revision": revision}),
                "client_ms": None,
                "created_at": db.now(),
            },
        )
    return supplement_id, doc_id, revision


def pending_reassessments(conn: sqlite3.Connection, corpus_key: str) -> list[str]:
    """その対象集合で，最新の版に対する判定がまだない質問項目を返す."""
    row = conn.execute(
        "SELECT revision, material_id FROM corpus WHERE key = ?", (corpus_key,)
    ).fetchone()
    if row is None:
        return []
    return [
        r["id"]
        for r in conn.execute(
            "SELECT i.id AS id FROM item_current i "
            "JOIN item_set s ON s.id = i.item_set_id "
            "WHERE s.material_id = ? AND i.published = 1 AND NOT EXISTS ("
            "  SELECT 1 FROM assessment a WHERE a.item_id = i.id AND a.corpus_key = ? "
            "  AND a.corpus_revision = ?) ORDER BY i.ord",
            (row["material_id"], corpus_key, row["revision"]),
        )
    ]


def own_demands(conn: sqlite3.Connection, session_id: str) -> dict[str, sqlite3.Row]:
    return {
        r["item_id"]: r
        for r in conn.execute(
            "SELECT * FROM demand_current WHERE session_id = ?", (session_id,)
        )
    }


def records_at_stage(
    conn: sqlite3.Connection, session_id: str, stage: int = 1
) -> dict[str, Any]:
    """その段階を終えた時点の記録を取り出す.

    第二段階での変更は禁じていない。禁じると，一連の利用体験を観察できなく
    なるためである。代わりに，すべての記録に段階を書き込み，ここで段階ごとに
    取り出せるようにしている。第一段階だけを分析するときはこれを使う。
    """
    view = "demand_at_stage1" if stage == 1 else "demand_current"
    demands = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM {view} WHERE session_id = ?", (session_id,)
        )
    ]
    reactions: dict[str, str] = {}
    for row in conn.execute(
        "SELECT span_id, kind FROM reaction_event WHERE session_id = ? AND stage <= ? "
        "AND span_id IS NOT NULL ORDER BY rowid",
        (session_id, stage),
    ):
        if row["kind"] == CLEAR_REACTION:
            reactions.pop(row["span_id"], None)
        else:
            reactions[row["span_id"]] = row["kind"]
    withdrawn = {
        db.jload(r["payload"], {}).get("event_id")
        for r in conn.execute(
            "SELECT payload FROM event WHERE session_id = ? AND name = 'free_text_withdrawn'",
            (session_id,),
        )
    }
    free_texts = [
        db.jload(r["payload"], {}).get("text", "")
        for r in conn.execute(
            "SELECT id, payload FROM event WHERE session_id = ? AND name = 'free_text_request' "
            "AND json_extract(payload, '$.stage') <= ? ORDER BY rowid",
            (session_id, stage),
        )
        if r["id"] not in withdrawn
    ]
    advanced = conn.execute(
        "SELECT created_at FROM event WHERE session_id = ? AND name = 'stage_advanced' "
        "ORDER BY rowid LIMIT 1",
        (session_id,),
    ).fetchone()
    return {
        "session_id": session_id,
        "stage": stage,
        "pending_demands": [d["item_id"] for d in demands if d["state"] == "pending"],
        "demands": demands,
        "reactions": reactions,
        "free_texts": [t for t in free_texts if t],
        "advanced_at": advanced["created_at"] if advanced else None,
    }
