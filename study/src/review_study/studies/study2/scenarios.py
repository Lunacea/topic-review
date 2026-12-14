"""研究2のシナリオの取り込みと固定した知りたい情報．"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, content_id
from review_study.studies.study2.design import LACK_TYPES, NEED_KINDS


def import_scenario(conn: sqlite3.Connection, data: dict[str, Any]) -> str:
    """模擬課題を取り込む.

    `text` は参加者に見せる状況の文であり，その人が気にしていることを日常の言葉で
    書き込む（質問の形にはしない）．`needs` の各要素は次を持つ．

    - key, text（採点者が見る指定要求），key_points（一致と判断する要点）
    - cue：状況の文のなかで，その指定要求を示している言葉．状況の文にそのまま含まれていること
    - answered：商品ページ（説明，要約，レビュー）で十分に答えられると人手で確かめたか
    - in_items：実験で見せる質問項目の一覧にあるか
    - kind：要求の三種類（answered，insufficient，unwritten）．省くと，answered から
      answered か unwritten を導く（以前の形式の課題を読むため）
    - insufficient の要求は，related_text（関連する記述．商品ページの文の一部）と
      lack_type（欠けている情報の種類）を持つ．condition_value（条件の値，例：寝室で就寝中）
      を持てば，条件の水準でも採点する
    - topic：知りたい情報の商品属性（例：モーターの音）．質問を知りたい情報に対応づける判定に使う．
      参加者内比較の計画では，回答枠にする知りたい情報（FRAME_KINDS）に必ず付け，一つの商品の
      知りたい情報どうしで重ねない（計画の作成時に確かめる．D92(1)）

    指定要求を状況の文に書き込むのは，研究者だけが知る「正解」を参加者に推測させない
    ためである．cue を必須にして，どの言葉で示したかを後から確かめられるようにする．
    """
    material_id = str(data.get("material_id") or "")
    if not material_id and data.get("productId"):
        row = conn.execute(
            "SELECT id FROM material WHERE product_id = ? ORDER BY version DESC LIMIT 1",
            (data["productId"],),
        ).fetchone()
        material_id = row["id"] if row else ""
    if not conn.execute(
        "SELECT 1 FROM material WHERE id = ?", (material_id,)
    ).fetchone():
        raise TrialError(
            "模擬課題の商品が見つからない（material_id か productId を指定する）"
        )
    text = str(data.get("text", "")).strip()
    if not text:
        raise TrialError("状況の文が空である")
    needs = list(data.get("needs") or [])
    if not needs:
        raise TrialError("課題に含めた知りたいことが一つもない")
    keys = [str(n.get("key", "")).strip() for n in needs]
    if any(not k for k in keys) or len(set(keys)) != len(keys):
        raise TrialError("知りたいことの key は空にせず，重複させない")
    for need in needs:
        if "answered" not in need:
            raise TrialError(
                "answered（商品ページで十分に答えられるか）を指定する．"
                "in_reviews（レビューに書かれているか）とは意味が違う"
            )
        cue = str(need.get("cue", "")).strip()
        if not cue or cue not in text:
            raise TrialError(f"{need.get('key')} の cue が状況の文に含まれていない")
    if "\n" in text:
        # 1行に一つの内容を書く形式：1行目はどんな人か，2行目以降は1行に知りたいことを一つだけ書く．
        # 演じる人が件数と中身を一目で確かめられるようにし，採点の単位と画面の箇条を一致させる．
        persona, concerns = scenario_lines(text)
        for need in needs:
            cue = str(need["cue"]).strip()
            if cue in persona:
                raise TrialError(
                    f"{need.get('key')}：1行目（どんな人か）に知りたいことを書かない"
                )
        for line in concerns:
            inside = [str(n.get("key")) for n in needs if str(n["cue"]).strip() in line]
            if len(inside) > 1:
                raise TrialError(
                    f"1行に知りたいことを二つ以上書かない（{'，'.join(inside)}）"
                )
    kinds = [_need_kind(n) for n in needs]
    for need, kind in zip(needs, kinds, strict=True):
        if kind == "insufficient":
            if need.get("lack_type") not in LACK_TYPES:
                raise TrialError(
                    f"{need.get('key')}：書かれているが足りない要求には lack_type"
                    f"（{', '.join(LACK_TYPES)}）を指定する"
                )
            if not str(need.get("related_text", "")).strip():
                raise TrialError(
                    f"{need.get('key')}：書かれているが足りない要求には related_text を指定する"
                )
        elif need.get("condition_value"):
            raise TrialError(
                f"{need.get('key')}：condition_value は書かれているが足りない要求にだけ付ける"
            )
    main = [n for n in needs if not n.get("answered")]
    if not main:
        raise TrialError(
            "商品ページで答えの出ない指定要求（answered: false）が一つもない"
        )
    unwritten = [n for n, k in zip(needs, kinds, strict=True) if k == "unwritten"]
    if unwritten and all(n.get("in_items") for n in unwritten):
        # 選択式の不利（候補にない要求は表せない）を測るため，候補にない事柄を少なくとも一つ含める．
        raise TrialError(
            "書かれていない指定要求のうち，質問項目にないもの（in_items: false）を一つ以上含める"
        )

    body = db.jdump({"material_id": material_id, "text": text, "needs": needs})
    scenario_id = content_id("scn", material_id, checksum(body))
    with db.transaction(conn):
        if conn.execute(
            "SELECT 1 FROM scenario WHERE id = ?", (scenario_id,)
        ).fetchone():
            return scenario_id
        db.insert(
            conn,
            "scenario",
            {
                "id": scenario_id,
                "material_id": material_id,
                "label": str(data.get("label", "")),
                "text": text,
                "author_note": str(data.get("author_note", "")),
                "created_at": db.now(),
            },
        )
        for i, need in enumerate(needs):
            db.insert(
                conn,
                "scenario_need",
                {
                    "id": content_id("snd", scenario_id, keys[i]),
                    "scenario_id": scenario_id,
                    "ord": i,
                    "key": keys[i],
                    "text": str(need.get("text", "")).strip(),
                    "cue": str(need["cue"]).strip(),
                    "key_points": str(need.get("key_points", "")).strip(),
                    "answered": int(bool(need.get("answered"))),
                    "in_items": int(bool(need.get("in_items"))),
                    "kind": kinds[i],
                    "lack_type": str(need.get("lack_type") or ""),
                    "related_text": str(need.get("related_text") or "").strip(),
                    "condition_value": str(need.get("condition_value") or "").strip(),
                    "topic": str(need.get("topic") or "").strip(),
                },
            )
    return scenario_id


def _need_kind(need: dict[str, Any]) -> str:
    """指定要求の種類．kind がなければ answered から導き，answered と矛盾すれば止める."""
    kind = need.get("kind")
    if kind is None:
        return "answered" if need.get("answered") else "unwritten"
    if kind not in NEED_KINDS:
        raise TrialError(
            f"{need.get('key')}：kind は {', '.join(NEED_KINDS)} のいずれか"
        )
    if (kind == "answered") != bool(need.get("answered")):
        raise TrialError(f"{need.get('key')}：kind と answered が食い違っている")
    return kind


def candidate_coverage(scenario: dict[str, Any]) -> float | None:
    """書かれていない指定要求のうち，質問項目の一覧で表せるものの割合（c）.

    質問項目の選択で記録する場合，書かれていない要求の再現率は原理的に c を超えない．
    仮説の非劣性がどの範囲で成り立ちうるかを見るため，課題を作った時点で報告する．
    """
    unwritten = [n for n in scenario["needs"] if n["kind"] == "unwritten"]
    return (
        round(sum(1 for n in unwritten if n["in_items"]) / len(unwritten), 4)
        if unwritten
        else None
    )


def scenario_lines(text: str) -> tuple[str, list[str]]:
    """課題文を，どんな人か（1行目）と知りたいこと・気にしていること（2行目以降）に分ける.

    課題文は1行に一つの内容を書く（改行で区切る）．改行のない以前の形式は文（．）で区切る．
    画面では知りたいことを箇条で並べ，演じる人が件数と中身を一目で確かめられるようにする．
    """
    if "\n" in text:
        parts = [line.strip() for line in text.splitlines() if line.strip()]
    else:
        parts = [f"{p.strip()}．" for p in text.split("．") if p.strip()]
    return (parts[0] if parts else ""), parts[1:]


def load_scenario(conn: sqlite3.Connection, scenario_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM scenario WHERE id = ?", (scenario_id,)).fetchone()
    if row is None:
        raise TrialError(f"模擬課題がない: {scenario_id}")
    needs = [
        dict(n)
        for n in conn.execute(
            "SELECT * FROM scenario_need WHERE scenario_id = ? ORDER BY ord",
            (scenario_id,),
        )
    ]
    persona, concerns = scenario_lines(row["text"])
    return {**dict(row), "needs": needs, "persona": persona, "concerns": concerns}


@dataclass
class SlotSpec:
    material_id: str
    item_set_id: str
    scenario_id: str
    digest_id: str | None = None
    """省略すると，その商品の最新の要約を使う（研究者が直したものを優先する）."""
