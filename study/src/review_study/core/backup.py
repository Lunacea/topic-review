"""稼働中のデータベースの整合したコピーと，その検証.

公開用のサーバでは，SQLite のファイルを1つのボリュームに置く．ボリュームは複製されないため，
別の場所へコピーを取り，そのコピーから戻せることを確かめておく．コピーは sqlite3 の
backup() で作る．書き込みの途中でも，ある時点の整合した内容になる（ファイルを直接写すと，
WAL に残った書き込みが欠けることがある）．
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from review_study.core import db


def make_backup(conn: sqlite3.Connection, dest: Path) -> dict[str, Any]:
    """conn の内容を dest に写し，写したものを検証する．dest が既にあれば上書きしない."""
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(f"{dest} は既にある．別の名前を指定する")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    target = sqlite3.connect(part)
    try:
        conn.backup(target)
    finally:
        target.close()
    part.rename(dest)
    return {"path": str(dest), **check_copy(dest)}


def check_copy(path: Path) -> dict[str, Any]:
    """コピーを開いて，壊れていないか，版，表ごとの行数，書き換えを禁じる仕組みを確かめる.

    元のファイルは読むだけにする．書き換えの禁止は，メモリ上に写したものに対して試す．
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} がない")
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    memory = sqlite3.connect(":memory:")
    try:
        source.backup(memory)
    finally:
        source.close()
    try:
        return _inspect(memory)
    finally:
        memory.close()


def _inspect(conn: sqlite3.Connection) -> dict[str, Any]:
    problems: list[str] = []
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        problems.append(f"整合性の検査で問題がある：{integrity}")
    row = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
    version = row[0] if row else None
    if version != db.SCHEMA_VERSION:
        problems.append(f"版が {version} で，実装の版 {db.SCHEMA_VERSION} と違う")
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    counts = {
        t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables
    }
    triggers = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    missing = [
        t
        for t in db.FROZEN_TABLES
        if f"{t}_no_update" not in triggers or f"{t}_no_delete" not in triggers
    ]
    if missing:
        problems.append("書き換えを禁じる仕組みがない表がある：" + "，".join(missing))
    frozen_check = "行のある表がないため試していない"
    for table in db.FROZEN_TABLES:
        if counts.get(table):
            try:
                conn.execute(f'DELETE FROM "{table}"')
            except sqlite3.DatabaseError:
                frozen_check = f"{table} の削除が拒まれた"
            else:
                problems.append(f"{table} の行を削除できてしまう")
                frozen_check = f"{table} の削除が通った"
            break
    return {
        "ok": not problems,
        "problems": problems,
        "version": version,
        "integrity": integrity,
        "frozen_check": frozen_check,
        "rows": {t: n for t, n in counts.items() if n},
    }
