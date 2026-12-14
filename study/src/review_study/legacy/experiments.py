"""実験の準備.

表示条件，参加者が見る内容の固定，招待の発行，セッションの開始を扱う．

参加者が見た内容は snapshot に写し取って固定する．固定した内容は後から
書き換えない．どの参加者が何を見たのかを後から復元できなければ，画面の
比較実験の結果を解釈できない．

要求者数は実測値をそのまま出す場合と，実験のために決めた値を出す場合が
ある．参加者が数十名の実験では実測値が母集団の分布を表さないため，
提示する人数を統制値として与えられるようにしてある．どちらを使ったかは
snapshot に残す．
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from review_study.core import db
from review_study.core.db import EVIDENCE_ACCESS, REQUEST_INPUTS
from review_study.core.ids import checksum, content_id, invitation_code, random_id
from review_study.legacy.assessment import assessment_elements, latest_assessment
from review_study.materials.ingest import base_corpus, corpus_documents

ROLES = ("buyer", "owner")
ROLE_LABELS_JA = {"buyer": "購入検討者", "owner": "使用経験者"}


class ExperimentError(ValueError):
    pass


@dataclass
class ConditionSpec:
    name: str
    material_id: str
    item_set_id: str | None = None
    request_input: str = "items"
    request_view: str = "unanswered"
    show_missing: bool = True
    allow_free_text: bool = False
    evidence_access: str = "second_stage"
    reaction_set: str = "role"
    display: str = "frozen"
    resolve_ui: bool = True


def create_experiment(conn: sqlite3.Connection, name: str, note: str = "") -> str:
    experiment_id = content_id("exp", name)
    with db.transaction(conn):
        if conn.execute(
            "SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)
        ).fetchone():
            return experiment_id
        db.insert(
            conn,
            "experiment",
            {"id": experiment_id, "name": name, "note": note, "created_at": db.now()},
        )
    return experiment_id


def create_condition(
    conn: sqlite3.Connection, experiment_id: str, spec: ConditionSpec
) -> str:
    if spec.request_input not in REQUEST_INPUTS:
        raise ExperimentError(f"表明方法が不正: {spec.request_input}")
    if spec.evidence_access not in EVIDENCE_ACCESS:
        raise ExperimentError(f"根拠の案内の設定が不正: {spec.evidence_access}")
    if spec.request_input == "items" and not spec.item_set_id:
        raise ExperimentError("質問項目を提示する条件には item_set_id が要る")
    condition_id = content_id("cnd", experiment_id, spec.name)
    with db.transaction(conn):
        if conn.execute(
            "SELECT 1 FROM condition WHERE id = ?", (condition_id,)
        ).fetchone():
            return condition_id
        db.insert(
            conn,
            "condition",
            {
                "id": condition_id,
                "experiment_id": experiment_id,
                "name": spec.name,
                "material_id": spec.material_id,
                "item_set_id": spec.item_set_id,
                "request_input": spec.request_input,
                "request_view": spec.request_view,
                "show_missing": int(spec.show_missing),
                "allow_free_text": int(spec.allow_free_text),
                "evidence_access": spec.evidence_access,
                "reaction_set": spec.reaction_set,
                "display": spec.display,
                "resolve_ui": int(spec.resolve_ui),
                "snapshot_id": None,
                "enabled": 1,
                "created_at": db.now(),
            },
        )
    return condition_id


def build_snapshot(
    conn: sqlite3.Connection,
    *,
    experiment_id: str,
    condition_id: str,
    demand_counts: dict[str, int] | None = None,
    demand_counts_note: str = "",
    label: str = "",
) -> str:
    """参加者が見る内容を写し取って固定する."""
    condition = conn.execute(
        "SELECT * FROM condition WHERE id = ?", (condition_id,)
    ).fetchone()
    if condition is None:
        raise ExperimentError(f"条件がない: {condition_id}")
    material_id = condition["material_id"]
    item_set_id = condition["item_set_id"]
    corpus_key = base_corpus(material_id)

    material = conn.execute(
        "SELECT * FROM material WHERE id = ?", (material_id,)
    ).fetchone()
    documents = corpus_documents(conn, material_id, corpus_key)
    spans = list(
        conn.execute(
            "SELECT s.* FROM span s JOIN document d ON d.id = s.document_id "
            "WHERE d.material_id = ? AND d.scope = '' ORDER BY d.ord, s.ord",
            (material_id,),
        )
    )

    items: list[dict[str, Any]] = []
    aspects: list[dict[str, Any]] = []
    if item_set_id:
        aspects = [
            {
                "id": r["id"],
                "name": r["name"],
                "description": r["description"],
                "ord": r["ord"],
            }
            for r in conn.execute(
                "SELECT * FROM aspect WHERE item_set_id = ? ORDER BY ord",
                (item_set_id,),
            )
        ]
        rows = list(
            conn.execute(
                "SELECT * FROM item_current WHERE item_set_id = ? AND published = 1 ORDER BY ord",
                (item_set_id,),
            )
        )
        if not rows:
            raise ExperimentError("公開済みの質問項目がない")
        for row in rows:
            assessment = latest_assessment(conn, row["id"], corpus_key)
            if assessment is None:
                raise ExperimentError(
                    f"判定が終わっていない質問項目がある: {row['text']}"
                )
            items.append(
                {
                    "id": row["id"],
                    "aspect_id": row["aspect_id"],
                    "ord": row["ord"],
                    "text": row["text"],
                    "required_elements": db.jload(row["required_elements"], []),
                    "attribute_type": row["attribute_type"],
                    "status": assessment["status"],
                    "evidence": db.jload(assessment["evidence"], []),
                    "missing": db.jload(assessment["missing"], []),
                    "elements": [
                        {
                            "key": e["element_key"],
                            "text": e["element_text"],
                            "evidence_type": e["evidence_type"],
                            "state": e["state"],
                            "evidence": db.jload(e["evidence"], []),
                        }
                        for e in assessment_elements(conn, assessment["id"])
                    ],
                    "evidence_source": assessment["evidence_source"],
                    "assessment_id": assessment["id"],
                    "demand_count": int((demand_counts or {}).get(row["id"], 0)),
                }
            )

    payload = {
        "experiment_id": experiment_id,
        "condition_id": condition_id,
        "material": {
            "id": material["id"],
            "product_id": material["product_id"],
            "version": material["version"],
            "name": material["name"],
            "category": material["category"],
            "spec_text": material["spec_text"],
            "description": material["description"],
            "source": material["source"],
            "edited": bool(material["edited"]),
        },
        "documents": [
            {
                "id": d["id"],
                "kind": d["kind"],
                "external_id": d["external_id"],
                "rating": d["rating"],
                "posted_at": d["posted_at"],
                "text": d["text"],
                "ord": d["ord"],
            }
            for d in documents
        ],
        "spans": [
            {
                "id": s["id"],
                "document_id": s["document_id"],
                "ord": s["ord"],
                "start": s["start"],
                "end": s["end"],
            }
            for s in spans
        ],
        "aspects": aspects,
        "items": items,
        "demand_counts_source": demand_counts_note
        or ("実測値" if demand_counts else "なし"),
        "corpus_key": corpus_key,
        "generated_at": db.now(),
    }
    body = db.jdump(payload)
    snapshot_id = content_id("snp", condition_id, checksum(body))

    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM snapshot WHERE id = ?", (snapshot_id,)
        ).fetchone():
            db.insert(
                conn,
                "snapshot",
                {
                    "id": snapshot_id,
                    "experiment_id": experiment_id,
                    "material_id": material_id,
                    "label": label,
                    "payload": body,
                    "checksum": checksum(body),
                    "created_at": db.now(),
                },
            )
        conn.execute(
            "UPDATE condition SET snapshot_id = ? WHERE id = ?",
            (snapshot_id, condition_id),
        )
    return snapshot_id


def load_snapshot(conn: sqlite3.Connection, snapshot_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM snapshot WHERE id = ?", (snapshot_id,)).fetchone()
    if row is None:
        raise ExperimentError(f"snapshot がない: {snapshot_id}")
    if checksum(row["payload"]) != row["checksum"]:
        raise ExperimentError("snapshot の内容が保存時と一致しない")
    return db.jload(row["payload"], {})


def _code_hash(code: str) -> str:
    return checksum(f"invite:{code}")


def create_invite(
    conn: sqlite3.Connection,
    *,
    condition_id: str,
    role: str,
    label: str = "",
    code: str | None = None,
) -> tuple[str, str]:
    """招待を作る．戻り値は（識別子，招待コード）．コードそのものは保存しない.

    `code` を渡すと，その文字列を招待コードにする．画面をいつでも開けるように
    しておきたいデモ用の入口を作るときだけ使う．実験の参加者には，推測できない
    コードを使うため渡さない．
    """
    if role not in ROLES:
        raise ExperimentError(f"役割が不正: {role}")
    condition = conn.execute(
        "SELECT * FROM condition WHERE id = ?", (condition_id,)
    ).fetchone()
    if condition is None:
        raise ExperimentError(f"条件がない: {condition_id}")
    code = code or invitation_code(9)
    invite_id = random_id("inv")
    with db.transaction(conn):
        db.insert(
            conn,
            "invite",
            {
                "id": invite_id,
                "code_hash": _code_hash(code),
                "experiment_id": condition["experiment_id"],
                "condition_id": condition_id,
                "role": role,
                "label": label,
                "created_at": db.now(),
            },
        )
    return invite_id, code


def start_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """招待コードからセッションを始める．同じコードなら同じセッションに戻る."""
    invite = conn.execute(
        "SELECT * FROM invite WHERE code_hash = ?", (_code_hash(code),)
    ).fetchone()
    if invite is None:
        raise ExperimentError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None:
        return existing
    condition = conn.execute(
        "SELECT * FROM condition WHERE id = ?", (invite["condition_id"],)
    ).fetchone()
    session_id = random_id("ses")
    with db.transaction(conn):
        db.insert(
            conn,
            "session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "condition_id": invite["condition_id"],
                "role": invite["role"],
                # 開始時点の固定表示をここで確定する。以降はこれを読むので，
                # 実験中に条件側の snapshot を作り直しても，途中で画面が
                # 変わることはない。
                "snapshot_id": condition["snapshot_id"],
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()


def end_session(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute(
        "UPDATE session SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (db.now(), session_id),
    )
