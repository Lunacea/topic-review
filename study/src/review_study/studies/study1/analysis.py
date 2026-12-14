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
  （記述の内容を表す文を選んだ回答 ÷ 二つの文のどちらかを選んだ回答）の95%区間を，使用経験者と記述箇所の
  二元のクラスタに頑健な分散（Cameron, Gelbach and Miller の V = V_使用経験者 + V_記述箇所 − V_両方の組．
  stats.cluster_robust_ols で切片だけの回帰．次元ごとに G/(G−1)・(N−1)/(N−K) の補正）と，自由度
  min(使用経験者の数, 記述箇所の数) − 1 の t 分布で求め，0〜1に収める．分散が負になれば二つの一元の分散の
  大きいほうに置き換え，置き換えたこと（fallback）を示す．記述箇所ごとの区間は Wilson のまま

使用経験者は，研究1と研究2の回答をまとめた参加（participation）ではその参加を一人とし，両商品の回答を
同じ人の回答として扱う．単独の招待ではセッションを一人とする．
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

from review_study.analysis import stats
from review_study.core.errors import TrialError
from review_study.participants import participation
from review_study.privacy import withdrawal
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study1 import service as owner

ORDER_LABELS = {**participation.ORDER_LABELS_JA, "": "研究1だけ"}
"""研究1と研究2の順．空は研究2の回答とまとめていない単独の招待."""

MIN_ANSWERS = 1
"""回答で情報が得られたとする回答の件数（「経験していない・覚えていない」を除く）．投稿済みのレビューと同じ1件（D85(2)）."""


def _sessions(conn: sqlite3.Connection, experiment_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT s.*, p.study_order FROM owner_session s LEFT JOIN participation p ON p.id = s.participation_id "
            f"WHERE s.experiment_id = ? AND s.method = 'role' AND s.ended_at IS NOT NULL AND {withdrawal.owner_clause('s')} "
            "ORDER BY s.started_at",
            (experiment_id,),
        )
    )


def responses(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答1件ごとの行（使用経験者 × 採用した記述箇所）．終えたセッションの最後の選択を使う."""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    out = []
    for s in _sessions(conn, experiment_id):
        profile = owner.owner_profile(conn, s["id"]) or {}
        for mention_id, r in owner.current_reactions(conn, s["id"]).items():
            if mention_id not in page["mentions"]:
                continue
            out.append(
                {
                    "experiment_id": experiment_id,
                    "owner_id": s["participation_id"] or s["id"],
                    "owner_session_id": s["id"],
                    "study_order": s["study_order"] or "",
                    "mention_id": mention_id,
                    "mention_key": page["mentions"][mention_id]["key"],
                    "consistency": r["consistency"],
                    "choice": r["choice"],
                    "potential": profile.get("posted_review") == "no",
                }
            )
    return out


def _by_order(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for order in ORDER_LABELS:
        mine = [
            r
            for r in rows
            if r["study_order"] == order and r["consistency"] != "not_experienced"
        ]
        k = sum(r["consistency"] == "consistent" for r in mine)
        out[f"same_{order or 'single'}"] = k
        out[f"answers_{order or 'single'}"] = len(mine)
    return out


def mention_rows(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    min_posted: int = study1_design.A1_MIN_POSTED,
    rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """採用した記述箇所ごとの行．分母は計画で固定した採用した記述箇所のすべて."""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    if page["target_unit"] != "mention":
        raise TrialError("A1は言及を対象にした計画で行う")
    product = conn.execute(
        "SELECT name FROM material WHERE id = ?", (plan["material_id"],)
    ).fetchone()
    posted = study1_posted.posted_consolidated(conn, plan["material_id"])
    rows = responses(conn, experiment_id) if rows is None else rows
    sessions = _sessions(conn, experiment_id)
    potential = [
        s
        for s in sessions
        if (owner.owner_profile(conn, s["id"]) or {}).get("posted_review") == "no"
    ]
    meta = {
        "experiment_id": experiment_id,
        "material_id": plan["material_id"],
        "product": product["name"] if product else "",
        "shown": len(sessions),
        "shown_potential": len(potential),
    }
    return [
        mention_row(
            {
                **meta,
                "mention_id": mention_id,
                "mention_key": m["key"],
                "topic": m["topic"],
            },
            [r for r in rows if r["mention_id"] == mention_id],
            [p["label"] for (mid, _), p in posted.items() if mid == mention_id],
            min_posted=min_posted,
        )
        for mention_id, m in page["mentions"].items()
    ]


def mention_row(
    meta: dict[str, Any],
    mine: list[dict[str, Any]],
    labels: list[str | None],
    *,
    min_posted: int = study1_design.A1_MIN_POSTED,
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
    not_experienced = sum(r["consistency"] == "not_experienced" for r in mine)
    pot = [r for r in mine if r.get("potential")]
    # 回答できた者の割合の分母は，その商品の投稿を終えた実験参加者全員（飛ばしたレビュー要素は回答できなかったものとする）．
    # 集計の外から行を作る場合（shown がない）は，選んだ者（経験していないを含む）を分母にする
    shown = meta.get("shown", answers + not_experienced)
    shown_potential = meta.get("shown_potential", len(pot))
    pot_answers = sum(r["consistency"] != "not_experienced" for r in pot)
    return {
        **meta,
        "reports": answers,
        "consistent": same,
        "inconsistent": opposite,
        "not_experienced": not_experienced,
        "answerable_share": answers / shown if shown else None,
        "potential_responses": len(pot),
        "potential_reports": pot_answers,
        "potential_answerable_share": pot_answers / shown_potential
        if shown_potential
        else None,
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
        "difference": (q - ps["share"])
        if q is not None and ps["share"] is not None
        else None,
        "no_posted_but_answer": int(direct and not posted_available),
        "opposite_any": int(opposite >= 1),
        **_by_order(mine),
    }


def _histogram(values: list[int]) -> dict[int, int]:
    counts = Counter(values)
    return {k: counts[k] for k in sorted(counts)}


POOLED_INTERVAL = (
    "使用経験者と記述箇所の二元のクラスタに頑健な分散（Cameron, Gelbach and Miller）．"
    "t 分布（自由度 min(使用経験者, 記述箇所) − 1）．0〜1に収める"
)


def _pooled(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """回答をまとめた同じ経験の割合と，使用経験者と記述箇所の二元のクラスタに頑健な分散による区間."""
    used = [r for r in rows if r["consistency"] in ("consistent", "inconsistent")]
    k = sum(r["consistency"] == "consistent" for r in used)
    result: dict[str, Any] = {
        "k": k,
        "n": len(used),
        "share": (k / len(used)) if used else None,
        "owners": len({r["owner_id"] for r in used}),
        "mentions": len({r["mention_id"] for r in used}),
        "low": None,
        "high": None,
        "half_width": None,
        "method": "cgm",
        "fallback": False,
    }
    if used:
        fit = stats.cluster_robust_ols(
            [float(r["consistency"] == "consistent") for r in used],
            {},
            {
                "owner": [r["owner_id"] for r in used],
                "mention": [r["mention_id"] for r in used],
            },
        )
        result |= stats.interval_fields(fit)
        if result["low"] is not None:
            result["low"], result["high"] = (
                max(0.0, result["low"]),
                min(1.0, result["high"]),
            )
    return result


def _seconds(start: str, end: str) -> float:
    from datetime import datetime

    def parse(t: str) -> datetime:
        return datetime.fromisoformat(t.replace("Z", "+00:00"))

    return (parse(end) - parse(start)).total_seconds()


def posting_time(
    conn: sqlite3.Connection, session_id: str, mention_ids
) -> float | None:
    """レビュー要素1件あたりの投稿時間（秒．修士論文表13）.

    商品ページを表示した時刻（task_shown）から，最後のレビュー要素に投稿した時刻（現在の選択の最後の行）
    までの時間を，投稿したレビュー要素の件数で割る．「経験していない・覚えていない」も件数に含める．
    """
    shown = owner._event_time(conn, session_id, "task_shown")
    latest: dict[str, sqlite3.Row] = {}
    for row in conn.execute(
        "SELECT span_id, consistency, created_at FROM owner_reaction WHERE session_id = ? ORDER BY rowid",
        (session_id,),
    ):
        latest[row["span_id"]] = row
    done = [r for sid, r in latest.items() if sid in mention_ids and r["consistency"]]
    if not shown or not done:
        return None
    return _seconds(shown, max(r["created_at"] for r in done)) / len(done)


def session_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """セッション（実験参加者 × 商品）ごとの行：投稿時間，潜在的レビュアーか，アンケートの回答."""
    plan = owner.owner_plan(conn, experiment_id)
    mention_ids = set(owner._page_from_snapshot(conn, plan["snapshot_id"])["mentions"])
    out = []
    for s in _sessions(conn, experiment_id):
        profile = owner.owner_profile(conn, s["id"]) or {}
        answers: dict[str, str] = {}
        for r in conn.execute(
            "SELECT question, value FROM owner_answer WHERE session_id = ? ORDER BY rowid",
            (s["id"],),
        ):
            answers[r["question"]] = r["value"]
        out.append(
            {
                "experiment_id": experiment_id,
                "owner_session_id": s["id"],
                "owner_id": s["participation_id"] or s["id"],
                "potential": profile.get("posted_review") == "no",
                "seconds_per_element": posting_time(conn, s["id"], mention_ids),
                **{
                    f"survey_{k}": int(answers[k])
                    if answers.get(k, "").isdigit()
                    else None
                    for k in study1_design.SURVEY_QUESTIONS
                },
                "gender": answers.get("gender", ""),
                "age": int(answers["age"])
                if answers.get("age", "").isdigit()
                else None,
            }
        )
    return out


def criteria(
    answerable_median: float | None, time_median: float | None
) -> dict[str, Any]:
    """事前に定めた2つの基準（修士論文7.5）．閾値が未定（None）なら判定しない."""
    a_min = study1_design.A1_ANSWERABLE_MEDIAN_MIN
    t_max = study1_design.A1_TIME_MEDIAN_MAX_SECONDS
    a_met = (
        None
        if a_min is None or answerable_median is None
        else answerable_median >= a_min
    )
    t_met = None if t_max is None or time_median is None else time_median <= t_max
    return {
        "answerable": {"median": answerable_median, "threshold": a_min, "met": a_met},
        "time": {"median": time_median, "threshold": t_max, "met": t_met},
        "both": None if a_met is None or t_met is None else (a_met and t_met),
    }


def summarize(
    mentions: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    sessions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """記述箇所ごとの行（mention_rows）と回答の行（responses）から，A4の集計を作る.

    sessions（session_rows）を渡すと，投稿時間，潜在的レビュアー，アンケートの集計と判断基準を加える.
    """
    sessions = sessions or []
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
                m["posted_same"] + m["posted_different"] + m["posted_undecidable"] == 0
                for m in mentions
            ),
        },
        "coverage_share": {
            "direct": stats.share(direct, total),
            "posted": stats.share(posted, total),
            "both": stats.share(both, total),
        },
        "main": {
            "no_posted_but_answer": sum(m["no_posted_but_answer"] for m in mentions),
            "opposite_any": sum(m["opposite_any"] for m in mentions),
        },
        "distribution": {
            "same_share": stats.five_numbers([m["same_share"] for m in mentions]),
            "difference": stats.five_numbers([m["difference"] for m in mentions]),
            "posted_n": {
                **stats.five_numbers([m["posted_n"] for m in mentions]),
                "histogram": _histogram([m["posted_n"] for m in mentions]),
            },
            "answers": {
                **stats.five_numbers([m["reports"] for m in mentions]),
                "histogram": _histogram([m["reports"] for m in mentions]),
            },
        },
        "answerable": stats.five_numbers([m["answerable_share"] for m in mentions]),
        "potential": {
            "owners": len({r["owner_id"] for r in rows if r.get("potential")}),
            "sessions": sum(x["potential"] for x in sessions),
            "reports": sum(m["potential_reports"] for m in mentions),
            "answerable": stats.five_numbers(
                [m["potential_answerable_share"] for m in mentions]
            ),
            "by_product": {
                exp: {
                    "owners": len(
                        {
                            r["owner_id"]
                            for r in rows
                            if r.get("potential") and r.get("experiment_id") == exp
                        }
                    ),
                    "reports": sum(
                        m["potential_reports"]
                        for m in mentions
                        if m.get("experiment_id") == exp
                    ),
                }
                for exp in dict.fromkeys(m.get("experiment_id") for m in mentions)
            },
        },
        "time": stats.five_numbers([x["seconds_per_element"] for x in sessions]),
        "survey": {
            k: stats.five_numbers([x[f"survey_{k}"] for x in sessions])
            for k in study1_design.SURVEY_QUESTIONS
        },
        "criteria": criteria(
            stats.five_numbers([m["answerable_share"] for m in mentions])["median"],
            stats.five_numbers([x["seconds_per_element"] for x in sessions])["median"],
        ),
        "pooled": _pooled(rows),
        "by_order": {
            order: {
                "label": label,
                **_pooled([r for r in rows if r["study_order"] == order]),
            }
            for order, label in ORDER_LABELS.items()
        },
        "method": {
            "mention_interval": "Wilson の95%区間",
            "pooled_interval": POOLED_INTERVAL,
            "tests": "行わない（記述的な評価）",
        },
    }


def analyze(
    conn: sqlite3.Connection,
    experiment_ids: list[str],
    *,
    min_posted: int = study1_design.A1_MIN_POSTED,
) -> dict[str, Any]:
    """研究1の計画（商品ごと）をまとめた集計．両商品の計画を渡すと，同じ使用経験者の回答を一人の回答として扱う."""
    if not experiment_ids:
        raise TrialError("研究1の計画を一つ以上指定する")
    rows: list[dict[str, Any]] = []
    mentions: list[dict[str, Any]] = []
    sessions = 0
    excluded = 0
    agreements = {}
    per_session: list[dict[str, Any]] = []
    for experiment_id in experiment_ids:
        mine = responses(conn, experiment_id)
        rows += mine
        per_session += session_rows(conn, experiment_id)
        mentions += mention_rows(conn, experiment_id, min_posted=min_posted, rows=mine)
        sessions += len(_sessions(conn, experiment_id))
        plan = owner.owner_plan(conn, experiment_id)
        excluded += len(
            owner._page_from_snapshot(conn, plan["snapshot_id"])["excluded_mentions"]
        )
        agreements[plan["material_id"]] = study1_posted.posted_agreement(
            conn, plan["material_id"]
        )
    result = summarize(mentions, rows, per_session)
    return {
        "experiment_ids": list(experiment_ids),
        "settings": {
            "min_posted": min_posted,
            "min_answers": MIN_ANSWERS,
            "interval": "cgm",
        },
        "sessions": sessions,
        "mentions_excluded": excluded,
        "posted_agreements": agreements,
        **result,
        "mentions": mentions,
        "responses": rows,
        "session_rows": per_session,
    }


# --- 書き出し ----------------------------------------------------------------------

SUMMARY_COLUMNS = ["key", "label", "value", "k", "n", "low", "high", "note"]
"""集計の表の列．key は指標の名前，label は日本語の名前，value は値（割合は0〜1），k と n は件数と分母，
low と high は95%区間，note は区間の求め方など."""


def summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    total = result["mentions_total"]
    pooled = result["pooled"]
    rows = [
        {
            "key": "mentions_total",
            "label": "対象の記述箇所（採用した言及）",
            "value": total,
            "n": total,
        },
        {"key": "owners", "label": "使用経験者", "value": result["owners"]},
        {
            "key": "pooled_same_share",
            "label": "同じ経験をしたと回答した人の割合（全体）",
            "value": pooled["share"],
            "k": pooled["k"],
            "n": pooled["n"],
            "low": pooled["low"],
            "high": pooled["high"],
            "note": result["method"]["pooled_interval"],
        },
        {
            "key": "not_experienced",
            "label": "「経験していない・覚えていない」を選んだ回答",
            "value": result["not_experienced"],
        },
    ]
    for key, label in (
        ("posted", "情報が得られた記述箇所の割合（投稿済みのレビュー）"),
        ("direct", "情報が得られた記述箇所の割合（この機能で得た回答）"),
        ("both", "情報が得られた記述箇所の割合（両方）"),
    ):
        s = result["coverage_share"][key]
        rows.append(
            {
                "key": f"coverage_{key}",
                "label": label,
                "value": s["share"],
                "k": s["k"],
                "n": s["n"],
                "low": s["low"],
                "high": s["high"],
                "note": "Wilson の95%区間．閾値は両方とも1件以上",
            }
        )
    rows += [
        {
            "key": "no_posted_but_answer",
            "label": "投稿済みのレビューでは得られず，回答では得られた記述箇所の数",
            "value": result["main"]["no_posted_but_answer"],
            "n": total,
        },
        {
            "key": "opposite_any",
            "label": "反対の内容を表す文を選んだ人が一人以上いた記述箇所の数",
            "value": result["main"]["opposite_any"],
            "n": total,
        },
    ]
    if "criteria" in result:
        crit = result["criteria"]
        rows += [
            {
                "key": "answerable_median",
                "label": "回答できた者の割合の中央値（レビュー要素の間）",
                "value": result["answerable"]["median"],
                "n": result["answerable"]["n"],
                "note": f"基準1：{crit['answerable']['threshold']} 以上（未定は None）．判定：{crit['answerable']['met']}",
            },
            {
                "key": "potential_answerable_median",
                "label": "潜在的レビュアーに限った回答できた者の割合の中央値",
                "value": result["potential"]["answerable"]["median"],
                "n": result["potential"]["answerable"]["n"],
            },
            {
                "key": "potential_owners",
                "label": "潜在的レビュアー（対象の商品にレビューを投稿したことがない実験参加者）",
                "value": result["potential"]["owners"],
            },
            {
                "key": "potential_reports",
                "label": "潜在的レビュアーの投稿（「経験していない・覚えていない」を除く）",
                "value": result["potential"]["reports"],
            },
            {
                "key": "time_median",
                "label": "レビュー要素1件あたりの投稿時間の中央値（秒．実験参加者の間）",
                "value": crit["time"]["median"],
                "n": result["time"]["n"],
                "note": f"四分位 {result['time']['q1']}〜{result['time']['q3']}．基準2：{crit['time']['threshold']} 以下．判定：{crit['time']['met']}",
            },
        ]
        for k, label in study1_design.SURVEY_QUESTIONS.items():
            v = result["survey"][k]
            rows.append(
                {
                    "key": f"survey_{k}",
                    "label": f"アンケート：{label}（5段階の中央値）",
                    "value": v["median"],
                    "n": v["n"],
                    "note": f"平均 {v['mean']}",
                }
            )
    for order, v in result["by_order"].items():
        rows.append(
            {
                "key": f"same_share_{order or 'single'}",
                "label": f"同じ経験をしたと回答した人の割合（{v['label']}）",
                "value": v["share"],
                "k": v["k"],
                "n": v["n"],
                "low": v["low"],
                "high": v["high"],
                "note": result["method"]["pooled_interval"],
            }
        )
    return [{c: r.get(c, "") for c in SUMMARY_COLUMNS} for r in rows]


DISTRIBUTION_COLUMNS = [
    "key",
    "label",
    "n",
    "min",
    "q1",
    "median",
    "q3",
    "max",
    "mean",
    "histogram",
]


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
        out.append(
            {
                "key": key,
                "label": label,
                **{k: d[k] for k in ("n", "min", "q1", "median", "q3", "max", "mean")},
                "histogram": " ".join(f"{k}:{v}" for k, v in hist.items())
                if hist
                else "",
            }
        )
    return out


MENTION_COLUMNS = [
    "experiment_id",
    "product",
    "mention_key",
    "topic",
    "consistent",
    "inconsistent",
    "not_experienced",
    "reports",
    "same_share",
    "same_low",
    "same_high",
    "posted_same",
    "posted_different",
    "posted_undecidable",
    "posted_unrelated",
    "posted_pending",
    "posted_n",
    "posted_share",
    "difference",
    "direct_available",
    "posted_available",
    "no_posted_but_answer",
    "opposite_any",
    *(f"{p}_{o or 'single'}" for o in ORDER_LABELS for p in ("same", "answers")),
]

RESPONSE_COLUMNS = [
    "experiment_id",
    "owner_id",
    "owner_session_id",
    "study_order",
    "mention_key",
    "choice",
    "consistency",
]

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
