"""LLMが提案したレビュー要素の下書き（study accuracy draft）と，確認後の取り込み."""

import json

from review_study.accuracy import prepare
from review_study.accuracy.draft import mention_draft
from review_study.cli import main
from review_study.llm.adapters.offline import ScriptedChat
from review_study.llm.client import StructuredCaller
from review_study.materials.ingest import import_material
from review_study.materials.targets import import_mentions


def _material(conn):
    return import_material(
        conn,
        {
            "productId": "draft-test",
            "name": "試験用の掃除機",
            "category": "家電",
            "reviews": [
                {"id": "r1", "text": "音は静かです．ごみ捨ては簡単です．静かです．"},
                {"id": "r2", "text": "安いです．"},
            ],
        },
    )


def _proposals(conn, settings, material_id):
    outputs = [
        json.dumps(
            {
                "mentions": [
                    {
                        "focus": "運転音",
                        "attribute": "運転音",
                        "quotes": ["音は静かです"],
                    },
                    {
                        "focus": "ごみ捨て",
                        "attribute": "手入れ",
                        "quotes": ["ごみ捨ては簡単です"],
                    },
                    {"focus": "静音", "attribute": "運転音", "quotes": ["静かです"]},
                ]
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "mentions": [
                    {"focus": "価格", "attribute": "その他", "quotes": ["安いです"]}
                ]
            },
            ensure_ascii=False,
        ),
    ]
    caller = StructuredCaller(conn, settings, ScriptedChat(outputs))
    return prepare.prepare_mentions(
        conn, caller, material_id, attributes=["運転音", "手入れ"]
    )


def test_draft_lists_proposals_with_what_to_check_and_imports_after_review(
    conn, settings
):
    material_id = _material(conn)
    task = _proposals(conn, settings, material_id)
    data = mention_draft(conn, task)
    by_key = {m["key"]: m for m in data["mentions"]}
    assert data["material_id"] == material_id and data["failed_reviews"] == []
    assert by_key["r1-2"] == {
        "key": "r1-2",
        "topic": "手入れ",
        "review": "r1",
        "target": ["ごみ捨ては簡単です"],
        "note": "モデルの提案（ごみ捨て）",
        "check": [],
    }
    assert any("一覧にない" in c for c in by_key["r2-1"]["check"])  # その他
    assert any("複数ある" in c for c in by_key["r1-3"]["check"])  # 「静かです」が2か所
    # 筆者が確認：その他の要素を消し，重なる引用を長くしてから取り込む
    data["mentions"] = [m for m in data["mentions"] if m["key"] != "r2-1"]
    by_key["r1-3"]["target"] = ["簡単です．静かです"]
    keys = import_mentions(conn, data)
    assert len(keys) == 3


def test_cli_writes_the_draft(conn, settings, tmp_path, capsys):
    material_id = _material(conn)
    task = _proposals(conn, settings, material_id)
    out = tmp_path / "draft.json"
    assert (
        main(
            [
                "--db",
                str(settings.db_path),
                "accuracy",
                "draft",
                "--task",
                task,
                "--out",
                str(out),
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["mentions"] == 4 and report["to_check"] == 2
    assert json.loads(out.read_text(encoding="utf-8"))["source_task"] == task
