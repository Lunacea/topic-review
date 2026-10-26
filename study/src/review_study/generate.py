"""質問項目を作る.

実験1で比べる三つの条件をここで扱う．資料として何を渡すかだけが違い，
指示文も出力の形も制約も同じである（[`prompts.py`](prompts.py)）．

| source | 渡す資料 |
|---|---|
| `product_info` | 商品情報とカテゴリだけ |
| `reviews` | レビューの抜粋だけ |
| `both` | 両方 |

以前の版（gen-1 / der-1）は，商品情報の側にだけ「まだ書かれていないことも
挙げよ」「経験属性を優先せよ」と指示し，レビューの側には「抜粋にないトピックを
足すな」と指示していた．これでは資料の違いによる効果と，指示の違いによる
効果を区別できない．とくに「経験属性を優先せよ」は，報告する指標である
経験属性の割合を直接動かしてしまう．いまはどちらの指示も外してある．

レビューを資料にしても，言語モデルは「1か月使った」という記述から
「半年後はどうか」という質問を作れる．したがって「レビューを入力にする
方法では未記述の事柄を扱えない」と一般化することはできない．この条件が
表すのは，レビューを資料としたときに何が出てくるかであって，抽出だけに
限った手法の限界ではない．

作った項目は推測であり，要望が確かめられた項目ではない．参加者に見せる
前に研究者が確認して公開する．
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from . import db, prompts
from .adapters.base import EmbedAdapter
from .ids import content_id, hash_payload
from .index import cluster, ensure_span_vectors, load_matrix, representatives
from .ingest import base_corpus, corpus_spans, product_info_text_from_row
from .llm import StructuredCaller
from .schemas import SCHEMA_VERSION, ItemGeneration

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")

SOURCES = ("product_info", "reviews", "both")
ORIGIN_OF = {"product_info": "product_info", "reviews": "review_derived", "both": "both"}
SOURCE_LABELS_JA = {
    "product_info": "商品情報から作る",
    "reviews": "レビューから作る",
    "both": "商品情報とレビューから作る",
}


@dataclass
class GenerationResult:
    item_set_id: str
    source: str
    aspect_count: int
    item_count: int
    experience_count: int
    run_ids: list[str]
    cached: bool


def unsupported_numbers(text: str, source: str) -> list[str]:
    """質問文にある数値のうち，資料に出てこないものを返す.

    資料にない数値が入っている項目は，資料から離れた推測を含む疑いがある．
    自動で捨てずに印だけ付け，研究者の確認と実験1の評定に回す．
    """
    source_numbers = set(_NUMBER.findall(source))
    return [n for n in dict.fromkeys(_NUMBER.findall(text)) if n not in source_numbers]


def review_excerpts(
    conn: sqlite3.Connection,
    embed: EmbedAdapter,
    material_id: str,
    *,
    groups: int,
    per_group: int,
    threshold: float,
) -> tuple[str, dict[int, list[str]]]:
    """レビューの区間をまとめ，まとまりごとに代表となる文を抜き出す."""
    spans = corpus_spans(conn, material_id, base_corpus(material_id), kinds=("review",))
    if not spans:
        raise ValueError("レビューの区間がない")
    ensure_span_vectors(conn, embed, spans)
    ids, matrix = load_matrix(conn, embed.model, [s["id"] for s in spans])
    by_id = {s["id"]: s for s in spans}

    picked_groups = cluster(matrix, threshold=threshold, max_clusters=groups)[:groups]
    blocks: list[str] = []
    sources: dict[int, list[str]] = {}
    for index, members in enumerate(picked_groups):
        span_ids = [ids[i] for i in representatives(matrix, members, count=per_group)]
        sources[index] = span_ids
        lines = "\n".join(f"- {by_id[sid]['text']}" for sid in span_ids)
        blocks.append(f"[トピック{index + 1}]\n{lines}")
    return "\n\n".join(blocks), sources


def build_items(
    conn: sqlite3.Connection,
    caller: StructuredCaller,
    material_id: str,
    *,
    source: str,
    embed: EmbedAdapter | None = None,
    aspect_count: int = 6,
    items_per_aspect: int = 3,
    max_chars: int = 2400,
    cluster_threshold: float = 0.55,
    excerpts_per_cluster: int = 5,
    label: str = "",
) -> GenerationResult:
    if source not in SOURCES:
        raise ValueError(f"資料の指定が不正: {source}")
    material = conn.execute("SELECT * FROM material WHERE id = ?", (material_id,)).fetchone()
    if material is None:
        raise ValueError(f"素材がない: {material_id}")

    info = product_info_text_from_row(material)[:max_chars]
    sources_by_aspect: dict[int, list[str]] = {}
    params: dict[str, object] = {
        "aspect_count": aspect_count,
        "items_per_aspect": items_per_aspect,
    }

    if source == "product_info":
        material_text = info
        material_kind = "product_info"
    else:
        if embed is None:
            raise ValueError("レビューを資料にするには埋め込みが要る")
        excerpts, sources_by_aspect = review_excerpts(
            conn,
            embed,
            material_id,
            groups=aspect_count,
            per_group=excerpts_per_cluster,
            threshold=cluster_threshold,
        )
        params |= {
            "cluster_threshold": cluster_threshold,
            "excerpts_per_cluster": excerpts_per_cluster,
            "embed_model": embed.model,
        }
        if source == "reviews":
            material_text = excerpts
            material_kind = "reviews"
        else:
            material_text = f"{info}\n\n{excerpts}"
            material_kind = "both"

    value, run_id, cached = caller.call(
        kind=f"items:{source}",
        prompt_version=prompts.ITEMS_VERSION,
        schema_version=SCHEMA_VERSION,
        model_cls=ItemGeneration,
        system=prompts.ITEMS_SYSTEM,
        user=prompts.items_user(
            material_kind=material_kind,
            material=material_text,
            aspect_count=aspect_count,
            items_per_aspect=items_per_aspect,
        ),
    )

    item_set_id = _store(
        conn,
        material_id=material_id,
        origin=ORIGIN_OF[source],
        label=label or SOURCE_LABELS_JA[source],
        model=caller.chat.model,
        prompt_version=prompts.ITEMS_VERSION,
        params={"source": source, **params},
        input_hash=hash_payload(material_text, aspect_count, items_per_aspect),
        generated=value,
        grounding_source=material_text,
        source_spans_by_aspect=sources_by_aspect,
    )
    return GenerationResult(
        item_set_id=item_set_id,
        source=source,
        aspect_count=len(value.aspects),
        item_count=value.item_count(),
        experience_count=sum(
            1 for a in value.aspects for i in a.items if i.attribute_type == "experience"
        ),
        run_ids=[run_id],
        cached=cached,
    )


def _store(
    conn: sqlite3.Connection,
    *,
    material_id: str,
    origin: str,
    label: str,
    model: str,
    prompt_version: str,
    params: dict[str, object],
    input_hash: str,
    generated: ItemGeneration,
    grounding_source: str,
    source_spans_by_aspect: dict[int, list[str]] | None = None,
) -> str:
    item_set_id = content_id(
        "iset", material_id, origin, model, prompt_version, input_hash, label
    )
    created = db.now()
    with db.transaction(conn):
        if conn.execute("SELECT 1 FROM item_set WHERE id = ?", (item_set_id,)).fetchone():
            return item_set_id
        db.insert(
            conn,
            "item_set",
            {
                "id": item_set_id,
                "material_id": material_id,
                "origin": origin,
                "label": label,
                "model": model,
                "prompt_version": prompt_version,
                "params": db.jdump(params),
                "input_hash": input_hash,
                "created_at": created,
            },
        )
        for a_index, aspect in enumerate(generated.aspects):
            aspect_id = content_id("asp", item_set_id, a_index)
            db.insert(
                conn,
                "aspect",
                {
                    "id": aspect_id,
                    "item_set_id": item_set_id,
                    "ord": a_index,
                    "name": aspect.name,
                    "description": aspect.description,
                },
            )
            spans = (source_spans_by_aspect or {}).get(a_index, [])
            for i_index, item in enumerate(aspect.items):
                flags = []
                bad = unsupported_numbers(item.text, grounding_source)
                if bad:
                    flags.append({"kind": "unsupported_number", "values": bad})
                db.insert(
                    conn,
                    "item",
                    {
                        "id": content_id("itm", aspect_id, i_index, item.text),
                        "item_set_id": item_set_id,
                        "aspect_id": aspect_id,
                        "ord": a_index * 100 + i_index,
                        "text": item.text,
                        "required_elements": db.jdump(
                            [
                                {"key": f"e{n}", "text": el.text, "evidence": el.evidence}
                                for n, el in enumerate(item.required_elements, start=1)
                            ]
                        ),
                        "attribute_type": item.attribute_type,
                        "rationale": item.rationale,
                        "source_spans": db.jdump(spans),
                        "flags": db.jdump(flags),
                        "created_at": created,
                    },
                )
    return item_set_id


def publish(
    conn: sqlite3.Connection, item_ids: list[str], *, actor: str = "researcher", note: str = ""
) -> int:
    return _set_published(conn, item_ids, True, actor, note)


def unpublish(
    conn: sqlite3.Connection, item_ids: list[str], *, actor: str = "researcher", note: str = ""
) -> int:
    return _set_published(conn, item_ids, False, actor, note)


def _set_published(
    conn: sqlite3.Connection, item_ids: list[str], published: bool, actor: str, note: str
) -> int:
    if not item_ids:
        return 0
    created = db.now()
    with db.transaction(conn):
        db.insert_many(
            conn,
            "item_publication",
            [
                {
                    "id": content_id("pub", item_id, created, int(published)),
                    "item_id": item_id,
                    "published": int(published),
                    "actor": actor,
                    "note": note,
                    "created_at": created,
                }
                for item_id in item_ids
            ],
        )
    return len(item_ids)
