"""精度確認の集計と書き出し.

割合は判定がそろった対象を分母にする．回の間の一致（評定者内）は同じ判定者の
1回目と2回目の両方で判定がそろった対象，判定者の間の一致は二人の1回目の両方で判定がそろった対象で，
一致率と Cohen のκ係数を求める．質問の候補は4つの観点ごと，記述箇所の分類は範囲（4区分）と商品属性
（適切・不適切）ごとに求め，抜けている記述箇所の数は完全に一致した割合を求める．
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

from review_study.accuracy.judging import (
    ATTRIBUTE_LABELS,
    PASSES,
    QUESTION_VIEWPOINTS,
    RANGE_LABELS,
    YES_NO,
    complete,
    get_task,
    items_of,
    latest,
    raters,
    units_of,
)
from review_study.accuracy.prepare import START_LABELS_JA
from review_study.analysis.stats import cohen_kappa
from review_study.core.errors import TrialError


def _share(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "share": round(k / n, 4) if n else None}


def _agree(a: list[str], b: list[str]) -> dict[str, Any]:
    n = len(a)
    agree = sum(x == y for x, y in zip(a, b, strict=True))
    kappa = cohen_kappa(a, b) if n else None
    return {
        "n": n,
        "agree": agree,
        "percent": round(agree / n, 4) if n else None,
        "kappa": None if kappa is None else round(kappa, 4),
    }


def _tasks(conn: sqlite3.Connection, task_ids: list[str]) -> list[dict[str, Any]]:
    if not task_ids:
        raise TrialError("集計する課題を選択する")
    tasks = [get_task(conn, t) for t in dict.fromkeys(task_ids)]
    if len({t["kind"] for t in tasks}) != 1:
        raise TrialError("質問の候補と記述箇所の分類は別々に集計する")
    return tasks


def _complete_answers(
    conn: sqlite3.Connection,
    tasks: list[dict[str, Any]],
    pass_: str,
    rater: str,
    target_kind: str = "item",
) -> dict[str, dict[str, Any]]:
    out = {}
    for t in tasks:
        for (kind, target), given in latest(conn, t["id"], pass_, rater).items():
            if kind == target_kind and complete(t["kind"], kind, given["answer"]):
                out[target] = {**given["answer"], "_note": given["note"]}
    return out


def all_raters(conn: sqlite3.Connection, task_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(r for t in task_ids for r in raters(conn, t)))


# --- 質問の候補 ----------------------------------------------------------------------


def _question_items(
    conn: sqlite3.Connection, tasks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out = []
    for t in tasks:
        units = {u["id"]: u for u in units_of(conn, t["id"])}
        for i in items_of(conn, t["id"]):
            u = units[i["unit_id"]]
            out.append(
                {
                    **i,
                    "material_name": t["material_name"],
                    "start_kind": u["start_kind"],
                    "mention_key": u["payload"].get("mention_key", ""),
                }
            )
    return out


def question_summary(
    conn: sqlite3.Connection, task_ids: list[str], rater: str
) -> dict[str, Any]:
    tasks = _tasks(conn, task_ids)
    if tasks[0]["kind"] != "questions":
        raise TrialError("質問の候補の課題ではない")
    items = _question_items(conn, tasks)
    by_id = {i["id"]: i for i in items}
    units = [u for t in tasks for u in units_of(conn, t["id"])]
    generation = {
        kind: {
            "starts": sum(u["start_kind"] == kind for u in units),
            "failed": sum(
                u["start_kind"] == kind and u["status"].startswith("failed:")
                for u in units
            ),
            "candidates": sum(i["start_kind"] == kind for i in items),
        }
        for kind in ("passage", "attribute")
    }
    passes: dict[str, Any] = {}
    answers = {p: _complete_answers(conn, tasks, p, rater) for p in PASSES}
    for p in PASSES:
        judged = answers[p]
        rows = []
        for key, label in [*QUESTION_VIEWPOINTS, ("all", "4つの観点すべて")]:

            def ok(a: dict[str, Any]) -> bool:
                if key == "all":
                    return all(a[k] == "yes" for k, _ in QUESTION_VIEWPOINTS)
                return a[key] == "yes"

            row = {
                "key": key,
                "label": label,
                "all": _share(sum(ok(a) for a in judged.values()), len(judged)),
            }
            for kind in ("passage", "attribute"):
                part = [
                    a for iid, a in judged.items() if by_id[iid]["start_kind"] == kind
                ]
                row[kind] = _share(sum(ok(a) for a in part), len(part))
            rows.append(row)
        examples = [
            {
                "text": by_id[iid]["text"],
                "material_name": by_id[iid]["material_name"],
                "start": START_LABELS_JA[by_id[iid]["start_kind"]],
                "attribute": by_id[iid]["attribute"],
                "no": [label for k, label in QUESTION_VIEWPOINTS if a[k] == "no"],
                "note": a["_note"],
            }
            for iid, a in judged.items()
            if any(a[k] == "no" for k, _ in QUESTION_VIEWPOINTS)
        ]
        passes[p] = {
            "judged": len(judged),
            "total": len(items),
            "reference_count": sum(
                bool(a.get("reference_used")) for a in judged.values()
            ),
            "rows": rows,
            "examples": examples,
        }
    both = [iid for iid in answers["1"] if iid in answers["2"]]
    agreement = [
        {
            "key": key,
            "label": label,
            **_agree(
                [answers["1"][i][key] for i in both],
                [answers["2"][i][key] for i in both],
            ),
        }
        for key, label in QUESTION_VIEWPOINTS
    ]
    others = []
    for other in all_raters(conn, task_ids):
        if other == rater:
            continue
        theirs = _complete_answers(conn, tasks, "1", other)
        shared = [iid for iid in answers["1"] if iid in theirs]
        if shared:
            others.append(
                {
                    "rater": other,
                    "rows": [
                        {
                            "key": key,
                            "label": label,
                            **_agree(
                                [answers["1"][i][key] for i in shared],
                                [theirs[i][key] for i in shared],
                            ),
                        }
                        for key, label in QUESTION_VIEWPOINTS
                    ],
                }
            )
    return {
        "kind": "questions",
        "rater": rater,
        "tasks": tasks,
        "generation": generation,
        "passes": passes,
        "agreement": agreement,
        "inter_rater": others,
    }


# --- 記述箇所の分類 ------------------------------------------------------------------


def _mention_parts(conn: sqlite3.Connection, tasks: list[dict[str, Any]]):
    items, units = [], []
    for t in tasks:
        unit_rows = units_of(conn, t["id"])
        units += [{**u, "material_name": t["material_name"]} for u in unit_rows]
        review = {u["id"]: u["payload"].get("review", "") for u in unit_rows}
        items += [
            {
                **i,
                "material_name": t["material_name"],
                "review": review.get(i["unit_id"], ""),
            }
            for i in items_of(conn, t["id"])
        ]
    return items, units


def mention_summary(
    conn: sqlite3.Connection, task_ids: list[str], rater: str
) -> dict[str, Any]:
    tasks = _tasks(conn, task_ids)
    if tasks[0]["kind"] != "mentions":
        raise TrialError("記述箇所の分類の課題ではない")
    items, units = _mention_parts(conn, tasks)
    by_id = {i["id"]: i for i in items}
    spans = {p: _complete_answers(conn, tasks, p, rater, "item") for p in PASSES}
    reviews = {p: _complete_answers(conn, tasks, p, rater, "unit") for p in PASSES}
    generation = {
        "reviews": len(units),
        "failed": sum(u["status"].startswith("failed:") for u in units),
        "spans": len(items),
        "outside_list": sum(not i["payload"].get("in_list", True) for i in items),
        "dropped": sum(len(u["payload"].get("dropped") or []) for u in units),
    }
    passes: dict[str, Any] = {}
    for p in PASSES:
        judged = spans[p]
        n = len(judged)
        range_rows = [
            {
                "key": k,
                "label": v,
                **_share(sum(a["range"] == k for a in judged.values()), n),
            }
            for k, v in RANGE_LABELS.items()
        ]
        mention_like = {i: a for i, a in judged.items() if a["range"] != "not_mention"}
        attr_ok = sum(a["attribute"] == "ok" for a in mention_like.values())
        both_ok = sum(
            a["range"] == "ok" and a["attribute"] == "ok" for a in judged.values()
        )
        per_attribute = []
        for name in dict.fromkeys(by_id[i]["attribute"] for i in judged):
            part = {i: a for i, a in judged.items() if by_id[i]["attribute"] == name}
            part_m = [a for a in part.values() if a["range"] != "not_mention"]
            per_attribute.append(
                {
                    "attribute": name,
                    "n": len(part),
                    "range_ok": _share(
                        sum(a["range"] == "ok" for a in part.values()), len(part)
                    ),
                    "attribute_ok": _share(
                        sum(a["attribute"] == "ok" for a in part_m), len(part_m)
                    ),
                }
            )
        corrections = Counter(
            (by_id[i]["attribute"], a["correct"])
            for i, a in mention_like.items()
            if a["attribute"] == "wrong"
        )
        missed = sum(a["missed"] for a in reviews[p].values())
        examples = [
            {
                "text": by_id[i]["text"],
                "material_name": by_id[i]["material_name"],
                "review": by_id[i]["review"],
                "attribute": by_id[i]["attribute"],
                "range": RANGE_LABELS[a["range"]],
                "correct": a.get("correct", ""),
                "note": a["_note"],
            }
            for i, a in judged.items()
            if a["range"] != "ok" or a.get("attribute") == "wrong"
        ]
        passes[p] = {
            "judged": n,
            "total": len(items),
            "reference_count": sum(
                bool(a.get("reference_used")) for a in judged.values()
            )
            + sum(bool(a.get("reference_used")) for a in reviews[p].values()),
            "reviews_judged": len(reviews[p]),
            "reviews_total": len(units) - generation["failed"],
            "range": range_rows,
            "attribute_ok": _share(attr_ok, len(mention_like)),
            "both_ok": _share(both_ok, n),
            "per_attribute": per_attribute,
            "corrections": [
                {"proposed": a, "correct": b, "n": c}
                for (a, b), c in corrections.most_common()
            ],
            "missed": missed,
            "examples": examples,
        }
    both = [i for i in spans["1"] if i in spans["2"]]
    both_m = [
        i
        for i in both
        if spans["1"][i]["range"] != "not_mention"
        and spans["2"][i]["range"] != "not_mention"
    ]
    both_r = [u for u in reviews["1"] if u in reviews["2"]]

    agreement = {
        "range": _agree(
            [spans["1"][i]["range"] for i in both],
            [spans["2"][i]["range"] for i in both],
        ),
        "attribute": _agree(
            [spans["1"][i]["attribute"] for i in both_m],
            [spans["2"][i]["attribute"] for i in both_m],
        ),
        "missed": _agree(
            [str(reviews["1"][u]["missed"]) for u in both_r],
            [str(reviews["2"][u]["missed"]) for u in both_r],
        ),
    }
    others = []
    for other in all_raters(conn, task_ids):
        if other == rater:
            continue
        theirs = _complete_answers(conn, tasks, "1", other, "item")
        shared = [i for i in spans["1"] if i in theirs]
        shared_m = [
            i
            for i in shared
            if spans["1"][i]["range"] != "not_mention"
            and theirs[i]["range"] != "not_mention"
        ]
        their_reviews = _complete_answers(conn, tasks, "1", other, "unit")
        shared_r = [u for u in reviews["1"] if u in their_reviews]
        if shared or shared_r:
            others.append(
                {
                    "rater": other,
                    "range": _agree(
                        [spans["1"][i]["range"] for i in shared],
                        [theirs[i]["range"] for i in shared],
                    ),
                    "attribute": _agree(
                        [spans["1"][i]["attribute"] for i in shared_m],
                        [theirs[i]["attribute"] for i in shared_m],
                    ),
                    "missed": _agree(
                        [str(reviews["1"][u]["missed"]) for u in shared_r],
                        [str(their_reviews[u]["missed"]) for u in shared_r],
                    ),
                }
            )
    return {
        "kind": "mentions",
        "rater": rater,
        "tasks": tasks,
        "generation": generation,
        "passes": passes,
        "agreement": agreement,
        "inter_rater": others,
    }


def summary(
    conn: sqlite3.Connection, task_ids: list[str], rater: str
) -> dict[str, Any]:
    tasks = _tasks(conn, task_ids)
    if tasks[0]["kind"] == "questions":
        return question_summary(conn, task_ids, rater)
    return mention_summary(conn, task_ids, rater)


# --- 書き出し ------------------------------------------------------------------------

COMMON_COLUMNS = [
    "task_id",
    "material_id",
    "material",
    "model",
    "endpoint",
    "prompt_version",
    "generation_started_at",
    "generated_at",
    "unit_id",
    "generation_status",
]
QUESTION_COLUMNS = [
    *COMMON_COLUMNS,
    "item_id",
    "start_kind",
    "attribute",
    "mention_key",
    "candidate",
    "options",
    "rank",
    "pass",
    "rater",
    *[k for k, _ in QUESTION_VIEWPOINTS],
    "complete",
    "reference_used",
    "note",
    "judged_at",
]
MENTION_COLUMNS = [
    *COMMON_COLUMNS,
    "row_type",
    "target_id",
    "review",
    "attribute",
    "in_list",
    "span_text",
    "ranges",
    "pass",
    "rater",
    "range",
    "attribute_judgment",
    "correct_attribute",
    "missed",
    "complete",
    "reference_used",
    "note",
    "judged_at",
]


def export_rows(
    conn: sqlite3.Connection, task_ids: list[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """回と判定者ごとに最後の判定を出す．判定のない項目や候補がない起点も行を残す．"""
    import json

    tasks = _tasks(conn, task_ids)
    kind = tasks[0]["kind"]
    rows: list[dict[str, Any]] = []
    for t in tasks:
        base = {
            "task_id": t["id"],
            "material_id": t["material_id"],
            "material": t["material_name"],
            "model": t["model"],
            "endpoint": t["endpoint"],
            "prompt_version": t["prompt_version"],
            "generation_started_at": t["started_at"],
            "generated_at": t["finished_at"],
        }
        units = {u["id"]: u for u in units_of(conn, t["id"])}
        targets: list[tuple[str, dict[str, Any]]] = []
        with_items = set()
        for i in items_of(conn, t["id"]):
            u = units[i["unit_id"]]
            with_items.add(u["id"])
            if kind == "questions":
                info = {
                    "item_id": i["id"],
                    "start_kind": u["start_kind"],
                    "attribute": i["attribute"],
                    "mention_key": u["payload"].get("mention_key", ""),
                    "candidate": i["text"],
                    "options": "／".join(i["payload"].get("options") or []),
                    "rank": i["payload"].get("rank", ""),
                }
            else:
                info = {
                    "row_type": "span",
                    "target_id": i["id"],
                    "review": u["payload"].get("review", ""),
                    "attribute": i["attribute"],
                    "in_list": int(bool(i["payload"].get("in_list", True))),
                    "span_text": i["text"],
                    "ranges": json.dumps(i["ranges"]),
                }
            info.update(unit_id=u["id"], generation_status=u["status"])
            targets.append((f"item:{i['id']}", info))
        for u in units.values():
            if kind == "mentions":
                info = {
                    "row_type": "review",
                    "target_id": u["id"],
                    "review": u["payload"].get("review", ""),
                }
            elif u["id"] not in with_items:
                info = {
                    "start_kind": u["start_kind"],
                    "attribute": u["attribute"],
                    "mention_key": u["payload"].get("mention_key", ""),
                }
            else:
                continue
            info.update(unit_id=u["id"], generation_status=u["status"])
            targets.append((f"unit:{u['id']}", info))
        judged: dict[str, list[dict[str, Any]]] = {}
        for rater in raters(conn, t["id"]):
            for p in PASSES:
                for (target_kind, target_id), given in latest(
                    conn, t["id"], p, rater
                ).items():
                    a = given["answer"]
                    row = {
                        "pass": p,
                        "rater": rater,
                        "complete": int(complete(kind, target_kind, a)),
                        "reference_used": int(bool(a.get("reference_used"))),
                        "note": given["note"],
                        "judged_at": given["created_at"],
                    }
                    if kind == "questions":
                        row |= {
                            k: YES_NO.get(a.get(k, ""), "")
                            for k, _ in QUESTION_VIEWPOINTS
                        }
                    else:
                        row |= {
                            "range": RANGE_LABELS.get(a.get("range", ""), ""),
                            "attribute_judgment": ATTRIBUTE_LABELS.get(
                                a.get("attribute", ""), ""
                            ),
                            "correct_attribute": a.get("correct", ""),
                            "missed": a.get("missed", ""),
                        }
                    judged.setdefault(f"{target_kind}:{target_id}", []).append(row)
        for key, info in targets:
            for row in judged.get(key) or [{}]:
                rows.append({**base, **info, **row})
    return (QUESTION_COLUMNS if kind == "questions" else MENTION_COLUMNS), rows


def spreadsheet_rows(rows):
    """Excelでモデル出力やメモが数式として実行されないようにする．"""
    return [
        {
            key: "'" + value
            if isinstance(value, str)
            and (
                value.lstrip().startswith(("=", "+", "-", "@"))
                or value.startswith(("\t", "\r", "\n"))
            )
            else value
            for key, value in row.items()
        }
        for row in rows
    ]
