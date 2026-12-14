"""モデルが提案したレビュー要素（記述箇所）を，取り込み用のJSONの下書きにする.

評価実験3・4の商品ページでは，LLMが提案した範囲と商品属性を筆者が確認・修正してから使う（修士論文7.3.2）．
`study accuracy prepare --kind mentions` の結果をこの下書きに書き出し，筆者が範囲・商品属性を直し，
要らない要素を消してから `study mentions` で取り込む．確認が要る点は各要素の `check` に書く
（`study mentions` は `check` を読まない．`note` は要素の注として残る）．
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from review_study.core.errors import TrialError

OTHER = "その他"


def mention_draft(conn: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    task = conn.execute(
        "SELECT * FROM accuracy_task WHERE id = ?", (task_id,)
    ).fetchone()
    if task is None:
        raise TrialError(f"課題 {task_id} がない")
    if task["kind"] != "mentions":
        raise TrialError("記述箇所の課題（--kind mentions）だけを下書きにできる")
    material = conn.execute(
        "SELECT id, product_id FROM material WHERE id = ?", (task["material_id"],)
    ).fetchone()
    mentions: list[dict[str, Any]] = []
    failed: list[str] = []
    for unit in conn.execute(
        "SELECT u.*, d.external_id, d.text FROM accuracy_unit u "
        "JOIN document d ON d.id = u.document_id WHERE u.task_id = ? ORDER BY u.ord",
        (task_id,),
    ):
        review = unit["external_id"] or unit["document_id"]
        if unit["status"] != "model":
            failed.append(review)
            continue
        items = conn.execute(
            "SELECT * FROM accuracy_item WHERE unit_id = ? ORDER BY ord", (unit["id"],)
        ).fetchall()
        for n, item in enumerate(items, start=1):
            text = unit["text"]
            quotes = [text[s:e] for s, e in json.loads(item["ranges"])]
            payload = json.loads(item["payload"] or "{}")
            check = []
            if item["attribute"] == OTHER or not payload.get("in_list", True):
                check.append("商品属性が一覧にない．一覧の名前に直すか，要素を消す")
            if any(text.count(q) > 1 for q in quotes):
                check.append("引用が本文に複数ある．一つに決まるよう長くする")
            if payload.get("missing_quotes"):
                check.append(
                    "本文に見つからなかった引用があった．範囲が足りているか確かめる"
                )
            mentions.append(
                {
                    "key": f"{review}-{n}",
                    "topic": item["attribute"],
                    "review": review,
                    "target": quotes,
                    "note": f"モデルの提案（{payload.get('focus', '')}）",
                    "check": check,
                }
            )
    return {
        "material_id": material["id"],
        "productId": material["product_id"],
        "source_task": task_id,
        "note": (
            "LLMが提案したレビュー要素の下書き．筆者が範囲と商品属性を確認・修正し，"
            "要らない要素を消してから study mentions で取り込む"
        ),
        "failed_reviews": failed,
        "mentions": mentions,
    }
