"""固定した商品ページの復元と，表示・質問生成に渡す情報の組み立て．"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum
from review_study.llm.schemas import SENTIMENT_LABELS_JA
from review_study.studies.study2.design import LEGACY_UI, normalize_ui, spec_rows
from review_study.studies.study2.invitations import (
    condition_of,
    is_within,
    method_of,
    slot_for_phase,
)
from review_study.studies.study2.scenarios import load_scenario


def page(conn: sqlite3.Connection, session: sqlite3.Row, phase: int) -> dict[str, Any]:
    """参加者に見せる商品ページ．固定した内容から組み立てる."""
    slot = slot_for_phase(conn, session, phase)
    snap = conn.execute(
        "SELECT * FROM snapshot WHERE id = ?", (slot["snapshot_id"],)
    ).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定した商品ページが見つからないか，内容が保存時と一致しない")
    payload = db.jload(snap["payload"], {})
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for span in payload["spans"]:
        by_doc.setdefault(span["document_id"], []).append(span)
    reviews = []
    for doc in payload["reviews"]:
        sentences = [
            {"id": s["id"], "text": doc["text"][s["start"] : s["end"]]}
            for s in sorted(by_doc.get(doc["id"], []), key=lambda x: x["ord"])
        ]
        reviews.append({**doc, "sentences": sentences})
    topics = []
    for topic in payload["topics"]:
        items = [i for i in payload["items"] if i["topic_id"] == topic["id"]]
        if items:
            topics.append({**topic, "items": items})
    scenario = (
        load_scenario(conn, slot["scenario_id"])
        if phase == 1 or is_within(session)
        else None
    )
    ratings = [r["rating"] for r in reviews if r.get("rating")]
    mention_topics_of: dict[str, list[str]] = {}
    for m in payload.get("mentions") or []:
        mention_topics_of.setdefault(m["topic"], []).append(m["id"])
    digest = payload.get("digest")
    if digest:
        digest = {
            **digest,
            "features": [
                {
                    **f,
                    "sentiment_label": SENTIMENT_LABELS_JA.get(f["sentiment"], ""),
                    "mention_ids": mention_topics_of.get(f["name"], []),
                }
                for f in digest["features"]
            ],
        }
    mentions = {}
    for m in payload.get("mentions") or []:
        mentions[m["id"]] = {
            **m,
            "target_text": "…".join(r["text"] for r in m["targets"]),
            "context_text": "…".join(r["text"] for r in m["contexts"]),
        }
    return {
        "phase": phase,
        "method": method_of(session, phase),
        "condition": condition_of(session, phase),
        "slot": dict(slot),
        "material": payload["material"],
        "mentions": mentions,
        "mention_topics": list(dict.fromkeys(m["topic"] for m in mentions.values())),
        "sentence_offsets": {
            sp["id"]: (sp["document_id"], sp["start"], sp["end"])
            for sp in payload["spans"]
        },
        "vocab": payload.get("vocab") or {},
        "spec_rows": spec_rows(payload["material"]["spec_text"]),
        "description_paragraphs": [
            p.strip()
            for p in payload["material"]["description"].split("\n")
            if p.strip()
        ],
        "rating_average": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "rating_count": len(ratings),
        "reviews": reviews,
        "topics": topics,
        "item_text": {i["id"]: i["text"] for i in payload["items"]},
        "topic_items": {t["name"]: t["items"] for t in topics},
        "unwritten_topics": [
            t["name"]
            for t in topics
            if t["name"] in set(payload.get("absent_topics") or [])
        ],
        "sentence_text": {s["id"]: s["text"] for r in reviews for s in r["sentences"]},
        "scenario": scenario,
        "digest": digest,
        "existing": payload.get("existing") or {},
        "ui": normalize_ui({**LEGACY_UI, **(payload.get("ui") or {})}),
    }


def apply_feature(view: dict[str, Any], feature_key: str) -> dict[str, Any]:
    """特徴のボタンで絞り込んだレビューと，強調する文の印を返す.

    計画に言及があれば，特徴を言及のトピックとして扱う．絞り込むのはそのトピックの言及を含む
    レビューであり，強調するのは言及の対象の範囲に重なる文である（立場別の反応で言及を
    単位にする計画では，画面で言及の範囲そのものを強調する）．言及がなければ，要約の根拠の
    文で絞り込む．絞り込んでも記録の対象は変わらない．見えるレビューが変わるだけである．
    """
    feature = None
    if view["digest"] and feature_key:
        feature = next(
            (f for f in view["digest"]["features"] if f["key"] == feature_key), None
        )
    if feature is None:
        return {
            "feature": None,
            "reviews": view["reviews"],
            "highlight": set(),
            "topic": "",
        }
    if feature.get("mention_ids"):
        ranges = [
            (view["mentions"][mid]["document_id"], r["start"], r["end"])
            for mid in feature["mention_ids"]
            for r in view["mentions"][mid]["targets"]
        ]
        marked = {
            sid
            for sid, (doc, start, end) in view["sentence_offsets"].items()
            if any(doc == d and start < e and s < end for d, s, e in ranges)
        }
        docs = {view["mentions"][mid]["document_id"] for mid in feature["mention_ids"]}
        shown = [r for r in view["reviews"] if r["id"] in docs]
    else:
        marked = set(feature["span_ids"])
        shown = [
            r for r in view["reviews"] if any(s["id"] in marked for s in r["sentences"])
        ]
    return {
        "feature": feature,
        "reviews": shown,
        "highlight": marked,
        "topic": feature["name"],
    }


def topic_names(view: dict[str, Any]) -> list[str]:
    """立場別の反応で「レビューにないことを知りたい」を付けられるトピック."""
    names = [f["name"] for f in (view["digest"] or {}).get("features", [])] or list(
        view["mention_topics"]
    )
    return list(dict.fromkeys([*names, *view["unwritten_topics"]]))


def review_topics(view: dict[str, Any]) -> dict[str, list[str]]:
    """レビューごとに，言及のあるトピック（本文での出現順）."""
    out: dict[str, list[tuple[int, str]]] = {}
    for m in view["mentions"].values():
        first = min(r["start"] for r in m["targets"])
        out.setdefault(m["document_id"], []).append((first, m["topic"]))
    return {
        rid: list(dict.fromkeys(t for _, t in sorted(pairs)))
        for rid, pairs in out.items()
    }


def effective_review_topics(
    view: dict[str, Any], global_topic: str, chosen: dict[str, str]
) -> dict[str, str]:
    """レビューごとに強調するトピック．レビューで選んだトピックを優先し，なければ特徴のトピックを使う."""
    topics = review_topics(view)
    out = {}
    for review in view["reviews"]:
        rid = review["id"]
        if rid in chosen:
            out[rid] = chosen[rid]
        elif global_topic in topics.get(rid, []):
            out[rid] = global_topic
        else:
            out[rid] = ""
    return out


ALL_TOPICS = "*"
"""mention_pieces で，トピックによらずすべての言及を強調する指定."""


def mention_pieces(
    view: dict[str, Any], topic: str | dict[str, str]
) -> dict[str, list[dict[str, Any]]]:
    """選んだトピックの言及を強調するための，レビューごとの本文の区切り.

    topic は，すべてのレビューに共通のトピックか，レビューごとのトピック（review_id → トピック）である．
    対象の範囲は反応できる部分，文脈の範囲は弱く強調する部分になる．連続しない範囲を
    持つ言及では，最初の範囲にだけ反応のメニューを付け，ほかの範囲はそこへの案内にする．
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for review in view["reviews"]:
        text = review["text"]
        labels: list[tuple[str, str]] = [("plain", "")] * len(text)
        this = topic.get(review["id"], "") if isinstance(topic, dict) else topic
        chosen = [
            m
            for m in view["mentions"].values()
            if this
            and (this == ALL_TOPICS or m["topic"] == this)
            and m["document_id"] == review["id"]
        ]
        for m in chosen:
            for r in m["contexts"]:
                for i in range(r["start"], r["end"]):
                    if labels[i][0] == "plain":
                        labels[i] = ("context", m["id"])
        for m in chosen:
            for r in m["targets"]:
                for i in range(r["start"], r["end"]):
                    labels[i] = ("target", m["id"])
        pieces: list[dict[str, Any]] = []
        seen: set[str] = set()
        start = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or labels[i] != labels[start]:
                kind, mention_id = labels[start]
                first = kind == "target" and mention_id not in seen
                if kind == "target":
                    seen.add(mention_id)
                pieces.append(
                    {
                        "text": text[start:i],
                        "kind": kind,
                        "mention_id": mention_id,
                        "first": first,
                    }
                )
                start = i
        # 言及の最後の範囲に印を付ける．研究1の回答の集計（機能A）を，その範囲の直後に出すために使う．
        last: dict[str, dict[str, Any]] = {}
        for piece in pieces:
            piece["last"] = False
            if piece["kind"] == "target":
                last[piece["mention_id"]] = piece
        for piece in last.values():
            piece["last"] = True
        out[review["id"]] = pieces
    return out


def _sentence_context(view: dict[str, Any], span_id: str) -> tuple[str, str]:
    """文と重なる言及のトピック（一つに決まるときだけ）と文脈.

    推定に渡す商品とレビューの情報は方式によらず共通にし，方式の差を購入検討者から
    得られる情報に限るため，文への反応にも，言及への反応と同じ注釈の情報を渡す．
    """
    if span_id not in view["sentence_offsets"]:
        return "", ""
    doc, start, end = view["sentence_offsets"][span_id]
    hits = [
        m
        for m in view["mentions"].values()
        if m["document_id"] == doc
        and any(r["start"] < end and start < r["end"] for r in m["targets"])
    ]
    topics = {m["topic"] for m in hits}
    context = "…".join(m["context_text"] for m in hits if m["context_text"])
    return (next(iter(topics)) if len(topics) == 1 else ""), context


def _target_column(view: dict[str, Any], target: str) -> str:
    """立場別の反応の対象が，文（span_id）か言及（mention_id）か．計画の設定で決まる."""
    if view["ui"]["target_unit"] == "mention":
        if target not in view["mentions"]:
            raise TrialError("この商品ページの言及ではない")
        return "mention_id"
    if target not in view["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")
    return "span_id"


def _check_cases(
    view: dict[str, Any], cases: dict[str, str] | None, forms: list[str] | None
) -> tuple[dict[str, str], list[str]]:
    from review_study.llm.requests import FORMS
    from review_study.materials.targets import CASE_FIELDS

    vocab = view["vocab"]
    out = {}
    for field, value in (cases or {}).items():
        value = str(value).strip()
        if not value:
            continue
        if field not in CASE_FIELDS or value not in vocab.get(field, []):
            raise TrialError("「どの場合について」は選択肢から選んでください")
        out[field] = value
    chosen = [f for f in FORMS if f in set(forms or [])]
    if len(chosen) != len(set(forms or [])):
        raise TrialError("「どんな情報を」の選択肢が不正である")
    return out, chosen


def passage_spec(
    view: dict[str, Any],
    column: str,
    target: str,
    lack_types: list[str],
    detail: dict[str, Any],
) -> dict[str, Any]:
    """記述箇所を起点にした生成の入力（共通入力を除く）．column は mention_id か span_id.

    本人の入力（note，lack_types．以前の画面の記録では cases，forms）と，指定した記述のトピックを渡す．指定した記述の原文
    （target_*，context_text）は，以前の第二の群の role_blind の相と，指定情報を加えない入力で生成し直す
    補助分析（regeneration）でだけ空にする（D57，D76）．「判断材料になった」は生成の起点にも入力にもしない．
    """
    mention = view["mentions"][target] if column == "mention_id" else None
    return {
        "kind": "detail",
        "start": "passage",
        "product": view["material"]["name"],
        "target_id": mention["key"] if mention else target,
        "target_text": mention["target_text"]
        if mention
        else view["sentence_text"][target],
        "context_text": mention["context_text"] if mention else "",
        "topic": mention["topic"] if mention else "",
        "cases": detail.get("cases", {}),
        "forms": detail.get("forms", []),
        "note": detail.get("note", ""),
        "lack_types": lack_types,
    }


def record_passage_spec(
    view: dict[str, Any], record: sqlite3.Row | dict[str, Any]
) -> dict[str, Any]:
    """記述箇所への「もっと詳しく知りたい」の記録（trial_record の行）から，そのときの生成の入力を組み立て直す."""
    column = "mention_id" if record["mention_id"] else "span_id"
    lack = [t for t in (record["text"] or "").split(",") if t]
    detail = (
        db.jload(record["detail"], {})
        if isinstance(record["detail"], str)
        else (record["detail"] or {})
    )
    return passage_spec(view, column, record[column], lack, detail)


SPEC_FIELDS = ("target_id", "target_text", "context_text")


def generation_context(view: dict[str, Any]) -> dict[str, Any]:
    """生成の共通入力．商品情報，全レビューの本文，言及IDと原文の対応，トピック一覧を同じ順で渡す.

    条件によらず同じ内容になる．採点用の課題・質問内容，報告の状態，使用経験者の回答は含めない．
    """
    material = view["material"]
    return {
        "product": material["name"],
        "spec_text": material.get("spec_text", ""),
        "description": material.get("description", ""),
        "reviews": [
            {"id": r.get("external_id") or r["id"], "text": r["text"]}
            for r in view["reviews"]
        ],
        "mentions": [
            {
                "id": m["key"],
                "topic": m["topic"],
                "review": next(
                    (
                        r.get("external_id") or r["id"]
                        for r in view["reviews"]
                        if r["id"] == m["document_id"]
                    ),
                    "",
                ),
                "target_text": m["target_text"],
                "context_text": m["context_text"],
            }
            for m in view["mentions"].values()
        ],
        "topics": list(
            dict.fromkeys(
                [*view["mention_topics"], *(t["name"] for t in view["topics"])]
            )
        ),
    }


def generation_input(
    view: dict[str, Any], spec: dict[str, Any], condition: str
) -> dict[str, Any]:
    """条件に応じた生成の入力．role_blind では指定した記述の原文だけを空にし，トピックは残す."""
    out = {**spec, "context": generation_context(view)}
    if condition == "role_blind":
        out |= {field: "" for field in SPEC_FIELDS}
    return out
