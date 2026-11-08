"""研究1の集計（表4のA4．修士論文7.4・7.5，D79，D85(2)，D86(5)，D88(2)）.

経験が一致するかを回答する機能で得た回答と，投稿済みのレビューの集計を，採用した記述箇所（言及）ごとに比べる．
検定は行わず，件数と区間を示す記述的な評価とする．

- 同じ経験をしたと回答した人の割合 p：記述箇所ごとに，記述の内容を表す文（content．一致として記録）を
  選んだ人の数 ÷ （記述の内容を表す文か反対の内容を表す文（opposite．不一致）を選んだ人の数）．
  「経験していない・覚えていない」は分母に含めず，人数を別に示す．区間は Wilson の95%区間
- 投稿済みのレビューの集計 q：筆者の確定した判定（2回の判定が一致した値か決め直した値．以前の記録は2名の
  判定）で，同じ経験（same）÷（同じ経験＋異なる経験（different））．判断できない（undecidable）と，
  対象の経験について述べていない（unrelated）は数えない
- 投稿済みのレビューの集計との差 q − p：q がある（同じ経験か異なる経験を述べたレビューが1件以上ある）記述箇所
  だけで求める（回答が1件もない記述箇所は p がないので求めない）
- 情報が得られた記述箇所の割合：投稿済みのレビューでは同じ経験か異なる経験を述べたレビューが，回答では
  「経験していない・覚えていない」を除く回答が，それぞれ1件以上ある記述箇所の割合．二つの情報源の閾値を
  そろえる（D85(2)）．分母は計画で固定した採用した記述箇所のすべて
- 主な結果（7.5）：投稿済みのレビューでは情報が得られず回答では得られた記述箇所の数と，反対の内容を表す文を
  選んだ人が一人以上いた記述箇所の数
- 分布：p，q − p，記述箇所ごとのレビューの件数と回答の件数
- 研究1と研究2の順（研究1が先，研究2が先．単独の招待は「研究1だけ」）で分けた p
- 全体の割合の区間：同じ使用経験者が複数の記述箇所（両商品）に回答しているので，回答をまとめた割合
  （記述の内容を表す文を選んだ回答 ÷ 二つの文のどちらかを選んだ回答）の95%区間を，使用経験者と記述箇所を
  それぞれ独立に復元抽出する二元のクラスタ・ブートストラップ（stats.two_way_bootstrap．反復2,000回，
  種は stats.BOOTSTRAP_SEED，パーセンタイル法）で求める．記述箇所ごとの区間は Wilson のまま

使用経験者は，研究1と研究2の回答をまとめた参加（participation）ではその参加を一人とし，両商品の回答を
同じ人の回答として扱う．単独の招待ではセッションを一人とする．
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

from . import owner, participation, stats
from .trial import TrialError

ORDER_LABELS = {**participation.ORDER_LABELS_JA, "": "研究1だけ"}
"""研究1と研究2の順．空は研究2の回答とまとめていない単独の招待."""

MIN_ANSWERS = 1
"""回答で情報が得られたとする回答の件数（「経験していない・覚えていない」を除く）．投稿済みのレビューと同じ1件（D85(2)）."""


def _sessions(conn: sqlite3.Connection, experiment_id: str) -> list[sqlite3.Row]:
    return list(conn.execute(
        "SELECT s.*, p.study_order FROM owner_session s LEFT JOIN participation p ON p.id = s.participation_id "
        "WHERE s.experiment_id = ? AND s.method = 'role' AND s.ended_at IS NOT NULL ORDER BY s.started_at",
        (experiment_id,),
    ))


def responses(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答1件ごとの行（使用経験者 × 採用した記述箇所）．終えたセッションの最後の選択を使う."""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    out = []
    for s in _sessions(conn, experiment_id):
        for mention_id, r in owner.current_reactions(conn, s["id"]).items():
            if mention_id not in page["mentions"]:
                continue
            out.append({
                "experiment_id": experiment_id,
                "owner_id": s["participation_id"] or s["id"],
                "owner_session_id": s["id"],
                "study_order": s["study_order"] or "",
                "mention_id": mention_id,
                "mention_key": page["mentions"][mention_id]["key"],
                "consistency": r["consistency"],
                "choice": r["choice"],
            })
    return out


def _by_order(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for order in ORDER_LABELS:
        mine = [r for r in rows if r["study_order"] == order and r["consistency"] != "not_experienced"]
        k = sum(r["consistency"] == "consistent" for r in mine)
        out[f"same_{order or 'single'}"] = k
        out[f"answers_{order or 'single'}"] = len(mine)
    return out


def mention_rows(
    conn: sqlite3.Connection, experiment_id: str, *, min_posted: int = owner.A1_MIN_POSTED,
    rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """採用した記述箇所ごとの行．分母は計画で固定した採用した記述箇所のすべて."""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    if page["target_unit"] != "mention":
        raise TrialError("A1は言及を対象にした計画で行う")
    product = conn.execute("SELECT name FROM material WHERE id = ?", (plan["material_id"],)).fetchone()
    posted = owner.posted_consolidated(conn, plan["material_id"])
    rows = responses(conn, experiment_id) if rows is None else rows
    meta = {"experiment_id": experiment_id, "material_id": plan["material_id"], "product": product["name"] if product else ""}
    return [
        mention_row(
            {**meta, "mention_id": mention_id, "mention_key": m["key"], "topic": m["topic"]},
            [r for r in rows if r["mention_id"] == mention_id],
            [p["label"] for (mid, _), p in posted.items() if mid == mention_id],
            min_posted=min_posted,
        )
        for mention_id, m in page["mentions"].items()
    ]


def mention_row(
    meta: dict[str, Any], mine: list[dict[str, Any]], labels: list[str | None], *, min_posted: int = owner.A1_MIN_POSTED
) -> dict[str, Any]:
    """一つの記述箇所の行．mine はその記述箇所への回答（consistency と study_order を持つ），labels は候補の
    レビューごとの確定した判定（same，different，undecidable，unrelated．未確定は None）."""
    same = sum(r["consistency"] == "consistent" for r in mine)
    opposite = sum(r["consistency"] == "inconsistent" for r in mine)
    posted_same = labels.count("same")
    posted_different = labels.count("different")
    posted_n = posted_same + posted_different
    answers = same + opposite
    ps = stats.share(same, answers)
    posted_available = posted_n >= max(1, min_posted)
    q = posted_same / posted_n if posted_available else None
    direct = answers >= MIN_ANSWERS
    return {
        **meta,
        "reports": answers,
        "consistent": same,
        "inconsistent": opposite,
        "not_experienced": sum(r["consistency"] == "not_experienced" for r in mine),
        "same_share": ps["share"],
        "same_low": ps["low"],
        "same_high": ps["high"],
        "direct_available": direct,
        "posted_same": posted_same,
        "posted_different": posted_different,
        "posted_undecidable": labels.count("undecidable"),
        "posted_unrelated": labels.count("unrelated"),
        "posted_pending": labels.count(None),
        "posted_n": posted_n,
        "posted_share": q,
        "posted_available": posted_available,
        "difference": (q - ps["share"]) if q is not None and ps["share"] is not None else None,
        "no_posted_but_answer": int(direct and not posted_available),
        "opposite_any": int(opposite >= 1),
        **_by_order(mine),
    }


def _histogram(values: list[int]) -> dict[int, int]:
    counts = Counter(values)
    return {k: counts[k] for k in sorted(counts)}


def _pooled(rows: list[dict[str, Any]], *, replicates: int, seed: int) -> dict[str, Any]:
    """回答をまとめた同じ経験の割合と，使用経験者と記述箇所の二元のクラスタ・ブートストラップの区間."""
    used = [r for r in rows if r["consistency"] in ("consistent", "inconsistent")]
    k = sum(r["consistency"] == "consistent" for r in used)
    result: dict[str, Any] = {"k": k, "n": len(used), "share": (k / len(used)) if used else None,
                              "owners": len({r["owner_id"] for r in used}),
                              "mentions": len({r["mention_id"] for r in used}), "low": None, "high": None}
    if used:
        y = [int(r["consistency"] == "consistent") for r in used]
        boot = stats.two_way_bootstrap(
            stats.ratio_statistic(y),
            stats.index_of([r["owner_id"] for r in used]),
            stats.index_of([r["mention_id"] for r in used]),
            replicates=replicates, seed=seed,
        )
        result |= {"low": boot["low"], "high": boot["high"], "bootstrap": boot}
    return result


def summarize(
    mentions: list[dict[str, Any]], rows: list[dict[str, Any]], *,
    replicates: int = stats.BOOTSTRAP_REPLICATES, seed: int = stats.BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """記述箇所ごとの行（mention_rows）と回答の行（responses）から，A4の集計を作る."""
    total = len(mentions)
    direct = sum(m["direct_available"] for m in mentions)
    posted = sum(m["posted_available"] for m in mentions)
    both = sum(m["direct_available"] and m["posted_available"] for m in mentions)
    return {
        "mentions_total": total,
        "owners": len({r["owner_id"] for r in rows}),
        "answers": sum(m["reports"] for m in mentions),
        "not_experienced": sum(m["not_experienced"] for m in mentions),
        "coverage": {
            "direct": direct,
            "posted": posted,
            "both": both,
            "posted_no_mention": sum(
                m["posted_same"] + m["posted_different"] + m["posted_undecidable"] == 0 for m in mentions),
        },
        "coverage_share": {"direct": stats.share(direct, total), "posted": stats.share(posted, total),
                           "both": stats.share(both, total)},
        "main": {
            "no_posted_but_answer": sum(m["no_posted_but_answer"] for m in mentions),
            "opposite_any": sum(m["opposite_any"] for m in mentions),
        },
        "distribution": {
            "same_share": stats.five_numbers([m["same_share"] for m in mentions]),
            "difference": stats.five_numbers([m["difference"] for m in mentions]),
            "posted_n": {**stats.five_numbers([m["posted_n"] for m in mentions]),
                         "histogram": _histogram([m["posted_n"] for m in mentions])},
            "answers": {**stats.five_numbers([m["reports"] for m in mentions]),
                        "histogram": _histogram([m["reports"] for m in mentions])},
        },
        "pooled": _pooled(rows, replicates=replicates, seed=seed),
        "by_order": {
            order: {"label": label, **_pooled([r for r in rows if r["study_order"] == order],
                                              replicates=replicates, seed=seed)}
            for order, label in ORDER_LABELS.items()
        },
        "method": {
            "mention_interval": "Wilson の95%区間",
            "pooled_interval": (
                f"使用経験者と記述箇所を独立に復元抽出する二元のクラスタ・ブートストラップ（{replicates}回，"
                f"種 {seed}，パーセンタイル法）"
            ),
            "tests": "行わない（記述的な評価）",
        },
    }


def analyze(
    conn: sqlite3.Connection, experiment_ids: list[str], *, min_posted: int = owner.A1_MIN_POSTED,
    replicates: int = stats.BOOTSTRAP_REPLICATES, seed: int = stats.BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """研究1の計画（商品ごと）をまとめた集計．両商品の計画を渡すと，同じ使用経験者の回答を一人の回答として扱う."""
    if not experiment_ids:
        raise TrialError("研究1の計画を一つ以上指定する")
    rows: list[dict[str, Any]] = []
    mentions: list[dict[str, Any]] = []
    sessions = 0
    excluded = 0
    agreements = {}
    for experiment_id in experiment_ids:
        mine = responses(conn, experiment_id)
        rows += mine
        mentions += mention_rows(conn, experiment_id, min_posted=min_posted, rows=mine)
        sessions += len(_sessions(conn, experiment_id))
        plan = owner.owner_plan(conn, experiment_id)
        excluded += len(owner._page_from_snapshot(conn, plan["snapshot_id"])["excluded_mentions"])
        agreements[plan["material_id"]] = owner.posted_agreement(conn, plan["material_id"])
    result = summarize(mentions, rows, replicates=replicates, seed=seed)
    return {
        "experiment_ids": list(experiment_ids),
        "settings": {"min_posted": min_posted, "min_answers": MIN_ANSWERS, "replicates": replicates, "seed": seed},
        "sessions": sessions,
        "mentions_excluded": excluded,
        "posted_agreements": agreements,
        **result,
        "mentions": mentions,
        "responses": rows,
    }


# --- 書き出し ----------------------------------------------------------------------

SUMMARY_COLUMNS = ["key", "label", "value", "k", "n", "low", "high", "note"]
"""集計の表の列．key は指標の名前，label は日本語の名前，value は値（割合は0〜1），k と n は件数と分母，
low と high は95%区間，note は区間の求め方など."""


def summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    total = result["mentions_total"]
    pooled = result["pooled"]
    rows = [
        {"key": "mentions_total", "label": "対象の記述箇所（採用した言及）", "value": total, "n": total},
        {"key": "owners", "label": "使用経験者", "value": result["owners"]},
        {"key": "pooled_same_share", "label": "同じ経験をしたと回答した人の割合（全体）", "value": pooled["share"],
         "k": pooled["k"], "n": pooled["n"], "low": pooled["low"], "high": pooled["high"],
         "note": result["method"]["pooled_interval"]},
        {"key": "not_experienced", "label": "「経験していない・覚えていない」を選んだ回答", "value": result["not_experienced"]},
    ]
    for key, label in (("posted", "情報が得られた記述箇所の割合（投稿済みのレビュー）"),
                       ("direct", "情報が得られた記述箇所の割合（この機能で得た回答）"),
                       ("both", "情報が得られた記述箇所の割合（両方）")):
        s = result["coverage_share"][key]
        rows.append({"key": f"coverage_{key}", "label": label, "value": s["share"], "k": s["k"], "n": s["n"],
                     "low": s["low"], "high": s["high"], "note": "Wilson の95%区間．閾値は両方とも1件以上"})
    rows += [
        {"key": "no_posted_but_answer", "label": "投稿済みのレビューでは得られず，回答では得られた記述箇所の数",
         "value": result["main"]["no_posted_but_answer"], "n": total},
        {"key": "opposite_any", "label": "反対の内容を表す文を選んだ人が一人以上いた記述箇所の数",
         "value": result["main"]["opposite_any"], "n": total},
    ]
    for order, v in result["by_order"].items():
        rows.append({"key": f"same_share_{order or 'single'}", "label": f"同じ経験をしたと回答した人の割合（{v['label']}）",
                     "value": v["share"], "k": v["k"], "n": v["n"], "low": v["low"], "high": v["high"],
                     "note": result["method"]["pooled_interval"]})
    return [{c: r.get(c, "") for c in SUMMARY_COLUMNS} for r in rows]


DISTRIBUTION_COLUMNS = ["key", "label", "n", "min", "q1", "median", "q3", "max", "mean", "histogram"]


def distribution_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    labels = {
        "same_share": "同じ経験をしたと回答した人の割合（記述箇所の間の分布）",
        "difference": "投稿済みのレビューの集計との差（q − p）",
        "posted_n": "記述箇所ごとのレビューの件数（同じ経験か異なる経験）",
        "answers": "記述箇所ごとの回答の件数（「経験していない・覚えていない」を除く）",
    }
    out = []
    for key, label in labels.items():
        d = result["distribution"][key]
        hist = d.get("histogram")
        out.append({"key": key, "label": label, **{k: d[k] for k in ("n", "min", "q1", "median", "q3", "max", "mean")},
                    "histogram": " ".join(f"{k}:{v}" for k, v in hist.items()) if hist else ""})
    return out


MENTION_COLUMNS = [
    "experiment_id", "product", "mention_key", "topic", "consistent", "inconsistent", "not_experienced", "reports",
    "same_share", "same_low", "same_high", "posted_same", "posted_different", "posted_undecidable", "posted_unrelated",
    "posted_pending", "posted_n", "posted_share", "difference", "direct_available", "posted_available",
    "no_posted_but_answer", "opposite_any",
    *(f"{p}_{o or 'single'}" for o in ORDER_LABELS for p in ("same", "answers")),
]

RESPONSE_COLUMNS = ["experiment_id", "owner_id", "owner_session_id", "study_order", "mention_key", "choice", "consistency"]

TABLES = {
    "a1-mentions": (lambda r: r["mentions"], MENTION_COLUMNS),
    "a1-summary": (summary_rows, SUMMARY_COLUMNS),
    "a1-distribution": (distribution_rows, DISTRIBUTION_COLUMNS),
    "a1-responses": (lambda r: r["responses"], RESPONSE_COLUMNS),
}
"""研究1の集計の表．画面（/research/owner/<exp>/<名前>.csv）と CLI（study owner a1 --table）で共通に使う."""


def table(result: dict[str, Any], name: str) -> tuple[list[str], list[dict[str, Any]]]:
    if name not in TABLES:
        raise TrialError(f"表の名前は {', '.join(TABLES)} のいずれか")
    rows_of, columns = TABLES[name]
    return columns, rows_of(result)
