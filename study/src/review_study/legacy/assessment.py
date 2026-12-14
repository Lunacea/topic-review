"""回答可能性の判定.

**要素を記録の単位にする。**質問項目ごとではなく，「回答に必要な要素」ごとに
資料を照合し，要素の状態から項目全体の状態を導く。モデルに項目全体の可否を
答えさせない。

以前の設計では，項目全体の可否をモデルに答えさせ，こちらで数えた要素の
充足と食い違ったときの扱いが決まっていなかった。そのため，要素が欠けて
いても，食い違う根拠があっても「全部回答できる」になる経路が残っていた。
導出にすれば，その食い違い自体が起こらない。

五つの約束がある。

第一に，検索の上位だけを見て「根拠がない」と決めない。上位に入らなかった
ことは，書かれていないことの根拠にならない。候補で見つからなければ，
残りの区間もすべて確かめる。

第二に，最後まで確かめられなかった要素は「確かめられていない」とする。
処理が失敗した場合は，その回で見つからなかった要素を「ない」に落とさない。

第三に，要素には安定した符号を付け，モデルにはその符号を返させる。以前は
要素名の部分一致で対応づけており，「音」が「静音モード」に当たるような
取り違えが起きた。

第四に，要素が求める根拠の種類（一例でよい／条件が分かること／傾向）を
指示に含め，一人が何か書いただけで充足としない。

第五に，根拠は保存済みの原文から取り出す。モデルには短い符号で区間を
示させ，実在する区間だけを採用する。ただし，符号が実在することと，その
区間が本当にその要素に答えていることは別である。後者は人手の参照判定で
確かめる。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from review_study.core import db
from review_study.core.db import ELEMENT_PRECEDENCE, derive_status
from review_study.core.ids import content_id
from review_study.legacy.index import ensure_span_vectors, rank_spans
from review_study.llm import prompts
from review_study.llm.adapters.base import AdapterError, EmbedAdapter
from review_study.llm.client import OutputRejected, StructuredCaller
from review_study.llm.schemas import SCHEMA_VERSION, Assessment
from review_study.materials.ingest import corpus_revision, corpus_spans


@dataclass
class ElementOutcome:
    key: str
    text: str
    evidence_type: str
    state: str
    evidence: list[dict[str, str]] = field(default_factory=list)
    note: str = ""

    def as_row(self) -> dict[str, Any]:
        return {
            "element_key": self.key,
            "element_text": self.text,
            "evidence_type": self.evidence_type,
            "state": self.state,
            "evidence": db.jdump(self.evidence),
            "note": self.note,
        }


@dataclass
class AssessOutcome:
    assessment_id: str
    status: str
    elements: list[ElementOutcome]
    examined: int
    total: int
    stages: list[str] = field(default_factory=list)
    run_ids: list[str] = field(default_factory=list)
    failure: str = ""
    conflicts: list[str] = field(default_factory=list)
    stopped_early: bool = False

    @property
    def evidence(self) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for element in self.elements:
            for ev in element.evidence:
                out.append({**ev, "element": element.text})
        return out

    @property
    def missing(self) -> list[str]:
        return [e.text for e in self.elements if e.state in ("absent", "unverified")]


def parse_elements(raw: Any) -> list[dict[str, str]]:
    """保存された必要要素を，符号つきの形にそろえる.

    古い形（文字列の配列）でも読めるようにしておく。符号は並び順から作る。
    """
    items = list(raw or [])
    out: list[dict[str, str]] = []
    for i, item in enumerate(items, start=1):
        if isinstance(item, str):
            out.append({"key": f"e{i}", "text": item, "evidence": "instance"})
        else:
            out.append(
                {
                    "key": str(item.get("key") or f"e{i}"),
                    "text": str(item.get("text", "")),
                    "evidence": str(item.get("evidence", "instance")),
                }
            )
    return [e for e in out if e["text"]]


def _passages(spans: list[sqlite3.Row]) -> tuple[str, dict[str, str], dict[str, str]]:
    """モデルに渡す資料と，符号から区間ID・原文IDへの対応表を作る."""
    lines = []
    span_of: dict[str, str] = {}
    doc_of: dict[str, str] = {}
    for i, span in enumerate(spans, start=1):
        label = f"S{i}"
        span_of[label] = span["id"]
        doc_of[label] = span["document_id"]
        origin = "商品説明" if span["doc_kind"] == "product_info" else "レビュー"
        if span["doc_kind"] == "supplement":
            origin = "使用経験者の投稿"
        source = span["doc_external_id"] or origin
        lines.append(f"[{label}] （{origin}／{source}）{span['text']}")
    return "\n".join(lines), span_of, doc_of


def _judge(
    caller: StructuredCaller,
    *,
    question: str,
    elements: list[dict[str, str]],
    spans: list[sqlite3.Row],
) -> tuple[Assessment, dict[str, str], dict[str, str], str]:
    passages, span_of, doc_of = _passages(spans)
    value, run_id, _ = caller.call(
        kind="assess",
        prompt_version=prompts.ASSESS_VERSION,
        schema_version=SCHEMA_VERSION,
        model_cls=Assessment,
        system=prompts.ASSESS_SYSTEM,
        user=prompts.assess_user(
            question=question, elements=elements, passages=passages
        ),
    )
    return value, span_of, doc_of, run_id


class _Collector:
    """まとまりごとの判定を，要素の単位で集める.

    三つの規則がある。

    第一に，**肯定的な状態への更新には，そのまとまりのなかで示された有効な
    根拠を要求する。**以前の判定で付いた根拠を流用させない。そうしないと，
    先に「条件が合うか分からない」で付いた引用を使って，あとから根拠なしに
    「根拠がある」へ昇格できてしまう。

    第二に，**根拠を示せない肯定的な判定を「ない」に落とさない。**引用が
    実在しないことは，資料に根拠がないことの証明ではない。そのまとまりの
    出力が使えなかったのだから，未検証として扱う。

    第三に，**すべてのまとまりで判定された要素だけを「ない」と結論できる。**
    要素の判定が返らなかったまとまり，判断できないと返ったまとまり，出力が
    使えなかったまとまりがあれば，その要素は確かめ切れていない。

    肯定と否定で必要な確かめ方が違うことに注意する。「根拠がある」は一つの
    まとまりで示せれば足りる。「ない」はすべてのまとまりを確かめて初めて
    言える。したがって，確かめ切れていないことは否定の結論だけを妨げる。
    """

    def __init__(self, elements: list[dict[str, str]]) -> None:
        self.elements = elements
        self.by_key = {e["key"]: e for e in elements}
        self.state: dict[str, str] = {e["key"]: "unverified" for e in elements}
        self.evidence: dict[str, list[dict[str, str]]] = {
            e["key"]: [] for e in elements
        }
        self.notes: dict[str, str] = {e["key"]: "" for e in elements}
        self.conflicts: list[str] = []
        self.unknown_keys: list[str] = []
        self.all_batches_ok = True
        self.batches = 0
        self.judged: dict[str, int] = {e["key"]: 0 for e in elements}
        self.unusable: dict[str, int] = {e["key"]: 0 for e in elements}
        self.unchecked: dict[str, int] = {e["key"]: 0 for e in elements}

    def add(
        self, value: Assessment, span_of: dict[str, str], doc_of: dict[str, str]
    ) -> None:
        self.batches += 1
        seen_keys: set[str] = set()
        for judged in value.elements:
            key = judged.key.strip()
            if key not in self.by_key:
                if key not in self.unknown_keys:
                    self.unknown_keys.append(key[:40])
                continue
            if key in seen_keys:
                # 同じ要素を二度返してきた。あとの判定は採らない。
                continue
            seen_keys.add(key)

            if judged.state == "unverified":
                # 「この資料だけでは判断できない」。確かめたことにはしない。
                self.unchecked[key] += 1
                continue

            self.judged[key] += 1

            # このまとまりのなかで実在を確かめられた引用
            cited: list[dict[str, str]] = []
            for ev in judged.evidence:
                label = ev.span.strip()
                span_id = span_of.get(label)
                if span_id is None:
                    continue
                cited.append(
                    {
                        "span_id": span_id,
                        "document_id": doc_of.get(label, ""),
                        "condition": ev.condition.strip()[:120],
                    }
                )

            state = judged.state
            if state in ("supported", "conditional", "contradicted") and not cited:
                # 根拠を示せない肯定的な判定。「ない」に落とさず，使えなかった
                # 出力として数える。
                self.unusable[key] += 1
                continue

            for entry in cited:
                if entry not in self.evidence[key]:
                    self.evidence[key].append(entry)
            if ELEMENT_PRECEDENCE[state] > ELEMENT_PRECEDENCE[self.state[key]]:
                self.state[key] = state
                self.notes[key] = judged.note

        for text in value.conflicts[:4]:
            body = text.strip()[:160]
            if body and body not in self.conflicts:
                self.conflicts.append(body)

    def batch_failed(self) -> None:
        self.batches += 1
        self.all_batches_ok = False

    def _fully_checked(self, key: str) -> bool:
        """その要素を「ない」と結論してよいか."""
        return (
            self.all_batches_ok
            and self.judged[key] == self.batches
            and self.unusable[key] == 0
            and self.unchecked[key] == 0
        )

    def finish(self) -> list[ElementOutcome]:
        out: list[ElementOutcome] = []
        for element in self.elements:
            key = element["key"]
            state = self.state[key]
            if state == "absent" and not self._fully_checked(key):
                state = "unverified"
            out.append(
                ElementOutcome(
                    key=key,
                    text=element["text"],
                    evidence_type=element["evidence"],
                    state=state,
                    evidence=self.evidence[key],
                    note=self.notes[key],
                )
            )
        return out

    def settled(self) -> bool:
        """すべての要素に根拠が揃ったか（打ち切りの判断に使う）."""
        return bool(self.elements) and all(
            self.state[e["key"]] == "supported" for e in self.elements
        )

    def composed_across_documents(self) -> list[str]:
        """一つの要素の根拠が複数の原文にまたがっている場合を印として残す.

        これは誤結合の疑いを示すだけで，**要素ごとに別の原文が一つずつ付く
        場合は検知しない。**「半年使った」と「異音はない」が別々の人の記述
        でも，それぞれ一つの原文なら印が付かない。同じ使用事例における条件と
        結果の対応は，この印では判別できない（4.2節）。
        """
        out = []
        for element in self.elements:
            docs = {
                e["document_id"]
                for e in self.evidence[element["key"]]
                if e["document_id"]
            }
            if len(docs) > 1 and element["evidence"] != "general":
                out.append(element["key"])
        return out

    def documents_per_element(self) -> dict[str, list[str]]:
        """要素ごとに，根拠がどの原文から来たか．事例の対応を人手で確かめるための記録."""
        return {
            e["key"]: sorted(
                {x["document_id"] for x in self.evidence[e["key"]] if x["document_id"]}
            )
            for e in self.elements
        }


def _evidence_source(conn: sqlite3.Connection, span_ids: list[str]) -> str:
    if not span_ids:
        return ""
    marks = ", ".join("?" for _ in span_ids)
    kinds = {
        row["kind"]
        for row in conn.execute(
            "SELECT DISTINCT d.kind AS kind FROM span s JOIN document d ON d.id = s.document_id "
            f"WHERE s.id IN ({marks})",
            tuple(span_ids),
        )
    }
    if kinds == {"product_info"}:
        return "product_info"
    if "product_info" in kinds:
        return "mixed"
    if "supplement" in kinds:
        return "supplement"
    return "review"


def assess_item(
    conn: sqlite3.Connection,
    caller: StructuredCaller,
    embed: EmbedAdapter,
    *,
    item_id: str,
    corpus_key: str,
    top_k: int = 12,
    sweep_batch: int = 10,
    stop_on_answerable: bool = True,
) -> AssessOutcome:
    """一つの質問項目を，要素ごとに判定する.

    `stop_on_answerable` を真にすると，すべての要素に根拠が揃った時点で
    残りの区間を見ない。処理量を抑えられるが，後に出てくる反例は確かめ
    ない。資料全体の整合まで見たい場合は偽にする。どちらで実行したかは
    coverage に残す。
    """
    item = conn.execute("SELECT * FROM item WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        raise ValueError(f"質問項目がない: {item_id}")
    item_set = conn.execute(
        "SELECT * FROM item_set WHERE id = ?", (item["item_set_id"],)
    ).fetchone()
    material_id = item_set["material_id"]
    revision = corpus_revision(conn, corpus_key)

    spans = corpus_spans(conn, material_id, corpus_key)
    if not spans:
        raise ValueError("判定の対象となる区間がない")
    ensure_span_vectors(conn, embed, spans)

    elements = parse_elements(db.jload(item["required_elements"], []))
    if not elements:
        raise ValueError(f"回答に必要な要素がない: {item_id}")
    by_id = {s["id"]: s for s in spans}
    collector = _Collector(elements)

    stages: list[str] = []
    run_ids: list[str] = []
    failures: list[str] = []
    examined_ids: set[str] = set()
    stopped_early = False

    def look_at(chunk: list[sqlite3.Row]) -> None:
        try:
            value, span_of, doc_of, run_id = _judge(
                caller, question=item["text"], elements=elements, spans=chunk
            )
            run_ids.append(run_id)
            examined_ids.update(s["id"] for s in chunk)
            collector.add(value, span_of, doc_of)
        except OutputRejected as exc:
            run_ids.append(exc.run_id)
            failures.append(f"判定を採用しなかった: {exc}")
            collector.batch_failed()
        except AdapterError as exc:
            failures.append(f"判定に失敗した: {exc}")
            collector.batch_failed()

    stages.append("candidates")
    ranked = rank_spans(conn, embed, spans, item["text"], top_k=top_k)
    look_at([by_id[r.span_id] for r in ranked])

    if not (stop_on_answerable and collector.settled()):
        rest = [s for s in spans if s["id"] not in examined_ids]
        if rest:
            stages.append("sweep")
        for i in range(0, len(rest), sweep_batch):
            look_at(rest[i : i + sweep_batch])
            if stop_on_answerable and collector.settled():
                stopped_early = i + sweep_batch < len(rest)
                break
    else:
        stopped_early = len(examined_ids) < len(spans)

    outcomes = collector.finish()
    status = derive_status([e.state for e in outcomes])
    all_spans = [ev["span_id"] for e in outcomes for ev in e.evidence]

    assessment_id = content_id("asm", item_id, corpus_key, revision, db.now())
    row = {
        "id": assessment_id,
        "item_id": item_id,
        "corpus_key": corpus_key,
        "corpus_revision": revision,
        "status": status,
        "evidence": db.jdump(
            [
                {
                    "span_id": ev["span_id"],
                    "element": e.text,
                    "condition": ev["condition"],
                }
                for e in outcomes
                for ev in e.evidence
            ]
        ),
        "missing": db.jdump(
            [e.text for e in outcomes if e.state in ("absent", "unverified")]
        ),
        "conflicts": db.jdump(collector.conflicts[:8]),
        "explanation": "",
        "coverage": db.jdump(
            {
                "examined_spans": len(examined_ids),
                "total_spans": len(spans),
                "stages": stages,
                "complete": len(examined_ids) == len(spans),
                "stopped_early": stopped_early,
                "all_batches_ok": collector.all_batches_ok,
                "element_states": {e.key: e.state for e in outcomes},
                "composed_across_documents": collector.composed_across_documents(),
                "documents_per_element": collector.documents_per_element(),
                "unknown_element_keys": collector.unknown_keys,
                "batches": collector.batches,
                "judged_per_element": collector.judged,
                "unusable_per_element": {
                    k: v for k, v in collector.unusable.items() if v
                },
                "unchecked_per_element": {
                    k: v for k, v in collector.unchecked.items() if v
                },
            }
        ),
        "evidence_source": _evidence_source(conn, all_spans),
        "run_ids": db.jdump(run_ids),
        "failure": " / ".join(failures)[:1000],
        "created_at": db.now(),
    }
    with db.transaction(conn):
        db.insert(conn, "assessment", row)
        db.insert_many(
            conn,
            "assessment_element",
            [
                {
                    "id": content_id("ase", assessment_id, e.key),
                    "assessment_id": assessment_id,
                    "ord": i,
                    **e.as_row(),
                }
                for i, e in enumerate(outcomes)
            ],
        )

    return AssessOutcome(
        assessment_id=assessment_id,
        status=status,
        elements=outcomes,
        examined=len(examined_ids),
        total=len(spans),
        stages=stages,
        run_ids=run_ids,
        failure=row["failure"],
        conflicts=collector.conflicts,
        stopped_early=stopped_early,
    )


def assess_item_set(
    conn: sqlite3.Connection,
    caller: StructuredCaller,
    embed: EmbedAdapter,
    *,
    item_set_id: str,
    corpus_key: str,
    top_k: int = 12,
    sweep_batch: int = 10,
    only_published: bool = False,
    stop_on_answerable: bool = True,
) -> list[AssessOutcome]:
    query = "SELECT id FROM item_current WHERE item_set_id = ?"
    if only_published:
        query += " AND published = 1"
    item_ids = [r["id"] for r in conn.execute(query + " ORDER BY ord", (item_set_id,))]
    return [
        assess_item(
            conn,
            caller,
            embed,
            item_id=item_id,
            corpus_key=corpus_key,
            top_k=top_k,
            sweep_batch=sweep_batch,
            stop_on_answerable=stop_on_answerable,
        )
        for item_id in item_ids
    ]


def latest_assessment(
    conn: sqlite3.Connection,
    item_id: str,
    corpus_key: str,
    *,
    revision: int | None = None,
) -> sqlite3.Row | None:
    if revision is None:
        return conn.execute(
            "SELECT * FROM assessment WHERE item_id = ? AND corpus_key = ? "
            "ORDER BY rowid DESC LIMIT 1",
            (item_id, corpus_key),
        ).fetchone()
    return conn.execute(
        "SELECT * FROM assessment WHERE item_id = ? AND corpus_key = ? AND corpus_revision = ? "
        "ORDER BY rowid DESC LIMIT 1",
        (item_id, corpus_key, revision),
    ).fetchone()


def assessment_elements(
    conn: sqlite3.Connection, assessment_id: str
) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM assessment_element WHERE assessment_id = ? ORDER BY ord",
            (assessment_id,),
        )
    )
