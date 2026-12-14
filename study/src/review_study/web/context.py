"""Webの接続，描画，研究者の認証．ルートはこの依存を受け取る．"""

from __future__ import annotations

import sqlite3
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from review_study.core import db
from review_study.core.config import Settings


@dataclass
class WebContext:
    settings: Settings
    templates: Jinja2Templates
    research_token: str
    _connections: ContextVar[list[sqlite3.Connection] | None] = field(
        default_factory=lambda: ContextVar("study_web_connections", default=None)
    )

    def connection(self) -> sqlite3.Connection:
        connections = self._connections.get()
        if connections is None:
            raise RuntimeError("DB接続はリクエストの処理中だけ作成できる")
        if not connections:
            connections.append(
                db.connect(self.settings.db_path, check_same_thread=False)
            )
        return connections[0]

    async def database_scope(self, request: Request, call_next):
        """リクエスト内の接続を共有し，例外の際も応答後に閉じる．"""
        connections: list[sqlite3.Connection] = []
        token = self._connections.set(connections)
        try:
            return await call_next(request)
        finally:
            for connection in connections:
                connection.close()
            self._connections.reset(token)

    def render(self, request: Request, name: str, ctx: dict[str, Any]) -> HTMLResponse:
        return self.templates.TemplateResponse(request, name, ctx)

    def guard(self, request: Request) -> None:
        """合言葉を確かめる．画面を開こうとしたときは合言葉の入力へ移し，保存の操作は拒む."""
        if not self.research_token:
            return
        if request.cookies.get("research") == self.research_token:
            return
        if request.query_params.get("token") == self.research_token:
            return
        if request.method == "GET":
            target = request.url.path + (
                f"?{request.url.query}" if request.url.query else ""
            )
            raise HTTPException(
                303,
                headers={"Location": "/research/login?" + urlencode({"next": target})},
            )
        raise HTTPException(403, "研究者用の合言葉が要る（/research/login で入力する）")

    def with_token_cookie(self, request: Request, response: Response) -> Response:
        if (
            self.research_token
            and request.query_params.get("token") == self.research_token
        ):
            response.set_cookie(
                "research", self.research_token, httponly=True, samesite="lax"
            )
        return response
