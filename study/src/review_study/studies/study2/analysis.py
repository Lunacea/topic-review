"""研究2の分析（表4のG1．修士論文8.4・8.5，D80，D86，D87，D92(3)．S10.8）.

提案の方式（role）と自由記述（free_text）を，購入検討者ごとに1商品ずつ使う参加者内比較で比べる．

作成時間（条件(1)）
  完了した課題（終了のボタンで終えた課題）の，商品ページの表示から終了までの時間を対数にする．
  両方式の課題を完了した購入検討者について d = log t(提案) − log t(自由記述) を求め，
  提案の方式の商品と順序（±1）で最小二乗法により回帰する（D95）．切片の両側t検定（5%）を行う．
  商品・順序を調整できない割り付けでは判定不能とする．片方だけ完了した課題の時間は主検定に含めず，
  方式ごとの完了件数と，分析に使えた対の数を示す．未完了の課題を制限時間に置き換えた同じ分析も行い，
  両方で有意に短い場合に条件(1)を満たす．混合効果モデルと同じ分析とは扱わない．

必要な情報が得られた割合（条件(2)）
  知りたい情報（回答枠）ごとに，回答の採点の確定値が「必須情報をすべて含む」なら成功とする．質問なし，回答できない，
  辞退，一部だけ，必須情報を含まない回答は失敗．割り付け漏れと回収漏れ（筆者の手続きの漏れ）は欠測として分母から
  除き，方式ごとの件数と理由を示す．未完了の課題（記録がなくても制限時間を過ぎた課題を含む）の知りたい情報も，
  制限時間までに確定した質問で判定する．実施中の課題の知りたい情報は数えず，件数を示す．
  採点などが未確定の知りたい情報は数えず，件数を示す．差（提案 − 自由記述）は，知りたい情報ごとの成功（0か1）を
  提案の方式の指示変数で回帰した係数と同じである．その95%区間は，購入検討者と使用経験者の二元のクラスタに頑健な
  分散（Cameron, Gelbach and Miller の V = V_購入検討者 + V_使用経験者 − V_両方の組．stats.cluster_robust_ols．
  次元ごとに G/(G−1)・(N−1)/(N−K) の補正）で，自由度 min(購入検討者の数, 使用経験者の数) − 1 の t 分布で求める．
  分散が負になれば二つの一元の分散の大きいほうに置き換え，置き換えたこと（fallback）を示す．回答が得られていない
  知りたい情報（質問なし，欠測）は，使用経験者の次元で一つだけのクラスタとする（他の知りたい情報と相関しない）．
  条件(2)は区間の下限が許容幅（−10ポイント）を上回るときに満たす．
  欠測の扱いを変えた四つの感度分析（両方式の欠測を失敗，両方式を成功，提案を失敗・自由記述を成功，その逆）と，
  一部の回答を成功とする分析，完了した課題に限る分析を併記する．

知りたい情報1件あたりの回答時間（条件(3)）
  課題ごとに，その課題の知りたい情報に回した質問の回答時間（回答できない・回答しないを含む．一つの質問は一度だけ）を
  合計し，その課題の知りたい情報の件数で割る．質問のない知りたい情報は0秒で分母に含める．回答時間の記録がない質問と，
  割り付け漏れ・回収漏れの知りたい情報は，同じ方式で観測した質問ごとの回答時間の平均で補う（補った件数を示す）．
  方式ごとに課題の値を平均し，差（提案 − 自由記述）の95%区間を，必要な情報が得られた割合と同じ二元のクラスタに
  頑健な分散で求める．差は，知りたい情報ごとに割り当てた秒数を提案の方式の指示変数で，重み 1/（課題の知りたい情報の
  件数）の最小二乗法で回帰した係数と同じであり，その推定関数を購入検討者，使用経験者，両方の組で合計する．
  条件(3)は区間の上限が許容幅（30秒）を下回るときに満たす．感度分析として，提案の方式の欠測を
  両方式で観測した最大の回答時間で補う分析を併記する．

判断：三つの条件をすべて満たせば「改善を確認」，そうでなければ「方式全体の改善は確定できなかった」．

補助指標：質問の適切さ（必要な情報と条件を表す質問が一つ以上確定した知りたい情報の割合．最初の質問か後から
確定した質問だけか），購入検討者本人の評価（回答を示し判断を回収できた知りたい情報で「得られた」の割合．示した件数と
回収した件数．筆者の採点との一致は本人の「一部だけ」と「得られなかった」をまとめて比べる），使用経験者が研究1を
先に行ったか後に行ったかで分けた必要な情報が得られた割合と回答時間．
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from collections import Counter
from typing import Any

from review_study.analysis import stats, time_model
from review_study.core import db
from review_study.core.errors import TrialError
from review_study.participants import participation
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scoring

METHODS = study2_design.WITHIN_PAIR
METHOD_LABELS = {"role": "提案の方式", "free_text": "自由記述"}
ALPHA = 0.05
MARGIN_INFO = -0.10
"""必要な情報が得られた割合の差（提案 − 自由記述）の許容幅（D87，Q05）."""
MARGIN_BURDEN = 30.0
"""知りたい情報1件あたりの回答時間の差の許容幅（秒．D87，Q22）."""

FINAL = ("success", "partial", "answer_none", "unable", "declined", "no_question")
"""判定が確定した知りたい情報の状態（scoring.FRAME_STATUS_JA のキー）．success だけが成功."""
MISSING = scoring.FRAME_MISSING
UNDETERMINED = ("pending", "question_unscored", "unmapped", "answer_unscored")
OUTSIDE = ("not_started", "incomplete")
ANSWERED = ("success", "partial", "answer_none", "unable", "declined")
"""使用経験者に質問を示し，結果（回答した・回答できない・回答しない）を記録した状態."""
TIMED_RESULT = (*ANSWERED, "answer_unscored")
"""採点待ちでも，記録済みの回答時間と回答者は負担の分析で使う．"""

FAILURE_LABELS = {
    "no_question": "質問が作成されなかった",
    "unable": "回答できないと回答された",
    "declined": "回答を辞退された",
    "partial": "必須情報の一部だけが回答された",
    "answer_none": "必須情報を含まない回答だった",
}
MISSING_LABELS = {
    "not_assigned": "欠測：割り付けの漏れ",
    "not_collected": "欠測：回収の漏れ",
    "withheld": "欠測：個人の情報を含むため示さなかった",
}
START_LABELS = {"passage": "記述箇所", "attribute": "商品属性"}
ORDER_LABELS = {**participation.ORDER_LABELS_JA, "": "単独の招待"}

SENSITIVITY_LABELS = {
    "missing_fail": "両方式の欠測を失敗とする",
    "missing_success": "両方式の欠測を成功とする",
    "role_fail_free_success": "提案の方式の欠測を失敗，自由記述の欠測を成功とする",
    "role_success_free_fail": "提案の方式の欠測を成功，自由記述の欠測を失敗とする",
    "partial_ok": "一部だけの回答を成功とする",
    "completed_only": "完了した課題に限る",
}
"""必要な情報が得られた割合の感度分析．最初の四つは欠測の扱い（研究2の分析計画の測定の規則）."""

DECISION_LABELS = {True: "改善を確認", False: "方式全体の改善は確定できなかった"}
CONDITION_LABELS = {True: "満たす", False: "満たさない", None: "判定できない"}


# --- 記録から分析の行を作る ------------------------------------------------------------


def task_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """購入検討者 × 方式（課題）ごとの行（scoring.phase_rows から）."""
    return [
        {
            "buyer": r["session_id"],
            "seq": r["seq"],
            "condition": r["condition"],
            "phase": r["phase"],
            "slot_ord": r["slot_ord"],
            "product": r["product"],
            "status": r["task_status"],
            "end": r["end"],
            "task_sec": r["task_sec"],
            "questions": r["questions"],
        }
        for r in scoring.phase_rows(conn, experiment_id)
    ]


def _request_starts(conn: sqlite3.Connection, experiment_id: str) -> dict[str, str]:
    """依頼 → 質問の起点（passage＝記述箇所，attribute＝商品属性）．提案の方式の記録の最初の生成で決める."""
    starts: dict[str, str] = {}
    for e in conn.execute(
        "SELECT e.payload FROM trial_event e JOIN trial_session s ON s.id = e.session_id "
        "WHERE s.experiment_id = ? AND e.name = 'generation' ORDER BY e.rowid",
        (experiment_id,),
    ):
        payload = db.jload(e["payload"], {})
        if payload.get("record_id"):
            starts.setdefault(payload["record_id"], payload.get("start") or "passage")
    out = {}
    for r in conn.execute(
        "SELECT r.id, r.record_id, rec.kind FROM request r JOIN trial_record rec ON rec.id = r.record_id "
        "JOIN trial_session s ON s.id = r.session_id WHERE s.experiment_id = ?",
        (experiment_id,),
    ):
        fallback = (
            "attribute"
            if r["kind"] == "topic"
            else ("" if r["kind"] == "free_text" else "passage")
        )
        out[r["id"]] = starts.get(r["record_id"], fallback)
    return out


def frame_analysis_rows(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """知りたい情報（回答枠）ごとの分析の行.

    buyer は購入検討者のセッション，owner は回答した使用経験者（研究1と研究2をまとめた参加ではその参加，単独の
    招待では回答のセッション．回答がなければ空），seconds はその質問の回答時間（質問を示してから結果を記録する
    まで），start は提案の方式の質問の起点，task_status は課題の状態．
    """
    tasks = {
        (r["session_id"], r["phase"]): r
        for r in scoring.phase_rows(conn, experiment_id)
    }
    sessions = {
        r["id"]: r
        for r in conn.execute(
            "SELECT s.id, s.participation_id, p.study_order FROM answer_session s "
            "LEFT JOIN participation p ON p.id = s.participation_id WHERE s.experiment_id = ?",
            (experiment_id,),
        )
    }
    seconds: dict[str, Any] = {}
    for a in answer.answer_rows(conn, experiment_id):
        seconds.setdefault(a["request_id"], a["seconds"])
    starts = _request_starts(conn, experiment_id)
    out = []
    for f in scoring.frame_rows(conn, experiment_id):
        s = sessions.get(f["owner_session_id"])
        answered = f["status"] in TIMED_RESULT
        task = tasks.get((f["session_id"], f["phase"]))
        out.append(
            {
                "frame_id": f["frame_id"],
                "buyer": f["session_id"],
                "seq": f["seq"],
                "condition": f["condition"],
                "phase": f["phase"],
                "slot_ord": f["slot_ord"],
                "product": f["product"],
                "need_key": f["need_key"],
                "need_kind": f["need_kind"],
                "status": f["status"],
                "success": f["success"],
                "task_status": task["task_status"] if task else "",
                "request_id": f["request_id"],
                "start": starts.get(f["request_id"], "")
                if f["request_id"] and f["condition"] == "role"
                else "",
                "owner": ((s["participation_id"] or s["id"]) if s else "")
                if answered
                else "",
                "study_order": (s["study_order"] or "") if s and answered else "",
                "seconds": seconds.get(f["request_id"]) if answered else None,
            }
        )
    return out


# --- 作成時間（条件(1)） -----------------------------------------------------------


def _buyer_differences(
    tasks: list[dict[str, Any]], *, censor_at: float | None
) -> list[dict[str, Any]]:
    """購入検討者ごとの d = log t(提案) − log t(自由記述) と，提案の方式の商品（s）と順（r）の±1の符号.

    censor_at が None なら完了した課題だけを使う．値があれば，未完了の課題（制限時間で終えた課題．記録がなくても
    制限時間を過ぎた課題を含む）の時間を censor_at 秒に置き換える．実施中の課題は使わない．
    """
    by: dict[str, dict[str, dict[str, Any]]] = {}
    for t in tasks:
        by.setdefault(t["buyer"], {})[t["condition"]] = t
    out = []
    for buyer, pair in by.items():
        if set(pair) != set(METHODS):
            continue
        times = {}
        for method, t in pair.items():
            if t["status"] == "completed" and t["task_sec"]:
                times[method] = float(t["task_sec"])
            elif censor_at is not None and t["status"] == "time_limit":
                times[method] = float(censor_at)
        if len(times) != 2 or min(times.values()) <= 0:
            continue
        role = pair["role"]
        out.append(
            {
                "buyer": buyer,
                "seq": role.get("seq", ""),
                "role_sec": times["role"],
                "free_text_sec": times["free_text"],
                "d": math.log(times["role"]) - math.log(times["free_text"]),
                "role_product": 1 if role["slot_ord"] == 1 else -1,
                "role_later": 1 if role["phase"] == 2 else -1,
                "censored": int(any(pair[m]["status"] != "completed" for m in METHODS)),
            }
        )
    return out


def method_effect(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """購入検討者内の対数時間の差を，商品と順序で調整する（D95）．"""
    return time_model.effect(
        [r["d"] for r in rows],
        [r["role_product"] for r in rows],
        [r["role_later"] for r in rows],
    )


def time_analysis(tasks: list[dict[str, Any]], time_limit_sec: float) -> dict[str, Any]:
    """作成時間の分析．方式ごとの完了率と質問の件数，主な分析と打ち切りの感度分析，条件(1)."""
    per: dict[str, Any] = {}
    for method in METHODS:
        mine = [t for t in tasks if t["condition"] == method]
        started = [t for t in mine if t["status"] not in ("not_started", "in_progress")]
        completed = [t for t in started if t["status"] == "completed"]
        times = [t["task_sec"] for t in completed if t["task_sec"] is not None]
        per[method] = {
            "started": len(started),
            "in_progress": sum(t["status"] == "in_progress" for t in mine),
            "completed": stats.share(len(completed), len(started)),
            "incomplete": dict(
                Counter(t["status"] for t in started if t["status"] != "completed")
            ),
            "questions_total": sum(t["questions"] for t in started),
            "questions_mean": (sum(t["questions"] for t in started) / len(started))
            if started
            else None,
            "questions_completed_mean": (
                sum(t["questions"] for t in completed) / len(completed)
            )
            if completed
            else None,
            "median_sec": statistics.median(times) if times else None,
            "geomean_sec": math.exp(statistics.mean(math.log(x) for x in times))
            if times and min(times) > 0
            else None,
        }
    main_rows = _buyer_differences(tasks, censor_at=None)
    censored_rows = _buyer_differences(tasks, censor_at=time_limit_sec)
    main, censored = method_effect(main_rows), method_effect(censored_rows)
    c1 = (
        None
        if main["significant_shorter"] is None
        or censored["significant_shorter"] is None
        else (main["significant_shorter"] and censored["significant_shorter"])
    )
    return {
        "by_method": per,
        "main": main,
        "censored": censored,
        "time_limit_sec": time_limit_sec,
        "buyers": main_rows,
        "buyers_censored": censored_rows,
        "condition": c1,
        "incomplete_tasks": sum(t["status"] == "time_limit" for t in tasks),
        "in_progress_tasks": sum(t["status"] == "in_progress" for t in tasks),
    }


# --- 必要な情報が得られた割合（条件(2)） -----------------------------------------------


def _info_diff(frames: list[dict[str, Any]], y: list[float]) -> dict[str, Any]:
    """方式ごとの割合と差（提案 − 自由記述）と，購入検討者と使用経験者の二元のクラスタに頑健な分散による区間."""
    role = [f["condition"] == "role" for f in frames]
    shares = {}
    for method in METHODS:
        vals = [v for v, f in zip(y, frames, strict=True) if f["condition"] == method]
        shares[method] = (sum(vals) / len(vals)) if vals else None
    diff = None if None in shares.values() else shares["role"] - shares["free_text"]
    result: dict[str, Any] = {
        "role": shares["role"],
        "free_text": shares["free_text"],
        "difference": diff,
        "low": None,
        "high": None,
        "half_width": None,
        "method": "cgm",
        "fallback": False,
    }
    if diff is not None:
        fit = stats.cluster_robust_ols(
            y,
            {"role": [float(r) for r in role]},
            {
                "buyer": [f["buyer"] for f in frames],
                "owner": [f["owner"] for f in frames],
            },
            target="role",
        )
        result |= stats.interval_fields(fit)
    return result


def _sensitivity_values(
    frames: list[dict[str, Any]], role_missing: int, free_missing: int
) -> list[float]:
    return [
        float(f["status"] == "success")
        if f["status"] in FINAL
        else float(role_missing if f["condition"] == "role" else free_missing)
        for f in frames
    ]


def info_analysis(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """必要な情報が得られた割合．frames は frame_analysis_rows の行."""
    counted = [f for f in frames if f["status"] not in OUTSIDE]
    decided = [f for f in counted if f["status"] in FINAL]
    missing = [f for f in counted if f["status"] in MISSING]
    per: dict[str, Any] = {}
    for method in METHODS:
        mine = [f for f in decided if f["condition"] == method]
        miss = [f for f in missing if f["condition"] == method]
        per[method] = {
            **stats.share(sum(f["status"] == "success" for f in mine), len(mine)),
            "frames": sum(f["condition"] == method for f in counted),
            "missing": len(miss),
            "missing_share": (len(miss) / (len(mine) + len(miss)))
            if mine or miss
            else None,
            "missing_reasons": {
                k: sum(f["status"] == k for f in miss) for k in MISSING
            },
            "failures": {
                k: sum(f["status"] == k for f in mine) for k in FAILURE_LABELS
            },
            "undetermined": sum(
                f["condition"] == method and f["status"] in UNDETERMINED
                for f in counted
            ),
            "outside": sum(
                f["condition"] == method and f["status"] in OUTSIDE for f in frames
            ),
            "in_progress": sum(
                f["condition"] == method and f["task_status"] == "in_progress"
                for f in frames
            ),
            "by_kind": {
                kind: stats.share(
                    sum(
                        f["status"] == "success" for f in mine if f["need_kind"] == kind
                    ),
                    sum(f["need_kind"] == kind for f in mine),
                )
                for kind in study2_design.FRAME_KINDS
            },
        }
    y = [float(f["status"] == "success") for f in decided]
    main = _info_diff(decided, y)
    with_missing = decided + missing
    sensitivity = {}
    for key, role_v, free_v in (
        ("missing_fail", 0, 0),
        ("missing_success", 1, 1),
        ("role_fail_free_success", 0, 1),
        ("role_success_free_fail", 1, 0),
    ):
        sensitivity[key] = _info_diff(
            with_missing, _sensitivity_values(with_missing, role_v, free_v)
        )
    sensitivity["partial_ok"] = _info_diff(
        decided, [float(f["status"] in ("success", "partial")) for f in decided]
    )
    completed = [f for f in decided if f["task_status"] == "completed"]
    sensitivity["completed_only"] = _info_diff(
        completed, [float(f["status"] == "success") for f in completed]
    )
    role_linked = [
        f for f in decided if f["condition"] == "role" and f["status"] != "no_question"
    ]
    starts = {
        start: {
            **stats.share(
                sum(
                    f["status"] == "success" for f in role_linked if f["start"] == start
                ),
                sum(f["start"] == start for f in role_linked),
            )
        }
        for start in START_LABELS
    }
    starts["no_question"] = {
        "n": sum(
            f["condition"] == "role" and f["status"] == "no_question" for f in decided
        )
    }
    condition = None if main["low"] is None else bool(main["low"] > MARGIN_INFO)
    return {
        "by_method": per,
        "main": main,
        "sensitivity": sensitivity,
        "starts": starts,
        "condition": condition,
        "margin": MARGIN_INFO,
        "undetermined": sum(f["status"] in UNDETERMINED for f in counted),
    }


# --- 知りたい情報1件あたりの回答時間（条件(3)） -------------------------------------------


def burden_tasks(
    frames: list[dict[str, Any]], *, impute: dict[str, float]
) -> list[dict[str, Any]]:
    """課題ごとの知りたい情報1件あたりの回答時間．impute は方式 → 欠測を補う秒数.

    frames には，その知りたい情報に割り当てる秒数（contribution）と，補ったか（imputed）を加えて返す．
    """
    by_task: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for f in frames:
        if f["status"] in OUTSIDE:
            continue
        by_task.setdefault((f["buyer"], f["phase"]), []).append(f)
    out = []
    for (buyer, phase), mine in by_task.items():
        seen: set[str] = set()
        total = 0.0
        imputed = 0
        for f in mine:
            if f["status"] == "no_question":
                f["contribution"], f["imputed"] = 0.0, ""
            elif f["request_id"] and f["request_id"] in seen:
                f["contribution"], f["imputed"] = (
                    0.0,
                    "",
                )  # 一つの質問の回答時間は一度だけ数える
            elif f["status"] in TIMED_RESULT and f["seconds"] is not None:
                f["contribution"], f["imputed"] = float(f["seconds"]), ""
            else:
                reason = (
                    "time_not_recorded" if f["status"] in TIMED_RESULT else f["status"]
                )
                f["contribution"], f["imputed"] = impute[f["condition"]], reason
                imputed += 1
            if f["request_id"]:
                seen.add(f["request_id"])
            total += f["contribution"]
        out.append(
            {
                "buyer": buyer,
                "seq": mine[0]["seq"],
                "condition": mine[0]["condition"],
                "phase": phase,
                "product": mine[0]["product"],
                "items": len(mine),
                "total_sec": total,
                "per_item_sec": total / len(mine),
                "imputed": imputed,
            }
        )
    return out


def _burden_estimate(
    frames: list[dict[str, Any]], impute: dict[str, float]
) -> dict[str, Any]:
    """方式ごとの課題の値の平均と差（提案 − 自由記述），購入検討者と使用経験者の二元のクラスタに頑健な分散による区間.

    差は，知りたい情報ごとの秒数（contribution）を提案の方式の指示変数で，重み 1/（課題の知りたい情報の件数）の
    最小二乗法で回帰した係数に等しい（重みつきの平均が課題の値の平均になる）．
    """
    frames = [dict(f) for f in frames]
    tasks = burden_tasks(frames, impute=impute)
    used = [f for f in frames if f["status"] not in OUTSIDE]
    means = {}
    for method in METHODS:
        vals = [t["per_item_sec"] for t in tasks if t["condition"] == method]
        means[method] = (sum(vals) / len(vals)) if vals else None
    diff = None if None in means.values() else means["role"] - means["free_text"]
    result: dict[str, Any] = {
        "role": means["role"],
        "free_text": means["free_text"],
        "difference": diff,
        "low": None,
        "high": None,
        "half_width": None,
        "method": "cgm",
        "fallback": False,
        "tasks": tasks,
        "frames": used,
    }
    if diff is None:
        return result
    items = Counter((f["buyer"], f["phase"]) for f in used)
    fit = stats.cluster_robust_ols(
        [f["contribution"] for f in used],
        {"role": [float(f["condition"] == "role") for f in used]},
        {"buyer": [f["buyer"] for f in used], "owner": [f["owner"] for f in used]},
        target="role",
        weights=[1.0 / items[(f["buyer"], f["phase"])] for f in used],
    )
    return result | stats.interval_fields(fit)


def burden_analysis(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """知りたい情報1件あたりの回答時間．欠測は同じ方式の質問ごとの回答時間の平均で補う."""
    observed: dict[str, list[float]] = {m: [] for m in METHODS}
    seen: set[str] = set()
    for f in frames:
        if (
            f["status"] in TIMED_RESULT
            and f["seconds"] is not None
            and f["request_id"] not in seen
        ):
            observed[f["condition"]].append(float(f["seconds"]))
            seen.add(f["request_id"])
    every = [x for v in observed.values() for x in v]
    if not every and any(f["status"] not in (*OUTSIDE, "no_question") for f in frames):
        return {
            "role": None,
            "free_text": None,
            "difference": None,
            "low": None,
            "high": None,
            "half_width": None,
            "method": "cgm",
            "fallback": False,
            "condition": None,
            "margin": MARGIN_BURDEN,
            "by_method": {},
            "impute": {},
            "sensitivity": None,
            "tasks": [],
            "frames": [],
        }
    mean_all = sum(every) / len(every) if every else 0.0
    impute = {m: (sum(v) / len(v)) if v else mean_all for m, v in observed.items()}
    main = _burden_estimate(frames, impute)
    maximum = max(every) if every else 0.0
    sensitivity = _burden_estimate(
        frames, {"role": maximum, "free_text": impute["free_text"]}
    )
    by_method = {}
    for method in METHODS:
        mine = [f for f in main["frames"] if f["condition"] == method]
        by_method[method] = {
            "mean": main[method],
            "tasks": sum(t["condition"] == method for t in main["tasks"]),
            "questions_timed": len(observed[method]),
            "question_mean_sec": impute[method] if observed[method] else None,
            "imputed": dict(Counter(f["imputed"] for f in mine if f["imputed"])),
        }
    condition = None if main["high"] is None else bool(main["high"] < MARGIN_BURDEN)
    return {
        **{
            k: main[k]
            for k in (
                "role",
                "free_text",
                "difference",
                "low",
                "high",
                "half_width",
                "method",
                "fallback",
            )
        },
        "interval": main.get("interval"),
        "condition": condition,
        "margin": MARGIN_BURDEN,
        "by_method": by_method,
        "impute": impute,
        "sensitivity": {
            k: sensitivity[k]
            for k in (
                "role",
                "free_text",
                "difference",
                "low",
                "high",
                "half_width",
                "method",
                "fallback",
            )
        }
        | {
            "role_imputed_with": maximum,
            "condition": None
            if sensitivity["high"] is None
            else bool(sensitivity["high"] < MARGIN_BURDEN),
        },
        "tasks": main["tasks"],
        "frames": main["frames"],
    }


# --- 判断 --------------------------------------------------------------------------


def decide(c1: bool | None, c2: bool | None, c3: bool | None) -> dict[str, Any]:
    """三つの条件による判断．すべて満たした（True）ときだけ改善を確認とする．判定できない条件（None）は満たさない扱い."""
    conditions = {"time": c1, "information": c2, "burden": c3}
    improved = all(v is True for v in conditions.values())
    return {
        "conditions": conditions,
        "improved": improved,
        "label": DECISION_LABELS[improved],
        "undetermined": [k for k, v in conditions.items() if v is None],
    }


# --- 補助指標 ------------------------------------------------------------------------


def adequacy_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """質問の適切さ（scoring.adequacy_rows）．必要な情報と条件を表す質問が一つ以上確定した知りたい情報の割合."""
    out = {}
    for method in METHODS:
        classes = Counter(
            r["adequacy_class"]
            for r in rows
            if r["condition"] == method and r["adequacy_class"]
        )
        n = sum(classes[k] for k in ("first", "later_only", "none", "no_question"))
        out[method] = {
            **stats.share(classes["first"] + classes["later_only"], n),
            "first": classes["first"],
            "later_only": classes["later_only"],
            "none": classes["none"],
            "no_question": classes["no_question"],
            "pending": classes["pending"],
        }
    return out


def survey_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """購入検討者本人の評価（survey.feedback_rows）．分母は回答を示し判断を回収できた知りたい情報.

    筆者の採点との一致は，本人の「一部だけ得られた」と「得られなかった」をまとめ，筆者の二値の採点（必須情報を
    すべて含むか）と，両方がある知りたい情報で比べる.
    """
    from review_study.analysis.stats import cohen_kappa

    out: dict[str, Any] = {}
    for method in METHODS:
        mine = [r for r in rows if r["condition"] == method]
        judged = [r for r in mine if r["judgment"]]
        out[method] = {
            **stats.share(
                sum(r["judgment"] == "obtained" for r in judged), len(judged)
            ),
            "eligible": len(mine),
            "shown": sum(r["shown"] for r in mine),
            "judged": len(judged),
        }
    both = [r for r in rows if r["judgment"] and r["answer_level"] in scoring.LEVELS]
    buyer = [
        "obtained" if r["judgment"] == "obtained" else "not_obtained" for r in both
    ]
    author = [
        "obtained" if r["answer_level"] == "match" else "not_obtained" for r in both
    ]
    table = Counter(zip(buyer, author, strict=True))
    agree = sum(a == b for a, b in zip(buyer, author, strict=True))
    out["agreement"] = {
        "n": len(both),
        "agree": agree,
        "share": (agree / len(both)) if both else None,
        "kappa": cohen_kappa(buyer, author, labels=("obtained", "not_obtained"))
        if both
        else None,
        "table": {
            f"{b}|{a}": table[(b, a)]
            for b in ("obtained", "not_obtained")
            for a in ("obtained", "not_obtained")
        },
        "unscored": sum(
            1 for r in rows if r["judgment"] and r["answer_level"] not in scoring.LEVELS
        ),
    }
    return out


def order_summary(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """使用経験者が研究1を先に行ったか後に行ったかで分けた，必要な情報が得られた割合と質問ごとの回答時間.

    使用経験者が結果を記録した知りたい情報だけを使う（質問なしと欠測は使用経験者がいないので含めない）．
    """
    out: dict[str, Any] = {}
    for method in METHODS:
        out[method] = {}
        for order, label in ORDER_LABELS.items():
            mine = [
                f
                for f in frames
                if f["condition"] == method
                and f["status"] in ANSWERED
                and f["owner"]
                and f["study_order"] == order
            ]
            times = [float(f["seconds"]) for f in mine if f["seconds"] is not None]
            out[method][order] = {
                "label": label,
                **stats.share(sum(f["status"] == "success" for f in mine), len(mine)),
                "seconds_mean": (sum(times) / len(times)) if times else None,
                "timed": len(times),
            }
    return out


# --- まとめ --------------------------------------------------------------------------


def analyze(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """研究2の分析のすべて（G1）."""
    plan = study2_planning.plan(conn, experiment_id)
    if plan["ui"]["design"] != "within":
        raise TrialError("参加者内比較（design = within）の計画ではない")
    from review_study.studies.study2 import survey

    tasks = task_rows(conn, experiment_id)
    frames = frame_analysis_rows(conn, experiment_id)
    time = time_analysis(tasks, float(plan["settings"]["time_limit_minutes"]) * 60.0)
    info = info_analysis(frames)
    burden = burden_analysis(frames)
    mapped = scoring.uses_mapping(conn, experiment_id)
    return {
        "experiment_id": experiment_id,
        "settings": {
            "interval": "cgm",
            "interval_label": INTERVAL_NOTE,
            "correction": stats.CLUSTER_CORRECTION,
            "alpha": ALPHA,
            "margin_information": MARGIN_INFO,
            "margin_burden": MARGIN_BURDEN,
        },
        "time": time,
        "information": info,
        "burden": burden,
        "decision": decide(time["condition"], info["condition"], burden["condition"]),
        "adequacy": adequacy_summary(scoring.adequacy_rows(conn, experiment_id))
        if mapped
        else None,
        "survey": survey_summary(survey.feedback_rows(conn, experiment_id)),
        "order": order_summary(frames),
        "tasks": tasks,
        "frames": frames,
    }


# --- 書き出し ----------------------------------------------------------------------

SUMMARY_COLUMNS = ["key", "label", "method", "value", "k", "n", "low", "high", "note"]
"""集計の表の列．method は role，free_text，difference（提案 − 自由記述）か空．割合は0〜1，時間は秒."""

INTERVAL_NOTE = (
    "購入検討者と使用経験者の二元のクラスタに頑健な分散（Cameron, Gelbach and Miller）．"
    "t 分布（自由度 min(購入検討者, 使用経験者) − 1）"
)


def _interval_note(v: dict[str, Any]) -> str:
    """区間の求め方と，自由度と，分散を置き換えたか."""
    detail = v.get("interval") or {}
    note = INTERVAL_NOTE
    if detail.get("df") is not None:
        note += f"．自由度 {detail['df']}"
    if v.get("fallback"):
        note += "．二元の分散が負になったため，一元の分散の大きいほうを使った"
    return note


def _row(key: str, label: str, method: str = "", **values: Any) -> dict[str, Any]:
    return {"key": key, "label": label, "method": method, **values}


def time_summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    t = result["time"]
    rows = []
    for method in METHODS:
        v = t["by_method"][method]
        c = v["completed"]
        rows += [
            _row(
                "completion",
                "完了した課題の割合",
                method,
                value=c["share"],
                k=c["k"],
                n=c["n"],
                low=c["low"],
                high=c["high"],
                note="Wilson の95%区間．未完了の内訳："
                + "，".join(
                    f"{scoring.TASK_STATUS_JA.get(k, k)} {n}件"
                    for k, n in v["incomplete"].items()
                ),
            ),
            _row(
                "questions_mean",
                "作成した質問の件数（開始した課題あたりの平均）",
                method,
                value=v["questions_mean"],
                k=v["questions_total"],
                n=v["started"],
            ),
            _row(
                "median_sec",
                "質問の作成時間の中央値（完了した課題，秒）",
                method,
                value=v["median_sec"],
                n=c["k"],
            ),
        ]
    for key, label, fit in (
        ("main", "方式の効果（完了した課題）", t["main"]),
        (
            "censored",
            "方式の効果（未完了を制限時間で打ち切った値とする）",
            t["censored"],
        ),
    ):
        rows.append(
            _row(
                f"{key}_log",
                f"{label}：対数時間の差",
                "difference",
                value=fit["estimate"],
                n=fit["buyers"],
                low=fit["low"],
                high=fit["high"],
                note=f"t = {fit['t']}，自由度 {fit['df']}，両側 p = {fit['p']}．識別を妨げた説明変数：{','.join(fit['dropped']) or 'なし'}",
            )
        )
        rows.append(
            _row(
                f"{key}_ratio",
                f"{label}：時間の比（提案 / 自由記述）",
                "difference",
                value=fit["ratio"],
                n=fit["buyers"],
                low=fit["ratio_low"],
                high=fit["ratio_high"],
            )
        )
    rows.append(
        _row(
            "condition_1",
            "条件(1)：両方の分析で提案の方式の作成時間が有意に短い",
            value=t["condition"],
        )
    )
    return rows


def info_summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    i = result["information"]
    rows = []
    for method in METHODS:
        v = i["by_method"][method]
        rows += [
            _row(
                "share",
                "必要な情報が得られた割合",
                method,
                value=v["share"],
                k=v["k"],
                n=v["n"],
                low=v["low"],
                high=v["high"],
                note="Wilson の95%区間",
            ),
            _row(
                "missing",
                "欠測（分母から除く）",
                method,
                value=v["missing_share"],
                k=v["missing"],
                n=v["n"] + v["missing"],
                note="，".join(
                    f"{MISSING_LABELS[k]} {n}件"
                    for k, n in v["missing_reasons"].items()
                ),
            ),
            _row(
                "undetermined",
                "未確定（採点などの待ち．数えない）",
                method,
                value=v["undetermined"],
            ),
        ]
    m = i["main"]
    rows.append(
        _row(
            "difference",
            "必要な情報が得られた割合の差（提案 − 自由記述）",
            "difference",
            value=m["difference"],
            low=m["low"],
            high=m["high"],
            note=_interval_note(m),
        )
    )
    for key, label in SENSITIVITY_LABELS.items():
        s = i["sensitivity"][key]
        rows.append(
            _row(
                f"sensitivity_{key}",
                f"感度分析：{label}",
                "difference",
                value=s["difference"],
                low=s["low"],
                high=s["high"],
                note=f"提案 {s['role']}，自由記述 {s['free_text']}",
            )
        )
    rows.append(
        _row(
            "condition_2",
            f"条件(2)：差の区間の下限が許容幅（{MARGIN_INFO * 100:+.0f}ポイント）を上回る",
            value=i["condition"],
        )
    )
    return rows


def info_type_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for method in METHODS:
        for kind in study2_design.FRAME_KINDS:
            s = result["information"]["by_method"][method]["by_kind"][kind]
            out.append(
                {
                    "method": method,
                    "need_kind": kind,
                    "label": study2_design.NEED_KIND_LABELS_JA[kind],
                    **s,
                }
            )
    return out


def info_reason_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for method in METHODS:
        v = result["information"]["by_method"][method]
        out += [
            {
                "method": method,
                "reason": k,
                "label": FAILURE_LABELS[k],
                "count": n,
                "kind": "failure",
            }
            for k, n in v["failures"].items()
        ]
        out += [
            {
                "method": method,
                "reason": k,
                "label": MISSING_LABELS[k],
                "count": n,
                "kind": "missing",
            }
            for k, n in v["missing_reasons"].items()
        ]
    return out


def info_start_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    starts = result["information"]["starts"]
    rows = [{"start": k, "label": START_LABELS[k], **starts[k]} for k in START_LABELS]
    rows.append(
        {
            "start": "no_question",
            "label": "質問が作成されなかった",
            "n": starts["no_question"]["n"],
        }
    )
    return rows


def burden_summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    b = result["burden"]
    rows = []
    for method, v in b["by_method"].items():
        rows.append(
            _row(
                "per_item_sec",
                "知りたい情報1件あたりの回答時間（課題の平均，秒）",
                method,
                value=v["mean"],
                n=v["tasks"],
                note="補った件数："
                + ("，".join(f"{k} {n}件" for k, n in v["imputed"].items()) or "なし")
                + f"．質問ごとの回答時間の平均 {v['question_mean_sec']}秒（{v['questions_timed']}問）",
            )
        )
    rows.append(
        _row(
            "difference",
            "知りたい情報1件あたりの回答時間の差（提案 − 自由記述）",
            "difference",
            value=b["difference"],
            low=b["low"],
            high=b["high"],
            note=_interval_note(b),
        )
    )
    s = b.get("sensitivity")
    if s:
        rows.append(
            _row(
                "sensitivity_max",
                "感度分析：提案の方式の欠測を観測した最大の回答時間で補う",
                "difference",
                value=s["difference"],
                low=s["low"],
                high=s["high"],
                note=f"補った値 {s['role_imputed_with']}秒．条件(3)：{s['condition']}",
            )
        )
    rows.append(
        _row(
            "condition_3",
            f"条件(3)：差の区間の上限が許容幅（{MARGIN_BURDEN:.0f}秒）を下回る",
            value=b["condition"],
        )
    )
    return rows


def decision_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    d = result["decision"]
    labels = {
        "time": "条件(1)：作成時間の短縮（両方の分析で有意）",
        "information": f"条件(2)：必要な情報が得られた割合の差の下限 > {MARGIN_INFO * 100:+.0f}ポイント",
        "burden": f"条件(3)：回答時間の差の上限 < {MARGIN_BURDEN:.0f}秒",
    }
    rows = [_row(k, labels[k], value=v) for k, v in d["conditions"].items()]
    rows.append(
        _row(
            "decision",
            "判断",
            value=d["label"],
            note=("判定できない条件：" + "，".join(d["undetermined"]))
            if d["undetermined"]
            else "",
        )
    )
    return rows


def auxiliary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    if result["adequacy"]:
        for method, v in result["adequacy"].items():
            rows.append(
                _row(
                    "adequacy",
                    "必要な情報と条件を表す質問が一つ以上確定した知りたい情報の割合",
                    method,
                    value=v["share"],
                    k=v["k"],
                    n=v["n"],
                    low=v["low"],
                    high=v["high"],
                    note=f"最初の質問 {v['first']}件，後から確定した質問だけ {v['later_only']}件，判定待ち {v['pending']}件",
                )
            )
    sv = result["survey"]
    for method in METHODS:
        v = sv[method]
        rows.append(
            _row(
                "survey_obtained",
                "購入検討者が「得られた」を選んだ知りたい情報の割合",
                method,
                value=v["share"],
                k=v["k"],
                n=v["n"],
                low=v["low"],
                high=v["high"],
                note=f"回答を示せる {v['eligible']}件，示した {v['shown']}件，回収した {v['judged']}件",
            )
        )
    a = sv["agreement"]
    rows.append(
        _row(
            "survey_agreement",
            "購入検討者の判断と筆者の採点の一致率（一部だけと得られなかったをまとめる）",
            value=a["share"],
            k=a["agree"],
            n=a["n"],
            note=f"κ = {a['kappa']}．"
            + "，".join(f"{k} {n}件" for k, n in a["table"].items()),
        )
    )
    for method in METHODS:
        for order, v in result["order"][method].items():
            rows.append(
                _row(
                    f"order_{order or 'single'}",
                    f"必要な情報が得られた割合（使用経験者が{v['label']}）",
                    method,
                    value=v["share"],
                    k=v["k"],
                    n=v["n"],
                    low=v["low"],
                    high=v["high"],
                    note=f"質問ごとの回答時間の平均 {v['seconds_mean']}秒（{v['timed']}問）",
                )
            )
    return rows


FRAME_COLUMNS = [
    "frame_id",
    "buyer",
    "seq",
    "condition",
    "phase",
    "slot_ord",
    "product",
    "need_key",
    "need_kind",
    "status",
    "success",
    "task_status",
    "request_id",
    "start",
    "owner",
    "study_order",
    "seconds",
]
TASK_COLUMNS = [
    "buyer",
    "seq",
    "condition",
    "phase",
    "slot_ord",
    "product",
    "status",
    "end",
    "task_sec",
    "questions",
]
BUYER_COLUMNS = [
    "analysis",
    "buyer",
    "seq",
    "role_sec",
    "free_text_sec",
    "d",
    "role_product",
    "role_later",
    "censored",
]
BURDEN_TASK_COLUMNS = [
    "buyer",
    "seq",
    "condition",
    "phase",
    "product",
    "items",
    "total_sec",
    "per_item_sec",
    "imputed",
]


def _time_buyers(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"analysis": "main", **r} for r in result["time"]["buyers"]] + [
        {"analysis": "censored", **r} for r in result["time"]["buyers_censored"]
    ]


TABLES = {
    "analysis-time": (time_summary_rows, SUMMARY_COLUMNS),
    "analysis-time-buyers": (_time_buyers, BUYER_COLUMNS),
    "analysis-tasks": (lambda r: r["tasks"], TASK_COLUMNS),
    "analysis-info": (info_summary_rows, SUMMARY_COLUMNS),
    "analysis-info-frames": (lambda r: r["frames"], FRAME_COLUMNS),
    "analysis-info-types": (
        info_type_rows,
        ["method", "need_kind", "label", "k", "n", "share", "low", "high"],
    ),
    "analysis-info-reasons": (
        info_reason_rows,
        ["method", "kind", "reason", "label", "count"],
    ),
    "analysis-info-starts": (
        info_start_rows,
        ["start", "label", "k", "n", "share", "low", "high"],
    ),
    "analysis-burden": (burden_summary_rows, SUMMARY_COLUMNS),
    "analysis-burden-tasks": (lambda r: r["burden"]["tasks"], BURDEN_TASK_COLUMNS),
    "analysis-decision": (decision_rows, SUMMARY_COLUMNS),
    "analysis-auxiliary": (auxiliary_rows, SUMMARY_COLUMNS),
}
"""研究2の分析の表（一つの分析に一つの表）．scoring.TABLES に加え，画面と CLI（study score table）で書き出す."""


def table_rows(
    conn: sqlite3.Connection, experiment_id: str, name: str
) -> list[dict[str, Any]]:
    rows_of, _ = TABLES[name]
    return rows_of(analyze(conn, experiment_id))
