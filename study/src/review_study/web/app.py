"""画面.

参加者と，研究者・評価者の画面を分ける．

`/research` は研究者が使う．商品と質問項目の確認，模擬課題，実験2の計画
（比べる方式の切り替え，招待の発行），聞き取りのシート，集計，書き出し．

`/rate` は実験1の評価者が使う．どの作り方で出た質問項目かは伏せる．
評定に要る商品説明とレビューは見せる．

`/interpret` は実験2の受け手，`/code` は採点者が使う．受け手の解釈が，課題に含めた知りたいことに
当たるかを判断する．どの方式の記録かは伏せる．

`/p` は参加者が使う．説明，前半（模擬課題），負担の評価，後半（自分の
関心），事後の書き出し，振り返り，属性の順に進む．保存する操作は，いまの段階と方式に
合っているかをサーバ側で確かめる．

`/u` は使用経験者の1回の参加（研究1の記述への回答と研究2の質問への回答をまとめたもの）の入口である．
参加者の記録を一度だけ尋ね，研究1は `/o`，研究2は `/a` の画面を，商品ごとのセッションで続けて使う．
`/o` と `/a` は以前の単独の招待でも使う．`/j` は研究1の第二段階の購入検討者が使う．

研究者・評価者・採点者の区画は合言葉で閉じる．既定の合言葉（config.DEFAULT_RESEARCH_TOKEN）は
公開された文書に書かれているので，参加者と同じサーバで動かすなら `STUDY_RESEARCH_TOKEN` で変える．
空にすると誰でも開ける．
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import math
import random
import secrets
import sqlite3
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import (
    analysis,
    answer,
    db,
    digest,
    export,
    generate,
    owner,
    participation,
    reference,
    regeneration,
    requests,
    scoring,
    study1,
    study2,
    survey,
    targets,
    trial,
    withdrawal,
)
from ..adapters.offline import HashEmbed
from ..config import DEFAULT_RESEARCH_TOKEN, Settings, load_settings
from ..config import research_token as configured_token
from ..config import site_password as configured_site_password
from ..db import ATTRIBUTE_LABELS_JA
from ..ids import random_id
from ..ingest import base_corpus, product_info_text_from_row
from . import logic
from .icons import icon

HERE = Path(__file__).parent
FORM_ITEM_IDS = Form(default=[])
FORM_LACK_TYPES = Form(default=[])

STEP_URLS = {
    "intro": "/p/intro",
    "task1": "/p/task/1",
    "rating": "/p/rating",
    "task2": "/p/task/2",
    "rating2": "/p/rating/2",
    "recall": "/p/recall",
    "reflection": "/p/reflection",
    "profile": "/p/profile",
    "done": "/p/done",
}
STEP_LABELS_JA = {
    "intro": "説明",
    "task1": "前半",
    "rating": "前半のアンケート",
    "task2": "後半",
    "rating2": "後半のアンケート",
    "recall": "書き出し",
    "reflection": "振り返り",
    "profile": "あなたについて",
    "done": "終了",
}
INTERVIEW_QUESTIONS = (
    "書き出したことのうち，記録しなかったものはありますか．それはなぜですか．",
    "質問項目（または書き込み欄，反応）で迷ったことはありますか．",
    "候補やレビューを見て，初めて気になったことはありますか．",
)


def _seeded_order(items: list[Any], seed_text: str) -> list[Any]:
    """評価者ごとに決まった順に入れ替える．読み込み直しても変わらない."""
    seed = int(hashlib.blake2b(seed_text.encode("utf-8"), digest_size=8).hexdigest(), 16)
    shuffled = list(items)
    random.Random(seed).shuffle(shuffled)
    return shuffled


def _group_reactions(records: list[dict[str, Any]]) -> dict[str, set[str]]:
    """文ごとの汎用の反応（一つの文に複数付けられる）."""
    out: dict[str, set[str]] = {}
    for r in records:
        if r["kind"] == "reaction":
            out.setdefault(r["span_id"], set()).add(r["reaction"])
    return out


def _group_comments(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """文ごとのコメント（自由記述の方式）."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if r["kind"] == "comment":
            out.setdefault(r["span_id"], []).append(r)
    return out


def _count(raw: str, limit: int = 200) -> int:
    """画面で入力した数．整数でなければ止める."""
    try:
        n = int(str(raw).strip())
    except ValueError as exc:
        raise trial.TrialError("数は整数で入力してください") from exc
    if not 1 <= n <= limit:
        raise trial.TrialError(f"数は1から{limit}までにしてください")
    return n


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
                    given = base64.b64decode(header[6:]).decode("utf-8").partition(":")[2]
                except (ValueError, UnicodeDecodeError):
                    given = ""
            if not secrets.compare_digest(given.encode("utf-8"), site_password.encode("utf-8")):
                return Response(
                    "このサイトは研究室の中だけで使う．合言葉を入力する（ユーザー名は空でよい）",
                    status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="topic-review", charset="UTF-8"'},
                    media_type="text/plain; charset=utf-8",
                )
            return await call_next(request)
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(
        icon=icon,
        method_label=lambda m: trial.METHOD_LABELS_JA.get(m, m),
        step_label=lambda s: STEP_LABELS_JA.get(s, s),
        attribute_label=lambda s: ATTRIBUTE_LABELS_JA.get(s, s),
        level_label=lambda s: trial.LEVEL_LABELS_JA.get(s, s),
        reaction_label=lambda s: trial.REACTIONS.get(s, s),
        buyer_label=trial.buyer_label,
        pct=lambda v: "—" if v is None else f"{v * 100:.1f}%",
        num=lambda v, d=1: "—" if v is None else f"{v:.{d}f}",
        asset=asset_url,
        token_state="open" if not research_token else ("default" if research_token == DEFAULT_RESEARCH_TOKEN else "set"),
        signed_pt=lambda v: "—" if v is None else ("0pt" if round(v * 100) == 0 else f"{v * 100:+.0f}pt"),
        times=lambda v: "—" if v is None else f"{math.exp(v):.2f}倍",
        when=lambda v: (v or "")[:16].replace("T", " "),
        need_kind=lambda k: trial.NEED_KIND_LABELS_JA.get(k, k),
        scenario_lines=trial.scenario_lines,
    )
    templates.env.filters["fromjson"] = lambda raw: json.loads(raw) if raw else []
    templates.env.filters["quote"] = trial.quote
    templates.env.filters["condition_label"] = lambda c: trial.CONDITION_LABELS_JA.get(c, c)
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    def conn() -> sqlite3.Connection:
        return db.open_db(settings.db_path)

    def render(request: Request, name: str, ctx: dict[str, Any]) -> HTMLResponse:
        return templates.TemplateResponse(request, name, ctx)

    def redirect(url: str) -> RedirectResponse:
        return RedirectResponse(url, status_code=303)

    @app.exception_handler(scoring.MappingNotReady)
    def mapping_not_ready(request: Request, exc: scoring.MappingNotReady) -> HTMLResponse:
        """質問の対応づけを終える前に使用経験者が質問への回答に進んだとき．参加者には研究の用語を出さない."""
        return templates.TemplateResponse(request, "a_wait.html", {}, status_code=503)

    # --- 研究者・評価者・採点者 -----------------------------------------------

    def guard(request: Request) -> None:
        """合言葉を確かめる．画面を開こうとしたときは合言葉の入力へ移し，保存の操作は拒む."""
        if not research_token:
            return
        if request.cookies.get("research") == research_token:
            return
        if request.query_params.get("token") == research_token:
            return
        if request.method == "GET":
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            raise HTTPException(303, headers={"Location": "/research/login?" + urlencode({"next": target})})
        raise HTTPException(403, "研究者用の合言葉が要る（/research/login で入力する）")

    def with_token_cookie(request: Request, response: Response) -> Response:
        if research_token and request.query_params.get("token") == research_token:
            response.set_cookie("research", research_token, httponly=True, samesite="lax")
        return response

    def safe_next(target: str) -> str:
        return target if target.startswith("/") and not target.startswith("//") else "/research"

    @app.get("/")
    def home():
        return redirect("/research")

    @app.get("/research/login", response_class=HTMLResponse)
    def research_login(request: Request, next: str = "/research"):
        return render(request, "research_login.html", {"next": safe_next(next), "error": ""})

    @app.post("/research/login", response_class=HTMLResponse)
    def research_login_post(request: Request, token: str = Form(default=""), next: str = Form(default="/research")):
        target = safe_next(next)
        if research_token and token.strip() != research_token:
            return render(request, "research_login.html", {"next": target, "error": "合言葉が違います"})
        response = redirect(target)
        if research_token:
            response.set_cookie("research", research_token, httponly=True, samesite="lax")
        return response

    def back(url: str, *, error: str = "", done: str = "", anchor: str = "") -> RedirectResponse:
        query = urlencode({k: v for k, v in (("error", error), ("done", done)) if v})
        return redirect(url + (f"?{query}" if query else "") + (f"#{anchor}" if anchor else ""))

    def _invite_states(c: sqlite3.Connection, table: str, session_table: str, experiment_id: str) -> list[dict[str, Any]]:
        """招待ごとの使われ方．finished（終えたセッションがある），active（始めたが終えていない），unused."""
        rows = []
        for i in c.execute(
            f"SELECT i.*, (SELECT COUNT(*) FROM {session_table} s WHERE s.invite_id = i.id) AS used, "
            f"(SELECT COUNT(*) FROM {session_table} s WHERE s.invite_id = i.id AND s.ended_at IS NOT NULL) AS finished "
            f"FROM {table} i WHERE i.experiment_id = ? ORDER BY i.rowid",
            (experiment_id,),
        ):
            state = "finished" if i["finished"] else ("active" if i["used"] else "unused")
            rows.append({**dict(i), "state": state})
        return rows

    def _tally(rows: list[dict[str, Any]]) -> dict[str, int]:
        out = {"invites": len(rows), "finished": 0, "active": 0, "unused": 0}
        for r in rows:
            out[r["state"]] += 1
        return out

    def progress_parts(t: dict[str, int], unit: str = "人") -> list[dict[str, Any]]:
        return [
            {"label": "完了", "value": t["finished"], "tone": "s-done"},
            {"label": "実施中", "value": t["active"], "tone": "s-active"},
            {"label": "未使用の招待", "value": t["unused"], "tone": "s-empty"},
        ]

    templates.env.globals["progress_parts"] = progress_parts
    templates.env.globals["logic"] = logic

    @app.get("/research/design", response_class=HTMLResponse)
    def research_design(request: Request):
        guard(request)
        c = conn()
        experiments = {
            "study2": [{"name": e["name"], "url": f"/research/experiments/{e['id']}"} for e in trial.trial_experiments(c)],
            "study1": [{"name": e["name"], "url": f"/research/owner/{e['id']}"} for e in owner.owner_experiments(c)],
        }
        return render(request, "research_design.html", {
            "studies": [logic.STUDY2, logic.STUDY1], "columns": logic.COLUMNS, "experiments": experiments,
        })

    def study2_facts(c: sqlite3.Connection, ov: dict[str, Any], frames: list[dict[str, Any]] | None = None) -> dict[str, list[str]]:
        """研究の設計の各列に添える，この実験の値."""
        plan, closed, b = ov["plan"], ov["closed"], ov["buyers"]
        facts: dict[str, list[str]] = {"functions": [], "subjects": [], "dataset": [], "analysis": []}
        if ov["within"]:
            facts["functions"].append("条件：" + "，".join(trial.CONDITION_LABELS_JA[x] for x in trial.CONDITIONS))
        else:
            facts["functions"].append("方式：" + "，".join(trial.METHOD_LABELS_JA.get(a["method"], a["method"]) for a in plan["arms"] if a["enabled"]))
        facts["functions"].append(f"候補 {plan['ui'].get('candidates', '—')}件，生成の試行 {plan['ui'].get('attempts', '—')}回（未確定，Q07）")
        facts["subjects"].append(f"購入検討者：完了 {b['finished']}人，実施中 {b['active']}人")
        if ov["within"]:
            done = c.execute(
                "SELECT COUNT(*) AS n FROM answer_session WHERE experiment_id = ? AND ended_at IS NOT NULL", (plan["experiment"]["id"],)
            ).fetchone()["n"]
            facts["subjects"].append(f"使用経験者：完了 {done}人")
            coders = sorted({r["coder"] for r in c.execute(
                "SELECT DISTINCT coder FROM score WHERE experiment_id = ? AND coder != ?", (plan["experiment"]["id"], scoring.CONSENSUS))})
            facts["subjects"].append("採点者：" + ("，".join(coders) if coders else "取り込みなし"))
        for slot in plan["slots"]:
            reviews = c.execute(
                "SELECT COUNT(*) AS n FROM document WHERE material_id = ? AND kind = 'review' AND scope = ''", (slot["material_id"],)
            ).fetchone()["n"]
            kinds: dict[str, int] = {}
            for n in slot["scenario"]["needs"]:
                kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
            short = {"insufficient": "不足", "unwritten": "記述なし", "answered": "対照"}
            parts = "，".join(f"{short.get(k, k)} {kinds[k]}" for k in ("insufficient", "unwritten", "answered") if kinds.get(k))
            facts["dataset"].append(f"商品{slot['ord'] + 1}：レビュー {reviews}件，質問内容 {sum(kinds.values())}件（{parts}）")
        if frames is not None:
            facts["dataset"].append(f"回答枠：{sum(f['status'] not in ('not_started', 'incomplete') for f in frames)}件（H3の分母）")
        facts["analysis"].append("H4：" + ("表示中（購入検討者は締め切り済み）" if closed["buyer"] else "購入検討者を締め切ると表示する"))
        if ov["within"]:
            facts["analysis"].append("H3：" + ("表示中（使用経験者は締め切り済み）" if closed["answer"] else "使用経験者を締め切ると表示する"))
        return facts

    def study1_facts(c: sqlite3.Connection, plan: dict[str, Any], page: dict[str, Any], owners: dict[str, int], closed: str | None) -> dict[str, list[str]]:
        reviews = len(page["reviews"])
        coders = sorted({r["coder"] for r in c.execute(
            "SELECT DISTINCT coder FROM posted_judgment WHERE material_id = ? AND coder != ?", (plan["material_id"], owner.POSTED_CONSENSUS))})
        return {
            "functions": ["使用条件：" + ("質問する（旧案）" if plan["conditions"] else "質問しない")],
            "subjects": [f"使用経験者：完了 {owners['finished']}人，実施中 {owners['active']}人", "判定者：" + ("，".join(coders) if coders else "取り込みなし")],
            "dataset": [f"レビュー {reviews}件，対象の言及 {len(page['mentions'])}件"],
            "analysis": ["A1：" + ("表示中（締め切り済み）" if closed else "使用経験者を締め切ると表示する"),
                         "情報が得られたとする件数：回答，投稿済みのレビューとも1件以上（D85(2)）"],
        }


    def trial_overview(c: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
        """研究2の実験の受付の状態と，購入検討者の進み具合."""
        plan = trial.plan(c, experiment_id)
        within = plan["ui"]["design"] == "within"
        closed = {r: trial.closed_at(c, experiment_id, r) for r in ("buyer", "answer")}
        invites = _invite_states(c, "trial_invite", "trial_session", experiment_id)
        if within:
            status = "完了" if closed["buyer"] and closed["answer"] else ("購入検討者を締め切り済み" if closed["buyer"] else "受付中")
        else:
            status = "完了" if closed["buyer"] else "受付中"
        return {"plan": plan, "within": within, "closed": closed, "invites": invites,
                "buyers": _tally(invites), "status": status}

    @app.get("/research", response_class=HTMLResponse)
    def research_index(request: Request):
        guard(request)
        c = conn()
        materials = list(
            c.execute(
                "SELECT m.*, (SELECT COUNT(*) FROM document d WHERE d.material_id = m.id "
                "AND d.kind = 'review' AND d.scope = '') AS reviews FROM material m "
                "ORDER BY m.created_at"
            )
        )
        item_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items, "
                "(SELECT COUNT(*) FROM item_current i WHERE i.item_set_id = s.id "
                "AND i.published = 1) AS published "
                "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        scenarios = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM scenario_need n WHERE n.scenario_id = s.id) AS needs "
                "FROM scenario s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        experiments = []
        for e in trial.trial_experiments(c):
            experiments.append({**dict(e), **trial_overview(c, e["id"])})
        owners = []
        for e in owner.owner_experiments(c):
            states = _invite_states(c, "owner_invite", "owner_session", e["id"])
            closed = trial.closed_at(c, e["id"], "owner")
            owners.append({**dict(e), "owners": _tally(states), "closed": closed,
                           "status": "完了" if closed else "受付中",
                           "judges": [j for j in owner.judge_experiments(c) if j["owner_experiment_id"] == e["id"]]})
        response = render(
            request,
            "research_index.html",
            {
                "materials": materials,
                "item_sets": item_sets,
                "scenarios": scenarios,
                "experiments": experiments,
                "owner_experiments": owners,
            },
        )
        return with_token_cookie(request, response)

    @app.get("/research/items/{item_set_id}", response_class=HTMLResponse)
    def research_items(request: Request, item_set_id: str):
        guard(request)
        c = conn()
        item_set = c.execute(
            "SELECT s.*, m.name AS material_name FROM item_set s JOIN material m "
            "ON m.id = s.material_id WHERE s.id = ?",
            (item_set_id,),
        ).fetchone()
        if item_set is None:
            raise HTTPException(404, "質問項目の集合がない")
        topics: list[dict[str, Any]] = []
        for topic in c.execute(
            "SELECT * FROM aspect WHERE item_set_id = ? ORDER BY ord", (item_set_id,)
        ):
            items = [
                {**dict(i), "flags": db.jload(i["flags"], [])}
                for i in c.execute(
                    "SELECT * FROM item_current WHERE aspect_id = ? ORDER BY ord", (topic["id"],)
                )
            ]
            topics.append({"name": topic["name"], "items": items})
        return render(request, "research_items.html", {"item_set": item_set, "topics": topics})

    @app.post("/research/items/{item_set_id}/publish")
    def research_publish(
        request: Request, item_set_id: str, item_ids: list[str] = FORM_ITEM_IDS
    ):
        guard(request)
        c = conn()
        current = [
            r["id"]
            for r in c.execute(
                "SELECT id FROM item_current WHERE item_set_id = ? AND published = 1",
                (item_set_id,),
            )
        ]
        to_publish = [i for i in item_ids if i not in current]
        to_withdraw = [i for i in current if i not in item_ids]
        if to_publish:
            generate.publish(c, to_publish)
        if to_withdraw:
            generate.unpublish(c, to_withdraw)
        return redirect(f"/research/items/{item_set_id}")

    def _experiment_sessions(c: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
        out = []
        for s in c.execute(
            "SELECT s.*, i.label AS label, i.stratum AS stratum FROM trial_session s "
            "JOIN trial_invite i ON i.id = s.invite_id WHERE s.experiment_id = ? "
            "ORDER BY s.started_at DESC",
            (experiment_id,),
        ):
            out.append({**dict(s), "step": trial.current_step(c, s["id"])})
        return out

    FRAME_STATUS_JA = {
        "success": ("成功", "s-done"),
        "partial": ("情報の一部だけを含む回答", "s-part"),
        "answer_none": ("必要な情報を含まない回答", "s-fail"),
        "unable": ("回答不能", "s-fail"),
        "declined": ("回答の辞退", "s-fail"),
        "no_question": ("質問なし", "s-fail"),
        "answer_unscored": ("回答の採点待ち", "s-wait"),
        "question_unscored": ("質問の採点待ち", "s-wait"),
        "unmapped": ("対応づけ待ち", "s-wait"),
        "pending": ("回答待ち", "s-active"),
        "not_assigned": ("割り付け漏れ（欠測）", "s-missing"),
        "not_collected": ("回収漏れ（欠測）", "s-missing"),
        "withheld": ("個人の情報のため示さない（欠測）", "s-missing"),
        "linked": ("回答者の割り付け待ち", "s-active"),
    }
    """回答枠の状態．not_started（招待が未使用）と incomplete（相が未確定）は分母に入れないので別に数える."""

    def frame_parts(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for f in frames:
            counts[f["status"]] = counts.get(f["status"], 0) + 1
        return [{"label": label, "value": counts.get(k, 0), "tone": tone}
                for k, (label, tone) in FRAME_STATUS_JA.items() if counts.get(k)]

    def scoring_parts(pg: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"label": "確定", "value": pg["done"], "tone": "s-done"},
            {"label": "1名だけ採点", "value": pg["single"], "tone": "s-active"},
            {"label": "協議待ち", "value": pg["disagree"], "tone": "s-wait"},
            {"label": "未採点", "value": pg["unscored"], "tone": "s-empty"},
        ]

    def mapping_parts(m: dict[str, Any]) -> list[dict[str, Any]]:
        agreed = m["questions"] - m["disagree"] - m["pass1_missing"] - m["pass2_missing"]
        return [
            {"label": "確定（2回の判定が一致）", "value": agreed, "tone": "s-done"},
            {"label": "確定（決め直した）", "value": m["resolved"], "tone": "s-done"},
            {"label": "決め直し待ち", "value": m["unresolved"], "tone": "s-wait"},
            {"label": "2回目の判定待ち", "value": m["pass2_missing"], "tone": "s-active"},
            {"label": "1回目の判定待ち", "value": m["pass1_missing"], "tone": "s-empty"},
        ]

    def pass_parts(m: dict[str, Any]) -> list[dict[str, Any]]:
        """筆者1人の2回の判定（passes.agreement）の進み具合."""
        return [
            {"label": "確定（2回の判定が一致）", "value": m["agreed"], "tone": "s-done"},
            {"label": "確定（決め直した）", "value": m["resolved"], "tone": "s-done"},
            {"label": "決め直し待ち", "value": m["unresolved"], "tone": "s-wait"},
            {"label": "2回目の判定待ち", "value": m["pass2_missing"], "tone": "s-active"},
            {"label": "1回目の判定待ち", "value": m["pass1_missing"], "tone": "s-empty"},
        ]

    ORDER_LABELS = {0: "商品1が先", 1: "商品2が先"}

    def within_orders(invites: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """4通りの順（方式の順 × 商品の順）の招待数と完了数．釣り合いを確かめる.

        以前の第二の群（g2）の招待は数えない．
        """
        pair = trial.WITHIN_PAIR
        out: dict[tuple[str, int], dict[str, Any]] = {}
        for conds in (pair, pair[::-1]):
            for first in (0, 1):
                label = " → ".join(trial.CONDITION_LABELS_JA[x] for x in conds)
                out[("→".join(conds), first)] = {"conditions": label, "first": ORDER_LABELS[first],
                                                 "invites": 0, "finished": 0}
        for i in invites:
            key = ("→".join(json.loads(i["conditions"] or "[]")), i["first_slot"])
            if i["grp"] == trial.WITHIN_GROUP and key in out:
                out[key]["invites"] += 1
                out[key]["finished"] += i["state"] == "finished"
        return list(out.values())

    def _step(id_: str, title: str, does: str, state: str) -> dict[str, str]:
        return {"id": id_, "title": title, "does": does, "state": state}

    @app.get("/research/experiments/{experiment_id}", response_class=HTMLResponse)
    def research_experiment(request: Request, experiment_id: str, error: str = "", done: str = ""):
        guard(request)
        c = conn()
        try:
            ov = trial_overview(c, experiment_id)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        plan, closed, buyers = ov["plan"], ov["closed"], ov["buyers"]
        for slot in plan["slots"]:
            slot["digest"] = digest.load(c, slot["digest_id"]) if slot["digest_id"] else None
            slot["coverage"] = trial.candidate_coverage(slot["scenario"])
        sessions = _experiment_sessions(c, experiment_id)
        methods = {a["id"]: a["method"] for a in plan["arms"]}
        for i in ov["invites"]:
            i["method"] = methods.get(i["arm_id"], "")
        keys = [trial.WITHIN_GROUP] if ov["within"] else [a["method"] for a in plan["arms"]]
        by_group = {k: _tally([i for i in ov["invites"] if (i["grp"] if ov["within"] else i["method"]) == k]) for k in keys}
        ctx: dict[str, Any] = {
            **ov,
            "ui_labels": trial.UI_LABELS_JA,
            "ui_names": {
                "topic_layout": "質問項目のトピック",
                "show_digest": "お客様のご意見（要約とトピックのボタン）",
                "show_existing": "質問項目の下の既存の記述",
                "target_unit": "反応の対象",
                "detail_fields": "「もっと詳しく知りたい」に添えるもの",
                "confirm": "質問候補の確認",
                "inference": "質問候補の作り方",
                "design": "設計",
                "on_failure": "生成できなかったとき",
                "candidates": "候補の数",
                "attempts": "生成の試行回数",
                "answer_max": "使用経験者一人あたりの質問の上限",
                "frame_link": "質問と知りたい情報の結びつけ",
            },
            "undecided": {"candidates": "Q07", "attempts": "Q07"},
            "sentiment_labels": trial.SENTIMENT_LABELS_JA,
            "sessions": sessions,
            "by_group": by_group,
            "primary": trial.PRIMARY_CONTRAST,
            "error": error,
            "done": done,
            "active_buyers": buyers["active"],
        }
        if ov["within"]:
            answers = _invite_states(c, "answer_invite", "answer_session", experiment_id)
            by_slot = {s["ord"]: _tally([a for a in answers if a["slot_ord"] == s["ord"]]) for s in plan["slots"]}
            q = scoring.progress(c, experiment_id, "question")
            a = scoring.progress(c, experiment_id, "answer")
            frames = scoring.frame_rows(c, experiment_id)
            outside = sum(f["status"] in ("not_started", "incomplete") for f in frames)
            mapping = scoring.mapping_agreement(c, experiment_id) if scoring.uses_mapping(c, experiment_id) else None
            q_done = mapping["ready"] if mapping else bool(q["targets"]) and q["done"] == q["targets"]
            answer_scores = scoring.answer_agreement(c, experiment_id) if mapping else None
            if answer_scores:
                a_done = bool(answer_scores["units"]) and answer_scores["ready"]
            else:
                a_done = bool(a["targets"]) and a["done"] == a["targets"]
            survey_state = survey.survey_state(c, experiment_id)
            feedback = survey.feedback_summary(c, experiment_id) if mapping else None
            adequacy = scoring.adequacy_rows(c, experiment_id) if mapping else []
            adequacy_counts = {k: sum(r["adequacy_class"] == k for r in adequacy) for k in scoring.ADEQUACY_CLASS_JA}
            link_step = (
                _step("map", "質問を知りたい情報に対応づける",
                      "方式名と作成の履歴を伏せた判定表で，質問が尋ねている商品属性によって，その相の知りたい情報に対応づけます．"
                      "2週間以上あけて，1回目を伏せて順序を改めた2回目の判定表で判定し直し，食い違いを決め直します．",
                      "done" if closed["buyer"] and q_done and mapping["questions"] else ("now" if closed["buyer"] else "todo"))
                if mapping else
                _step("score-q", "質問を採点する", "方式を伏せた採点表に2名が記入し，取り込みます．判定が異なる行は協議して取り込みます．",
                      "done" if closed["buyer"] and q_done else ("now" if closed["buyer"] else "todo"))
            )
            steps = [
                _step("plan", "計画を確認する", "商品・課題文・質問内容と画面の設定を，招待の作成前に確認します．", "done"),
                _step("invite", "購入検討者を招待する", "方式の順2通り × 商品の順2通りの4件を1まとまりとして招待を作成し，同じ層では番号の小さい順に配布します．",
                      "done" if closed["buyer"] else ("now" if not buyers["invites"] else "done")),
                _step("run", "購入検討者の実施状況を確認する", "完了した人数と，4通りの順序の均衡を確認します．",
                      "done" if closed["buyer"] else ("now" if buyers["invites"] else "todo")),
                _step("close-buyer", "購入検討者の受付を締め切る", "予定の人数がそろったら締め切ります．採点の分母はここで確定します．",
                      "done" if closed["buyer"] else ("now" if buyers["finished"] else "todo")),
                link_step,
                _step("answer", "使用経験者に回答を求める", "回答枠に対応づけた質問に，商品ごとの使用経験者が回答します．",
                      "done" if closed["answer"] else ("now" if q_done or answers else "todo")),
                _step("close-answer", "使用経験者の受付を締め切る", "回答の収集を終了します．これで実験の実施は完了です．",
                      "done" if closed["answer"] else ("now" if by_slot and any(t["finished"] for t in by_slot.values()) else "todo")),
                _step("score-a", "回答を採点する",
                      "必須情報と採点の例を固定してから，方式名と履歴を伏せた採点表で回答を採点します．2週間以上あけて，"
                      "1回目を伏せて順序を改めた2回目の採点表で採点し直し，食い違いを決め直します．"
                      if mapping else "回答が必要な情報を含むかを2名が採点し，取り込みます．",
                      "done" if closed["answer"] and a_done else ("now" if closed["answer"] else "todo")),
                *([
                    _step("adequacy", "質問の適切さを判定する（補助指標）",
                          "対応づけとは別の判定表で，質問が必要な情報と条件を表しているかを判定します．",
                          "done" if adequacy_counts["pending"] == 0 and any(adequacy_counts.values())
                          else ("now" if q_done and mapping["questions"] else "todo")),
                    _step("feedback", "購入検討者に回答を示す",
                          "使用経験者の受付を締め切った後にアンケートを開き，購入検討者が自分の質問への回答を見て，"
                          "知りたいことが得られたかを選びます．",
                          "done" if survey_state["closed_at"] and not survey_state["open"]
                          else ("now" if closed["answer"] else "todo")),
                ] if mapping else []),
                _step("analyze", "分析する", "締め切った後に，H3・H4の結果と分析用の表を確認します．",
                      "now" if closed["buyer"] and closed["answer"] else "todo"),
            ]
            ctx |= {
                "facts": study2_facts(c, ov, frames),
                "steps": steps,
                "orders": within_orders(ov["invites"]),
                "answer_slots": by_slot,
                "answer_invites": answers,
                "q_progress": q,
                "a_progress": a,
                "q_parts": scoring_parts(q),
                "a_parts": scoring_parts(a),
                "frame_parts": frame_parts([f for f in frames if f["status"] not in ("not_started", "incomplete")]),
                "frames_outside": outside,
                "answer_active": sum(t["active"] for t in by_slot.values()),
                "agreement": {u: scoring.agreement(c, experiment_id, u) for u in scoring.UNITS},
                "mapping": mapping,
                "mapping_parts": mapping_parts(mapping) if mapping else [],
                "presentation_counts": scoring.presentation_counts(c, experiment_id) if mapping else {},
                "answer_scores": answer_scores,
                "answer_parts": pass_parts(answer_scores) if answer_scores else [],
                "rubric_rows": scoring.rubric_rows(c, experiment_id) if mapping else [],
                "rubric_frozen": scoring.rubric_frozen(c, experiment_id) if mapping else None,
                "adequacy_counts": adequacy_counts,
                "adequacy_labels": scoring.ADEQUACY_CLASS_JA,
                "survey_state": survey_state,
                "feedback": feedback,
            }
        else:
            steps = [
                _step("plan", "計画を確認する", "商品・購入検討者の状況説明・事前に設定した質問内容と画面の設定を確認します．", "done"),
                _step("arms", "比較する方式を選択する", "主比較の二つは外せません．追加の比較は招待の作成前に決定します．",
                      "done" if buyers["invites"] else "now"),
                _step("invite", "購入検討者を招待する", "1まとまりは「方式の数 × 商品の順2通り」件です．",
                      "done" if closed["buyer"] or buyers["invites"] else "todo"),
                _step("run", "実施状況を確認する", "完了した人数を方式ごとに確認します．",
                      "done" if closed["buyer"] else ("now" if buyers["invites"] else "todo")),
                _step("close-buyer", "受付を締め切る", "予定の人数がそろったら締め切ります．",
                      "done" if closed["buyer"] else ("now" if buyers["finished"] else "todo")),
                _step("score", "受け手の解釈と採点", "受け手と採点者が，方式を伏せた画面で作業します．",
                      "now" if closed["buyer"] else "todo"),
                _step("analyze", "分析する", "締め切った後に，方式ごとの値と分析用の表を確認します．",
                      "now" if closed["buyer"] else "todo"),
            ]
            ctx |= {"steps": steps, "facts": study2_facts(c, ov)}
        return render(request, "research_experiment.html", ctx)

    @app.post("/research/experiments/{experiment_id}/arms/{method}")
    def research_arm(
        request: Request, experiment_id: str, method: str, enabled: int = Form(...)
    ):
        guard(request)
        c = conn()
        try:
            trial.set_arm_enabled(c, experiment_id, method, bool(enabled))
        except trial.TrialError as exc:
            return back(f"/research/experiments/{experiment_id}", error=str(exc), anchor="arms")
        return back(f"/research/experiments/{experiment_id}", anchor="arms")

    def close_role(c: sqlite3.Connection, experiment_id: str, role: str, note: str, confirm: str, allowed: tuple[str, ...]) -> str:
        """締め切りを記録する．戻り値は画面に出す失敗の文（成功なら空）."""
        if role not in allowed:
            return "この実験では締め切れない対象です"
        if confirm != "1":
            return "締め切ることを確認したら，確認の欄に印を付けてください"
        try:
            trial.close_recruitment(c, experiment_id, role, note)
        except trial.TrialError as exc:
            return str(exc)
        return ""

    @app.post("/research/experiments/{experiment_id}/close")
    def research_close(
        request: Request,
        experiment_id: str,
        role: str = Form(...),
        note: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            within = trial.plan(c, experiment_id)["ui"]["design"] == "within"
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        error = close_role(c, experiment_id, role, note, confirm, ("buyer", "answer") if within else ("buyer",))
        anchor = "close-answer" if role == "answer" else "close-buyer"
        done = "" if error else f"{trial.CLOSE_ROLES[role]}の受付を締め切りました"
        return back(f"/research/experiments/{experiment_id}", error=error, done=done, anchor=anchor)

    @app.post("/research/experiments/{experiment_id}/invites", response_class=HTMLResponse)
    def research_invites(
        request: Request,
        experiment_id: str,
        stratum: str = Form(default=""),
        blocks: str = Form(default="1"),
    ):
        guard(request)
        c = conn()
        try:
            created = trial.create_invites(c, experiment_id, stratum=stratum.strip(), blocks=_count(blocks))
        except trial.TrialError as exc:
            return back(f"/research/experiments/{experiment_id}", error=str(exc), anchor="invite")
        plan = trial.plan(c, experiment_id)
        rows = [
            {"番号": f"{i['stratum'] or '—'}-{i['seq']:03d}", "招待コード": i["code"],
             "条件・方式": " → ".join(trial.CONDITION_LABELS_JA[x] for x in i["conditions"].split("→"))
             if i.get("conditions") else trial.METHOD_LABELS_JA.get(i["method"], i["method"]),
             "前半の商品": f"商品{i['first_slot'] + 1}"}
            for i in created
        ]
        return render(request, "research_invites.html",
                      {"title": "購入検討者の招待", "back": f"/research/experiments/{experiment_id}#invite",
                       "name": plan["experiment"]["name"], "rows": rows,
                       "lead": "同じ層の参加者には，番号の小さい順に配布してください．"})

    @app.post("/research/experiments/{experiment_id}/answer-invites", response_class=HTMLResponse)
    def research_answer_invites(
        request: Request,
        experiment_id: str,
        slot: int = Form(...),
        count: str = Form(default="1"),
        label: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            n = _count(count)
            codes = [answer.create_answer_invite(c, experiment_id, slot_ord=slot, label=label.strip()) for _ in range(n)]
        except trial.TrialError as exc:
            return back(f"/research/experiments/{experiment_id}", error=str(exc), anchor="answer")
        plan = trial.plan(c, experiment_id)
        product = next(s["material_name"] for s in plan["slots"] if s["ord"] == slot)
        rows = [{"番号": f"{k}", "招待コード": code, "商品": product, "メモ": label.strip() or "—"} for k, code in enumerate(codes, 1)]
        return render(request, "research_invites.html",
                      {"title": "使用経験者の招待", "back": f"/research/experiments/{experiment_id}#answer",
                       "name": plan["experiment"]["name"], "rows": rows,
                       "lead": "商品の使用経験者に配布してください．質問は，回答の開始時に方式と無関係に割り付けます．"})

    def read_upload(file: UploadFile) -> list[dict[str, Any]]:
        raw = file.file.read().decode("utf-8-sig")
        if (file.filename or "").endswith(".json"):
            data = json.loads(raw)
            return list(data if isinstance(data, list) else data.get("rows", []))
        return list(csv.DictReader(io.StringIO(raw)))

    @app.post("/research/experiments/{experiment_id}/scores")
    def research_scores(
        request: Request,
        experiment_id: str,
        unit: str = Form(...),
        coder: str = Form(default=""),
        file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        anchor = "score-a" if unit == "answer" else "score-q"
        try:
            saved = scoring.import_scores(c, experiment_id, coder=coder, unit=unit, rows=read_upload(file))
        except (trial.TrialError, ValueError, KeyError) as exc:
            return back(f"/research/experiments/{experiment_id}", error=f"取り込めませんでした：{exc}", anchor=anchor)
        return back(f"/research/experiments/{experiment_id}", done=f"{coder.strip()}さんの採点を{saved}件取り込みました", anchor=anchor)

    @app.post("/research/experiments/{experiment_id}/mapping")
    def research_mapping(
        request: Request,
        experiment_id: str,
        pass_: str = Form(..., alias="pass"),
        file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        before = c.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0]
        try:
            saved = scoring.import_mapping(c, experiment_id, pass_, read_upload(file))
        except (trial.TrialError, ValueError, KeyError) as exc:
            return back(f"/research/experiments/{experiment_id}", error=f"取り込めませんでした：{exc}", anchor="map")
        checked = c.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0] - before
        label = "決め直し" if pass_ == "final" else f"{pass_}回目の判定"
        extra = f"．個人の情報の確認を{checked}件記録しました" if checked else ""
        return back(f"/research/experiments/{experiment_id}", done=f"{label}を{saved}件取り込みました{extra}", anchor="map")

    def experiment_upload(request: Request, experiment_id: str, anchor: str, run) -> RedirectResponse:
        """研究2の判定表・採点表の取り込み．run は取り込む関数で，画面に出す完了の文を返す."""
        guard(request)
        c = conn()
        try:
            message = run(c)
        except (trial.TrialError, ValueError, KeyError) as exc:
            return back(f"/research/experiments/{experiment_id}", error=f"取り込めませんでした：{exc}", anchor=anchor)
        return back(f"/research/experiments/{experiment_id}", done=message, anchor=anchor)

    @app.post("/research/experiments/{experiment_id}/rubric")
    def research_rubric(request: Request, experiment_id: str, file: UploadFile = File(...)):
        return experiment_upload(
            request, experiment_id, "score-a",
            lambda c: f"必須情報と採点の例を{scoring.import_rubric(c, experiment_id, read_upload(file))}件登録しました",
        )

    @app.post("/research/experiments/{experiment_id}/rubric/freeze")
    def research_rubric_freeze(request: Request, experiment_id: str, confirm: str = Form(default="")):
        guard(request)
        c = conn()
        if confirm != "1":
            return back(f"/research/experiments/{experiment_id}", anchor="score-a",
                        error="固定することを確認したら，確認の欄に印を付けてください")
        try:
            record = scoring.freeze_rubric(c, experiment_id)
        except trial.TrialError as exc:
            return back(f"/research/experiments/{experiment_id}", error=str(exc), anchor="score-a")
        return back(f"/research/experiments/{experiment_id}", anchor="score-a",
                    done=f"必須情報と採点の例を固定しました（{record['frozen_at'][:16].replace('T', ' ')}）")

    @app.post("/research/experiments/{experiment_id}/answer-scores")
    def research_answer_scores(
        request: Request, experiment_id: str, pass_: str = Form(..., alias="pass"), file: UploadFile = File(...)
    ):
        label = "決め直し" if pass_ == "final" else f"{pass_}回目の採点"
        return experiment_upload(
            request, experiment_id, "score-a",
            lambda c: f"{label}を{scoring.import_answer_scores(c, experiment_id, pass_, read_upload(file))}件取り込みました",
        )

    @app.post("/research/experiments/{experiment_id}/adequacy")
    def research_adequacy(request: Request, experiment_id: str, file: UploadFile = File(...)):
        return experiment_upload(
            request, experiment_id, "adequacy",
            lambda c: f"質問の適切さの判定を{scoring.import_adequacy(c, experiment_id, read_upload(file))}件取り込みました",
        )

    @app.post("/research/experiments/{experiment_id}/regeneration")
    def research_regeneration(request: Request, experiment_id: str, file: UploadFile = File(...)):
        guard(request)
        c = conn()
        url = f"/research/experiments/{experiment_id}/analysis"
        try:
            saved = regeneration.import_judgments(c, experiment_id, read_upload(file))
        except (trial.TrialError, ValueError, KeyError) as exc:
            return back(url, error=f"取り込めませんでした：{exc}", anchor="regen-title")
        return back(url, done=f"補助分析の判定を{saved}件取り込みました", anchor="regen-title")

    @app.post("/research/experiments/{experiment_id}/survey")
    def research_survey(request: Request, experiment_id: str, action: str = Form(...)):
        guard(request)
        c = conn()
        try:
            if action == "open":
                survey.open_survey(c, experiment_id)
            elif action == "close":
                survey.close_survey(c, experiment_id)
            else:
                raise trial.TrialError("操作は open か close")
        except trial.TrialError as exc:
            return back(f"/research/experiments/{experiment_id}", error=str(exc), anchor="feedback")
        return back(f"/research/experiments/{experiment_id}", anchor="feedback",
                    done="アンケートを開きました" if action == "open" else "アンケートを閉じました")

    @app.get("/research/sessions/{session_id}", response_class=HTMLResponse)
    def research_session(request: Request, session_id: str):
        guard(request)
        c = conn()
        try:
            session = trial.get_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        phases = []
        for phase in (1, 2):
            view = trial.page(c, session, phase)
            records = trial.describe_records(trial.current_records(c, session_id, phase), view)
            phases.append({"phase": phase, "view": view, "records": records})
        notes = list(
            c.execute(
                "SELECT * FROM interview_note WHERE session_id = ? ORDER BY rowid", (session_id,)
            )
        )
        reflection: dict[str, dict[str, str]] = {}
        general: dict[str, str] = {}
        for a in trial.answers(c, session_id, "reflection"):
            if a["record_id"]:
                reflection.setdefault(a["record_id"], {})[a["question"]] = a["value"]
            else:
                general[a["question"]] = a["value"]
        general_questions = {
            "hard": trial.REFLECTION_GENERAL["hard"],
            "missing": trial.REFLECTION_GENERAL["missing"][session["method"]],
            "digest": trial.REFLECTION_GENERAL["digest"],
        }
        profile_labels = {k: v[0] for k, v in trial.PROFILE_QUESTIONS.items()}
        profile_labels |= {f"own_{p['phase']}": f"{p['view']['material']['name']}の使用経験" for p in phases}
        return render(
            request,
            "research_session.html",
            {
                "reflection": reflection,
                "general": general,
                "general_questions": general_questions,
                "profile_labels": profile_labels,
                "session": session,
                "step": trial.current_step(c, session_id),
                "phases": phases,
                "metrics": trial.session_metrics(c, session_id),
                "recall": trial.recall_items(c, session_id),
                "notes": notes,
                "questions": INTERVIEW_QUESTIONS,
                "rating_questions": trial.RATING_QUESTIONS,
            },
        )

    @app.post("/research/sessions/{session_id}/notes")
    def research_note(
        request: Request, session_id: str, text: str = Form(...), author: str = Form(default="")
    ):
        guard(request)
        c = conn()
        try:
            trial.add_interview_note(c, session_id, text, author)
        except trial.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return redirect(f"/research/sessions/{session_id}#notes")

    def _methods_for(c: sqlite3.Connection, experiment_id: str, include_all: bool) -> list[str] | None:
        return [a["method"] for a in trial.arms(c, experiment_id)] if include_all else None

    @app.get("/research/experiments/{experiment_id}/analysis", response_class=HTMLResponse)
    def research_analysis(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        try:
            ov = trial_overview(c, experiment_id)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        ctx: dict[str, Any] = {**ov, "rating_questions": trial.RATING_QUESTIONS, "all": bool(all)}
        if ov["within"]:
            summary = scoring.summary(c, experiment_id)
            frames = scoring.frame_rows(c, experiment_id)
            mapping = scoring.uses_mapping(c, experiment_id)
            ctx |= {
                "summary": summary,
                "mapping": mapping,
                "frames_outside": sum(f["status"] in ("not_started", "incomplete") for f in frames),
                "facts": study2_facts(c, ov, frames),
            }
            if mapping:
                # 新しい計画（S10.8）：三つの条件と補助指標．2名の採点の表示は出さない
                ctx |= {
                    "analysis": study2.analyze(c, experiment_id),
                    "method_names": study2.METHOD_LABELS,
                    "failure_labels": study2.FAILURE_LABELS,
                    "missing_labels": study2.MISSING_LABELS,
                    "start_labels": study2.START_LABELS,
                    "sensitivity_labels": study2.SENSITIVITY_LABELS,
                    "order_labels": study2.ORDER_LABELS,
                    "ok": study2.CONDITION_LABELS,
                    "auxiliary": regeneration.analyze(c, experiment_id),
                    "regen_labels": {"conditions": regeneration.CONDITION_LABELS,
                                     "excluded": regeneration.EXCLUDED_LABELS, "links": regeneration.LINK_LABELS},
                }
            else:
                # 以前の計画（採点による結びつけ，2名の採点）の記録を読む
                by_condition = {
                    cond: frame_parts([f for f in frames if f["condition"] == cond and f["status"] not in ("not_started", "incomplete")])
                    for cond in ("role", "free_text")
                }
                phases = scoring.phase_rows(c, experiment_id)
                ctx |= {
                    "paired": scoring.paired(c, experiment_id),
                    "q_progress": scoring.progress(c, experiment_id, "question"),
                    "a_progress": scoring.progress(c, experiment_id, "answer"),
                    "frame_by_condition": by_condition,
                    "unconfirmed_phases": sum(1 for r in phases if not r["completed"]),
                    "phases_total": len(phases),
                }
        else:
            try:
                summary = trial.comparison_summary(
                    c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
                )
            except trial.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            ctx |= {"summary": summary, "facts": study2_facts(c, ov)}
        return render(request, "research_analysis.html", ctx)

    @app.get("/research/experiments/{experiment_id}/participants.csv")
    def research_participants_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        summary = trial.comparison_summary(
            c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
        )
        columns = [
            "session_id", "method", "stratum", "first_slot", "finished",
            "records_1", "no_match_1", "used_1", "records_2", "recall_items",
            "time_1_sec", "hidden_1_sec", "time_1_active_sec",
            "op_sentence_1_sec", "op_unwritten_1_sec", "op_confirm_1_sec", "time_2_sec", "precision", "recall",
            "recall_insufficient", "recall_insufficient_condition", "recall_unwritten",
            "recall_in_items", "recall_not_in_items", "answered_recorded", "control_affirmed",
            "conveyed", "sec_per_conveyed",
            *[f"loss_{k}" for k in trial.LOSS_KINDS],
            "meets_required", "receivers", "coders",
            "feature_clicks_1", "feature_clicks_2",
            *[f"rating_{q}" for q in trial.RATING_QUESTIONS],
            *[f"profile_{q}" for q in (*trial.PROFILE_QUESTIONS, "own_1", "own_2")],
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for p in summary["participants"]:
            row = {**p, "coders": " ".join(p["coders"]), "receivers": " ".join(p["receivers"])}
            row.update({f"rating_{q}": p["rating"].get(q, "") for q in trial.RATING_QUESTIONS})
            row.update({f"profile_{q}": v for q, v in p["profile"].items()})
            row.update({f"loss_{k}": v for k, v in p["losses"].items()})
            writer.writerow(["" if row.get(k) is None else row.get(k) for k in columns])
        return Response(
            "﻿" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=participants.csv"},
        )

    @app.get("/research/experiments/{experiment_id}/needs.csv")
    def research_needs_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        rows = trial.need_rows(c, experiment_id, methods=_methods_for(c, experiment_id, bool(all)))
        columns = [
            "session_id", "method", "product", "first_slot", "stratum", "need_key",
            "kind", "lack_type", "answered", "in_items", "conveyed", "partial",
            "conveyed_condition", "pairs", "meets_required",
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[k] for k in columns])
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=needs.csv"},
        )

    @app.get("/research/experiments/{experiment_id}/need-pairs.csv")
    def research_need_pairs_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        rows = trial.need_pair_rows(
            c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
        )
        columns = [
            "session_id", "method", "product", "stratum", "receiver", "coder", "need_key",
            "kind", "in_items", "level", "condition", "meets_required",
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row[k] is None else row[k] for k in columns])
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=need-pairs.csv"},
        )

    @app.get("/research/rq1", response_class=HTMLResponse)
    def research_rq1(request: Request, sets: str = ""):
        guard(request)
        c = conn()
        all_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name FROM item_set s JOIN material m "
                "ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        chosen = [s for s in sets.split(",") if s]
        summary = None
        error = ""
        if chosen:
            marks = ", ".join("?" for _ in chosen)
            materials = {
                r["material_id"]
                for r in c.execute(
                    f"SELECT material_id FROM item_set WHERE id IN ({marks})", tuple(chosen)
                )
            }
            if len(materials) != 1:
                error = "同じ商品の集合だけを選ぶ"
            else:
                summary = analysis.rq0_summary(
                    c, HashEmbed(), item_set_ids=chosen, corpus_key=base_corpus(materials.pop())
                )
        return render(
            request,
            "research_rq1.html",
            {
                "item_sets": all_sets,
                "chosen": chosen,
                "summary": json.dumps(summary, ensure_ascii=False, indent=2) if summary else "",
                "error": error,
            },
        )

    @app.get("/research/export")
    def research_export(request: Request):
        guard(request)
        c = conn()
        directory = Path(tempfile.mkdtemp(prefix="review-study-export-"))
        path = export.export_bundle(c, directory / "export.zip")
        return FileResponse(
            path, filename="review-study-export.zip", media_type="application/zip"
        )

    @app.get("/research/export/analysis")
    def research_export_analysis(request: Request):
        """分析用の書き出し（撤回した参加者，直接の識別子，分析に要らない自由記述を除く）."""
        guard(request)
        c = conn()
        directory = Path(tempfile.mkdtemp(prefix="review-study-analysis-"))
        path = export.analysis_bundle(c, directory / "analysis.zip")
        return FileResponse(path, filename="review-study-analysis.zip", media_type="application/zip")

    @app.get("/research/withdrawals", response_class=HTMLResponse)
    def research_withdrawals(request: Request, error: str = "", done: str = ""):
        guard(request)
        c = conn()
        return render(request, "research_withdrawals.html", {
            "rows": withdrawal.rows(c), "kinds": withdrawal.KINDS, "reasons": withdrawal.REASONS,
            "error": error, "done": done,
        })

    @app.post("/research/withdrawals")
    def research_withdraw(
        request: Request,
        reason: str = Form(...),
        code: str = Form(default=""),
        kind: str = Form(default=""),
        subject_id: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        url = "/research/withdrawals"
        if confirm != "1":
            return back(url, error="撤回は取り消せないことを確認したら，確認の欄に印を付けてください")
        try:
            if code.strip():
                kind, subject_id = withdrawal.resolve_code(c, code)
            elif not (kind and subject_id.strip()):
                raise trial.TrialError("招待コードか，種類と記録のIDを入力してください")
            record = withdrawal.withdraw(c, kind, subject_id, reason)
        except trial.TrialError as exc:
            return back(url, error=f"記録できませんでした：{exc}")
        return back(url, done=f"撤回を記録しました（{withdrawal.KINDS[record['kind']][1]} {record['subject_id']}）")

    # --- 実験1の評定 ------------------------------------------------------

    def _material_for_item(c: sqlite3.Connection, item_id: str) -> dict[str, Any]:
        """評定の材料．出所ではないので隠さない."""
        row = c.execute(
            "SELECT m.* FROM item i JOIN item_set s ON s.id = i.item_set_id "
            "JOIN material m ON m.id = s.material_id WHERE i.id = ?",
            (item_id,),
        ).fetchone()
        reviews = [
            dict(r)
            for r in c.execute(
                "SELECT external_id, rating, text FROM document "
                "WHERE material_id = ? AND kind = 'review' AND scope = '' ORDER BY ord",
                (row["id"],),
            )
        ]
        return {"name": row["name"], "info": product_info_text_from_row(row), "reviews": reviews}

    @app.get("/rate", response_class=HTMLResponse)
    def rate(request: Request, judge: str = "", sets: str = "", n: int = 0):
        guard(request)
        c = conn()
        all_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items "
                "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        chosen = [s for s in sets.split(",") if s]
        if not judge.strip() or not chosen:
            response = render(
                request, "rate_start.html", {"item_sets": all_sets, "judge": judge, "error": ""}
            )
            return with_token_cookie(request, response)
        try:
            pool = analysis.rating_pool(c, chosen, n or None)
        except ValueError as exc:
            return render(
                request,
                "rate_start.html",
                {"item_sets": all_sets, "judge": judge, "error": str(exc)},
            )
        done = {
            r["item_id"]
            for r in c.execute(
                "SELECT DISTINCT item_id FROM item_rating WHERE judge = ?", (judge.strip(),)
            )
        }
        queue = [i for i in _seeded_order(pool, f"{judge}:{sets}:{n}") if i not in done]
        item = (
            c.execute("SELECT * FROM item WHERE id = ?", (queue[0],)).fetchone() if queue else None
        )
        return render(
            request,
            "rate.html",
            {
                "judge": judge,
                "sets": sets,
                "n": n,
                "item": item,
                "material": _material_for_item(c, item["id"]) if item else None,
                "remaining": len(queue),
                "total": len(pool),
            },
        )

    @app.post("/rate")
    def rate_post(
        request: Request,
        judge: str = Form(...),
        sets: str = Form(...),
        n: int = Form(default=0),
        item_id: str = Form(...),
        attribute_type: str = Form(...),
        answerable: str = Form(...),
        relevance: int = Form(...),
        grounded: str = Form(...),
        note: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        if attribute_type not in ("search", "experience", "unclear"):
            raise HTTPException(400, "属性の評定が不正")
        if answerable not in ("yes", "partial", "no", "unsure"):
            raise HTTPException(400, "回答の見立てが不正")
        if not 1 <= relevance <= 5:
            raise HTTPException(400, "有用性は1〜5で選ぶ")
        with db.transaction(c):
            db.insert(
                c,
                "item_rating",
                {
                    "id": random_id("rat"),
                    "item_id": item_id,
                    "judge": judge.strip(),
                    "attribute_type": attribute_type,
                    "answerable": answerable,
                    "relevance": int(relevance),
                    "grounded": 1 if grounded == "1" else 0,
                    "note": note,
                    "created_at": db.now(),
                },
            )
        return redirect("/rate?" + urlencode({"judge": judge, "sets": sets, "n": n}))

    # --- 既存の記述の参照判定 ------------------------------------------------

    @app.get("/judge", response_class=HTMLResponse)
    def judge(request: Request, judge: str = "", sets: str = "", error: str = ""):
        guard(request)
        c = conn()
        chosen = [s for s in sets.split(",") if s]
        if not judge.strip() or not chosen:
            all_sets = list(
                c.execute(
                    "SELECT s.*, m.name AS material_name, "
                    "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items "
                    "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
                )
            )
            response = render(
                request, "judge_start.html", {"item_sets": all_sets, "judge": judge}
            )
            return with_token_cookie(request, response)
        try:
            pending = reference.queue(c, judge, chosen)
            total = sum(
                c.execute(
                    "SELECT COUNT(*) AS n FROM item WHERE item_set_id = ?", (s,)
                ).fetchone()["n"]
                for s in chosen
            )
            material = reference.material_for(c, pending[0]) if pending else None
        except reference.JudgeError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "judge.html",
            {
                "judge": judge,
                "sets": sets,
                "material": material,
                "remaining": len(pending),
                "total": total,
                "choices": reference.STATUS_CHOICES,
                "guide": reference.GUIDE,
                "error": error,
            },
        )

    @app.post("/judge")
    async def judge_post(request: Request):
        guard(request)
        c = conn()
        form = await request.form()
        judge_name = str(form.get("judge", ""))
        sets = str(form.get("sets", ""))
        back = "/judge?" + urlencode({"judge": judge_name, "sets": sets})
        try:
            shown = int(str(form.get("shown_ms") or 0))
            sent = int(str(form.get("sent_ms") or 0))
            reference.save(
                c,
                judge=judge_name,
                item_id=str(form.get("item_id", "")),
                status=str(form.get("status", "")),
                evidence=[str(v) for v in form.getlist("evidence")],
                note=str(form.get("note", "")),
                duration_ms=(sent - shown) if shown and sent > shown else None,
            )
        except (reference.JudgeError, ValueError) as exc:
            return redirect(back + "&" + urlencode({"error": str(exc)}))
        return redirect(back)

    # --- 実験2の受け手の解釈 -------------------------------------------------

    @app.get("/interpret", response_class=HTMLResponse)
    def interpret(request: Request, receiver: str = "", experiment: str = "", error: str = ""):
        guard(request)
        c = conn()
        if not receiver.strip() or not experiment:
            response = render(
                request,
                "interpret_start.html",
                {"experiments": trial.trial_experiments(c), "receiver": receiver},
            )
            return with_token_cookie(request, response)
        try:
            queue = trial.interpretation_queue(c, experiment, receiver)
        except trial.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "interpret.html",
            {
                "receiver": receiver,
                "experiment": experiment,
                "record": queue[0] if queue else None,
                "remaining": len(queue),
                "max_chars": trial.INTERPRETATION_MAX_CHARS,
                "error": error,
            },
        )

    @app.post("/interpret")
    def interpret_post(
        request: Request,
        receiver: str = Form(...),
        experiment: str = Form(...),
        record_id: str = Form(...),
        text: str = Form(default=""),
    ):
        guard(request)
        back = "/interpret?" + urlencode({"receiver": receiver, "experiment": experiment})
        try:
            trial.save_interpretation(conn(), receiver, record_id, text)
        except trial.TrialError as exc:
            return redirect(back + "&" + urlencode({"error": str(exc)}))
        return redirect(back)

    # --- 実験2の採点 ------------------------------------------------------

    @app.get("/code", response_class=HTMLResponse)
    def code(request: Request, coder: str = "", experiment: str = ""):
        guard(request)
        c = conn()
        experiments = trial.trial_experiments(c)
        if not coder.strip() or not experiment:
            response = render(
                request, "code_start.html", {"experiments": experiments, "coder": coder}
            )
            return with_token_cookie(request, response)
        try:
            queue = trial.coding_queue(c, experiment, coder)
            total = len(trial.coding_queue(c, experiment, coder, include_done=True))
        except trial.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        target = queue[0] if queue else None
        return render(
            request,
            "code.html",
            {
                "coder": coder,
                "experiment": experiment,
                "target": target,
                "scenario": trial.load_scenario(c, target["scenario_id"]) if target else None,
                "remaining": len(queue),
                "total": total,
                "levels": trial.LEVELS,
                "need_kind_labels": trial.NEED_KIND_LABELS_JA,
                "lack_types": trial.LACK_TYPES,
            },
        )

    @app.post("/code")
    async def code_post(request: Request):
        guard(request)
        form = await request.form()
        coder = str(form.get("coder", ""))
        experiment = str(form.get("experiment", ""))
        levels = {
            key[len("need:"):]: str(value) for key, value in form.items() if key.startswith("need:")
        }
        conditions = {
            key[len("condition:"):]: str(value) == "1"
            for key, value in form.items()
            if key.startswith("condition:")
        }
        c = conn()
        try:
            trial.save_coding(
                c,
                coder,
                str(form.get("interpretation_id", "")),
                levels,
                int(str(form.get("extra") or 0)),
                conditions,
            )
        except (trial.TrialError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return redirect("/code?" + urlencode({"coder": coder, "experiment": experiment}))

    # --- 参加者 ----------------------------------------------------------

    def participant(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("tsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return trial.get_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def goto_step(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
        return redirect(STEP_URLS[trial.current_step(c, session_id)])

    def fail(url: str, exc: Exception, anchor: str = "") -> RedirectResponse:
        return redirect(f"{url}?error={quote(str(exc))}" + (f"#{anchor}" if anchor else ""))

    def at_step(
        request: Request, c: sqlite3.Connection, step: str
    ) -> sqlite3.Row | RedirectResponse:
        """その画面を出してよい段階か．違えば，いるべき画面へ送る."""
        session = participant(request, c)
        if trial.current_step(c, session["id"]) != step:
            return goto_step(c, session["id"])
        return session

    @app.get("/p", response_class=HTMLResponse)
    def p_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error})

    @app.post("/p")
    def p_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = trial.start_session(c, code)
        except trial.TrialError as exc:
            return fail("/p", exc)
        response = goto_step(c, session["id"])
        response.set_cookie("tsid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/p/next")
    def p_next(request: Request):
        c = conn()
        return goto_step(c, participant(request, c)["id"])

    @app.get("/p/intro", response_class=HTMLResponse)
    def p_intro(request: Request):
        c = conn()
        session = at_step(request, c, "intro")
        if isinstance(session, RedirectResponse):
            return session
        return intro_page(request, c, session)

    def intro_page(
        request: Request, c: sqlite3.Connection, session: sqlite3.Row,
        answers: dict[str, str] | None = None, wrong: list[dict[str, Any]] | None = None,
    ) -> HTMLResponse:
        plan = trial.plan(c, session["experiment_id"])
        view = trial.page(c, session, 1)
        method = trial.method_of(session, 1)
        within = trial.is_within(session)
        # 参加者内比較では，前半と後半で方式が変わることがある．後半の教示は後半の課題の画面で示す．
        return render(
            request,
            "p_intro.html",
            {
                "method": method,
                "within": within,
                "time_limit": plan["settings"]["time_limit_minutes"],
                "method_instruction": trial.method_instruction(method, view["ui"], bool(view["digest"])),
                "steps": trial.method_steps(method, view["ui"], bool(view["digest"])),
                "checks": trial.INTRO_CHECKS,
                "answers": answers or {},
                "wrong": {w["key"] for w in (wrong or [])},
                "wrong_where": [w["where"] for w in (wrong or [])],
            },
        )

    @app.post("/p/intro")
    async def p_intro_post(request: Request):
        c = conn()
        session = participant(request, c)
        if trial.current_step(c, session["id"]) == "intro":
            form = await request.form()
            answers = {ch["key"]: str(form.get(ch["key"], "")) for ch in trial.INTRO_CHECKS}
            wrong = trial.check_intro(c, session["id"], answers)
            if wrong:
                return intro_page(request, c, session, answers, wrong)
            trial.complete_intro(c, session["id"])
        return goto_step(c, session["id"])

    @app.get("/p/task/{phase}", response_class=HTMLResponse)
    def p_task(request: Request, phase: int, error: str = ""):
        c = conn()
        if phase not in (1, 2):
            raise HTTPException(404, "課題は前半と後半だけ")
        session = at_step(request, c, f"task{phase}")
        if isinstance(session, RedirectResponse):
            return session
        view = trial.page(c, session, phase)
        trial.mark_brief_shown(c, session["id"], phase)
        gated = not trial.brief_done(c, session["id"], phase)
        records = trial.describe_records(trial.current_records(c, session["id"], phase), view)
        session_requests = trial.requests_of(c, session["id"], phase)
        shown = trial.apply_feature(view, trial.active_feature(c, session["id"], phase))
        # 要約の特徴を出す計画では，特徴のボタンが言及のトピックを兼ねる．出さない計画ではトピックのボタンを別に出す．
        mention_topic = shown["topic"] if view["digest"] else trial.active_mention_topic(c, session["id"], phase)
        # レビューごとのトピックのボタンで選んだトピックを優先し，なければ特徴のトピックをどのレビューにも強調する．
        review_topic = trial.effective_review_topics(
            view, mention_topic, trial.active_review_topics(c, session["id"], phase)
        )
        plan = trial.plan(c, session["experiment_id"])
        selected = {r["item_id"] for r in records if r["kind"] == "item"}
        method = trial.method_of(session, phase)
        within = trial.is_within(session)
        return render(
            request,
            "p_task.html",
            {
                "phase": phase,
                "gated": gated,
                "within": within,
                "method": method,
                "view": view,
                "shown": shown,
                "open_topic": request.query_params.get("open", ""),
                "topic_counts": {
                    t["id"]: sum(1 for i in t["items"] if i["id"] in selected) for t in view["topics"]
                },
                "records": records,
                "selected_items": selected,
                "reactions_by_span": _group_reactions(records),
                "buyer_used": {
                    r["span_id"] or r["mention_id"]
                    for r in records
                    if r["kind"] == "buyer" and r["reaction"] == "used"
                },
                "buyer_detail": {
                    r["span_id"] or r["mention_id"]: r
                    for r in records
                    if r["kind"] == "buyer" and r["reaction"] == "detail"
                },
                "requests": session_requests,
                "pending_requests": sum(1 for r in session_requests.values() if r["origin"] == "pending"),
                "unit": view["ui"]["target_unit"],
                "detail_mode": view["ui"]["detail_fields"],
                "case_fields": targets.CASE_FIELDS,
                "vocab": view["vocab"],
                "forms": requests.FORMS,
                "mention_topic": mention_topic,
                "review_topics": trial.review_topics(view),
                "review_topic": review_topic,
                "pieces": trial.mention_pieces(view, review_topic),
                "topic_reactable": any(m["topic"] == mention_topic for m in view["mentions"].values()),
                "unwritten_topic": trial.active_unwritten_topic(c, session["id"], phase),
                "other_topic": trial.OTHER_TOPIC,
                "topic_wants": {r["detail"].get("topic"): r for r in records if r["kind"] == "topic"},
                "attribute_options": list(
                    dict.fromkeys([*view["mention_topics"], *(t["name"] for t in view["topics"])])
                ),
                "comments_by_span": _group_comments(records),
                "sentence_records": [r for r in records if r["kind"] in ("buyer", "comment", "reaction")],
                "no_match": any(r["kind"] == "no_match" for r in records),
                "free_texts": [r for r in records if r["kind"] == "free_text"],
                "reactions": trial.REACTIONS,
                "buyer_reactions": trial.BUYER_REACTIONS,
                "lack_types": trial.LACK_TYPES,
                "lack_type_hints": trial.LACK_TYPE_HINTS,
                "sentence_mode": method in trial.SENTENCE_METHODS,
                "item_mode": method in trial.ITEM_METHODS,
                "time_limit": plan["settings"]["time_limit_minutes"],
                "remaining": trial.remaining_seconds(c, session["id"], phase),
                "common_instruction": trial.COMMON_INSTRUCTION,
                "method_instruction": trial.method_instruction(method, view["ui"], bool(view["digest"])),
                "steps": trial.method_steps(method, view["ui"], bool(view["digest"])),
                "record_rows": trial.record_groups(records, view, session_requests),
                "phase_instruction": trial.PHASE_INSTRUCTIONS[1 if within else phase],
                "error": error,
            },
        )

    def task_action(
        request: Request, phase: int, anchor: str, action, open_topic: str = ""
    ) -> RedirectResponse:
        c = conn()
        session = participant(request, c)
        try:
            action(c, session["id"])
        except trial.TrialError as exc:
            return fail(f"/p/task/{phase}", exc, "input")
        # JavaScript がない場合でも，操作したトピックを開いたまま戻す．
        query = f"?{urlencode({'open': open_topic})}" if open_topic else ""
        return redirect(f"/p/task/{phase}{query}#{anchor}")

    @app.post("/p/task/{phase}/item")
    def p_item(
        request: Request,
        phase: int,
        item_id: str = Form(...),
        selected: int = Form(...),
        topic_id: str = Form(default=""),
    ):
        return task_action(
            request,
            phase,
            f"item-{item_id}",
            lambda c, sid: trial.set_item(c, sid, phase, item_id, bool(selected)),
            open_topic=topic_id,
        )

    @app.post("/p/task/{phase}/feature")
    def p_feature(request: Request, phase: int, feature: str = Form(default="")):
        return task_action(
            request, phase, "reviews", lambda c, sid: trial.set_feature(c, sid, phase, feature)
        )

    @app.post("/p/task/{phase}/event")
    def p_ui_event(
        request: Request, phase: int, name: str = Form(...), target: str = Form(default="")
    ):
        c = conn()
        session = participant(request, c)
        try:
            trial.log_ui_event(c, session["id"], phase, name, target)
        except trial.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(status_code=204)

    @app.post("/p/task/{phase}/no-match")
    def p_no_match(request: Request, phase: int, on: int = Form(...)):
        return task_action(
            request, phase, "input", lambda c, sid: trial.set_no_match(c, sid, phase, bool(on))
        )

    @app.post("/p/task/{phase}/free-text")
    def p_free_text(
        request: Request,
        phase: int,
        text: str = Form(...),
        topic: str = Form(default=""),
        back: str = Form(default="input"),
    ):
        return task_action(
            request,
            phase,
            back if back in ("input", "unwritten") else "input",
            lambda c, sid: trial.add_free_text(c, sid, phase, text, topic=topic),
        )

    @app.post("/p/task/{phase}/free-text/remove")
    def p_free_text_remove(request: Request, phase: int, record_id: str = Form(...)):
        return task_action(
            request,
            phase,
            "input",
            lambda c, sid: trial.remove_free_text(c, sid, phase, record_id),
        )

    @app.post("/p/task/{phase}/reaction")
    def p_reaction(
        request: Request,
        phase: int,
        span_id: str = Form(...),
        reaction: str = Form(default=""),
        on: int = Form(default=1),
    ):
        return task_action(
            request,
            phase,
            f"m-{span_id}",
            lambda c, sid: trial.set_reaction(
                c, sid, phase, span_id, reaction, on=bool(on), caller=inference_caller(c, sid)
            ),
        )

    def inference_caller(c: sqlite3.Connection, session_id: str):
        """推定に言語モデルを使う計画なら，呼び出しの道具を作る．使わなければ None."""
        session = trial.get_session(c, session_id)
        if trial.plan(c, session["experiment_id"])["ui"]["inference"] != "model":
            return None
        from ..adapters import build_chat
        from ..llm import StructuredCaller

        return StructuredCaller(c, settings, build_chat(settings))

    @app.post("/p/task/{phase}/buyer-used")
    def p_buyer_used(
        request: Request,
        phase: int,
        target: str = Form(default=""),
        span_id: str = Form(default=""),
        on: int = Form(...),
    ):
        tid = target or span_id
        return task_action(
            request,
            phase,
            f"m-{tid}",
            lambda c, sid: trial.set_buyer_used(c, sid, phase, tid, bool(on)),
        )

    @app.post("/p/task/{phase}/buyer-detail")
    async def p_buyer_detail(request: Request, phase: int):
        form = await request.form()
        tid = str(form.get("target") or form.get("span_id") or "")
        types = [str(v) for v in form.getlist("types")]
        forms = [str(v) for v in form.getlist("forms")]
        cases = {k[len("case_"):]: str(v) for k, v in form.items() if k.startswith("case_")}
        clear = str(form.get("clear") or "") == "1"
        return task_action(
            request,
            phase,
            f"m-{tid}",
            lambda c, sid: trial.set_buyer_detail(
                c, sid, phase, tid, types, cases=cases, forms=forms, remove=clear,
                caller=inference_caller(c, sid),
            ),
        )

    @app.post("/p/task/{phase}/request")
    def p_request(
        request: Request,
        phase: int,
        record_id: str = Form(...),
        choice: str = Form(default=""),
        text: str = Form(default=""),
        target: str = Form(default=""),
    ):
        def act(c, sid):
            if not choice.lstrip("-").isdigit():
                raise trial.TrialError("候補から選ぶか，「どれでもない」を選んでください")
            trial.confirm_request(c, sid, phase, record_id, int(choice), text)

        return task_action(request, phase, f"m-{target}" if target else f"confirm-btn-{record_id}", act)

    @app.post("/p/task/{phase}/unwritten-topic")
    def p_unwritten_topic(request: Request, phase: int, topic: str = Form(default="")):
        return task_action(
            request, phase, "unwritten", lambda c, sid: trial.set_unwritten_topic(c, sid, phase, topic)
        )

    @app.post("/p/task/{phase}/topic-want")
    async def p_topic_want(request: Request, phase: int):
        form = await request.form()
        topic = str(form.get("topic") or "")
        on = str(form.get("on") or "0") == "1"
        forms = [str(v) for v in form.getlist("forms")]
        cases = {k[len("case_"):]: str(v) for k, v in form.items() if k.startswith("case_")}
        return task_action(
            request,
            phase,
            "unwritten",
            lambda c, sid: trial.set_topic_want(
                c, sid, phase, topic, on, cases=cases, forms=forms, caller=inference_caller(c, sid)
            ),
        )

    @app.post("/p/task/{phase}/brief")
    def p_brief(request: Request, phase: int):
        c = conn()
        session = participant(request, c)
        try:
            trial.complete_brief(c, session["id"], phase)
        except trial.TrialError:
            return goto_step(c, session["id"])
        return redirect(f"/p/task/{phase}#product")

    @app.post("/p/task/{phase}/review-topic")
    def p_review_topic(request: Request, phase: int, review: str = Form(...), topic: str = Form(default="")):
        return task_action(
            request, phase, f"rv-{review}", lambda c, sid: trial.set_review_topic(c, sid, phase, review, topic)
        )

    @app.post("/p/task/{phase}/mention-topic")
    def p_mention_topic(request: Request, phase: int, topic: str = Form(default="")):
        return task_action(
            request, phase, "reviews", lambda c, sid: trial.set_mention_topic(c, sid, phase, topic)
        )

    @app.post("/p/task/{phase}/comment")
    def p_comment(request: Request, phase: int, span_id: str = Form(...), text: str = Form(...)):
        return task_action(
            request,
            phase,
            f"m-{span_id}",
            lambda c, sid: trial.add_comment(c, sid, phase, span_id, text),
        )

    @app.post("/p/task/{phase}/comment/remove")
    def p_comment_remove(
        request: Request, phase: int, record_id: str = Form(...), target: str = Form(default="")
    ):
        return task_action(
            request,
            phase,
            f"m-{target}" if target else "input",
            lambda c, sid: trial.remove_comment(c, sid, phase, record_id),
        )

    @app.post("/p/task/{phase}/confirm")
    def p_confirm(request: Request, phase: int):
        c = conn()
        session = participant(request, c)
        try:
            trial.confirm_task(c, session["id"], phase)
        except trial.TrialError as exc:
            return fail(f"/p/task/{phase}", exc)
        return goto_step(c, session["id"])

    def rating_page(
        request: Request, session: sqlite3.Row, values: dict[str, Any] | None = None, error: str = "",
        phase: int = 1,
    ) -> HTMLResponse:
        response = render(
            request,
            "p_rating.html",
            {
                "questions": trial.RATING_QUESTIONS,
                "scale": trial.RATING_SCALE,
                "reason_question": trial.RATING_REASON,
                "reason_max": trial.RATING_REASON_MAX_CHARS,
                "method": trial.method_of(session, phase),
                "phase": phase,
                "within": trial.is_within(session),
                "timed_out": trial.task_end(conn(), session["id"], phase) == "time_limit",
                "values": {k: str(v) for k, v in (values or {}).items()},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/rating", response_class=HTMLResponse)
    def p_rating(request: Request):
        c = conn()
        session = at_step(request, c, "rating")
        if isinstance(session, RedirectResponse):
            return session
        return rating_page(request, session)

    @app.get("/p/rating/2", response_class=HTMLResponse)
    def p_rating2(request: Request):
        c = conn()
        session = at_step(request, c, "rating2")
        if isinstance(session, RedirectResponse):
            return session
        return rating_page(request, session, phase=2)

    @app.post("/p/rating")
    @app.post("/p/rating/{phase}")
    async def p_rating_post(request: Request, phase: int = 1):
        c = conn()
        session = participant(request, c)
        form = await request.form()
        try:
            values = {q: int(str(form.get(q) or 0)) for q in trial.RATING_QUESTIONS}
            reasons = {q: str(form.get(f"reason:{q}") or "") for q in trial.RATING_QUESTIONS}
            trial.save_ratings(c, session["id"], values, reasons, phase=phase)
        except (trial.TrialError, ValueError) as exc:
            # 書いた理由を消さずに，同じ画面で直してもらう．
            return rating_page(request, session, dict(form), str(exc), phase=phase)
        return goto_step(c, session["id"])

    @app.get("/p/recall", response_class=HTMLResponse)
    def p_recall(request: Request, error: str = ""):
        c = conn()
        session = at_step(request, c, "recall")
        if isinstance(session, RedirectResponse):
            return session
        plan = trial.plan(c, session["experiment_id"])
        return render(
            request,
            "p_recall.html",
            {
                "product": trial.page(c, session, 2)["material"]["name"],
                "items": trial.recall_items(c, session["id"]),
                "limit": plan["settings"]["recall_max"],
                "error": error,
            },
        )

    @app.post("/p/recall")
    def p_recall_post(request: Request, text: str = Form(...)):
        c = conn()
        session = participant(request, c)
        try:
            trial.add_recall(c, session["id"], text)
        except trial.TrialError as exc:
            return fail("/p/recall", exc, "recall-text")
        return redirect("/p/recall#recall-text")

    @app.post("/p/recall/done")
    def p_recall_done(request: Request):
        c = conn()
        session = participant(request, c)
        try:
            trial.finish_recall(c, session["id"])
        except trial.TrialError as exc:
            return fail("/p/recall", exc)
        return goto_step(c, session["id"])

    def reflection_page(
        request: Request,
        c: sqlite3.Connection,
        session: sqlite3.Row,
        values: dict[str, str] | None = None,
        error: str = "",
    ) -> HTMLResponse:
        response = render(
            request,
            "p_reflection.html",
            {
                "targets": trial.reflection_targets(c, session["id"]),
                "general": trial.reflection_questions(c, session["id"]),
                "reason_question": trial.REFLECTION_REASON[session["method"]],
                "reason_hint": trial.REFLECTION_HINT,
                "use_question": trial.REFLECTION_USE,
                "origin_question": trial.REFLECTION_ORIGIN,
                "origin_choices": trial.REFLECTION_ORIGIN_CHOICES[session["method"]],
                "importance_question": trial.REFLECTION_IMPORTANCE,
                "importance_choices": trial.REFLECTION_IMPORTANCE_CHOICES,
                "use_hint": trial.REFLECTION_USE_HINT,
                "max_chars": trial.REFLECTION_MAX_CHARS,
                "general_max": trial.GENERAL_MAX_CHARS,
                "values": values or {},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/reflection", response_class=HTMLResponse)
    def p_reflection(request: Request):
        c = conn()
        session = at_step(request, c, "reflection")
        if isinstance(session, RedirectResponse):
            return session
        return reflection_page(request, c, session)

    @app.post("/p/reflection")
    async def p_reflection_post(request: Request):
        c = conn()
        session = participant(request, c)
        form = {k: str(v) for k, v in (await request.form()).items()}
        per_record: dict[str, dict[str, str]] = {}
        general: dict[str, str] = {}
        for key, value in form.items():
            kind, _, rest = key.partition(":")
            if kind in ("reason", "use", "origin", "importance"):
                per_record.setdefault(rest, {})[kind] = value
            elif kind == "general":
                general[rest] = value
        try:
            trial.save_reflection(c, session["id"], per_record, general)
        except trial.TrialError as exc:
            # 書いた内容を消さずに，同じ画面で直してもらう．
            return reflection_page(request, c, session, form, str(exc))
        return goto_step(c, session["id"])

    def profile_page(
        request: Request,
        c: sqlite3.Connection,
        session: sqlite3.Row,
        values: dict[str, str] | None = None,
        error: str = "",
    ) -> HTMLResponse:
        response = render(
            request,
            "p_profile.html",
            {
                "questions": trial.profile_questions(c, session["id"]),
                "within": trial.is_within(session),
                "values": values or {},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/profile", response_class=HTMLResponse)
    def p_profile(request: Request):
        c = conn()
        session = at_step(request, c, "profile")
        if isinstance(session, RedirectResponse):
            return session
        return profile_page(request, c, session)

    @app.post("/p/profile")
    async def p_profile_post(request: Request):
        c = conn()
        session = participant(request, c)
        form = {k: str(v) for k, v in (await request.form()).items()}
        try:
            trial.save_profile(c, session["id"], form)
        except trial.TrialError as exc:
            return profile_page(request, c, session, form, str(exc))
        return goto_step(c, session["id"])

    @app.get("/p/done", response_class=HTMLResponse)
    def p_done(request: Request):
        return render(request, "p_done.html", {})

    # --- 研究2：すべての回答が得られた後の，購入検討者への回答の提示（F1） -------------------------

    def feedback_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("fsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return trial.get_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/f", response_class=HTMLResponse)
    def f_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {
            "error": error, "action": "/f", "lead": "回答のご確認",
            "hint": "実験に参加したときの招待コードを入力してください．", "button": "表示する",
        })

    @app.post("/f")
    def f_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = survey.session_by_code(c, code)
        except trial.TrialError as exc:
            return fail("/f", exc)
        response = redirect("/f/survey")
        response.set_cookie("fsid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/f/survey", response_class=HTMLResponse)
    def f_survey(request: Request, error: str = ""):
        c = conn()
        session = feedback_session(request, c)
        if survey.submitted(c, session["id"]):
            return redirect("/f/done")
        try:
            items = survey.show(c, session)
        except survey.SurveyClosed:
            return render(request, "f_survey.html", {"closed": True})
        return render(request, "f_survey.html", {"items": items, "choices": survey.JUDGMENTS, "error": error})

    @app.post("/f/survey")
    async def f_survey_post(request: Request):
        c = conn()
        session = feedback_session(request, c)
        form = await request.form()
        values = {k[2:]: str(v) for k, v in form.items() if k.startswith("j_")}
        try:
            survey.save(c, session, values)
        except survey.SurveyClosed:
            return redirect("/f/survey")
        except trial.TrialError as exc:
            return fail("/f/survey", exc)
        return redirect("/f/done")

    @app.get("/f/done", response_class=HTMLResponse)
    def f_done(request: Request):
        return render(request, "f_survey.html", {"done": True})

    # --- 研究2の第二段階：使用経験者が依頼に答える -------------------------------------------

    ANSWER_URLS = {"conditions": "/a/conditions", "task": "/a/task", "finish": "/a/task", "done": "/a/done"}

    def answer_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("asid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return answer.get_answer_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def answer_goto(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
        return redirect(ANSWER_URLS[answer.answer_step(c, session_id)])

    @app.get("/a", response_class=HTMLResponse)
    def a_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error, "action": "/a", "lead": "使っている人への質問"})

    @app.post("/a")
    def a_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = answer.start_answer_session(c, code)
        except trial.TrialError as exc:
            return fail("/a", exc)
        response = answer_goto(c, session["id"])
        response.set_cookie("asid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/a/conditions", response_class=HTMLResponse)
    def a_conditions(request: Request, error: str = ""):
        c = conn()
        session = answer_session(request, c)
        if session["ended_at"]:
            return redirect("/a/done")
        try:
            form = answer.conditions_form(c, session)
        except trial.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "o_conditions.html",
            {"material": {"name": form["product"]}, "fields": form["fields"], "options": form["options"],
             "current": form["current"], "error": error, "action": "/a/conditions",
             "lead": "使っている人に，購入を考えている人からの質問に答えてもらいます．はじめに，ふだんの使い方を教えてください．"},
        )

    @app.post("/a/conditions")
    async def a_conditions_post(request: Request):
        c = conn()
        session = answer_session(request, c)
        form = await request.form()
        try:
            answer.save_conditions(c, session["id"], {k: str(form.get(k, "")) for k in targets.OWNER_FIELDS})
        except trial.TrialError as exc:
            return fail("/a/conditions", exc)
        return answer_goto(c, session["id"])

    @app.get("/a/task", response_class=HTMLResponse)
    def a_task(request: Request, error: str = ""):
        c = conn()
        session = answer_session(request, c)
        step = answer.answer_step(c, session["id"])
        if step == "conditions" or step == "done":
            return answer_goto(c, session["id"])
        if not answer.brief_done(c, session["id"]):
            # 作業の前に，この画面ですることを示す．質問は指示を読み終えてから出す．
            answer.mark_brief_shown(c, session["id"])
            return render(request, "a_task.html", {"gated": True, "item": None, "error": error})
        items = answer.queue(c, session["id"])
        if not items:
            return render(request, "a_task.html", {"item": None, "error": error, "more": bool(session["participation_id"])})
        current = items[0]
        answer.mark_shown(c, session["id"], current["id"])
        # 使用条件を尋ねない計画（参加者内比較）では，条件の欄を出さない．
        form = (
            answer.conditions_form(c, session)
            if answer.asks_conditions(c, session)
            else {"fields": {}, "options": {}, "current": {}}
        )
        return render(
            request,
            "a_task.html",
            {
                "item": answer.request_view(c, current, session),
                "remaining": len(items),
                "show_product": len(answer.group(c, session["id"])) > 1,
                "cannot_text": answer.CANNOT_ANSWER_TEXT,
                "decline_text": answer.DECLINE_TEXT,
                "fields": form["fields"],
                "options": form["options"],
                "current": form["current"],
                "error": error,
            },
        )

    @app.post("/a/brief")
    def a_brief(request: Request):
        c = conn()
        session = answer_session(request, c)
        answer.complete_brief(c, session["id"])
        return redirect("/a/task")

    @app.post("/a/answer")
    async def a_answer(request: Request):
        c = conn()
        session = answer_session(request, c)
        form = await request.form()
        request_id, outcome = str(form.get("request_id", "")), str(form.get("outcome", "answer"))
        try:
            if outcome == "decline":
                answer.decline(c, session["id"], request_id)
            else:
                answer.save_answer(
                    c,
                    session["id"],
                    request_id,
                    gate="unknown" if outcome == "cannot" else "can",
                    choice=str(form.get("choice", "")) if outcome != "cannot" else "",
                    number=str(form.get("number", "")) if outcome != "cannot" else "",
                    text=str(form.get("text", "")) if outcome != "cannot" else "",
                    conditions={k: str(form.get(k, "")) for k in targets.OWNER_FIELDS},
                )
        except trial.TrialError as exc:
            return fail("/a/task", exc)
        return redirect("/a/task")

    @app.post("/a/finish")
    def a_finish(request: Request):
        c = conn()
        session = answer_session(request, c)
        answer.finish(c, session["id"])
        return redirect("/a/done")

    @app.get("/a/done", response_class=HTMLResponse)
    def a_done(request: Request):
        c = conn()
        session_id = request.cookies.get("asid")
        row = c.execute("SELECT participation_id FROM answer_session WHERE id = ?", (session_id or "",)).fetchone()
        if row is not None and row["participation_id"]:
            return redirect("/u/next")  # まとめた参加では，次の部分へ進む
        return render(request, "p_done.html", {})

    @app.get("/research/experiments/{experiment_id}/requests.csv")
    def research_requests_csv(request: Request, experiment_id: str):
        guard(request)
        rows = answer.request_rows(conn(), experiment_id)
        columns = [
            "request_id", "session_id", "method", "slot_ord", "record_kind", "reaction", "target",
            "lack_types", "cases", "forms", "origin", "inference", "candidates", "chosen", "text", "options",
        ]
        return csv_response(columns, rows, "requests.csv")

    def within_csv(request: Request, experiment_id: str, name: str) -> Response:
        guard(request)
        try:
            columns, rows = scoring.table(conn(), experiment_id, name)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        return csv_response(columns, rows, f"{name}.csv")

    @app.get("/research/experiments/{experiment_id}/question-sheet.csv")
    def research_question_sheet(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "question-sheet")

    @app.get("/research/experiments/{experiment_id}/answer-sheet.csv")
    def research_answer_sheet(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "answer-sheet")

    @app.get("/research/experiments/{experiment_id}/mapping-sheet-1.csv")
    def research_mapping_sheet_1(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-sheet-1")

    @app.get("/research/experiments/{experiment_id}/mapping-sheet-2.csv")
    def research_mapping_sheet_2(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-sheet-2")

    @app.get("/research/experiments/{experiment_id}/mapping-final.csv")
    def research_mapping_final(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-final")

    @app.get("/research/experiments/{experiment_id}/mapping.csv")
    def research_mapping_table(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping")

    def within_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            return within_csv(request, experiment_id, name)

        return route

    for _name in ("rubric", "answer-sheet-1", "answer-sheet-2", "answer-final", "answer-scores", "adequacy-sheet",
                  "adequacy", "feedback", *study2.TABLES, *regeneration.TABLES):
        app.get(f"/research/experiments/{{experiment_id}}/{_name}.csv")(within_csv_route(_name))

    @app.get("/research/experiments/{experiment_id}/frames.csv")
    def research_frames(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "frames")

    @app.get("/research/experiments/{experiment_id}/phases.csv")
    def research_phases(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "phases")

    @app.get("/research/experiments/{experiment_id}/answers.csv")
    def research_answers_csv(request: Request, experiment_id: str):
        guard(request)
        return csv_response(answer.ANSWER_COLUMNS, answer.answer_rows(conn(), experiment_id), "answers.csv")

    # --- 研究1：使用経験者（第一段階） ------------------------------------------------

    OWNER_URLS = {"conditions": "/o/conditions", "task": "/o/task", "reflection": "/o/reflection", "done": "/o/done"}

    def owner_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("osid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return owner.get_owner_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def owner_goto(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
        return redirect(OWNER_URLS[owner.owner_step(c, session_id)])

    def owner_at(request: Request, c: sqlite3.Connection, step: str) -> sqlite3.Row | RedirectResponse:
        session = owner_session(request, c)
        if owner.owner_step(c, session["id"]) != step:
            return owner_goto(c, session["id"])
        return session

    @app.get("/o", response_class=HTMLResponse)
    def o_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error, "action": "/o", "lead": "使用経験についての調査"})

    @app.post("/o")
    def o_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = owner.start_owner_session(c, code)
        except trial.TrialError as exc:
            return fail("/o", exc)
        response = owner_goto(c, session["id"])
        response.set_cookie("osid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/o/conditions", response_class=HTMLResponse)
    def o_conditions(request: Request, error: str = ""):
        c = conn()
        session = owner_session(request, c)
        if owner.owner_step(c, session["id"]) not in ("conditions", "task"):
            return owner_goto(c, session["id"])
        page = owner.owner_page(c, session)
        return render(
            request,
            "o_conditions.html",
            {
                "material": page["material"],
                "fields": owner.CONDITION_FIELDS if owner.collects_conditions(page["plan"]) else {},
                "options": page["plan"]["conditions"],
                "current": owner.base_condition(c, session["id"]) or {},
                "usage_questions": page["usage_questions"],
                "usage_answers": owner.usage_answers(c, session["id"]),
                "profile_questions": owner.PROFILE_QUESTIONS,
                "profile": owner.owner_profile(c, session["id"]) or {},
                "error": error,
            },
        )

    @app.post("/o/conditions")
    async def o_conditions_post(request: Request):
        c = conn()
        session = owner_session(request, c)
        form = await request.form()
        values = {key: str(form.get(key, "")) for key in owner.CONDITION_FIELDS}
        page = owner.owner_page(c, session)
        responses = {q["key"]: str(form.get(f"usage:{q['key']}", "")) for q in page["usage_questions"]}
        profile = {key: str(form.get(key, "")) for key in owner.PROFILE_QUESTIONS}
        try:
            owner.save_conditions(c, session["id"], values, usage_responses=responses, profile=profile)
        except trial.TrialError as exc:
            return render(request, "o_conditions.html", {
                "material": page["material"],
                "fields": owner.CONDITION_FIELDS if owner.collects_conditions(page["plan"]) else {},
                "options": page["plan"]["conditions"], "current": values,
                "usage_questions": page["usage_questions"], "usage_answers": responses,
                "profile_questions": owner.PROFILE_QUESTIONS, "profile": profile, "error": str(exc),
            })
        return owner_goto(c, session["id"])

    @app.get("/o/task", response_class=HTMLResponse)
    def o_task(request: Request, error: str = ""):
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        owner.mark_brief_shown(c, session["id"])
        page = owner.owner_page(c, session)
        review_topic = owner.active_review_topics(c, session["id"]) if page["target_unit"] == "mention" else {}
        reactions = owner.current_reactions(c, session["id"])
        base = owner.base_condition(c, session["id"]) or {}
        per_span = owner.sentence_conditions(c, session["id"])
        return render(
            request,
            "o_task.html",
            {
                "gated": not owner.brief_done(c, session["id"]),
                "method": session["method"],
                "page": page,
                "reactions": reactions,
                "notes": owner.current_notes(c, session["id"]),
                "review_topics": trial.review_topics(page),
                "review_topic": review_topic,
                "pieces": trial.mention_pieces(page, review_topic) if page["target_unit"] == "mention" else {},
                "unwritten_topic": owner.active_unwritten_topic(c, session["id"]),
                "other_topic": owner.OTHER_TOPIC,
                "answered": owner.answered_spans(c, session),
                "generic": trial.REACTIONS,
                "comment_max": owner.COMMENT_MAX_CHARS,
                "conditions": {sid: per_span.get(sid, base) for sid in page["sentence_text"]},
                "changed": {sid for sid, values in per_span.items() if values != base},
                "base": base,
                "fields": owner.CONDITION_FIELDS if owner.collects_conditions(page["plan"]) else {},
                "options": page["plan"]["conditions"],
                "choice_stem": owner.CHOICE_STEM,
                "choices": {
                    mid: owner.choice_options(page, session["id"], mid) for mid in page["mentions"]
                } if page["has_choices"] else {},
                "error": error,
            },
        )

    def owner_action(request: Request, anchor: str, action) -> RedirectResponse:
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        try:
            action(c, session["id"])
        except trial.TrialError as exc:
            return fail("/o/task", exc, "input")
        return redirect(f"/o/task#{anchor}")

    @app.post("/o/task/generic")
    def o_generic(request: Request, span_id: str = Form(...), reaction: str = Form(...), on: int = Form(...)):
        return owner_action(
            request, f"m-{span_id}", lambda c, sid: owner.set_generic_reaction(c, sid, span_id, reaction, bool(on))
        )

    @app.post("/o/task/review-topic")
    def o_review_topic(request: Request, review: str = Form(...), topic: str = Form(default="")):
        return owner_action(request, f"rv-{review}", lambda c, sid: owner.set_review_topic(c, sid, review, topic))

    @app.post("/o/task/unwritten-topic")
    def o_unwritten_topic(request: Request, topic: str = Form(default="")):
        return owner_action(request, "unwritten", lambda c, sid: owner.set_unwritten_topic(c, sid, topic))

    @app.post("/o/task/unwritten")
    def o_unwritten(request: Request, topic: str = Form(...), text: str = Form(default="")):
        return owner_action(request, "unwritten", lambda c, sid: owner.add_unwritten(c, sid, topic, text))

    @app.post("/o/task/unwritten/remove")
    def o_unwritten_remove(request: Request, record_id: str = Form(...)):
        return owner_action(request, "unwritten", lambda c, sid: owner.remove_unwritten(c, sid, record_id))

    @app.post("/o/task/brief")
    def o_brief(request: Request):
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        owner.complete_brief(c, session["id"])
        return redirect("/o/task#product")

    @app.post("/o/task/reaction")
    def o_reaction(
        request: Request,
        span_id: str = Form(...),
        choice: str = Form(default=""),
        period: str = Form(default=""),
        scene: str = Form(default=""),
        usage: str = Form(default=""),
        clear: int = Form(default=0),
    ):
        c = conn()
        session = owner_session(request, c)
        try:
            if clear:
                owner.save_choice(c, session["id"], span_id, "")
            else:
                if not choice:
                    raise trial.TrialError("あなたの経験に近いものを選んでください")
                values = {"period": period, "scene": scene, "usage": usage}
                owner.save_choice(
                    c, session["id"], span_id, choice, condition=values if any(values.values()) else None,
                )
        except trial.TrialError as exc:
            return fail("/o/task", exc, "input")
        return redirect(f"/o/task#m-{span_id}")

    @app.post("/o/task/confirm")
    def o_confirm(request: Request):
        c = conn()
        session = owner_session(request, c)
        try:
            owner.confirm_owner_task(c, session["id"])
        except trial.TrialError as exc:
            return fail("/o/task", exc)
        return owner_goto(c, session["id"])

    @app.get("/o/reflection", response_class=HTMLResponse)
    def o_reflection(request: Request, error: str = ""):
        c = conn()
        session = owner_at(request, c, "reflection")
        if isinstance(session, RedirectResponse):
            return session
        return render(
            request,
            "o_reflection.html",
            {"questions": owner.REFLECTION_QUESTIONS, "max_chars": owner.REFLECTION_MAX_CHARS, "error": error},
        )

    @app.post("/o/reflection")
    async def o_reflection_post(request: Request):
        c = conn()
        session = owner_session(request, c)
        form = await request.form()
        values = {k: str(form.get(k, "")) for k in owner.REFLECTION_QUESTIONS}
        try:
            owner.save_owner_reflection(c, session["id"], values)
        except trial.TrialError as exc:
            return fail("/o/reflection", exc)
        return owner_goto(c, session["id"])

    @app.get("/o/done", response_class=HTMLResponse)
    def o_done(request: Request):
        c = conn()
        session_id = request.cookies.get("osid")
        row = c.execute("SELECT participation_id FROM owner_session WHERE id = ?", (session_id or "",)).fetchone()
        if row is not None and row["participation_id"]:
            return redirect("/u/next")  # まとめた参加では，次の商品か次の部分へ進む
        return render(request, "p_done.html", {})

    # --- 使用経験者の1回の参加（研究1と研究2の回答をまとめたもの） ------------------------------

    def participation_of(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        participation_id = request.cookies.get("usid")
        if not participation_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return participation.get(c, participation_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/u", response_class=HTMLResponse)
    def u_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error, "action": "/u", "lead": "使用経験についての調査"})

    @app.post("/u")
    def u_start_post(code: str = Form(...)):
        c = conn()
        try:
            started = participation.start(c, code)
        except trial.TrialError as exc:
            return fail("/u", exc)
        response = redirect("/u/next")
        response.set_cookie("usid", started["id"], httponly=True, samesite="lax")
        return response

    @app.get("/u/next")
    def u_next(request: Request):
        """いまの段階の画面へ送る．研究1と研究2の画面は，商品ごとのセッションを Cookie に入れて使う."""
        c = conn()
        current = participation.step(c, participation_of(request, c)["id"])
        if current["step"] == "profile":
            return redirect("/u/profile")
        if current["step"] == "owner":
            response = owner_goto(c, current["session_id"])
            response.set_cookie("osid", current["session_id"], httponly=True, samesite="lax")
            return response
        if current["step"] == "answer":
            response = answer_goto(c, current["session_id"])
            response.set_cookie("asid", current["session_id"], httponly=True, samesite="lax")
            return response
        return redirect("/u/done")

    def u_profile_page(request: Request, c: sqlite3.Connection, pid: str, values: dict[str, str], error: str = "") -> HTMLResponse:
        form = participation.profile_form(c, pid)
        return render(request, "u_profile.html", {**form, "values": values, "error": error})

    @app.get("/u/profile", response_class=HTMLResponse)
    def u_profile(request: Request, error: str = ""):
        c = conn()
        pid = participation_of(request, c)["id"]
        if participation.step(c, pid)["step"] != "profile":
            return redirect("/u/next")
        return u_profile_page(request, c, pid, {}, error)

    @app.post("/u/profile")
    async def u_profile_post(request: Request):
        c = conn()
        pid = participation_of(request, c)["id"]
        values = {k: str(v) for k, v in (await request.form()).items()}
        try:
            participation.save_profile(c, pid, values)
        except trial.TrialError as exc:
            return u_profile_page(request, c, pid, values, str(exc))
        return redirect("/u/next")

    @app.get("/u/done", response_class=HTMLResponse)
    def u_done(request: Request):
        return render(request, "p_done.html", {})

    # --- 研究1：購入検討者による当てはまりの判断（第二段階） ------------------------------------

    def judge_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("jsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return owner.get_judge_session(c, session_id)
        except trial.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    JUDGE_URLS = {"intro": "/j/intro", "task": "/j/task", "done": "/j/done"}

    @app.get("/j", response_class=HTMLResponse)
    def j_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error, "action": "/j", "lead": "レビューの読み取りについての調査"})

    @app.post("/j")
    def j_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = owner.start_judge_session(c, code)
        except trial.TrialError as exc:
            return fail("/j", exc)
        response = redirect(JUDGE_URLS[owner.judge_step(c, session["id"])])
        response.set_cookie("jsid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/j/intro", response_class=HTMLResponse)
    def j_intro(request: Request):
        c = conn()
        session = judge_session(request, c)
        if owner.judge_step(c, session["id"]) != "intro":
            return redirect(JUDGE_URLS[owner.judge_step(c, session["id"])])
        return render(request, "j_intro.html", {"display": session["display"]})

    @app.post("/j/intro")
    def j_intro_post(request: Request):
        c = conn()
        session = judge_session(request, c)
        owner.complete_judge_intro(c, session["id"])
        return redirect(JUDGE_URLS[owner.judge_step(c, session["id"])])

    @app.get("/j/task", response_class=HTMLResponse)
    def j_task(request: Request, error: str = ""):
        c = conn()
        session = judge_session(request, c)
        if owner.judge_step(c, session["id"]) != "task":
            return redirect(JUDGE_URLS[owner.judge_step(c, session["id"])])
        view = owner.judge_view(c, session)
        return render(
            request,
            "j_task.html",
            {
                "view": view,
                "answers": owner.ANSWERS,
                "confidence": owner.CONFIDENCE,
                "consistency": owner.CONSISTENCY,
                "error": error,
            },
        )

    @app.post("/j/task")
    async def j_task_post(request: Request):
        c = conn()
        session = judge_session(request, c)
        form = await request.form()
        view = owner.judge_view(c, session)
        answers = {}
        for t in view["targets"]:
            answer = str(form.get(f"answer:{t['span_id']}", ""))
            confidence = str(form.get(f"confidence:{t['span_id']}", ""))
            if answer or confidence:
                answers[t["span_id"]] = (answer, int(confidence) if confidence.isdigit() else 0)
        try:
            owner.save_judgements(c, session["id"], answers)
        except trial.TrialError as exc:
            return fail("/j/task", exc)
        return redirect(JUDGE_URLS[owner.judge_step(c, session["id"])])

    @app.get("/j/done", response_class=HTMLResponse)
    def j_done(request: Request):
        return render(request, "p_done.html", {})

    # --- 研究1の研究者の画面と書き出し ---------------------------------------------

    def csv_response(columns: list[str], rows: list[dict[str, Any]], filename: str) -> Response:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(k) is None else row.get(k) for k in columns])
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    @app.get("/research/owner/{experiment_id}", response_class=HTMLResponse)
    def research_owner(request: Request, experiment_id: str, bootstrap: int = 200, error: str = "", done: str = ""):
        guard(request)
        c = conn()
        try:
            plan = owner.owner_plan(c, experiment_id)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        page = owner._page_from_snapshot(c, plan["snapshot_id"])
        closed = trial.closed_at(c, experiment_id, "owner")
        states = _invite_states(c, "owner_invite", "owner_session", experiment_id)
        owners = _tally(states)
        a1_ready = page["target_unit"] == "mention"
        a1 = owner.a1_analysis(c, experiment_id) if a1_ready else None
        posted = owner.posted_agreement(c, plan["material_id"])
        legacy = bool(plan["conditions"])
        steps = [
            _step("plan", "計画を確認する", "表示するレビューと対象の言及を，招待の作成前に確認します．", "done"),
            _step("invite", "使用経験者を招待する", "商品の使用経験者に招待コードを配布します．",
                  "done" if closed or owners["invites"] else "now"),
            _step("run", "実施状況を確認する", "完了した人数と，使用確認の回答を確認します．",
                  "done" if closed else ("now" if owners["invites"] else "todo")),
            _step("close-owner", "受付を締め切る", "予定の人数がそろったら締め切ります．これで実験の実施は完了です．",
                  "done" if closed else ("now" if owners["finished"] else "todo")),
            _step("posted", "投稿済みのレビューを集計する",
                  "対象の言及ごとに，その言及を含まないレビューの同じ商品属性の記述を筆者が判定します．2週間以上あけて，"
                  "1回目を伏せて順序を改めた2回目の判定表で判定し直し，食い違いを決め直します．"
                  if posted["mode"] == "single" else
                  "以前の記録：対象の言及ごとに，ほかのレビューの同じトピックの記述を2名が抽出・判定し，取り込みます．",
                  "done" if posted["pairs"] and not posted["pending"] else ("now" if closed else "todo")),
            _step("analyze", "A1を分析する", "締め切った後に，同じ経験をしたと回答した人の割合，投稿済みのレビューの集計との差，"
                  "情報が得られた記述箇所の割合を確認します．",
                  "now" if closed else "todo"),
        ]
        return render(
            request,
            "research_owner.html",
            {
                "plan": plan,
                "page": page,
                "facts": study1_facts(c, plan, page, owners, closed),
                "steps": steps,
                "closed": closed,
                "owners": owners,
                "status": "完了" if closed else "受付中",
                "a1": a1,
                "a1_tables": list(study1.TABLES),
                "posted": posted,
                "posted_parts": pass_parts(posted) if posted["mode"] == "single" else [],
                "legacy": legacy,
                "groups": owner.group_counts(c, experiment_id) if legacy else {},
                "sessions": owner.owner_session_rows(c, experiment_id),
                "h1": owner.h1_analysis(c, experiment_id, bootstrap=max(0, min(bootstrap, 2000))) if legacy else None,
                "sentence_text": page["sentence_text"],
                "criteria": owner.CRITERIA,
                "relations": owner.INVITE_RELATIONS,
                "profile_questions": owner.PROFILE_QUESTIONS,
                **combined_options(c, plan),
                "judges": [j for j in owner.judge_experiments(c) if j["owner_experiment_id"] == experiment_id],
                "error": error,
                "done": done,
            },
        )

    def combined_options(c: sqlite3.Connection, plan: dict[str, Any]) -> dict[str, Any]:
        """研究1と研究2をまとめた招待で選べる，研究2の計画（参加者内比較でこの商品を含む）と，もう一方の商品の研究1の計画."""
        answer_plans = []
        for e in trial.trial_experiments(c):
            p = trial.plan(c, e["id"])
            if p["ui"]["design"] == "within" and plan["material_id"] in {s["material_id"] for s in p["slots"]}:
                answer_plans.append({"id": e["id"], "name": e["name"], "counts": participation.invite_counts(c, e["id"])})
        other_plans = [
            {"id": e["id"], "name": e["name"]}
            for e in owner.owner_experiments(c)
            if e["material_id"] != plan["material_id"] and not owner.owner_plan(c, e["id"])["conditions"]
        ]
        return {"answer_plans": answer_plans, "other_owner_plans": other_plans, "order_labels": participation.ORDER_LABELS_JA}

    @app.post("/research/owner/{experiment_id}/invites", response_class=HTMLResponse)
    def research_owner_invites(
        request: Request, experiment_id: str, count: str = Form(default="1"), label: str = Form(default=""),
        route: str = Form(default=""), relation: str = Form(default=""),
        answer_experiment: str = Form(default=""), other_owner: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            n = _count(count)
            if not route.strip() or relation not in owner.INVITE_RELATIONS:
                raise trial.TrialError("募集の経路と，筆者との関係の有無を記入してください")
            if answer_experiment:
                # 研究1と研究2の回答をまとめた参加（B1）．研究1と研究2の順は半数ずつになるよう決める．
                created = participation.create_invites(
                    c, answer_experiment, [experiment_id, other_owner], n,
                    label=label.strip(), route=route, relation=relation,
                )
            else:
                created = [
                    {"code": owner.create_owner_invite(c, experiment_id, label=label.strip(), route=route, relation=relation),
                     "study_order": ""}
                    for _ in range(n)
                ]
        except trial.TrialError as exc:
            return back(f"/research/owner/{experiment_id}", error=str(exc), anchor="invite")
        plan = owner.owner_plan(c, experiment_id)
        rows = [{"番号": f"{k}", "招待コード": item["code"],
                 "入口": "/u" if answer_experiment else "/o",
                 "順": participation.ORDER_LABELS_JA.get(item["study_order"], "研究1だけ"),
                 "募集の経路": route.strip(),
                 "筆者との関係": owner.INVITE_RELATIONS[relation], "メモ": label.strip() or "—"}
                for k, item in enumerate(created, 1)]
        return render(request, "research_invites.html",
                      {"title": "使用経験者の招待", "back": f"/research/owner/{experiment_id}#invite",
                       "name": plan["name"], "rows": rows,
                       "lead": "商品の使用経験者に配布してください．入口が /u の招待では，参加者の記録を一度だけ回答し，"
                               "研究1の記述への回答と研究2の質問への回答を，表の順で続けて行います．"
                       if answer_experiment else "商品の使用経験者に配布してください．"})

    @app.post("/research/owner/{experiment_id}/close")
    def research_owner_close(
        request: Request, experiment_id: str, role: str = Form(default="owner"),
        note: str = Form(default=""), confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        owner.owner_plan(c, experiment_id)
        error = close_role(c, experiment_id, role, note, confirm, ("owner",))
        return back(f"/research/owner/{experiment_id}", error=error,
                    done="" if error else "使用経験者の受付を締め切りました", anchor="close-owner")

    @app.post("/research/owner/{experiment_id}/posted")
    def research_owner_posted(
        request: Request, experiment_id: str, coder: str = Form(default=""),
        pass_: str = Form(default="", alias="pass"), file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        plan = owner.owner_plan(c, experiment_id)
        try:
            if pass_:
                saved = owner.import_posted_pass(c, plan["material_id"], pass_, read_upload(file))
                message = f"{'決め直し' if pass_ == 'final' else pass_ + '回目の判定'}を{saved}件取り込みました"
            else:
                saved = owner.import_posted(c, plan["material_id"], read_upload(file), coder=coder.strip())
                message = f"{coder.strip()}さんの判定を{saved}件取り込みました"
        except (trial.TrialError, ValueError, KeyError) as exc:
            return back(f"/research/owner/{experiment_id}", error=f"取り込めませんでした：{exc}", anchor="posted")
        return back(f"/research/owner/{experiment_id}", done=message, anchor="posted")

    def posted_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            guard(request)
            c = conn()
            try:
                columns, rows = owner.posted_table(c, owner.owner_plan(c, experiment_id)["material_id"], name)
            except trial.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            return csv_response(columns, rows, f"{name}.csv")

        return route

    for _name in owner.POSTED_TABLES:
        app.get(f"/research/owner/{{experiment_id}}/{_name}.csv")(posted_csv_route(_name))

    def a1_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            guard(request)
            c = conn()
            try:
                columns, rows = study1.table(owner.a1_analysis(c, experiment_id), name)
            except trial.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            return csv_response(columns, rows, f"{name}.csv")

        return route

    for _name in study1.TABLES:
        app.get(f"/research/owner/{{experiment_id}}/{_name}.csv")(a1_csv_route(_name))

    @app.get("/research/owner/{experiment_id}/sessions.csv")
    def research_owner_sessions_csv(request: Request, experiment_id: str):
        guard(request)
        rows = [{**r, "usage_answers": db.jdump(r["usage_answers"])}
                for r in owner.owner_session_rows(conn(), experiment_id)]
        return csv_response(
            ["session_id", "participation_id", "study_order", "method", "group", "stratum", "finished", "task_sec",
             "reactions", "route", "relation", *owner.PROFILE_QUESTIONS, "usage_answers"],
            rows, "owner-sessions.csv",
        )

    @app.get("/research/owner/{experiment_id}/reactions.csv")
    def research_owner_csv(request: Request, experiment_id: str):
        guard(request)
        rows = [
            {**r, "depends": " ".join(r["depends"])} for r in owner.owner_rows(conn(), experiment_id, finished_only=False)
        ]
        columns = [
            "session_id", "group", "span_id", "consistency", "choice", "choice_order", "depends", "condition_changed",
            *[f"condition_{f}" for f in owner.CONDITION_FIELDS], "match_value",
        ]
        return csv_response(columns, rows, "owner-reactions.csv")

    @app.get("/research/judge/{experiment_id}", response_class=HTMLResponse)
    def research_judge(request: Request, experiment_id: str, error: str = "", done: str = ""):
        guard(request)
        c = conn()
        try:
            summary = owner.judge_summary(c, experiment_id)
        except trial.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        states = _invite_states(c, "judge_invite", "judge_session", experiment_id)
        closed = trial.closed_at(c, experiment_id, "judge")
        return render(request, "research_judge.html", {
            "summary": summary, "plan": owner.judge_plan(c, experiment_id), "closed": closed,
            "judges": _tally(states), "status": "完了" if closed else "受付中", "error": error, "done": done,
        })

    @app.post("/research/judge/{experiment_id}/close")
    def research_judge_close(
        request: Request, experiment_id: str, role: str = Form(default="judge"),
        note: str = Form(default=""), confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        owner.judge_plan(c, experiment_id)
        error = close_role(c, experiment_id, role, note, confirm, ("judge",))
        return back(f"/research/judge/{experiment_id}", error=error,
                    done="" if error else "受付を締め切りました", anchor="close-judge")

    @app.get("/research/judge/{experiment_id}/judgements.csv")
    def research_judge_csv(request: Request, experiment_id: str):
        guard(request)
        columns = [
            "session_id", "display", "situation", "span_id", "answer", "confidence",
            "reference", "reference_n", "reference_share", "agree",
        ]
        return csv_response(columns, owner.judge_rows(conn(), experiment_id), "judgements.csv")

    return app
