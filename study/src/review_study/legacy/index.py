"""区間の埋め込みと，関連する記述の並べ替え.

関連付けには埋め込みの類似度と文字bigramの重なりを併用する．埋め込みだけ
では型番や単位のような表記が効きにくく，文字の一致だけでは言い換えを
拾えないためである．

ここでの並べ替えは，判定に渡す候補を選ぶためのものである．上位に入らな
かったことを根拠に「回答がない」と結論づけてはならない．その判断は
`assess` 側で全区間を確かめてから行う．
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np

from review_study.core import db
from review_study.llm.adapters.base import EmbedAdapter
from review_study.materials.textseg import bigram_overlap


@dataclass
class Ranked:
    span_id: str
    score: float
    cosine: float
    overlap: float


def ensure_span_vectors(
    conn: sqlite3.Connection,
    embed: EmbedAdapter,
    spans: list[sqlite3.Row],
    *,
    batch_size: int = 64,
) -> int:
    """未計算の区間だけ埋め込みを作って保存する．作った件数を返す."""
    if not spans:
        return 0
    existing = {
        row["span_id"]
        for row in conn.execute(
            "SELECT span_id FROM span_vector WHERE model = ?", (embed.model,)
        )
    }
    todo = [s for s in spans if s["id"] not in existing]
    made = 0
    for i in range(0, len(todo), batch_size):
        chunk = todo[i : i + batch_size]
        vectors = embed.embed([s["text"] for s in chunk])
        rows = []
        for span, vec in zip(chunk, vectors, strict=True):
            arr = np.asarray(vec, dtype=np.float32)
            rows.append(
                {
                    "span_id": span["id"],
                    "model": embed.model,
                    "dim": int(arr.shape[0]),
                    "vec": arr.tobytes(),
                }
            )
        with db.transaction(conn):
            db.insert_many(conn, "span_vector", rows)
        made += len(rows)
    return made


def load_matrix(
    conn: sqlite3.Connection, model: str, span_ids: list[str]
) -> tuple[list[str], np.ndarray]:
    """保存済みの埋め込みを行列として読む．未計算の区間は含めない."""
    if not span_ids:
        return [], np.zeros((0, 0), dtype=np.float32)
    marks = ", ".join("?" for _ in span_ids)
    rows = list(
        conn.execute(
            f"SELECT span_id, dim, vec FROM span_vector WHERE model = ? AND span_id IN ({marks})",
            (model, *span_ids),
        )
    )
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    order = {sid: i for i, sid in enumerate(span_ids)}
    rows.sort(key=lambda r: order[r["span_id"]])
    dim = int(rows[0]["dim"])
    matrix = np.vstack(
        [np.frombuffer(r["vec"], dtype=np.float32, count=int(r["dim"])) for r in rows]
    )
    if matrix.shape[1] != dim:
        raise ValueError("保存された埋め込みの次元が揃っていない")
    return [r["span_id"] for r in rows], matrix


def normalize(matrix: np.ndarray) -> np.ndarray:
    if matrix.size == 0:
        return matrix
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def rank_spans(
    conn: sqlite3.Connection,
    embed: EmbedAdapter,
    spans: list[sqlite3.Row],
    query: str,
    *,
    top_k: int = 12,
    weight_cosine: float = 0.7,
) -> list[Ranked]:
    """質問項目に近い区間を並べる．戻り値は上位 `top_k` 件."""
    if not spans:
        return []
    span_ids = [s["id"] for s in spans]
    ids, matrix = load_matrix(conn, embed.model, span_ids)
    cosines: dict[str, float] = {}
    if ids:
        query_vec = normalize(embed.embed([query]))[0]
        sims = normalize(matrix) @ query_vec
        cosines = {sid: float(v) for sid, v in zip(ids, sims, strict=True)}

    ranked = []
    for span in spans:
        cos = cosines.get(span["id"], 0.0)
        overlap = bigram_overlap(query, span["text"])
        score = weight_cosine * cos + (1.0 - weight_cosine) * overlap
        ranked.append(Ranked(span["id"], score, cos, overlap))
    ranked.sort(key=lambda r: (-r.score, r.span_id))
    return ranked[:top_k]


def cluster(
    matrix: np.ndarray, *, threshold: float = 0.55, max_clusters: int = 40
) -> list[list[int]]:
    """平均連結法による階層的クラスタリング.

    外部の実装に依存させない．対象は一製品分の区間（多くても数千件）で
    あり，総当たりで足りる．しきい値はコサイン類似度で指定する．
    """
    n = matrix.shape[0]
    if n == 0:
        return []
    if n == 1:
        return [[0]]
    unit = normalize(matrix)
    sim = unit @ unit.T
    np.fill_diagonal(sim, -1.0)

    clusters: dict[int, list[int]] = {i: [i] for i in range(n)}
    active = set(range(n))
    scores = sim.copy()

    while len(active) > 1:
        best = -1.0
        pair = None
        for i in sorted(active):
            for j in sorted(active):
                if j <= i:
                    continue
                if scores[i, j] > best:
                    best = scores[i, j]
                    pair = (i, j)
        if pair is None or (best < threshold and len(active) <= max_clusters):
            break
        i, j = pair
        size_i, size_j = len(clusters[i]), len(clusters[j])
        clusters[i] = clusters[i] + clusters[j]
        for k in active:
            if k in (i, j):
                continue
            merged = (scores[i, k] * size_i + scores[j, k] * size_j) / (size_i + size_j)
            scores[i, k] = scores[k, i] = merged
        active.discard(j)
        del clusters[j]

    return [
        sorted(members)
        for _, members in sorted(clusters.items(), key=lambda kv: -len(kv[1]))
    ]


def representatives(
    matrix: np.ndarray, members: list[int], *, count: int = 4
) -> list[int]:
    """クラスタの中心に近い区間を選ぶ."""
    if not members:
        return []
    unit = normalize(matrix[members])
    centroid = unit.mean(axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm:
        centroid = centroid / norm
    sims = unit @ centroid
    order = np.argsort(-sims)
    return [members[int(i)] for i in order[:count]]
