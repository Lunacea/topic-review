"""FastAPIの起動，テンプレートの設定，領域別ルートの登録．

参加者の状態と分析の計算は各領域のサービスに置く．DB接続の寿命と認証はWebContextで管理する．
"""

from __future__ import annotations

import base64
import json
import math
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from review_study.core import db
from review_study.core.config import DEFAULT_RESEARCH_TOKEN, Settings, load_settings
from review_study.core.config import research_token as configured_token
from review_study.core.config import site_password as configured_site_password
from review_study.core.db import ATTRIBUTE_LABELS_JA
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial
from review_study.web import logic
from review_study.web.constants import HERE, STEP_LABELS_JA
from review_study.web.context import WebContext
from review_study.web.icons import icon
from review_study.web.research_support import progress_parts
from review_study.web.routes import (
    accuracy,
    answers,
    buyers,
    exports,
    feedback,
    legacy_judging,
    owners,
    participation,
    prestudy,
    research,
    research_owner,
)


def asset_url(name: str) -> str:
    """静的ファイルの URL．更新した時刻を付け，古い版がブラウザに残らないようにする."""
    try:
        version = int((HERE / "static" / name).stat().st_mtime)
    except OSError:
        version = 0
    return f"/static/{name}?v={version}"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    research_token = configured_token()
    site_password = configured_site_password()
    app = FastAPI(title="レビュー研究の実験システム")

    @app.get("/healthz")
    def healthz():
        """死活確認．サイトの合言葉なしで開ける（ホスティングの監視用）."""
        return {"ok": True}

    if site_password:

        @app.middleware("http")
        async def site_gate(request: Request, call_next):
            if request.url.path == "/healthz":
                return await call_next(request)
            given = ""
            header = request.headers.get("authorization", "")
            if header.startswith("Basic "):
                try:
                    given = (
                        base64.b64decode(header[6:]).decode("utf-8").partition(":")[2]
                    )
                except (ValueError, UnicodeDecodeError):
                    given = ""
            if not secrets.compare_digest(
                given.encode("utf-8"), site_password.encode("utf-8")
            ):
                return Response(
                    "このサイトは研究室の中だけで使う．合言葉を入力する（ユーザー名は空でよい）",
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Basic realm="topic-review", charset="UTF-8"'
                    },
                    media_type="text/plain; charset=utf-8",
                )
            return await call_next(request)

    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(
        icon=icon,
        method_label=lambda m: study2_design.METHOD_LABELS_JA.get(m, m),
        step_label=lambda s: STEP_LABELS_JA.get(s, s),
        attribute_label=lambda s: ATTRIBUTE_LABELS_JA.get(s, s),
        level_label=lambda s: study2_design.LEVEL_LABELS_JA.get(s, s),
        reaction_label=lambda s: study2_design.REACTIONS.get(s, s),
        buyer_label=trial.buyer_label,
        pct=lambda v: "—" if v is None else f"{v * 100:.1f}%",
        num=lambda v, d=1: "—" if v is None else f"{v:.{d}f}",
        asset=asset_url,
        token_state="open"
        if not research_token
        else ("default" if research_token == DEFAULT_RESEARCH_TOKEN else "set"),
        signed_pt=lambda v: (
            "—"
            if v is None
            else ("0pt" if round(v * 100) == 0 else f"{v * 100:+.0f}pt")
        ),
        times=lambda v: "—" if v is None else f"{math.exp(v):.2f}倍",
        when=lambda v: (v or "")[:16].replace("T", " "),
        need_kind=lambda k: study2_design.NEED_KIND_LABELS_JA.get(k, k),
        scenario_lines=study2_scenarios.scenario_lines,
    )
    templates.env.globals["progress_parts"] = progress_parts
    templates.env.globals["logic"] = logic
    templates.env.filters["fromjson"] = lambda raw: json.loads(raw) if raw else []
    templates.env.filters["quote"] = study2_design.quote
    templates.env.filters["condition_label"] = lambda c: (
        study2_design.CONDITION_LABELS_JA.get(c, c)
    )
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.exception_handler(scoring.MappingNotReady)
    def mapping_not_ready(
        request: Request, exc: scoring.MappingNotReady
    ) -> HTMLResponse:
        """質問の対応づけを終える前に使用経験者が質問への回答に進んだとき．参加者には研究の用語を出さない."""
        return templates.TemplateResponse(request, "a_wait.html", {}, status_code=503)

    ctx = WebContext(settings, templates, research_token)
    app.state.context = ctx
    # スキーマの確認と移行は起動時に一度行う．リクエストは接続だけを作る．
    initialized = db.open_db(settings.db_path)
    initialized.close()
    app.middleware("http")(ctx.database_scope)
    buyers.register(app, ctx)
    feedback.register(app, ctx)
    answers.register(app, ctx)
    exports.register(app, ctx)
    owners.register(app, ctx)
    participation.register(app, ctx)
    legacy_judging.register(app, ctx)
    research_owner.register(app, ctx)
    research.register(app, ctx)
    accuracy.register(app, ctx)
    prestudy.register(app, ctx)
    return app
