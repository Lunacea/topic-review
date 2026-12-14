"""研究者の画面の表示と表の共通処理．"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import sqlite3
from typing import Any

from fastapi import UploadFile
from fastapi.responses import Response

from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.materials.ingest import product_info_text_from_row
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial


def _invite_states(
    c: sqlite3.Connection, table: str, session_table: str, experiment_id: str
) -> list[dict[str, Any]]:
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


def study2_facts(
    c: sqlite3.Connection,
    ov: dict[str, Any],
    frames: list[dict[str, Any]] | None = None,
) -> dict[str, list[str]]:
    """研究の設計の各列に添える，この実験の値."""
    plan, closed, b = ov["plan"], ov["closed"], ov["buyers"]
    facts: dict[str, list[str]] = {
        "functions": [],
        "subjects": [],
        "dataset": [],
        "analysis": [],
    }
    if ov["within"]:
        facts["functions"].append(
            "条件："
            + "，".join(
                study2_design.CONDITION_LABELS_JA[x] for x in study2_design.CONDITIONS
            )
        )
    else:
        facts["functions"].append(
            "方式："
            + "，".join(
                study2_design.METHOD_LABELS_JA.get(a["method"], a["method"])
                for a in plan["arms"]
                if a["enabled"]
            )
        )
    facts["functions"].append(
        f"候補 {plan['ui'].get('candidates', '—')}件，生成の試行 {plan['ui'].get('attempts', '—')}回（未確定，Q07）"
    )
    facts["subjects"].append(
        f"購入検討者：完了 {b['finished']}人，実施中 {b['active']}人"
    )
    if ov["within"]:
        done = c.execute(
            "SELECT COUNT(*) AS n FROM answer_session WHERE experiment_id = ? AND ended_at IS NOT NULL",
            (plan["experiment"]["id"],),
        ).fetchone()["n"]
        facts["subjects"].append(f"使用経験者：完了 {done}人")
        coders = sorted(
            {
                r["coder"]
                for r in c.execute(
                    "SELECT DISTINCT coder FROM score WHERE experiment_id = ? AND coder != ?",
                    (plan["experiment"]["id"], scoring.CONSENSUS),
                )
            }
        )
        facts["subjects"].append(
            "採点者：" + ("，".join(coders) if coders else "取り込みなし")
        )
    for slot in plan["slots"]:
        reviews = c.execute(
            "SELECT COUNT(*) AS n FROM document WHERE material_id = ? AND kind = 'review' AND scope = ''",
            (slot["material_id"],),
        ).fetchone()["n"]
        kinds: dict[str, int] = {}
        for n in slot["scenario"]["needs"]:
            kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
        short = {"insufficient": "不足", "unwritten": "記述なし", "answered": "対照"}
        parts = "，".join(
            f"{short.get(k, k)} {kinds[k]}"
            for k in ("insufficient", "unwritten", "answered")
            if kinds.get(k)
        )
        facts["dataset"].append(
            f"商品{slot['ord'] + 1}：レビュー {reviews}件，質問内容 {sum(kinds.values())}件（{parts}）"
        )
    if frames is not None:
        facts["dataset"].append(
            f"回答枠：{sum(f['status'] not in ('not_started', 'incomplete') for f in frames)}件（H3の分母）"
        )
    facts["analysis"].append(
        "H4："
        + (
            "表示中（購入検討者は締め切り済み）"
            if closed["buyer"]
            else "購入検討者を締め切ると表示する"
        )
    )
    if ov["within"]:
        facts["analysis"].append(
            "H3："
            + (
                "表示中（使用経験者は締め切り済み）"
                if closed["answer"]
                else "使用経験者を締め切ると表示する"
            )
        )
    return facts


def study1_facts(
    c: sqlite3.Connection,
    plan: dict[str, Any],
    page: dict[str, Any],
    owners: dict[str, int],
    closed: str | None,
) -> dict[str, list[str]]:
    reviews = len(page["reviews"])
    coders = sorted(
        {
            r["coder"]
            for r in c.execute(
                "SELECT DISTINCT coder FROM posted_judgment WHERE material_id = ? AND coder != ?",
                (plan["material_id"], study1_posted.POSTED_CONSENSUS),
            )
        }
    )
    return {
        "functions": [
            "使用条件：" + ("質問する（旧案）" if plan["conditions"] else "質問しない")
        ],
        "subjects": [
            f"使用経験者：完了 {owners['finished']}人，実施中 {owners['active']}人",
            "判定者：" + ("，".join(coders) if coders else "取り込みなし"),
        ],
        "dataset": [f"レビュー {reviews}件，対象の言及 {len(page['mentions'])}件"],
        "analysis": [
            "A1："
            + (
                "表示中（締め切り済み）" if closed else "使用経験者を締め切ると表示する"
            ),
            "情報が得られたとする件数：回答，投稿済みのレビューとも1件以上（D85(2)）",
        ],
    }


def trial_overview(c: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """研究2の実験の受付の状態と，購入検討者の進み具合."""
    plan = study2_planning.plan(c, experiment_id)
    within = plan["ui"]["design"] == "within"
    closed = {
        r: core_recruitment.closed_at(c, experiment_id, r) for r in ("buyer", "answer")
    }
    invites = _invite_states(c, "trial_invite", "trial_session", experiment_id)
    if within:
        status = (
            "完了"
            if closed["buyer"] and closed["answer"]
            else ("購入検討者を締め切り済み" if closed["buyer"] else "受付中")
        )
    else:
        status = "完了" if closed["buyer"] else "受付中"
    return {
        "plan": plan,
        "within": within,
        "closed": closed,
        "invites": invites,
        "buyers": _tally(invites),
        "status": status,
    }


def _experiment_sessions(
    c: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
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


def frame_parts(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for f in frames:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    return [
        {"label": label, "value": counts.get(k, 0), "tone": tone}
        for k, (label, tone) in FRAME_STATUS_JA.items()
        if counts.get(k)
    ]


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
    pair = study2_design.WITHIN_PAIR
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for conds in (pair, pair[::-1]):
        for first in (0, 1):
            label = " → ".join(study2_design.CONDITION_LABELS_JA[x] for x in conds)
            out[("→".join(conds), first)] = {
                "conditions": label,
                "first": ORDER_LABELS[first],
                "invites": 0,
                "finished": 0,
            }
    for i in invites:
        key = ("→".join(json.loads(i["conditions"] or "[]")), i["first_slot"])
        if i["grp"] == study2_design.WITHIN_GROUP and key in out:
            out[key]["invites"] += 1
            out[key]["finished"] += i["state"] == "finished"
    return list(out.values())


def _step(id_: str, title: str, does: str, state: str) -> dict[str, str]:
    return {"id": id_, "title": title, "does": does, "state": state}


def close_role(
    c: sqlite3.Connection,
    experiment_id: str,
    role: str,
    note: str,
    confirm: str,
    allowed: tuple[str, ...],
) -> str:
    """締め切りを記録する．戻り値は画面に出す失敗の文（成功なら空）."""
    if role not in allowed:
        return "この実験では締め切れない対象です"
    if confirm != "1":
        return "締め切ることを確認したら，確認の欄に印を付けてください"
    try:
        core_recruitment.close_recruitment(c, experiment_id, role, note)
    except core_errors.TrialError as exc:
        return str(exc)
    return ""


def read_upload(file: UploadFile) -> list[dict[str, Any]]:
    raw = file.file.read().decode("utf-8-sig")
    if (file.filename or "").endswith(".json"):
        data = json.loads(raw)
        return list(data if isinstance(data, list) else data.get("rows", []))
    return list(csv.DictReader(io.StringIO(raw)))


def _methods_for(
    c: sqlite3.Connection, experiment_id: str, include_all: bool
) -> list[str] | None:
    return (
        [a["method"] for a in study2_planning.arms(c, experiment_id)]
        if include_all
        else None
    )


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
    return {
        "name": row["name"],
        "info": product_info_text_from_row(row),
        "reviews": reviews,
    }


def csv_response(
    columns: list[str], rows: list[dict[str, Any]], filename: str
) -> Response:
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


def _seeded_order(items: list[Any], seed_text: str) -> list[Any]:
    """評価者ごとに決まった順に入れ替える．読み込み直しても変わらない."""
    seed = int(
        hashlib.blake2b(seed_text.encode("utf-8"), digest_size=8).hexdigest(), 16
    )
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
        raise core_errors.TrialError("数は整数で入力してください") from exc
    if not 1 <= n <= limit:
        raise core_errors.TrialError(f"数は1から{limit}までにしてください")
    return n
