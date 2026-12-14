"""common のコマンド処理．"""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from review_study.core import db
from review_study.core.config import Settings
from review_study.llm import endpoint as endpoint_mod
from review_study.llm.adapters.offline import HashEmbed, PlaceholderChat
from review_study.llm.client import StructuredCaller
from review_study.llm.factory import build_chat, build_embed


def _out(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


_connection_stack: ContextVar[ExitStack | None] = ContextVar(
    "cli_connections", default=None
)


@contextmanager
def connection_scope():
    """コマンドが開いた接続を，成功時も失敗時も閉じる．"""
    with ExitStack() as stack:
        token = _connection_stack.set(stack)
        try:
            yield
        finally:
            _connection_stack.reset(token)


def _conn(settings: Settings) -> sqlite3.Connection:
    connection = db.open_db(settings.db_path)
    stack = _connection_stack.get()
    if stack is not None:
        stack.callback(connection.close)
    return connection


def _caller(
    conn: sqlite3.Connection, settings: Settings, *, offline: bool
) -> StructuredCaller:
    """生成の接続．許可していない接続先なら，組み立てる前に理由を示して止める（endpoint.py）."""
    if not offline:
        endpoint_mod.require(settings.base_url, settings.llm_allowed, what="生成")
    chat = PlaceholderChat() if offline else build_chat(settings)
    return StructuredCaller(conn, settings, chat)


def _embed(settings: Settings, *, offline: bool):
    if not offline and settings.embed_provider != "hash":
        endpoint_mod.require(
            settings.embed_base_url, settings.llm_allowed, what="埋め込み"
        )
    return HashEmbed() if offline else build_embed(settings)


def _write_csv(path: str, columns: list[str], rows: list[dict[str, Any]]) -> None:
    import csv

    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(k) is None else row.get(k) for k in columns])


def _read_rows(path: str) -> list[dict[str, Any]]:
    import csv

    if path.endswith(".json"):
        return list(_read_json(path))
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _read_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))
