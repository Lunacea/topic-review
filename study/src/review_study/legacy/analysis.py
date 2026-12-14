"""集計.

実験1（質問項目の出所による違い）と実験2（自動判定と人手参照判定の一致）
を集計する．

自動判定の精度は，研究者が訂正する前の出力に対して出す．訂正後の表示を
精度として数えると，実際より良い値になる．また，失敗した判定を分母から
外した値を出す場合は，失敗率を必ず併記する．
"""

from __future__ import annotations

import hashlib
import itertools
import random
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from review_study.analysis.stats import cohen_kappa as cohen_kappa
from review_study.core import db
from review_study.legacy.assessment import latest_assessment
from review_study.legacy.index import normalize
from review_study.llm.adapters.base import EmbedAdapter

STATUSES = ("answerable", "partial", "not_found", "undetermined")


# --- 実験1 ---------------------------------------------------------------


@dataclass
class ItemSetSummary:
    item_set_id: str
    origin: str
    label: str
    items: int
    experience_by_model: int
    rated_items: int
    experience_by_judges: int
    grounded_items: int
    mean_relevance: float | None
    status_counts: dict[str, int] = field(default_factory=dict)
    unanswered_experience_relevant: int = 0
    matched_in_other: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_set_id": self.item_set_id,
            "origin": self.origin,
            "label": self.label,
            "items": self.items,
            "experience_by_model": self.experience_by_model,
            "rated_items": self.rated_items,
            "experience_by_judges": self.experience_by_judges,
            "grounded_items": self.grounded_items,
            "mean_relevance": self.mean_relevance,
            "status_counts": self.status_counts,
            "unanswered_experience_relevant": self.unanswered_experience_relevant,
            "matched_in_other": self.matched_in_other,
        }


def _majority(values: list[str]) -> str | None:
    if not values:
        return None
    counts = Counter(values).most_common()
    if len(counts) > 1 and counts[0][1] == counts[1][1]:
        return None
    return counts[0][0]


def rating_pool(
    conn: sqlite3.Connection, item_set_ids: list[str], per_set: int | None = None
) -> list[str]:
    """実験1で評定する質問項目．どの作り方の集合からも同じ数だけ選ぶ.

    作り方によって出てくる質問項目の数が違うため，そのまま評定して件数を比べると，
    多く作る方式が有利になる．集合ごとに同じ数を，集合ごとに決まった順で選ぶ．
    `per_set` を省くと，最も少ない集合の数にそろえる．
    """
    if not item_set_ids:
        return []
    by_set: dict[str, list[str]] = {}
    for set_id in item_set_ids:
        by_set[set_id] = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM item WHERE item_set_id = ? ORDER BY ord", (set_id,)
            )
        ]
    smallest = min(len(v) for v in by_set.values())
    n = smallest if per_set is None else per_set
    if n < 1 or n > smallest:
        raise ValueError(f"1集合あたりの数は1〜{smallest}にする")
    pool: list[str] = []
    for set_id, ids in by_set.items():
        seed = int(hashlib.sha256(set_id.encode("utf-8")).hexdigest()[:12], 16)
        chosen = set(random.Random(seed).sample(ids, n))
        pool += [i for i in ids if i in chosen]
    return pool


def rq0_summary(
    conn: sqlite3.Connection,
    embed: EmbedAdapter,
    *,
    item_set_ids: list[str],
    corpus_key: str,
    relevance_threshold: int = 4,
    match_threshold: float = 0.8,
) -> dict[str, Any]:
    """質問項目の出所ごとの内訳と，集合どうしの重なりを求める.

    主要な指標は「レビューに回答がなく，経験属性であり，購買判断に有用と
    評定された項目」の件数である．提案の前提が成り立つかはここで決まる．
    """
    summaries: list[ItemSetSummary] = []
    texts: dict[str, list[tuple[str, str]]] = {}

    for item_set_id in item_set_ids:
        item_set = conn.execute(
            "SELECT * FROM item_set WHERE id = ?", (item_set_id,)
        ).fetchone()
        if item_set is None:
            raise ValueError(f"質問項目の集合がない: {item_set_id}")
        items = list(
            conn.execute(
                "SELECT * FROM item WHERE item_set_id = ? ORDER BY ord", (item_set_id,)
            )
        )
        texts[item_set_id] = [(i["id"], i["text"]) for i in items]

        ratings: dict[str, list[sqlite3.Row]] = defaultdict(list)
        if items:
            marks = ", ".join("?" for _ in items)
            for row in conn.execute(
                f"SELECT * FROM item_rating WHERE item_id IN ({marks})",
                tuple(i["id"] for i in items),
            ):
                ratings[row["item_id"]].append(row)

        status_counts: Counter[str] = Counter()
        experience_judges = 0
        grounded = 0
        rated = 0
        relevances: list[float] = []
        target = 0

        for item in items:
            assessment = latest_assessment(conn, item["id"], corpus_key)
            status = assessment["status"] if assessment else "unassessed"
            status_counts[status] += 1

            rows = ratings.get(item["id"], [])
            if not rows:
                continue
            rated += 1
            attr = _majority([r["attribute_type"] for r in rows])
            if attr == "experience":
                experience_judges += 1
            if all(r["grounded"] for r in rows):
                grounded += 1
            mean_relevance = sum(r["relevance"] for r in rows) / len(rows)
            relevances.append(mean_relevance)
            answerable = _majority([r["answerable"] for r in rows])
            if (
                attr == "experience"
                and answerable in ("no", "partial")
                and mean_relevance >= relevance_threshold
            ):
                target += 1

        summaries.append(
            ItemSetSummary(
                item_set_id=item_set_id,
                origin=item_set["origin"],
                label=item_set["label"],
                items=len(items),
                experience_by_model=sum(
                    1 for i in items if i["attribute_type"] == "experience"
                ),
                rated_items=rated,
                experience_by_judges=experience_judges,
                grounded_items=grounded,
                mean_relevance=(sum(relevances) / len(relevances))
                if relevances
                else None,
                status_counts=dict(status_counts),
                unanswered_experience_relevant=target,
            )
        )

    overlaps = _overlap(embed, texts, match_threshold)
    for summary in summaries:
        summary.matched_in_other = overlaps.get(summary.item_set_id, 0)

    return {
        "corpus_key": corpus_key,
        "relevance_threshold": relevance_threshold,
        "match_threshold": match_threshold,
        "item_sets": [s.as_dict() for s in summaries],
        "note": (
            "『レビューに回答がなく，経験属性であり，購買判断に有用』と評定された"
            "項目の件数が主要な指標である．評定が付いていない項目は分母に入れない．"
        ),
    }


def _overlap(
    embed: EmbedAdapter, texts: dict[str, list[tuple[str, str]]], threshold: float
) -> dict[str, int]:
    """集合どうしで内容が重なる項目の件数を数える."""
    if len(texts) < 2:
        return {k: 0 for k in texts}
    vectors = {
        key: normalize(embed.embed([t for _, t in items]))
        if items
        else np.zeros((0, 1))
        for key, items in texts.items()
    }
    result: dict[str, int] = {}
    for key, matrix in vectors.items():
        other = [v for k, v in vectors.items() if k != key and v.size]
        if not other or not matrix.size:
            result[key] = 0
            continue
        stacked = np.vstack(other)
        sims = matrix @ stacked.T
        result[key] = int((sims.max(axis=1) >= threshold).sum())
    return result


# --- 実験2 ---------------------------------------------------------------


def fleiss_kappa(
    assignments: list[list[str]], labels: tuple[str, ...] = STATUSES
) -> float | None:
    """評定者数が一定の場合の一致度．各要素は一つの対象への全評定."""
    rows = [row for row in assignments if row]
    if not rows:
        return None
    sizes = {len(r) for r in rows}
    if len(sizes) != 1:
        return None
    raters = sizes.pop()
    if raters < 2:
        return None
    n = len(rows)
    counts = [[row.count(label) for label in labels] for row in rows]
    p_i = [
        (sum(c * c for c in row) - raters) / (raters * (raters - 1)) for row in counts
    ]
    p_bar = sum(p_i) / n
    p_j = [sum(row[j] for row in counts) / (n * raters) for j in range(len(labels))]
    pe = sum(p * p for p in p_j)
    if pe >= 1.0:
        return None
    return (p_bar - pe) / (1 - pe)


def _prf(matrix: dict[tuple[str, str], int], label: str) -> dict[str, float]:
    tp = matrix.get((label, label), 0)
    predicted = sum(v for (_, pred), v in matrix.items() if pred == label)
    actual = sum(v for (ref, _), v in matrix.items() if ref == label)
    precision = tp / predicted if predicted else 0.0
    recall = tp / actual if actual else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "support": actual}


def rq2_summary(
    conn: sqlite3.Connection,
    *,
    item_ids: list[str],
    corpus_key: str,
    corpus_revision: int | None = None,
) -> dict[str, Any]:
    """自動判定と人手参照判定を突き合わせる.

    **資料の版をそろえてから比べる。**版を指定しないと，投稿が加わった後の
    自動判定と，加わる前の人手判定を比べてしまう。指定がなければ，その
    対象集合の現在の版を使う。
    """
    if corpus_revision is None:
        row = conn.execute(
            "SELECT revision FROM corpus WHERE key = ?", (corpus_key,)
        ).fetchone()
        corpus_revision = int(row["revision"]) if row else 1
    per_item: list[dict[str, Any]] = []
    matrix: Counter[tuple[str, str]] = Counter()
    judge_labels: dict[str, dict[str, str]] = defaultdict(dict)
    failures = 0
    assessed = 0
    evidence_hits = 0
    evidence_checked = 0

    for item_id in item_ids:
        assessment = latest_assessment(
            conn, item_id, corpus_key, revision=corpus_revision
        )
        if assessment is None:
            continue
        assessed += 1
        if assessment["failure"]:
            failures += 1

        rows = list(
            conn.execute(
                "SELECT * FROM reference_judgment WHERE item_id = ? AND corpus_key = ? "
                "AND corpus_revision = ? ORDER BY rowid",
                (item_id, corpus_key, corpus_revision),
            )
        )
        latest_per_judge: dict[str, sqlite3.Row] = {}
        for row in rows:
            latest_per_judge[row["judge"]] = row
        for judge, row in latest_per_judge.items():
            judge_labels[judge][item_id] = row["status"]

        reference = _majority([r["status"] for r in latest_per_judge.values()])
        entry = {
            "item_id": item_id,
            "ai_status": assessment["status"],
            "reference_status": reference,
            "judges": len(latest_per_judge),
            "failure": bool(assessment["failure"]),
        }
        if reference is not None:
            matrix[(reference, assessment["status"])] += 1
            # 根拠の一致は，両方が「答えがある」とした項目だけで見る．参照判定が
            # 「ない」とした項目を入れると，分類の誤りを根拠の不一致として二重に数える．
            if assessment["status"] in ("answerable", "partial") and reference in (
                "answerable",
                "partial",
            ):
                evidence_checked += 1
                ai_spans = {e["span_id"] for e in db.jload(assessment["evidence"], [])}
                ref_spans: set[str] = set()
                for row in latest_per_judge.values():
                    ref_spans |= {e for e in db.jload(row["evidence"], [])}
                if ai_spans & ref_spans:
                    evidence_hits += 1
                entry["evidence_agrees"] = bool(ai_spans & ref_spans)
        per_item.append(entry)

    compared = sum(matrix.values())
    accuracy = (
        sum(v for (ref, pred), v in matrix.items() if ref == pred) / compared
        if compared
        else None
    )
    wrong_answerable = sum(
        v
        for (ref, pred), v in matrix.items()
        if pred == "answerable" and ref != "answerable"
    )
    predicted_answerable = sum(
        v for (_, pred), v in matrix.items() if pred == "answerable"
    )
    should_request = sum(v for (ref, _), v in matrix.items() if ref != "answerable")
    missed_requests = wrong_answerable
    per_class = {label: _prf(matrix, label) for label in STATUSES}
    supported = [v["f1"] for v in per_class.values() if v["support"]]
    macro_f1 = sum(supported) / len(supported) if supported else None

    pairs = {}
    common_judges = sorted(judge_labels)
    for a, b in itertools.combinations(common_judges, 2):
        shared = sorted(set(judge_labels[a]) & set(judge_labels[b]))
        if shared:
            pairs[f"{a}|{b}"] = cohen_kappa(
                [judge_labels[a][i] for i in shared],
                [judge_labels[b][i] for i in shared],
            )

    all_items = sorted({i for labels in judge_labels.values() for i in labels})
    rows_for_fleiss = [
        [judge_labels[j][i] for j in common_judges if i in judge_labels[j]]
        for i in all_items
    ]

    return {
        "corpus_key": corpus_key,
        "corpus_revision": corpus_revision,
        "items_assessed": assessed,
        "items_compared": compared,
        "accuracy": accuracy,
        "macro_f1": macro_f1,
        # 分母の違う三つを別々に出す。ひとつの「誤answerable率」では読み違える。
        "wrong_answerable_over_all": (wrong_answerable / compared)
        if compared
        else None,
        "wrong_answerable_over_predicted": (
            wrong_answerable / predicted_answerable if predicted_answerable else None
        ),
        "missed_request_rate": (
            missed_requests / should_request if should_request else None
        ),
        "per_class": per_class,
        "confusion": {f"{ref}->{pred}": v for (ref, pred), v in sorted(matrix.items())},
        "judges": common_judges,
        "cohen_kappa": pairs,
        "fleiss_kappa": fleiss_kappa(rows_for_fleiss),
        "failure_rate": failures / assessed if assessed else None,
        "evidence_agreement": (
            evidence_hits / evidence_checked if evidence_checked else None
        ),
        "per_item": per_item,
        "note": (
            "研究者が訂正した後の表示ではなく，自動判定の元の出力と比較している。"
            "失敗した判定も分母に含め，失敗率を併記する。"
            "evidence_agreement は，自動判定と参照判定の両方が答えありとした項目のうち，"
            "区間がひとつでも重なる割合であり，"
            "引用が意味的にその要素を支持しているかの評定ではない。"
        ),
    }


# --- 実験4 ---------------------------------------------------------------


def rq3_gain(
    conn: sqlite3.Connection,
    *,
    item_ids: list[str],
    corpus_key: str,
    before: int,
    after: int,
) -> dict[str, Any]:
    """投稿の前後で，新たに根拠が得られた（質問，要素）の組を数える.

    投稿の件数では数えない。ひとつの充実した投稿と，同じ内容を三つに分けた
    投稿で点が変わってしまうためである。数えるのは「どの要素に根拠が付いた
    か」であり，同じ組は一度だけ数える。

    **基準時点の判定がない組は，利得に数えない。**以前は欠測を「確かめられて
    いない」で埋めていたため，投稿が一件もなくても，あとから判定しただけで
    利得が計上された。基準がない組は `not_evaluable` として別に数える。

    「別の原文からの根拠が加わった」ことは，独立した裏づけとは限らない。
    同じ人の追記，転載，一つの投稿の分割でも原文は別になる。ここでは
    `additional_document_evidence` と呼び，独立性は主張しない。
    """
    if before >= after:
        raise ValueError("before は after より小さい版でなければならない")

    def states(revision: int) -> dict[tuple[str, str], tuple[str, set[str]]]:
        out: dict[tuple[str, str], tuple[str, set[str]]] = {}
        for item_id in item_ids:
            row = latest_assessment(conn, item_id, corpus_key, revision=revision)
            if row is None:
                continue
            for element in conn.execute(
                "SELECT * FROM assessment_element WHERE assessment_id = ? ORDER BY ord",
                (row["id"],),
            ):
                docs = {
                    e.get("document_id", "") for e in db.jload(element["evidence"], [])
                }
                out[(item_id, element["element_key"])] = (element["state"], docs)
        return out

    old_states = states(before)
    new_states = states(after)

    # その間に，**この対象集合へ**入った投稿。以前は item_id だけで数えて
    # いたため，別の条件・別の参加者・比較の後の投稿まで混ざっていた。
    into_corpus = conn.execute(
        "SELECT COUNT(*) AS n FROM supplement "
        "WHERE corpus_key = ? AND corpus_revision > ? AND corpus_revision <= ?",
        (corpus_key, before, after),
    ).fetchone()["n"]
    marks = ", ".join("?" for _ in item_ids) or "''"
    addressed = conn.execute(
        f"SELECT COUNT(*) AS n FROM supplement WHERE corpus_key = ? "
        f"AND corpus_revision > ? AND corpus_revision <= ? AND item_id IN ({marks})",
        (corpus_key, before, after, *item_ids),
    ).fetchone()["n"]
    untracked = conn.execute(
        "SELECT COUNT(*) AS n FROM supplement WHERE corpus_key = '' OR corpus_revision = 0"
    ).fetchone()["n"]

    newly: list[dict[str, str]] = []
    additional: list[dict[str, str]] = []
    not_evaluable: list[dict[str, str]] = []
    for key, (state, docs) in new_states.items():
        if key not in old_states:
            not_evaluable.append(
                {
                    "item_id": key[0],
                    "element_key": key[1],
                    "reason": "基準時点の判定がない",
                }
            )
            continue
        was, old_docs = old_states[key]
        if state == "supported" and was != "supported":
            newly.append({"item_id": key[0], "element_key": key[1], "from": was})
        elif state == "supported" and was == "supported" and docs - old_docs:
            additional.append({"item_id": key[0], "element_key": key[1]})
    for key in old_states:
        if key not in new_states:
            not_evaluable.append(
                {
                    "item_id": key[0],
                    "element_key": key[1],
                    "reason": "比較時点の判定がない",
                }
            )

    return {
        "corpus_key": corpus_key,
        "revisions": {"before": before, "after": after},
        # 対象集合へ入った件数と，この質問宛ての件数は別に数える。ある質問への
        # 投稿が，別の質問の根拠になることもあるため。
        "supplements_into_corpus": into_corpus,
        "supplements_addressed_to_these_items": addressed,
        "supplements_without_corpus_record": untracked,
        "newly_supported_elements": len(newly),
        "additional_document_evidence": len(additional),
        "not_evaluable_elements": len(not_evaluable),
        "detail": {
            "newly_supported": newly,
            "additional_document_evidence": additional,
            "not_evaluable": not_evaluable,
        },
        "note": (
            "数えるのは（質問，要素）の組であり，投稿の件数ではない。"
            "基準時点の判定がない組は利得に数えず not_evaluable とする。"
            "additional_document_evidence は別の原文から根拠が加わったことを指し，"
            "投稿者や使用事例が独立であることは確かめていない。"
            "投稿の件数は，この対象集合の before より後 after 以下の版に入ったものだけを数える。"
            "0件の場合，利得は資料の再判定によるものであり投稿の効果ではない。"
            "件数が1件以上あっても，新しい根拠がその投稿に由来することの保証にはならない。"
            "評価に使うモデル・指示文・採点条件を前後でそろえ，根拠の出どころを確かめる。"
        ),
    }
