"""投稿済みのレビューの判定表，二度の判定と確定．"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.analysis import passes
from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.studies.study1.service import mention_choices

POSTED_LABELS = {
    "same": "同じ経験",
    "different": "異なる経験",
    "undecidable": "判断できない",
}

POSTED_PASS_LABELS = {**POSTED_LABELS, "unrelated": "対象の経験について述べていない"}

POSTED_CONSENSUS = "consensus"

POSTED_CODERS = 2


def _review_docs(
    conn: sqlite3.Connection, material_id: str
) -> tuple[dict[str, str], dict[str, str]]:
    """レビューの外部IDか文書ID → 文書ID と，文書ID → 判定表に出すレビューの名前（外部IDがなければ文書ID）."""
    docs: dict[str, str] = {}
    names: dict[str, str] = {}
    for d in conn.execute(
        "SELECT id, external_id FROM document WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
        (material_id,),
    ):
        docs[d["id"]] = d["id"]
        names[d["id"]] = str(d["external_id"] or d["id"])
        if d["external_id"]:
            docs[str(d["external_id"])] = d["id"]
    return docs, names


def import_posted(
    conn: sqlite3.Connection,
    material_id: str,
    rows: list[dict[str, Any]],
    *,
    coder: str = "",
) -> int:
    """以前の手順（2名の判定と協議）の判定を取り込む．戻り値は保存した行数.

    各行は mention（対象の言及の key），review（抽出したレビューの外部IDか文書ID），label
    （same，different，undecidable），excerpt（抽出した記述．任意），coder（行ごとの採点者．
    省略すると引数の coder）を持つ．対象の言及を含むレビュー自身は抽出元にできない．
    筆者1人の判定（import_posted_pass）を取り込んだ商品には取り込まない（判定の手順を混ぜない）．
    """
    if conn.execute(
        "SELECT 1 FROM posted_pass WHERE material_id = ? LIMIT 1", (material_id,)
    ).fetchone():
        raise TrialError(
            "この商品は筆者1人の判定（--pass）で集計している．2名の判定（--coder）は取り込まない"
        )
    mentions = {
        r["key"]: dict(r)
        for r in conn.execute(
            "SELECT * FROM mention WHERE material_id = ?", (material_id,)
        )
    }
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    docs, _ = _review_docs(conn, material_id)
    out = []
    for i, row in enumerate(rows, start=1):
        who = str(row.get("coder") or coder).strip()
        key, review = (
            str(row.get("mention", "")).strip(),
            str(row.get("review", "")).strip(),
        )
        label = str(row.get("label", "")).strip()
        if not who:
            raise TrialError(f"{i}件目：採点者がない")
        if key not in mentions:
            raise TrialError(f"{i}件目：この商品の言及ではない（{key}）")
        if review not in docs:
            raise TrialError(f"{i}件目：この商品のレビューではない（{review}）")
        if docs[review] == mentions[key]["document_id"]:
            raise TrialError(
                f"{i}件目：対象の言及を含むレビュー自身は比較用の集計に使わない（{key}）"
            )
        if label not in POSTED_LABELS:
            raise TrialError(
                f"{i}件目：label は {', '.join(POSTED_LABELS)} のいずれか（{label}）"
            )
        out.append(
            {
                "id": random_id("pjd"),
                "material_id": material_id,
                "mention_id": mentions[key]["id"],
                "document_id": docs[review],
                "excerpt": str(row.get("excerpt", "")).strip(),
                "coder": who,
                "label": label,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "posted_judgment", out)
    return len(out)


def posted_mode(conn: sqlite3.Connection, material_id: str) -> str:
    """投稿済みのレビューの集計の判定の手順．single は筆者1人の2回の判定（D90），legacy は以前の2名の判定.

    筆者1人の判定の行があるか，どちらの行もない商品は single とする．2名の判定の行だけがある商品（版17までの
    記録）は legacy とし，以前の規則で読む．
    """
    if conn.execute(
        "SELECT 1 FROM posted_pass WHERE material_id = ? LIMIT 1", (material_id,)
    ).fetchone():
        return "single"
    if conn.execute(
        "SELECT 1 FROM posted_judgment WHERE material_id = ? LIMIT 1", (material_id,)
    ).fetchone():
        return "legacy"
    return "single"


def _mention_text(conn: sqlite3.Connection, mention_id: str) -> str:
    return "…".join(
        r["text"]
        for r in conn.execute(
            "SELECT text FROM mention_range WHERE mention_id = ? AND role = 'target' ORDER BY start",
            (mention_id,),
        )
    )


def posted_units(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    """判定の対象（採用した言及と候補のレビューの組）.

    採用した言及（mention_choice の最後の登録が adopted）ごとに，その言及を含まないレビューのうち，同じ
    商品属性（トピック）の言及があるレビューを候補にする．候補の記述（statements）は，そのレビューの同じ
    商品属性の言及の原文すべてである．判定と件数の単位はレビュー1件である（修士論文7.3.4）．
    同じ商品属性の記述の抽出は，商品ごとに登録した言及（人が確かめた範囲）を使う．
    """
    choices = mention_choices(conn, material_id)
    mentions = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM mention WHERE material_id = ? ORDER BY ord, key",
            (material_id,),
        )
    ]
    _, names = _review_docs(conn, material_id)
    texts = {m["id"]: _mention_text(conn, m["id"]) for m in mentions}
    out = []
    for m in mentions:
        choice = choices.get(m["id"])
        if not choice or choice["decision"] != "adopted":
            continue
        by_doc: dict[str, list[dict[str, Any]]] = {}
        for other in mentions:
            if (
                other["topic"] == m["topic"]
                and other["document_id"] != m["document_id"]
            ):
                by_doc.setdefault(other["document_id"], []).append(other)
        for document_id, found in by_doc.items():
            out.append(
                {
                    "mention_id": m["id"],
                    "mention": m["key"],
                    "topic": m["topic"],
                    "mention_text": texts[m["id"]],
                    "claim": choice["content"],
                    "document_id": document_id,
                    "review": names.get(document_id, document_id),
                    "candidates": " ".join(o["key"] for o in found),
                    "statements": " ／ ".join(texts[o["id"]] for o in found),
                }
            )
    return out


def _latest_posted(conn: sqlite3.Connection, material_id: str) -> passes.Latest:
    latest = passes.empty()
    for r in conn.execute(
        "SELECT * FROM posted_pass WHERE material_id = ? ORDER BY rowid", (material_id,)
    ):
        latest[r["pass"]][(r["mention_id"], r["document_id"])] = r["label"]
    return latest


def _posted_row(unit: dict[str, Any], pass_: str) -> dict[str, Any]:
    return {
        "pass": pass_,
        **{
            k: unit[k]
            for k in (
                "mention",
                "topic",
                "mention_text",
                "claim",
                "review",
                "candidates",
                "statements",
            )
        },
        "label": "",
    }


def posted_sheet(
    conn: sqlite3.Connection, material_id: str, pass_: str = "1"
) -> list[dict[str, Any]]:
    """投稿済みのレビューの集計の判定表（1回目か2回目）.

    対象の言及の原文と，記述の内容を表す文（claim）は伏せずに出す．候補のレビューは対象の言及ごとにまとめ，
    対象の言及の順と，対象の言及の中の候補の順を回ごとに異なる種で無作為にする．ほかの回の判定は出さない．
    判定者は label に same，different，undecidable，unrelated のいずれかを書く．
    """
    if pass_ not in ("1", "2"):
        raise TrialError("判定表の回は 1 か 2")
    groups: dict[str, list[dict[str, Any]]] = {}
    for u in posted_units(conn, material_id):
        groups.setdefault(u["mention_id"], []).append(u)
    rng = passes.rng("posted", material_id, pass_)
    order = sorted(groups)
    rng.shuffle(order)
    rows = []
    for mention_id in order:
        units = sorted(groups[mention_id], key=lambda u: u["document_id"])
        rng.shuffle(units)
        rows.extend(_posted_row(u, pass_) for u in units)
    return rows


def posted_disagreements(
    conn: sqlite3.Connection, material_id: str
) -> list[dict[str, Any]]:
    """1回目と2回目の判定が異なった組の決め直しの表．両方の判定を示し，label に決め直した値を書く."""
    latest = _latest_posted(conn, material_id)
    rows = []
    for u in posted_units(conn, material_id):
        key = (u["mention_id"], u["document_id"])
        state, _ = passes.status(latest, key)
        if state not in ("disagree", "resolved"):
            continue
        rows.append(
            {
                **_posted_row(u, "final"),
                "pass1": latest["1"][key],
                "pass2": latest["2"][key],
                "label": latest["final"].get(key, "") if state == "resolved" else "",
            }
        )
    passes.rng("posted", material_id, "final").shuffle(rows)
    return rows


def import_posted_pass(
    conn: sqlite3.Connection, material_id: str, pass_: str, rows: list[dict[str, Any]]
) -> int:
    """筆者1人の判定表（1回目・2回目・決め直し）を取り込む．label が空の行は飛ばす．戻り値は保存した行数.

    label は same，different，undecidable，unrelated（日本語の名前も可）．2回目は1回目を判定した組だけ，
    決め直しは2回の判定が異なった組だけを受け付ける．
    """
    if pass_ not in passes.PASSES:
        raise TrialError(f"判定の回は {', '.join(passes.PASSES)} のいずれか")
    mentions = {
        r["key"]: r["id"]
        for r in conn.execute(
            "SELECT id, key FROM mention WHERE material_id = ?", (material_id,)
        )
    }
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    docs, _ = _review_docs(conn, material_id)
    units = {
        (u["mention_id"], u["document_id"]) for u in posted_units(conn, material_id)
    }
    latest = _latest_posted(conn, material_id)
    by_name = {v: k for k, v in POSTED_PASS_LABELS.items()}
    out = []
    for i, row in enumerate(rows, start=2):
        raw = str(row.get("label", "")).strip()
        if not raw:
            continue
        label = by_name.get(raw, raw)
        if label not in POSTED_PASS_LABELS:
            raise TrialError(
                f"{i}行目：label は {', '.join(POSTED_PASS_LABELS)} のいずれか（{raw}）"
            )
        marked = str(row.get("pass", "")).strip()
        if marked and marked != pass_:
            raise TrialError(
                f"{i}行目：{marked}回目の判定表の行を {pass_} として取り込もうとしている"
            )
        key, review = (
            str(row.get("mention", "")).strip(),
            str(row.get("review", "")).strip(),
        )
        if key not in mentions:
            raise TrialError(f"{i}行目：この商品の言及ではない（{key}）")
        if review not in docs:
            raise TrialError(f"{i}行目：この商品のレビューではない（{review}）")
        pair = (mentions[key], docs[review])
        if pair not in units:
            raise TrialError(
                f"{i}行目：判定の対象ではない組である（{key}，{review}）．判定表の行だけを取り込む"
            )
        problem = passes.check(latest, pair, pass_)
        if problem:
            raise TrialError(f"{i}行目：{problem}（{key}，{review}）")
        out.append(
            {
                "id": random_id("ppj"),
                "material_id": material_id,
                "pass": pass_,
                "mention_id": pair[0],
                "document_id": pair[1],
                "label": label,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "posted_pass", out)
    return len(out)


def posted_records(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    """組ごとの判定の記録（分析用）．pass1，pass2，final と，確定した判定（label）と状態."""
    latest = _latest_posted(conn, material_id)
    out = []
    for u in posted_units(conn, material_id):
        key = (u["mention_id"], u["document_id"])
        state, label = passes.status(latest, key)
        out.append(
            {
                **{
                    k: v for k, v in u.items() if k not in ("mention_id", "document_id")
                },
                "pass1": latest["1"].get(key, ""),
                "pass2": latest["2"].get(key, ""),
                "final": latest["final"].get(key, ""),
                "label": label or "",
                "status": state,
            }
        )
    return out


POSTED_TABLES = {
    "posted-sheet-1": (
        lambda conn, material_id: posted_sheet(conn, material_id, "1"),
        [
            "pass",
            "mention",
            "topic",
            "mention_text",
            "claim",
            "review",
            "candidates",
            "statements",
            "label",
        ],
    ),
    "posted-sheet-2": (
        lambda conn, material_id: posted_sheet(conn, material_id, "2"),
        [
            "pass",
            "mention",
            "topic",
            "mention_text",
            "claim",
            "review",
            "candidates",
            "statements",
            "label",
        ],
    ),
    "posted-final": (
        posted_disagreements,
        [
            "pass",
            "mention",
            "topic",
            "mention_text",
            "claim",
            "review",
            "candidates",
            "statements",
            "pass1",
            "pass2",
            "label",
        ],
    ),
    "posted": (
        posted_records,
        [
            "mention",
            "topic",
            "review",
            "candidates",
            "pass1",
            "pass2",
            "final",
            "label",
            "status",
        ],
    ),
}


def posted_table(
    conn: sqlite3.Connection, material_id: str, name: str
) -> tuple[list[str], list[dict[str, Any]]]:
    if name not in POSTED_TABLES:
        raise TrialError(f"表の名前は {', '.join(POSTED_TABLES)} のいずれか")
    rows_of, columns = POSTED_TABLES[name]
    return columns, rows_of(conn, material_id)


def _posted_legacy(
    conn: sqlite3.Connection, material_id: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """以前の2名の判定の組ごとの値.

    独立に判定した採点者（consensus 以外）のうち，抽出しなかった人は「抽出なし」とみなす．
    協議後の判定があればそれを使い，なければ全員が抽出して同じ判定なら agreed，そうでなければ
    disagree（協議待ち）とする．採点者が1名なら single とし，集計に使わない．
    """
    latest: dict[tuple[str, str], dict[str, str]] = {}
    coders: set[str] = set()
    for r in conn.execute(
        "SELECT * FROM posted_judgment WHERE material_id = ? ORDER BY rowid",
        (material_id,),
    ):
        latest.setdefault((r["mention_id"], r["document_id"]), {})[r["coder"]] = r[
            "label"
        ]
        if r["coder"] != POSTED_CONSENSUS:
            coders.add(r["coder"])
    out = {}
    for pair, labels in latest.items():
        independent = {c: labels.get(c, "") for c in sorted(coders)}
        if POSTED_CONSENSUS in labels:
            status, label = "consensus", labels[POSTED_CONSENSUS]
        elif len(coders) < POSTED_CODERS:
            status, label = "single", None
        elif len(set(independent.values())) == 1:
            status, label = "agreed", next(iter(independent.values()))
        else:
            status, label = "disagree", None
        out[pair] = {"status": status, "label": label, "coders": independent}
    return out


def posted_consolidated(
    conn: sqlite3.Connection, material_id: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """対象の言及と候補のレビューの組ごとの確定した判定（label．未確定なら None）と状態（status）.

    筆者1人の判定（posted_mode = single）では，判定の対象のすべての組を返し，2回の判定が一致した値か
    決め直した値を確定とする．以前の2名の判定（legacy）は，判定した組を以前の規則で読む．
    """
    if posted_mode(conn, material_id) == "legacy":
        return _posted_legacy(conn, material_id)
    latest = _latest_posted(conn, material_id)
    out = {}
    for u in posted_units(conn, material_id):
        key = (u["mention_id"], u["document_id"])
        state, label = passes.status(latest, key)
        out[key] = {"status": state, "label": label, "coders": {}}
    return out


def posted_agreement(conn: sqlite3.Connection, material_id: str) -> dict[str, Any]:
    """判定の一致.

    筆者1人の判定では，1回目と2回目の一致率とκ係数（評定者内の一致）と決め直しの進み具合
    （passes.agreement）．pending は確定していない組の数．以前の2名の判定では，協議前の抽出の一致と
    判定の一致．
    """
    if posted_mode(conn, material_id) == "legacy":
        pairs = list(_posted_legacy(conn, material_id).values())
        multi = [p for p in pairs if len(p["coders"]) >= POSTED_CODERS]
        both = [p for p in multi if all(p["coders"].values())]
        return {
            "mode": "legacy",
            "pairs": len(multi),
            "extraction_agreement": (len(both) / len(multi)) if multi else None,
            "label_agreement": (
                sum(len(set(p["coders"].values())) == 1 for p in both) / len(both)
            )
            if both
            else None,
            "pending": sum(p["status"] == "disagree" for p in pairs),
        }
    keys = [
        (u["mention_id"], u["document_id"]) for u in posted_units(conn, material_id)
    ]
    result = passes.agreement(_latest_posted(conn, material_id), keys)
    return {
        "mode": "single",
        **result,
        "pending": result["units"] - result["agreed"] - result["resolved"],
    }
