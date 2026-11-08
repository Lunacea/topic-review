from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from review_study import db
from review_study.adapters.offline import HashEmbed, ScriptedChat
from review_study.config import Settings
from review_study.llm import StructuredCaller

SAMPLE = {
    "productId": "fan-001",
    "name": "卓上サーキュレーター AirCalm X1",
    "category": "季節家電",
    "spec": "風量3段階／消費電力 18W／本体質量 1.2kg／首振り左右90度",
    "description": "静音設計のDCモーターを採用した卓上サーキュレーターです。オフィスや寝室でお使いいただけます。",
    "source": "架空の素材（試験用）",
    "edited": True,
    "reviews": [
        {
            "id": "r1",
            "rating": 5,
            "text": "弱運転はとても静かです。寝室で使っても気になりません。デザインも気に入りました。",
        },
        {
            "id": "r2",
            "rating": 3,
            "text": "強運転にすると音が大きくなります。リビングでは少し気になりました。",
        },
        {
            "id": "r3",
            "rating": 4,
            "text": "軽いので部屋の移動が楽です。首振りの角度はもう少し広いとよかったです。",
        },
    ],
}


@pytest.fixture(autouse=True)
def open_research_area(monkeypatch):
    """研究者の画面の試験では合言葉を空にする（合言葉そのものは test_trial_web で確かめる）."""
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(db_path=tmp_path / "study.db", daily_call_limit=10_000)


@pytest.fixture
def conn(settings: Settings):
    connection = db.open_db(settings.db_path)
    yield connection
    connection.close()


@pytest.fixture
def clock(monkeypatch):
    """記録の時刻を1回ごとに1秒進める（確定の順を決めるため）．offset を足すと時計を進められる."""
    start = datetime(2026, 11, 5, tzinfo=UTC)
    ticks = iter(range(10**6))
    state = {"offset": 0}

    def now() -> str:
        at = start + timedelta(seconds=next(ticks) + state["offset"])
        return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    monkeypatch.setattr(db, "now", now)
    return state


@pytest.fixture
def embed() -> HashEmbed:
    return HashEmbed()


def generation_json(aspects: list[tuple[str, list[tuple[str, str, list]]]]) -> str:
    """質問項目の生成結果を組み立てる.

    要素は文字列でも `(本文, 根拠の種類)` でも書ける。文字列のときは
    「一例でよい」とみなす。
    """

    def element(value):
        if isinstance(value, str):
            return {"text": value, "evidence": "instance"}
        return {"text": value[0], "evidence": value[1]}

    return json.dumps(
        {
            "aspects": [
                {
                    "name": name,
                    "description": "",
                    "items": [
                        {
                            "text": text,
                            "required_elements": [element(e) for e in elements],
                            "attribute_type": kind,
                            "rationale": "",
                        }
                        for text, kind, elements in items
                    ],
                }
                for name, items in aspects
            ]
        },
        ensure_ascii=False,
    )


def element_keys(user: str) -> list[str]:
    """判定の指示文から，要素の符号を取り出す."""
    return re.findall(r"^- (e\d+):", user, flags=re.MULTILINE)


def spans_in(user: str) -> list[tuple[str, str]]:
    """判定の指示文から，区間の符号と本文を取り出す."""
    return re.findall(r"^\[(S\d+)\] （[^）]+）(.*)$", user, flags=re.MULTILINE)


def judgement(states: dict[str, str], evidence: dict[str, str] | None = None,
              conflicts: list[str] | None = None) -> str:
    """要素ごとの判定を組み立てる."""
    evidence = evidence or {}
    return json.dumps(
        {
            "elements": [
                {
                    "key": key,
                    "state": state,
                    "evidence": (
                        [{"span": evidence[key], "condition": ""}] if key in evidence else []
                    ),
                    "note": "",
                }
                for key, state in states.items()
            ],
            "conflicts": conflicts or [],
        },
        ensure_ascii=False,
    )


class KeywordJudge:
    """資料に特定の語が含まれていれば，すべての要素に根拠があるとみなす試験用の判定."""

    def __init__(self, keywords: dict[str, str]) -> None:
        self.keywords = keywords
        self.model = "offline-judge"
        self.provider = "offline"
        self.calls: list[str] = []

    def __call__(self, system: str, user: str) -> str:
        self.calls.append(user)
        question = user.split("\n")[1] if "\n" in user else user
        keys = element_keys(user)
        keyword = next((k for k in self.keywords if k in question), None)
        if keyword:
            target = self.keywords[keyword]
            for label, body in spans_in(user):
                if target in body:
                    return judgement({k: "supported" for k in keys}, {k: label for k in keys})
        return judgement({k: "absent" for k in keys})


def caller_for(conn, settings: Settings, responses, *, model: str = "offline-scripted"):
    """試験用の呼び出し口.

    `model` を変えると保存済み出力の使い回しを避けられる。同じ入力に別の
    応答を返させたい試験で使う（実運用ではモデルが違えば別の記録になる，
    という仕組みをそのまま利用している）。
    """
    return StructuredCaller(conn, settings, ScriptedChat(responses, model=model))


def map_questions(conn, experiment_id: str, rule, second=None) -> None:
    """質問と知りたい情報の対応づけの判定表を1回目と2回目に記入して取り込む（S10.6）.

    rule（2回目は second．省くと rule）は判定表の行を受け取り，知りたい情報の鍵か none を返す.
    """
    from review_study import scoring

    for pass_, judge in (("1", rule), ("2", second or rule)):
        sheet = scoring.mapping_sheet(conn, experiment_id, pass_)
        scoring.import_mapping(conn, experiment_id, pass_, [{**r, "need_key": judge(r)} for r in sheet])


def legacy_plan(conn, experiment_id: str) -> None:
    """版16までに作った計画（frame_link の設定を持たない計画）を模す．書き換えを禁じる仕掛けを外して戻す."""
    from review_study import db

    row = conn.execute("SELECT ui FROM trial_plan WHERE experiment_id = ?", (experiment_id,)).fetchone()
    ui = {k: v for k, v in db.jload(row["ui"], {}).items() if k != "frame_link"}
    conn.execute("DROP TRIGGER trial_plan_no_update")
    conn.execute("UPDATE trial_plan SET ui = ? WHERE experiment_id = ?", (db.jdump(ui), experiment_id))
    conn.executescript(db._frozen_triggers())
