"""質問項目の公開状態．素材の準備と，以前の自動生成の両方で使う．"""

import sqlite3

from review_study.core import db
from review_study.core.ids import content_id


def publish(
    conn: sqlite3.Connection,
    item_ids: list[str],
    *,
    actor: str = "researcher",
    note: str = "",
) -> int:
    return _set_published(conn, item_ids, True, actor, note)


def unpublish(
    conn: sqlite3.Connection,
    item_ids: list[str],
    *,
    actor: str = "researcher",
    note: str = "",
) -> int:
    return _set_published(conn, item_ids, False, actor, note)


def _set_published(
    conn: sqlite3.Connection,
    item_ids: list[str],
    published: bool,
    actor: str,
    note: str,
) -> int:
    if not item_ids:
        return 0
    created = db.now()
    with db.transaction(conn):
        db.insert_many(
            conn,
            "item_publication",
            [
                {
                    "id": content_id("pub", item_id, created, int(published)),
                    "item_id": item_id,
                    "published": int(published),
                    "actor": actor,
                    "note": note,
                    "created_at": created,
                }
                for item_id in item_ids
            ],
        )
    return len(item_ids)
