"""研究2の補助分析：記述箇所を示したことが質問の候補に与えた影響（D76，D84(5)，D93．修士論文8.5）.

対象
  提案の方式（role）の課題のうち，最初の生成の起点が記述箇所（start = passage）だった課題の，最初に示された
  記述箇所（その生成の記録）である．最初の生成の起点が商品属性だった課題は除き，数を示す．生成のない課題，
  終えていない課題，知りたい情報に対応づかない記述箇所も除き，理由ごとに数える．以前の第二の群（role_blind）の
  記録は含めない．生成は相を終えた時刻（trial.effective_end_time）までのものだけを見る．

記述箇所に対応づけた知りたい情報
  シナリオの「書かれているが足りない」知りたい情報は，作成時に関連する記述（related_text．商品ページの文の一部）を
  持つ．記述箇所の原文（言及の対象と文脈，文の単位なら文）が related_text を含む知りたい情報を，その記述箇所に
  対応づけた知りたい情報とする（link = related_text）．含むものがなければ，記述箇所の商品属性（言及のトピック）と
  商品属性が等しい回答枠の知りたい情報を使う（link = attribute．一つの商品の中で商品属性は重ならない．D92(1)）．
  どちらもなければ対象から除く（no_item）．

生成し直し
  対象ごとに，記述箇所の情報を入力する入力（with．課題で使った入力と同じ）と，入力しない入力（without．同じ商品情報・
  レビュー・商品属性・本人の補足で，指定した記述の原文と範囲だけを空にする．trial.generation_input の role_blind）で，
  参加者を介さずに候補を REPEATS 回ずつ生成する．二つの条件は繰り返しごとに交互に呼ぶ．計画の生成の方式・候補の数・
  試行回数を使い，失敗したときに規則の候補へ切り替えない（on_failure = fail）．接続の失敗（failed:error）は記録せずに
  止め，もう一度実行すると足りない分だけを生成する．使えない出力（failed:rejected，failed:filtered）は候補のない
  生成として記録する．入力のハッシュ，出力，条件，繰り返しの番号，モデルとプロンプトの版，時刻を残す．

判定
  候補のある生成の1位の候補を，条件と繰り返しの番号を伏せ，無作為に並べた判定表（regeneration-sheet）に出す．
  筆者が，1位の候補が記述箇所に対応づけた知りたい情報を尋ねているかを asks に yes か no で1回だけ判定する
  （同じ生成の最後の行を使う）．候補の文の言い回し（「この記述」など）から条件が推測できる場合は伏せきれない．

集計
  条件ごとに，1位の候補が知りたい情報を尋ねていた生成の件数と割合（分母は判定が済んだ生成と候補のない生成．候補の
  ない生成は尋ねていないとする）．対象ごとに条件ごとの割合（REPEATS 回の平均）を求め，その差（with − without）を
  対象で平均し，対象を復元抽出するブートストラップ（stats.two_way_bootstrap の一つ目の単位だけを使う．反復と種は
  stats と同じ．パーセンタイル法）で95%区間を求める．差は両方の条件の生成がすべて判定済みの対象で求める．
  REPEATS 回は生成のばらつきを確かめるための回数であり，独立な標本とは扱わない（区間は対象の数だけを反映する）．
"""

from __future__ import annotations

import random
import sqlite3
import time
from collections import Counter
from typing import Any

import numpy as np

from review_study.analysis import passes, stats
from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import hash_payload, random_id
from review_study.llm import prompts
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial

CONDITIONS = ("with", "without")
CONDITION_LABELS = {
    "with": "記述箇所の情報を入力する",
    "without": "記述箇所の情報を入力しない",
}
CONDITION_INPUT = {"with": "role", "without": "role_blind"}
"""条件ごとの trial.generation_input の条件（without は指定した記述の原文と範囲を空にする）."""
REPEATS = 3
"""対象ごと・条件ごとに生成し直す回数（D84(5)）."""

EXCLUDED_LABELS = {
    "attribute_first": "最初の生成の起点が商品属性だった課題",
    "no_generation": "生成のない課題",
    "unfinished": "終えていない課題（未開始か実施中）",
    "no_item": "記述箇所に対応づけた知りたい情報がない",
}
LINK_LABELS = {
    "related_text": "関連する記述（related_text）を含む",
    "attribute": "商品属性が等しい",
}
RUN_STATUS_LABELS = {
    "asks": "1位の候補が知りたい情報を尋ねていた",
    "not_asks": "1位の候補が知りたい情報を尋ねていなかった",
    "no_candidate": "候補がなかった（尋ねていないとする）",
    "pending": "未確定：判定待ち",
}
JUDGE_INPUT = scoring.ADEQUACY_INPUT
NOTE = (
    f"{REPEATS}回の生成は生成のばらつきを確かめるための回数であり，独立な標本とは扱わない．"
    "区間は対象（記述箇所）を復元抽出するブートストラップで求め，対象の数だけを反映する"
)


# --- 対象 ----------------------------------------------------------------------------


def _statement(view: dict[str, Any], record: sqlite3.Row) -> dict[str, str]:
    if record["mention_id"]:
        m = view["mentions"][record["mention_id"]]
        return {
            "statement_id": m["key"],
            "statement": m["target_text"],
            "context": m["context_text"],
            "attribute": m["topic"],
        }
    return {
        "statement_id": record["span_id"],
        "statement": view["sentence_text"].get(record["span_id"], ""),
        "context": "",
        "attribute": "",
    }


def _linked_need(
    needs: list[dict[str, Any]], st: dict[str, str]
) -> tuple[dict[str, Any] | None, str]:
    """記述箇所に対応づけた知りたい情報と，その根拠（LINK_LABELS のキー）."""
    text = f"{st['statement']}\n{st['context']}"
    for n in needs:
        related = (n.get("related_text") or "").strip()
        if n["kind"] == "insufficient" and related and related in text:
            return n, "related_text"
    if st["attribute"]:
        for n in needs:
            if (
                n["kind"] in study2_design.FRAME_KINDS
                and n.get("topic") == st["attribute"]
            ):
                return n, "attribute"
    return None, ""


def targets(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """補助分析の対象と，除いた課題・記述箇所の理由ごとの数."""
    out: list[dict[str, Any]] = []
    excluded: Counter[str] = Counter()
    tasks = 0
    for s in scoring.within_sessions(conn, experiment_id):
        for phase in (1, 2):
            if study2_invitations.condition_of(s, phase) != "role":
                continue
            tasks += 1
            end_at = trial.effective_end_time(conn, s["id"], phase)
            if not trial.effective_end(conn, s["id"], phase) or end_at is None:
                excluded["unfinished"] += 1
                continue
            first = next(
                (
                    e
                    for e in conn.execute(
                        "SELECT payload, created_at FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'generation' "
                        "ORDER BY rowid",
                        (s["id"], phase),
                    )
                    if trial.at_or_before(e["created_at"], end_at)
                ),
                None,
            )
            if first is None:
                excluded["no_generation"] += 1
                continue
            payload = db.jload(first["payload"], {})
            if (payload.get("start") or "passage") != "passage":
                excluded["attribute_first"] += 1
                continue
            record = conn.execute(
                "SELECT * FROM trial_record WHERE id = ?", (payload.get("record_id"),)
            ).fetchone()
            if record is None or record["kind"] != "buyer":
                excluded["no_generation"] += 1
                continue
            view = study2_pages.page(conn, s, phase)
            st = _statement(view, record)
            need, link = _linked_need(view["scenario"]["needs"], st)
            if need is None:
                excluded["no_item"] += 1
                continue
            out.append(
                {
                    "target_id": record["id"],
                    "session_id": s["id"],
                    "seq": s["seq"],
                    "phase": phase,
                    "slot_ord": view["slot"]["ord"],
                    "product": view["material"]["name"],
                    "record_id": record["id"],
                    **st,
                    "need_id": need["id"],
                    "need_key": need["key"],
                    "need_kind": need["kind"],
                    "need": need["text"],
                    "key_points": need["key_points"],
                    "link": link,
                }
            )
    return {
        "targets": out,
        "excluded": {k: excluded[k] for k in EXCLUDED_LABELS},
        "role_tasks": tasks,
    }


# --- 生成し直し --------------------------------------------------------------------------


def _existing(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[tuple[str, str, int], sqlite3.Row]:
    return {
        (r["record_id"], r["condition"], r["rep"]): r
        for r in conn.execute(
            "SELECT * FROM regeneration WHERE experiment_id = ? ORDER BY rowid",
            (experiment_id,),
        )
    }


def generation_inputs(
    conn: sqlite3.Connection, target: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """対象の二つの条件の生成の入力（共通入力を含む）."""
    session = study2_invitations.get_session(conn, target["session_id"])
    view = study2_pages.page(conn, session, target["phase"])
    record = conn.execute(
        "SELECT * FROM trial_record WHERE id = ?", (target["record_id"],)
    ).fetchone()
    spec = study2_pages.record_passage_spec(view, record)
    return {
        c: study2_pages.generation_input(view, spec, CONDITION_INPUT[c])
        for c in CONDITIONS
    }


def regenerate(
    conn: sqlite3.Connection,
    experiment_id: str,
    caller: Any = None,
    *,
    repeats: int = REPEATS,
) -> dict[str, Any]:
    """対象ごとに二つの条件で候補を repeats 回ずつ生成し直して記録する．記録済みの組は飛ばす.

    caller は設定した生成の接続（llm.StructuredCaller）．計画の生成の方式が template なら規則の候補になる．
    """
    from review_study.llm.requests import candidates_for

    plan = study2_planning.plan(conn, experiment_id)
    if plan["ui"]["design"] != "within":
        raise TrialError("参加者内比較（design = within）の計画ではない")
    ui = plan["ui"]
    if ui["inference"] == "model" and caller is not None:
        # 許可していない接続先には，参加者の記録から作った入力を送らない（endpoint.py）
        from review_study.llm.endpoint import EndpointNotAllowed

        check = getattr(getattr(caller, "chat", None), "check_endpoint", None)
        try:
            if check is not None:
                check()
        except EndpointNotAllowed as exc:
            raise TrialError(f"補助分析の生成を止めた：{exc}") from exc
    found = targets(conn, experiment_id)
    have = _existing(conn, experiment_id)
    created = skipped = 0
    for t in found["targets"]:
        inputs = None
        vocab = None
        for rep in range(1, repeats + 1):
            for condition in CONDITIONS:
                if (t["record_id"], condition, rep) in have:
                    skipped += 1
                    continue
                if inputs is None:
                    inputs = generation_inputs(conn, t)
                    vocab = study2_pages.page(
                        conn,
                        study2_invitations.get_session(conn, t["session_id"]),
                        t["phase"],
                    )["vocab"]
                given = inputs[condition]
                started = time.monotonic()
                candidates, method, run_id = candidates_for(
                    given,
                    ui["inference"],
                    caller=caller,
                    vocab=vocab,
                    n=ui["candidates"],
                    attempts=ui["attempts"],
                    on_failure="fail",
                )
                wait_ms = int((time.monotonic() - started) * 1000)
                if method == "failed:error":
                    raise TrialError(
                        f"生成の接続に失敗した（{t['product']}，{t['statement'][:20]}…）．接続を確かめてもう一度実行すると，"
                        f"足りない分だけを生成する（記録済み {created}件）"
                    )
                run = (
                    conn.execute(
                        "SELECT model, prompt_version FROM llm_run WHERE id = ?",
                        (run_id,),
                    ).fetchone()
                    if run_id
                    else None
                )
                with db.transaction(conn):
                    db.insert(
                        conn,
                        "regeneration",
                        {
                            "id": random_id("rgn"),
                            "experiment_id": experiment_id,
                            "session_id": t["session_id"],
                            "phase": t["phase"],
                            "record_id": t["record_id"],
                            "condition": condition,
                            "rep": rep,
                            "spec": db.jdump(
                                {k: v for k, v in given.items() if k != "context"}
                            ),
                            "input_hash": hash_payload(db.jdump(given)),
                            "inference": method,
                            "run_id": run_id,
                            "model": run["model"] if run else "",
                            "prompt_version": run["prompt_version"]
                            if run
                            else (
                                prompts.REQUEST_VERSION if method == "model" else method
                            ),
                            "candidates": db.jdump(candidates),
                            "wait_ms": wait_ms,
                            "created_at": db.now(),
                        },
                    )
                created += 1
    return {
        "targets": len(found["targets"]),
        "excluded": found["excluded"],
        "created": created,
        "existing": skipped,
        "repeats": repeats,
    }


# --- 判定 ----------------------------------------------------------------------------


def _top(row: sqlite3.Row) -> str:
    candidates = db.jload(row["candidates"], [])
    return (candidates[0]["text"] if candidates else "").strip()


def _judgments(conn: sqlite3.Connection, experiment_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in conn.execute(
        "SELECT * FROM regeneration_judgment WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        out[r["regeneration_id"]] = r["asks"]
    return out


def run_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """生成し直した記録ごとの行（条件つき．判定の後に読む）．status は RUN_STATUS_LABELS のキー."""
    by_target = {t["record_id"]: t for t in targets(conn, experiment_id)["targets"]}
    judged = _judgments(conn, experiment_id)
    out = []
    for r in conn.execute(
        "SELECT * FROM regeneration WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        t = by_target.get(r["record_id"])
        if t is None:
            continue
        top = _top(r)
        asks = judged.get(r["id"])
        status = (
            "no_candidate"
            if not top
            else ("pending" if asks is None else ("asks" if asks else "not_asks"))
        )
        out.append(
            {
                "run_id": r["id"],
                "target_id": t["target_id"],
                "seq": t["seq"],
                "phase": t["phase"],
                "product": t["product"],
                "statement_id": t["statement_id"],
                "need_key": t["need_key"],
                "link": t["link"],
                "condition": r["condition"],
                "rep": r["rep"],
                "inference": r["inference"],
                "model": r["model"],
                "prompt_version": r["prompt_version"],
                "input_hash": r["input_hash"],
                "llm_run_id": r["run_id"] or "",
                "top": top,
                "asks": "" if asks is None else asks,
                "status": status,
                "created_at": r["created_at"],
            }
        )
    return out


def sheet(
    conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None
) -> list[dict[str, Any]]:
    """判定表．1位の候補がある生成を，条件・繰り返しの番号・購入検討者を伏せて無作為に並べる.

    記述箇所（候補が「この記述」と呼ぶもの）と，対応づけた知りたい情報と必須情報（登録済みならその値，なければ要点）を
    示す．asks に yes か no を書く．
    """
    study2_planning.plan(conn, experiment_id)
    by_target = {t["record_id"]: t for t in targets(conn, experiment_id)["targets"]}
    criteria = scoring.rubric(conn, experiment_id)
    rows = []
    for r in conn.execute(
        "SELECT * FROM regeneration WHERE experiment_id = ? ORDER BY id",
        (experiment_id,),
    ):
        t = by_target.get(r["record_id"])
        top = _top(r)
        if t is None or not top:
            continue
        rows.append(
            {
                "run_id": r["id"],
                "product": t["product"],
                "statement": t["statement"],
                "need": t["need"],
                "required": criteria.get(t["need_id"], {}).get("required")
                or t["key_points"],
                "candidate": top,
                "asks": "",
            }
        )
    (
        random.Random(seed)
        if seed is not None
        else passes.rng("regeneration", experiment_id, "1")
    ).shuffle(rows)
    return rows


def import_judgments(
    conn: sqlite3.Connection, experiment_id: str, rows: list[dict[str, Any]]
) -> int:
    """記入した判定表を取り込む．asks が空の行は飛ばす．戻り値は保存した行数."""
    valid = {r["run_id"] for r in sheet(conn, experiment_id, seed=0)}
    out = []
    for i, row in enumerate(rows, start=2):
        raw = str(row.get("asks", "")).strip()
        if not raw:
            continue
        if raw not in JUDGE_INPUT:
            raise TrialError(f"{i}行目：asks は yes か no（{raw}）")
        run_id = str(row.get("run_id", "")).strip()
        if run_id not in valid:
            raise TrialError(f"{i}行目：判定表の生成ではない（{run_id}）")
        out.append(
            {
                "id": random_id("rgj"),
                "experiment_id": experiment_id,
                "regeneration_id": run_id,
                "asks": JUDGE_INPUT[raw],
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "regeneration_judgment", out)
    return len(out)


# --- 集計 ----------------------------------------------------------------------------


def summarize(
    runs: list[dict[str, Any]],
    *,
    repeats: int = REPEATS,
    replicates: int = stats.BOOTSTRAP_REPLICATES,
    seed: int = stats.BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """run_rows の行から，条件ごとの割合と，対象ごとの差（with − without）の平均と区間."""
    per: dict[str, Any] = {}
    for c in CONDITIONS:
        mine = [r for r in runs if r["condition"] == c]
        counts = Counter(r["status"] for r in mine)
        decided = counts["asks"] + counts["not_asks"] + counts["no_candidate"]
        per[c] = {
            "label": CONDITION_LABELS[c],
            "runs": len(mine),
            "k": counts["asks"],
            "n": decided,
            "share": (counts["asks"] / decided) if decided else None,
            "no_candidate": counts["no_candidate"],
            "pending": counts["pending"],
        }
    by_target: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for r in runs:
        by_target.setdefault(r["target_id"], {c: [] for c in CONDITIONS})[
            r["condition"]
        ].append(r)
    complete, incomplete = [], 0
    for target_id, parts in by_target.items():
        if all(
            len(parts[c]) >= repeats and all(r["status"] != "pending" for r in parts[c])
            for c in CONDITIONS
        ):
            means = {
                c: sum(r["status"] == "asks" for r in parts[c]) / len(parts[c])
                for c in CONDITIONS
            }
            complete.append(
                {
                    "target_id": target_id,
                    "with": means["with"],
                    "without": means["without"],
                    "difference": means["with"] - means["without"],
                }
            )
        else:
            incomplete += 1
    diffs = np.array([t["difference"] for t in complete], dtype=float)
    paired: dict[str, Any] = {
        "targets": len(complete),
        "incomplete": incomplete,
        "with": float(np.mean([t["with"] for t in complete])) if complete else None,
        "without": float(np.mean([t["without"] for t in complete]))
        if complete
        else None,
        "difference": float(diffs.mean()) if len(diffs) else None,
        "low": None,
        "high": None,
    }
    if len(diffs):

        def stat(wa: np.ndarray, wb: np.ndarray) -> np.ndarray:
            with np.errstate(invalid="ignore", divide="ignore"):
                return (wa @ diffs) / wa.sum(axis=1)

        boot = stats.two_way_bootstrap(
            stat,
            list(range(len(diffs))),
            [-1] * len(diffs),
            replicates=replicates,
            seed=seed,
        )
        paired |= {"low": boot["low"], "high": boot["high"], "bootstrap": boot}
    return {
        "by_condition": per,
        "paired": paired,
        "targets": complete,
        "repeats": repeats,
        "note": NOTE,
    }


def analyze(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    replicates: int = stats.BOOTSTRAP_REPLICATES,
    seed: int = stats.BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """補助分析のすべて（対象と除いた数，生成の進み具合，条件ごとの割合，対象ごとの差と区間）."""
    found = targets(conn, experiment_id)
    runs = run_rows(conn, experiment_id)
    expected = len(found["targets"]) * REPEATS * len(CONDITIONS)
    result = summarize(runs, replicates=replicates, seed=seed)
    return {
        "role_tasks": found["role_tasks"],
        "targets": len(found["targets"]),
        "excluded": found["excluded"],
        "links": dict(Counter(t["link"] for t in found["targets"])),
        "runs": len(runs),
        "runs_expected": expected,
        "pending": sum(r["status"] == "pending" for r in runs),
        "models": sorted(
            {f"{r['model'] or r['inference']}（{r['prompt_version']}）" for r in runs}
        ),
        **result,
        "settings": {"replicates": replicates, "seed": seed, "repeats": REPEATS},
    }


def summary_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    """補助分析の集計の表（study2.SUMMARY_COLUMNS と同じ列）."""
    rows = [
        {
            "key": "role_tasks",
            "label": "提案の方式の課題",
            "method": "",
            "value": result["role_tasks"],
        },
        {
            "key": "targets",
            "label": "対象（最初の生成の起点が記述箇所だった課題の最初の記述箇所）",
            "method": "",
            "value": result["targets"],
            "note": "対応づけの根拠："
            + "，".join(
                f"{LINK_LABELS.get(k, k)} {n}件" for k, n in result["links"].items()
            ),
        },
    ]
    rows += [
        {
            "key": f"excluded_{k}",
            "label": f"除いた数：{label}",
            "method": "",
            "value": result["excluded"][k],
        }
        for k, label in EXCLUDED_LABELS.items()
    ]
    rows.append(
        {
            "key": "runs",
            "label": "生成し直した記録",
            "method": "",
            "value": result["runs"],
            "n": result["runs_expected"],
            "note": "，".join(result["models"]),
        }
    )
    for c, v in result["by_condition"].items():
        rows.append(
            {
                "key": "share",
                "label": "1位の候補が知りたい情報を尋ねていた割合",
                "method": c,
                "value": v["share"],
                "k": v["k"],
                "n": v["n"],
                "note": f"{v['label']}．候補なし {v['no_candidate']}件，判定待ち {v['pending']}件",
            }
        )
    p = result["paired"]
    rows.append(
        {
            "key": "difference",
            "label": "対象ごとの割合の差（入力する − 入力しない）の平均",
            "method": "difference",
            "value": p["difference"],
            "n": p["targets"],
            "low": p["low"],
            "high": p["high"],
            "note": f"判定が済んでいない対象 {p['incomplete']}件．{result['note']}",
        }
    )
    return rows


TABLES = {
    "regeneration-sheet": (
        sheet,
        ["run_id", "product", "statement", "need", "required", "candidate", "asks"],
    ),
    "regeneration-runs": (
        run_rows,
        [
            "run_id",
            "target_id",
            "seq",
            "phase",
            "product",
            "statement_id",
            "need_key",
            "link",
            "condition",
            "rep",
            "inference",
            "model",
            "prompt_version",
            "input_hash",
            "llm_run_id",
            "top",
            "asks",
            "status",
            "created_at",
        ],
    ),
    "regeneration-targets": (
        lambda conn, experiment_id: targets(conn, experiment_id)["targets"],
        [
            "target_id",
            "seq",
            "phase",
            "slot_ord",
            "product",
            "record_id",
            "statement_id",
            "statement",
            "context",
            "attribute",
            "need_id",
            "need_key",
            "need_kind",
            "need",
            "link",
        ],
    ),
    "analysis-regeneration": (
        lambda conn, experiment_id: summary_rows(analyze(conn, experiment_id)),
        ["key", "label", "method", "value", "k", "n", "low", "high", "note"],
    ),
}
"""補助分析の表．scoring.table から書き出す（画面の CSV と study score table）."""
