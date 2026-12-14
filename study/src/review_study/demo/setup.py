"""画面を確かめるためのデモ素材.

Amazon Reviews 2023（McAuley Lab）から2商品を選び，商品情報とレビューの一部を
日本語に翻訳したものを使う（`demo/amazon2023_ja.json`）．質問項目と模擬課題，
言及の範囲，研究1の回答の選択肢（二つの文）と採否，研究2の必須情報と採点の例，条件の語彙はデモのために手で書いたもので，モデルの出力ではない．レビューの要約と特徴は，
研究室のサーバの qwen3.8 で作った出力を元に，レビュー本文と照らして直したものである
（直した点は要約の note に書いてある）．

デモの招待コードは使い回せる．終わったあとに同じコードを入れると，新しい
セッションが始まる．この一式は実験の結果ではない．商品には翻訳した印
（edited）を付け，質問項目の集合には「デモ用」と書いてある．
"""

from __future__ import annotations

import json
import sqlite3
from functools import cache
from importlib import resources
from typing import Any

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core.ids import content_id
from review_study.materials import digest as digest_mod
from review_study.materials import targets
from review_study.materials.ingest import import_material
from review_study.materials.publication import publish
from review_study.participants import participation
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import scoring

DEMO_NOTE = "デモ用に手で用意したもの．モデルの出力ではない．"
DEMO_EXPERIMENT = "デモ（実験2）"
DEMO_CODES = {
    "role": "demo-role",
    "free_text": "demo-free",
    "reactions": "demo-reactions",
    "comments": "demo-comments",
}
"""本実験の三つの方式と，予備調査だけで試す文へのコメントの方式."""
DEMO_ANSWER_CODE = "demo-answer"
DEMO_UI = {
    "target_unit": "mention",
    "detail_fields": "cases_forms",
    "confirm": True,
    "inference": "template",
    "agreement_display": True,
}
"""研究2のデモの画面の設定．言及を反応の対象にし，知りたいことを任意で書き添える欄（cases_forms）を使い，
推定した依頼を購入検討者に確かめてもらう．デモでは，研究1の回答の集計（機能A）も商品ページに出す．
研究2の実験の計画では出さない（agreement_display の既定．方式によらず同じ商品ページを示すため）．"""
DEMO_WITHIN_EXPERIMENT = "デモ（研究2・二群の参加者内比較）"
DEMO_WITHIN_CODES = {"role": "demo-g1", "free_text": "demo-g1-free"}
"""現在の研究2の本実験の形．キーは前半の方式で，demo-g1 は前半が提案の方式・後半が自由記述，
demo-g1-free はその逆（どちらも1件目の商品から）．本実験では四通りの順を招待のまとまりで均衡化する.

計画の名前（DEMO_WITHIN_EXPERIMENT）は，作成済みのデモのデータベースで同じ計画を指すように変えない．"""
DEMO_WITHIN_ANSWER_CODE = "demo-answer-g1"
DEMO_OWNER_A1_EXPERIMENT = "デモ（研究1・A1）"
DEMO_OWNER_A1_CODE = "demo-owner-a1"
"""使用条件を尋ねない研究1の主評価（A1）の画面のデモ."""
DEMO_OWNER_A1_EXPERIMENT_2 = "デモ（研究1・A1・商品2）"
DEMO_PARTICIPATION_CODES = {
    "owner_first": "demo-owner-u1",
    "answer_first": "demo-owner-u2",
}
"""研究1と研究2の回答をまとめた1回の参加のデモ（入口は /u）．demo-owner-u1 は研究1が先，demo-owner-u2 は
研究2が先．研究1は両商品（DEMO_OWNER_A1_EXPERIMENT と DEMO_OWNER_A1_EXPERIMENT_2），研究2は参加者内比較の計画."""
DEMO_OWNER_EXPERIMENT = "デモ（研究1・使用経験者）"
DEMO_OWNER_CODE = "demo-owner"
DEMO_OWNER_CODES = {"role": DEMO_OWNER_CODE, "reactions": "demo-owner-reactions"}
"""研究1の第一段階の方式ごとのデモのコード．立場別の反応以外は予備調査で試す方式."""
DEMO_OWNER_CONDITIONS = {
    "period": ["1か月未満", "1か月〜1年", "1年以上"],
    "scene": ["寝室（大人）", "子ども部屋", "仕事部屋・書斎", "旅行先"],
    "usage": ["音を大きめにしている", "音を小さめにしている"],
}
"""研究1のデモの使用条件の選択肢．デモのために手で決めたもの."""


@cache
def _demo_text() -> str:
    return (
        resources.files("review_study")
        .joinpath("demo/amazon2023_ja.json")
        .read_text(encoding="utf-8")
    )


def demo_data() -> dict[str, Any]:
    """翻訳した素材，質問項目，模擬課題．呼び出しごとに独立した値を返す．"""
    return json.loads(_demo_text())


def _build_item_set(
    conn: sqlite3.Connection,
    material_id: str,
    item_set_id: str,
    topics: list[dict[str, Any]],
) -> None:
    created = db.now()
    item_ids: list[str] = []
    with db.transaction(conn):
        db.insert(
            conn,
            "item_set",
            {
                "id": item_set_id,
                "material_id": material_id,
                "origin": "product_info",
                "label": "デモ用（手で用意した質問項目）",
                "model": "（手書き）",
                "prompt_version": "demo",
                "params": db.jdump({"note": DEMO_NOTE}),
                "input_hash": "demo",
                "created_at": created,
            },
        )
        for t_index, topic in enumerate(topics):
            topic_id = content_id("asp", item_set_id, t_index)
            db.insert(
                conn,
                "aspect",
                {
                    "id": topic_id,
                    "item_set_id": item_set_id,
                    "ord": t_index,
                    "name": topic["name"],
                    "description": "",
                },
            )
            for i_index, item in enumerate(topic["items"]):
                item_id = content_id("itm", topic_id, i_index, item["text"])
                db.insert(
                    conn,
                    "item",
                    {
                        "id": item_id,
                        "item_set_id": item_set_id,
                        "aspect_id": topic_id,
                        "ord": t_index * 100 + i_index,
                        "text": item["text"],
                        "required_elements": db.jdump(
                            [
                                {
                                    "key": "e1",
                                    "text": item["text"][:60],
                                    "evidence": "instance",
                                }
                            ]
                        ),
                        "attribute_type": item["attribute"],
                        "rationale": DEMO_NOTE,
                        "source_spans": db.jdump([]),
                        "flags": db.jdump([]),
                        "created_at": created,
                    },
                )
                item_ids.append(item_id)
    publish(conn, item_ids, actor="demo", note=DEMO_NOTE)


def _ensure_product(
    conn: sqlite3.Connection, material: dict[str, Any], max_span_chars: int
) -> tuple[str, str]:
    material_id = content_id("mat", material["productId"], material["version"])
    if not conn.execute(
        "SELECT 1 FROM material WHERE id = ?", (material_id,)
    ).fetchone():
        material_id = import_material(conn, material, max_span_chars=max_span_chars)
    item_set_id = content_id("iset", material_id, "demo")
    if not conn.execute(
        "SELECT 1 FROM item_set WHERE id = ?", (item_set_id,)
    ).fetchone():
        _build_item_set(
            conn, material_id, item_set_id, demo_data()["topics"][material["productId"]]
        )
    return material_id, item_set_id


def setup(conn: sqlite3.Connection, *, max_span_chars: int = 120) -> dict[str, Any]:
    """デモ一式を用意する．すでにあるものは作り直さない."""
    data = demo_data()
    slots = []
    for material in data["materials"]:
        material_id, item_set_id = _ensure_product(conn, material, max_span_chars)
        spec = data["digests"][material["productId"]]
        digest_id = digest_mod.import_digest(
            conn, material_id, spec, origin="demo", note=spec.get("note", "")
        )
        targets.import_vocab(
            conn,
            {"material_id": material_id, "vocab": data["vocab"][material["productId"]]},
        )
        targets.import_mentions(
            conn,
            {
                "material_id": material_id,
                "mentions": data["mentions"][material["productId"]],
                "absent_topics": data["absent_topics"].get(material["productId"], []),
            },
        )
        owner.import_mention_choices(
            conn, material_id, data["mention_choices"][material["productId"]]
        )
        scenario_id = study2_scenarios.import_scenario(
            conn,
            {
                "material_id": material_id,
                "author_note": DEMO_NOTE,
                **data["scenarios"][material["productId"]],
            },
        )
        slots.append(
            study2_scenarios.SlotSpec(material_id, item_set_id, scenario_id, digest_id)
        )

    experiment_id = content_id("exp", DEMO_EXPERIMENT)
    if not conn.execute(
        "SELECT 1 FROM trial_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone():
        experiment_id = study2_planning.create_plan(
            conn,
            name=DEMO_EXPERIMENT,
            slots=slots,
            methods=tuple(DEMO_CODES),
            time_limit_minutes=8,
            note=DEMO_NOTE,
            ui=DEMO_UI,
        )
        answer.create_answer_invite(
            conn,
            experiment_id,
            slot_ord=0,
            label="デモ（使用経験者の回答）",
            code=DEMO_ANSWER_CODE,
            reusable=True,
        )
        for method, code in DEMO_CODES.items():
            study2_invitations.create_invite(
                conn,
                experiment_id,
                method=method,
                first_slot=0,
                stratum="デモ",
                label=f"デモ（{study2_design.METHOD_LABELS_JA[method]}）",
                code=code,
                reusable=True,
            )
    within_id = content_id("exp", DEMO_WITHIN_EXPERIMENT)
    if not conn.execute(
        "SELECT 1 FROM trial_plan WHERE experiment_id = ?", (within_id,)
    ).fetchone():
        within_id = study2_planning.create_plan(
            conn,
            name=DEMO_WITHIN_EXPERIMENT,
            slots=slots,
            methods=study2_design.PRIMARY_CONTRAST,
            time_limit_minutes=8,
            note=DEMO_NOTE,
            ui={**DEMO_UI, "design": "within"},
        )
        for first, code in DEMO_WITHIN_CODES.items():
            order = [first, *(m for m in study2_design.WITHIN_PAIR if m != first)]
            study2_invitations.create_invite(
                conn,
                within_id,
                method=first,
                first_slot=0,
                stratum="デモ",
                label=f"デモ（{' → '.join(study2_design.CONDITION_LABELS_JA[m] for m in order)}）",
                code=code,
                reusable=True,
                conditions=order,
            )
        answer.create_answer_invite(
            conn,
            within_id,
            slot_ord=0,
            label="デモ（使用経験者の回答）",
            code=DEMO_WITHIN_ANSWER_CODE,
            reusable=True,
        )
    if (
        scoring.uses_mapping(conn, within_id)
        and not scoring.rubric(conn, within_id)
        and not scoring.rubric_frozen(conn, within_id)
    ):
        # 必須情報と採点の例は登録だけ行い，固定は研究者の画面か study score freeze で試せるようにする．
        product_ids = [m["productId"] for m in data["materials"]]
        scoring.import_rubric(
            conn,
            within_id,
            [
                {
                    "need_id": n["id"],
                    **data["rubrics"][product_ids[n["slot_ord"]]][n["key"]],
                }
                for n in scoring.experiment_needs(conn, within_id)
                if n["key"] in data["rubrics"].get(product_ids[n["slot_ord"]], {})
            ],
        )
    a1_id = content_id("exp", DEMO_OWNER_A1_EXPERIMENT)
    if not conn.execute(
        "SELECT 1 FROM owner_plan WHERE experiment_id = ?", (a1_id,)
    ).fetchone():
        a1_id = owner.create_owner_plan(
            conn,
            name=DEMO_OWNER_A1_EXPERIMENT,
            material_id=slots[0].material_id,
            conditions={},
            note=DEMO_NOTE,
        )
        owner.create_owner_invite(
            conn,
            a1_id,
            label="デモ（使用経験者・A1）",
            code=DEMO_OWNER_A1_CODE,
            reusable=True,
        )
    a1_second = content_id("exp", DEMO_OWNER_A1_EXPERIMENT_2)
    if not conn.execute(
        "SELECT 1 FROM owner_plan WHERE experiment_id = ?", (a1_second,)
    ).fetchone():
        a1_second = owner.create_owner_plan(
            conn,
            name=DEMO_OWNER_A1_EXPERIMENT_2,
            material_id=slots[1].material_id,
            conditions={},
            note=DEMO_NOTE,
        )
    for order, code in DEMO_PARTICIPATION_CODES.items():
        try:
            participation.invite_of(conn, code)
        except core_errors.TrialError:
            participation.create_invite(
                conn,
                within_id,
                [a1_id, a1_second],
                label=f"デモ（使用経験者・{participation.ORDER_LABELS_JA[order]}）",
                code=code,
                reusable=True,
                study_order=order,
            )
    owner_experiment_id = content_id("exp", DEMO_OWNER_EXPERIMENT)
    if not conn.execute(
        "SELECT 1 FROM owner_plan WHERE experiment_id = ?", (owner_experiment_id,)
    ).fetchone():
        owner_experiment_id = owner.create_owner_plan(
            conn,
            name=DEMO_OWNER_EXPERIMENT,
            material_id=slots[0].material_id,
            conditions=DEMO_OWNER_CONDITIONS,
            note=DEMO_NOTE,
        )
        owner.create_owner_invite(
            conn,
            owner_experiment_id,
            label="デモ（使用経験者）",
            code=DEMO_OWNER_CODE,
            reusable=True,
        )
        for method, code in DEMO_OWNER_CODES.items():
            if method != "role":
                owner.create_owner_invite(
                    conn,
                    owner_experiment_id,
                    label=f"デモ（使用経験者・{study1_design.OWNER_METHOD_LABELS_JA[method]}）",
                    code=code,
                    reusable=True,
                    method=method,
                )
    return {
        "experiment_id": experiment_id,
        "owner_experiment_id": owner_experiment_id,
        "owner_code": DEMO_OWNER_CODE,
        "owner_codes": dict(DEMO_OWNER_CODES),
        "answer_code": DEMO_ANSWER_CODE,
        "codes": dict(DEMO_CODES),
        "within_experiment_id": within_id,
        "within_codes": dict(DEMO_WITHIN_CODES),
        "within_answer_code": DEMO_WITHIN_ANSWER_CODE,
        "owner_a1_experiment_id": a1_id,
        "owner_a1_code": DEMO_OWNER_A1_CODE,
        "owner_a1_second_experiment_id": a1_second,
        "participation_codes": dict(DEMO_PARTICIPATION_CODES),
        "source": data["citation"],
        "note": DEMO_NOTE,
    }
