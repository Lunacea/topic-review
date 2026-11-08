"""研究1：使用経験者の反応と，購入検討者による当てはまりの判断.

第一段階では，対象の商品と同じ型番を使っている人（使用経験者）が，レビューの記述箇所（言及）ごとに，
記述の内容を表す文，反対の内容を表す文，「経験していない・覚えていない」から，自分の経験に近いものを
選ぶ（D88(1)）．前者を一致，後者を不一致として記録する．二つの文の表示の順は，回答者と記述箇所ごとに
無作為にする．二つの文と，記述箇所の採否（四つの基準）は，研究者が回答の前に登録し（import_mention_choices），
計画を作成した時点の内容で固定する．参加者ごとに，募集の経路と筆者との関係（招待の作成時に研究者が記入），
レビューの投稿経験と対象の商品の使用期間・使用頻度（最初の画面で本人が回答）を記録する（D69）．

以下の使用条件と群（表示群・基準群），第二段階は以前の案（A2）であり，使用条件を尋ねる計画でだけ使う．
反応は，その記述について思い浮かべた使用条件と対応づけて記録する．使用条件は最初に一度入力し，記述ごとに直せる．

使用経験者は，使用条件を入力した時点で，照合に使う条件の値（既定では主な使用場面）
ごとに，表示群と基準群へ交互に割り付ける（2人のまとまりの中の順は無作為）．表示群の
反応からは購入検討者に示す集計を，基準群の反応からは当てはまりの判断の照合先を作る．
同じ人の反応を表示と照合先の両方に使うと，一致率を楽観的に評価するおそれがあるため
である．第一段階では，ほかの使用経験者の反応を見せない．

第二段階では，状況を指定した購入検討者が，文ごとにその状況でも成り立つかを判断する．
表示条件は三つである．D1 はデータセットに記録されたレビュー単位の「役に立った」の件数，
D2 は表示群の問1と問2の件数，D3 は D2 に使用条件の値ごとの内訳と問2の種類の内訳を
加えたものである．D2 と D3 は同じ反応から作り，使用条件との対応の有無だけを変える．
表示する集計は計画を作った時点で固定する．

照合先（基準の判断）は，状況と同じ使用条件の値を文ごとの使用条件とした基準群の問1から
定める．「経験していない・覚えていない」を除いた回答が min_n 件以上あり，一方が share
以上なら，その側を基準の判断とする．満たさない文は基準を定めない．基準一致率は，同じ
使用条件の独立した使用経験者の判断との一致の度合いであり，個人への当てはまりの正しさ
ではない．検定は書き出した行で行う．
"""

from __future__ import annotations

import random
import re
import secrets
import sqlite3
import statistics
from collections import Counter
from typing import Any

from . import db, passes
from .ids import checksum, content_id, random_id
from .trial import TrialError, _seconds, require_open

CONSISTENCY = {
    "consistent": "経験と一致する",
    "inconsistent": "経験と異なる",
    "not_experienced": "経験していない・覚えていない",
}
"""記録する一致の区分と，研究者の画面での名前．使用経験者には，この名前ではなく二つの文を示す（CHOICES）."""

CHOICE_STEM = "あなたの経験に近いものを選んでください．"
"""研究1の回答画面の設問．「一致しますか」とは尋ねない．同意・不同意の形式は一致が多く出やすいため，
記述の内容に即した二つの文を示して選んでもらう（D88(1)）."""

CHOICES = {"content": "consistent", "opposite": "inconsistent", "not_experienced": "not_experienced"}
"""選んだもの → 記録する一致の区分．記述の内容を表す文（content）を選んだ回答を一致，反対の内容を表す文
（opposite）を選んだ回答を不一致として集計する．既存の区分（CONSISTENCY）で記録するので，集計は変わらない."""

NOT_EXPERIENCED_TEXT = CONSISTENCY["not_experienced"]

CRITERIA = {
    "1": "商品について何がどうであるかを具体的に述べている",
    "2": "扱う主張が一つである",
    "3": "条件のもとでの経験なら，その条件が記述に含まれる",
    "4": "記述の内容と反対の内容の二つの文で使用経験を分けられる",
}
"""回答してもらう記述箇所（言及）を選ぶ四つの基準（修士論文7.3.2，D69，D92(4)）．除外の理由は番号で記録する."""

DECISIONS = {"adopted": "採用", "excluded": "除外"}

DEPENDS = {
    "scene": "使用場面・環境",
    "period": "使用した期間",
    "usage": "使い方・設定",
    "person": "使用する人の特性",
}
"""以前の任意の設問（問2）：使用条件によって結果が異なると思うか．本実験の画面には出さない．
以前の記録の集計と，第二段階（補助的な探索）の表示のために残す."""

CONDITION_FIELDS = {
    "period": "使用した期間",
    "scene": "主な使用場面と環境",
    "usage": "主な使い方と設定",
}
"""使用経験者が入力する使用条件．値は計画ごとの一覧から選ぶ．個人を特定できない粒度にする."""

PROFILE_QUESTIONS = {
    "posted_review": (
        "ネットショップなどで，商品のレビューを投稿したことがありますか．",
        {"yes": "ある", "no": "ない"},
    ),
    "usage_period": (
        "この商品をどのくらいの期間使っていますか．使うのをやめた場合は，使っていた期間を選んでください．",
        {"lt_1m": "1か月未満", "1m_6m": "1か月以上半年未満", "6m_1y": "半年以上1年未満",
         "1y_3y": "1年以上3年未満", "ge_3y": "3年以上"},
    ),
    "usage_frequency": (
        "この商品をどのくらいの頻度で使っていますか．使うのをやめた場合は，使っていたころの頻度を選んでください．",
        {"daily": "ほぼ毎日", "weekly_some": "週に数回", "weekly": "週に1回くらい",
         "monthly": "月に数回", "rarely": "月に1回より少ない"},
    ),
}
"""使用経験者の参加者の記録（D69，修士論文7.3.1）．レビューの投稿経験と，対象の商品の使用期間と使用頻度を，
最初の画面で本人に答えてもらう．選択肢は予備実験の後に見直す."""

INVITE_RELATIONS = {"yes": "あり", "no": "なし"}
"""筆者との関係の有無．募集の経路とともに，研究者が招待の作成時に記入する（D69）."""
INVITE_ROUTE_MAX_CHARS = 100

REFLECTION_QUESTIONS = {
    "missing": "選択肢では表せなかったことはありましたか．あれば書いてください．",
    "hard": "答えるときに，迷ったことや答えにくかったことがあれば書いてください．",
    "unwritten": "レビューに書かれていなかった経験で，購入を考えている人に伝えたいことがあれば書いてください．",
}
REFLECTION_MAX_CHARS = 600

OWNER_METHODS = ("role", "reactions")
OWNER_METHOD_LABELS_JA = {
    "role": "立場別の反応（提案）",
    "reactions": "汎用の反応（先行研究の6種類）",
}
"""第一段階で使用経験者が使う方式．本実験は立場別の反応だけを使う．汎用の反応は，研究2と
対称な比較を予備調査で試すために置く（反応の対象は文のまま）．自由記述は独立した方式にせず，
事後の振り返りの設問（unwritten）と，立場別の反応の画面の「レビューに書かれていないこと」の
入口で集める．第二段階の表示（D2，D3）は立場別の反応からしか作れないので，群（表示群・
基準群）は立場別の反応の参加者だけに割り付ける．
"""
TARGET_UNITS = ("mention", "sentence")
OTHER_TOPIC = "ほかのトピック"
COMMENT_MAX_CHARS = 300

DISPLAYS = ("D1", "D2", "D3")
DISPLAY_LABELS_JA = {
    "D1": "「役に立った」の件数",
    "D2": "使用経験者の反応の件数",
    "D3": "使用経験者の反応の件数と，使用条件ごとの内訳",
}
ANSWERS = {"holds": "成り立つ", "not_holds": "成り立たない", "unknown": "判断できない"}
CONFIDENCE = {1: "まったく自信がない", 2: "あまり自信がない", 3: "どちらともいえない", 4: "やや自信がある", 5: "とても自信がある"}

REFERENCE_MIN_N = 5
REFERENCE_SHARE = 0.7
"""基準の判断を定める条件の初期値．予備調査の後，本実験の前に固定する."""


# --- 計画（第一段階） ----------------------------------------------------------


def _check_conditions(conditions: dict[str, list[str]], match_on: str) -> dict[str, list[str]]:
    """使用条件の選択肢を確かめる．空なら使用条件を尋ねない計画（A1の主評価．T15）."""
    if not conditions:
        return {}
    out = {}
    for field, label in CONDITION_FIELDS.items():
        values = [str(v).strip() for v in conditions.get(field, [])]
        if not values or any(not v for v in values) or len(set(values)) != len(values):
            raise TrialError(f"使用条件「{label}」の選択肢を，空にせず重複させずに指定する")
        out[field] = values
    if set(conditions) - set(CONDITION_FIELDS):
        raise TrialError(f"使用条件にない項目: {sorted(set(conditions) - set(CONDITION_FIELDS))}")
    if match_on not in CONDITION_FIELDS:
        raise TrialError(f"照合に使う使用条件は {', '.join(CONDITION_FIELDS)} のいずれか")
    return out


def create_owner_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    material_id: str,
    conditions: dict[str, list[str]],
    match_on: str = "scene",
    note: str = "",
    usage_questions: list[dict[str, str]] | None = None,
    target_unit: str = "mention",
) -> str:
    """第一段階の計画を作る．見せるレビュー，文の区切り，言及，記述のないトピックを固定する.

    target_unit は立場別の反応の対象の単位である．mention（既定）は研究2と同じ言及を対象にし，
    レビューごとのトピックのボタンで強調して選ぶ．汎用の反応の対象は単位によらず文である．
    """
    from .targets import absent_topics_of, mentions_of

    conditions = _check_conditions(conditions, match_on)
    if target_unit not in TARGET_UNITS:
        raise TrialError(f"反応の対象の単位は {', '.join(TARGET_UNITS)} のいずれか")
    questions = []
    for q in usage_questions or []:
        key, text = str(q.get("key", "")).strip(), str(q.get("text", "")).strip()
        if not key or not text or key in {v["key"] for v in questions}:
            raise TrialError("使用確認の質問には重複しないkeyと，空でないtextを指定する")
        questions.append({"key": key, "text": text})
    material = conn.execute("SELECT * FROM material WHERE id = ?", (material_id,)).fetchone()
    if material is None:
        raise TrialError(f"商品がない: {material_id}")
    experiment_id = content_id("exp", name)
    if conn.execute("SELECT 1 FROM owner_plan WHERE experiment_id = ?", (experiment_id,)).fetchone():
        raise TrialError(f"同じ名前の計画がすでにある: {name}")
    reviews = [
        dict(d)
        for d in conn.execute(
            "SELECT id, external_id, rating, posted_at, text, ord FROM document "
            "WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
            (material_id,),
        )
    ]
    spans = [
        dict(s)
        for s in conn.execute(
            "SELECT s.id, s.document_id, s.ord, s.start, s.\"end\" AS \"end\" FROM span s "
            "JOIN document d ON d.id = s.document_id "
            "WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' ORDER BY d.ord, s.ord",
            (material_id,),
        )
    ]
    mentions = mentions_of(conn, material_id) if target_unit == "mention" else []
    if target_unit == "mention" and not mentions:
        raise TrialError("言及を反応の対象にする計画だが，商品に言及がない（study mentions で取り込む）")
    excluded: list[dict[str, Any]] = []
    if target_unit == "mention":
        from .targets import require_full_coverage

        require_full_coverage(conn, material_id)
        mentions, excluded = _adopted_mentions(conn, material_id, mentions)
    payload = {
        "kind": "owner_page",
        "target_unit": target_unit,
        "mentions": mentions,
        "excluded_mentions": excluded,
        "absent_topics": absent_topics_of(conn, material_id) if target_unit == "mention" else [],
        "material": {
            "id": material["id"],
            "name": material["name"],
            "category": material["category"],
            "spec_text": material["spec_text"],
            "description": material["description"],
            "edited": bool(material["edited"]),
        },
        "reviews": reviews,
        "spans": spans,
        "usage_questions": questions,
    }
    body = db.jdump(payload)
    snapshot_id = content_id("snp", experiment_id, material_id, checksum(body))
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone():
            db.insert(conn, "experiment", {"id": experiment_id, "name": name, "note": note, "created_at": db.now()})
        db.insert(
            conn,
            "snapshot",
            {
                "id": snapshot_id,
                "experiment_id": experiment_id,
                "material_id": material_id,
                "label": f"{name}：使用経験者に見せるレビュー",
                "payload": body,
                "checksum": checksum(body),
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "owner_plan",
            {
                "experiment_id": experiment_id,
                "material_id": material_id,
                "snapshot_id": snapshot_id,
                "conditions": db.jdump(conditions),
                "match_on": match_on,
                "target_unit": target_unit,
                "created_at": db.now(),
            },
        )
    return experiment_id


def _parse_failed(value: Any) -> list[str]:
    parts = value if isinstance(value, list) else re.split(r"[\s,，、・/]+", str(value or ""))
    out = sorted({str(p).strip() for p in parts if str(p).strip()})
    unknown = [p for p in out if p not in CRITERIA]
    if unknown:
        raise TrialError(f"基準の番号は {', '.join(CRITERIA)} のいずれか（{'，'.join(unknown)}）")
    return out


def import_mention_choices(conn: sqlite3.Connection, material_id: str, rows: list[dict[str, Any]]) -> int:
    """記述箇所（言及）ごとの回答の選択肢と採否を取り込む．戻り値は保存した行数.

    各行は mention（言及の key），decision（adopted か excluded．「採用」「除外」とも書ける），
    content（記述の内容を表す文），opposite（反対の内容を表す文），failed（満たさなかった基準の番号．
    1〜4 を「,」や空白で区切る），note（任意）を持つ．採用する言及は二つの異なる文を持ち，failed を
    持たない．除外する言及は failed か note を持つ（基準によらない除外，例えば件数の上限による
    無作為な除外は note に書く）．最後の登録と同じ内容の行は保存しないので，同じ表を取り込み直しても
    行は増えない．計画は作成した時点の登録で固定するので，作成済みの計画の画面は変わらない．
    """
    mentions = {
        r["key"]: r["id"] for r in conn.execute("SELECT id, key FROM mention WHERE material_id = ?", (material_id,))
    }
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    current = mention_choices(conn, material_id)
    out, seen = [], set()
    for i, row in enumerate(rows, start=1):
        key = str(row.get("mention", "")).strip()
        if key not in mentions:
            raise TrialError(f"{i}件目：この商品の言及ではない（{key}）")
        if key in seen:
            raise TrialError(f"{i}件目：同じ言及が二度ある（{key}）")
        seen.add(key)
        raw = str(row.get("decision", "")).strip()
        decision = {v: k for k, v in DECISIONS.items()}.get(raw, raw)
        if decision not in DECISIONS:
            raise TrialError(f"{i}件目：decision は adopted か excluded（{raw}）")
        content, opposite = str(row.get("content", "")).strip(), str(row.get("opposite", "")).strip()
        note = str(row.get("note", "") or "").strip()
        try:
            failed = _parse_failed(row.get("failed", ""))
        except TrialError as exc:
            raise TrialError(f"{i}件目：{exc}") from exc
        if decision == "adopted":
            if not content or not opposite:
                raise TrialError(f"{i}件目：採用する言及には，記述の内容を表す文と反対の内容を表す文の両方が要る（{key}）")
            if content == opposite:
                raise TrialError(f"{i}件目：二つの文が同じである（{key}）")
            if failed:
                raise TrialError(f"{i}件目：採用する言及に，満たさなかった基準は書かない（{key}）")
        elif not failed and not note:
            raise TrialError(f"{i}件目：除外する言及には，満たさなかった基準（failed）か理由（note）を書く（{key}）")
        entry = {"decision": decision, "content": content, "opposite": opposite, "failed": ",".join(failed), "note": note}
        mention_id = mentions[key]
        last = current.get(mention_id)
        if last and all(last[k] == v for k, v in entry.items() if k != "failed") and ",".join(last["failed"]) == entry["failed"]:
            continue
        out.append({"id": random_id("mch"), "material_id": material_id, "mention_id": mention_id, **entry,
                    "created_at": db.now()})
    with db.transaction(conn):
        db.insert_many(conn, "mention_choice", out)
    return len(out)


def mention_choices(conn: sqlite3.Connection, material_id: str) -> dict[str, dict[str, Any]]:
    """言及ごとの最後の登録（回答の選択肢と採否）."""
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute("SELECT * FROM mention_choice WHERE material_id = ? ORDER BY rowid", (material_id,)):
        out[r["mention_id"]] = {
            "decision": r["decision"], "content": r["content"], "opposite": r["opposite"],
            "failed": [f for f in r["failed"].split(",") if f], "note": r["note"],
        }
    return out


def _adopted_mentions(
    conn: sqlite3.Connection, material_id: str, mentions: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """計画に固定する，採用した言及（二つの文つき）と，除外した言及（理由つき）.

    採否が未登録の言及があれば計画を作らない．回答の前にすべての記述箇所を基準に照らして選ぶ手順
    （修士論文7.3.2）を飛ばしたまま，回答を集めないためである．
    """
    choices = mention_choices(conn, material_id)
    missing = [m["key"] for m in mentions if m["id"] not in choices]
    if missing:
        raise TrialError(
            "回答の選択肢（二つの文）と採否が登録されていない言及がある: "
            f"{'，'.join(missing)}（study owner choices で登録する）"
        )
    adopted, excluded = [], []
    for m in mentions:
        c = choices[m["id"]]
        if c["decision"] == "adopted":
            adopted.append({**m, "content": c["content"], "opposite": c["opposite"]})
        else:
            excluded.append({"id": m["id"], "key": m["key"], "topic": m["topic"], "failed": c["failed"], "note": c["note"]})
    if not adopted:
        raise TrialError("採用した言及がない．回答してもらう記述箇所を一つ以上採用する")
    return adopted, excluded


def owner_plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM owner_plan WHERE experiment_id = ?", (experiment_id,)).fetchone()
    if row is None:
        raise TrialError(f"研究1の計画がない: {experiment_id}")
    experiment = conn.execute("SELECT * FROM experiment WHERE id = ?", (experiment_id,)).fetchone()
    return {
        **dict(row),
        "name": experiment["name"],
        "conditions": db.jload(row["conditions"], {}),
    }


def owner_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.material_id, "
            "(SELECT COUNT(*) FROM owner_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN owner_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


def _page_from_snapshot(conn: sqlite3.Connection, snapshot_id: str) -> dict[str, Any]:
    snap = conn.execute("SELECT * FROM snapshot WHERE id = ?", (snapshot_id,)).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定したレビューが見つからないか，内容が保存時と一致しない")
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
    from .trial import spec_rows

    material = payload["material"]
    ratings = [r["rating"] for r in reviews if r.get("rating")]
    unit = payload.get("target_unit", "sentence")
    by_id = {r["id"]: r for r in reviews}
    mentions = {}
    for m in payload.get("mentions") or []:
        mentions[m["id"]] = {
            **m,
            "target_text": "…".join(r["text"] for r in m["targets"]),
            "context_text": "…".join(r["text"] for r in m["contexts"]),
        }
    sentence_text = {s["id"]: s["text"] for r in reviews for s in r["sentences"]}
    sentence_review = {s["id"]: r for r in reviews for s in r["sentences"]}
    if unit == "mention":
        role_text = {mid: m["target_text"] for mid, m in mentions.items()}
        role_review = {mid: by_id[m["document_id"]] for mid, m in mentions.items() if m["document_id"] in by_id}
    else:
        role_text, role_review = sentence_text, sentence_review
    return {
        "target_unit": unit,
        "mentions": mentions,
        "absent_topics": payload.get("absent_topics") or [],
        "role_text": role_text,
        "role_review": role_review,
        "material": material,
        "spec_rows": spec_rows(material.get("spec_text") or ""),
        "description_paragraphs": [p.strip() for p in (material.get("description") or "").split("\n") if p.strip()],
        "rating_average": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "rating_count": len(ratings),
        "reviews": reviews,
        "sentence_text": sentence_text,
        "sentence_review": sentence_review,
        "usage_questions": payload.get("usage_questions", []),
        "excluded_mentions": payload.get("excluded_mentions") or [],
        "has_choices": unit == "mention" and bool(mentions)
        and all(m.get("content") and m.get("opposite") for m in mentions.values()),
    }


def _require_choices(page: dict[str, Any]) -> None:
    """立場別の回答（本実験）は，記述ごとの二つの文を固定した計画でだけ行う.

    版14までに作った計画や文を対象にした計画には二つの文がないので，招待もセッションも作らない．
    """
    if not page["has_choices"]:
        raise TrialError(
            "この計画には，記述ごとの二つの文（記述の内容を表す文と反対の内容を表す文）がない．"
            "study owner choices で登録してから，計画を作り直す"
        )


def choice_order(session_id: str, mention_id: str) -> tuple[str, str]:
    """二つの文の表示の順．回答者と記述箇所ごとに無作為に決め，画面を開き直しても変えない.

    無作為に作ったセッションの識別子と記述箇所の識別子から決めるので，保存しなくても後から再現できる．
    回答を保存するときは，表示した順も記録する（owner_reaction.choice_order）．
    """
    head = int(checksum(f"choice-order:{session_id}:{mention_id}")[:8], 16)
    return ("content", "opposite") if head % 2 == 0 else ("opposite", "content")


def choice_options(page: dict[str, Any], session_id: str, mention_id: str) -> list[dict[str, str]]:
    """回答画面に出す選択肢．二つの文（表示の順は choice_order）と「経験していない・覚えていない」."""
    m = page["mentions"][mention_id]
    return [{"key": k, "text": m[k]} for k in choice_order(session_id, mention_id)] + [
        {"key": "not_experienced", "text": NOT_EXPERIENCED_TEXT}
    ]


# --- 招待とセッション（第一段階） ---------------------------------------------------


def _code_hash(code: str) -> str:
    return checksum(f"owner-invite:{code}")


def create_owner_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
    method: str = "role",
    route: str = "",
    relation: str = "",
) -> str:
    """招待コードを作る．route（募集の経路）と relation（筆者との関係．yes か no）は研究者が記入する.

    デモと試験では空のままでよい．本実験の招待は研究者の画面か study owner invites で記入して作る．
    """
    plan = owner_plan(conn, experiment_id)
    if method not in OWNER_METHODS:
        raise TrialError(f"方式は {', '.join(OWNER_METHODS)} のいずれか")
    route, relation = route.strip(), relation.strip()
    if relation and relation not in INVITE_RELATIONS:
        raise TrialError(f"筆者との関係は {', '.join(INVITE_RELATIONS)} のいずれか")
    if len(route) > INVITE_ROUTE_MAX_CHARS:
        raise TrialError(f"募集の経路は{INVITE_ROUTE_MAX_CHARS}文字までにする")
    if method == "role":
        _require_choices(_page_from_snapshot(conn, plan["snapshot_id"]))
    require_open(conn, experiment_id, "owner")
    code = code or secrets.token_urlsafe(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_invite",
            {
                "id": random_id("oiv"),
                "code_hash": _code_hash(code),
                "experiment_id": experiment_id,
                "method": method,
                "label": label,
                "reusable": int(reusable),
                "created_at": db.now(),
                "route": route,
                "relation": relation,
            },
        )
    return code


def start_owner_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM owner_invite WHERE code_hash = ?", (_code_hash(code.strip()),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    if invite["method"] == "role":
        _require_choices(_page_from_snapshot(conn, owner_plan(conn, invite["experiment_id"])["snapshot_id"]))
    existing = conn.execute(
        "SELECT * FROM owner_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1", (invite["id"],)
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "owner")
    session_id = random_id("oss")
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "method": invite["method"],
                "grp": None,
                "stratum": "",
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_owner_session(conn, session_id)


def get_owner_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM owner_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _log(conn: sqlite3.Connection, session_id: str, name: str, payload: dict[str, Any] | None = None) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_event",
            {
                "id": random_id("oev"),
                "session_id": session_id,
                "name": name,
                "payload": db.jdump(payload or {}),
                "created_at": db.now(),
            },
        )


def _event_time(conn: sqlite3.Connection, session_id: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM owner_event WHERE session_id = ? AND name = ? ORDER BY rowid LIMIT 1",
        (session_id, name),
    ).fetchone()
    return row["created_at"] if row else None


OWNER_STEPS = ("conditions", "task", "reflection", "done")


def collects_conditions(plan: dict[str, Any]) -> bool:
    """使用条件を尋ねる計画か．尋ねない計画では，使用確認の質問だけを最初に出す（なければ省く）."""
    return bool(plan["conditions"])


def _setup_done(conn: sqlite3.Connection, session_id: str, plan: dict[str, Any]) -> bool:
    if owner_profile(conn, session_id) is None:
        return False
    if collects_conditions(plan):
        return base_condition(conn, session_id) is not None
    if _page_from_snapshot(conn, plan["snapshot_id"])["usage_questions"]:
        return _event_time(conn, session_id, "usage_answers") is not None
    return True


def owner_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_owner_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _setup_done(conn, session_id, owner_plan(conn, session["experiment_id"])):
        return "conditions"
    if not _event_time(conn, session_id, "task_confirmed"):
        return "task"
    return "reflection"


def _require(conn: sqlite3.Connection, session_id: str, *steps: str) -> sqlite3.Row:
    step = owner_step(conn, session_id)
    if step not in steps:
        raise TrialError(f"いまはこの操作はできない（現在：{step}）")
    return get_owner_session(conn, session_id)


def owner_page(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    plan = owner_plan(conn, session["experiment_id"])
    return {**_page_from_snapshot(conn, plan["snapshot_id"]), "plan": plan}


def _check_values(plan: dict[str, Any], values: dict[str, str]) -> dict[str, str]:
    if not collects_conditions(plan):
        return {}
    out = {}
    for field, label in CONDITION_FIELDS.items():
        value = str(values.get(field, "")).strip()
        if value not in plan["conditions"][field]:
            raise TrialError(f"「{label}」を選択肢から選んでください")
        out[field] = value
    return out


def _assign_group(conn: sqlite3.Connection, experiment_id: str, stratum: str) -> str:
    """書き込みトランザクション内で，条件別の割付人数を均衡させる.

    招待を開いた順と条件を保存する順は異なるため，セッションの作成順は使わない．
    """
    assigned = [
        r["grp"]
        for r in conn.execute(
            "SELECT grp FROM owner_session WHERE experiment_id = ? AND stratum = ? AND grp IS NOT NULL "
            "ORDER BY rowid",
            (experiment_id, stratum),
        )
    ]
    if assigned.count("display") != assigned.count("reference"):
        return "display" if assigned.count("display") < assigned.count("reference") else "reference"
    return random.SystemRandom().choice(("display", "reference"))


def usage_answers(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """使用に関する確認質問への回答．真偽の自動判定は行わない."""
    row = conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'usage_answers' ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return db.jload(row["payload"], {}) if row else {}


def owner_profile(conn: sqlite3.Connection, session_id: str) -> dict[str, str] | None:
    """参加者の記録（レビューの投稿経験，使用期間，使用頻度）の最後の回答．未回答なら None."""
    row = conn.execute(
        "SELECT * FROM owner_profile WHERE session_id = ? ORDER BY rowid DESC LIMIT 1", (session_id,)
    ).fetchone()
    return {key: row[key] for key in PROFILE_QUESTIONS} if row else None


def _check_profile(values: dict[str, str]) -> dict[str, str]:
    out = {}
    for key, (_, options) in PROFILE_QUESTIONS.items():
        value = str(values.get(key, "")).strip()
        if value not in options:
            raise TrialError("レビューの投稿と，この商品を使っている期間と頻度について，それぞれ選んでください")
        out[key] = value
    return out


def save_conditions(
    conn: sqlite3.Connection, session_id: str, values: dict[str, str],
    *, usage_responses: dict[str, str] | None = None, profile: dict[str, str] | None = None,
) -> None:
    """最初の画面の回答を保存する．参加者の記録（profile）は必須で，使用確認の質問と使用条件は計画にあれば尋ねる.

    使用条件を尋ねる以前の案の計画では，初めて保存したときに群を割り付ける．profile を省くと保存済みの回答を使う．
    """
    session = _require(conn, session_id, "conditions", "task")
    plan = owner_plan(conn, session["experiment_id"])
    saved_profile = owner_profile(conn, session_id)
    checked_profile = _check_profile((saved_profile or {}) if profile is None else profile)
    profile_rows = (
        [] if checked_profile == saved_profile
        else [{"id": random_id("opf"), "session_id": session_id, **checked_profile, "created_at": db.now()}]
    )
    checked = _check_values(plan, values)
    questions = _page_from_snapshot(conn, plan["snapshot_id"])["usage_questions"]
    responses = usage_answers(conn, session_id) if usage_responses is None else usage_responses
    responses = {q["key"]: str(responses.get(q["key"], "")).strip() for q in questions}
    if any(not value or len(value) > REFLECTION_MAX_CHARS for value in responses.values()):
        raise TrialError(f"使用に関する確認の質問に，それぞれ1〜{REFLECTION_MAX_CHARS}文字で回答してください")
    if not collects_conditions(plan):
        # 使用条件を尋ねない計画：参加者の記録と使用確認の回答だけを残す．群の割り付け（A2の表示群・基準群）もしない．
        with db.transaction(conn):
            db.insert_many(conn, "owner_profile", profile_rows)
            if questions:
                db.insert(
                    conn, "owner_event",
                    {"id": random_id("oev"), "session_id": session_id, "name": "usage_answers",
                     "payload": db.jdump(responses), "created_at": db.now()},
                )
        return
    with db.transaction(conn):
        # 条件の保存と割付を一緒に確定する．別の参加者の同時保存が割り込まないようにする．
        session = _require(conn, session_id, "conditions", "task")
        db.insert_many(conn, "owner_profile", profile_rows)
        # 修正前の版7には文ごとの条件を保存していない反応がある．初期値変更の前に保護する．
        per_span = sentence_conditions(conn, session_id)
        for span_id, reaction in current_reactions(conn, session_id).items():
            if span_id not in per_span:
                db.insert(
                    conn, "owner_condition",
                    {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id,
                     **reaction["condition"], "created_at": db.now()},
                )
        if session["grp"] is None and session["method"] == "role":
            stratum = checked[plan["match_on"]]
            grp = _assign_group(conn, session["experiment_id"], stratum)
            conn.execute(
                "UPDATE owner_session SET grp = ?, stratum = ? WHERE id = ? AND grp IS NULL",
                (grp, stratum, session_id),
            )
        db.insert(
            conn,
            "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": None, **checked, "created_at": db.now()},
        )
        db.insert(
            conn, "owner_event",
            {"id": random_id("oev"), "session_id": session_id, "name": "conditions_saved",
             "payload": db.jdump(checked), "created_at": db.now()},
        )
        if questions:
            db.insert(
                conn, "owner_event",
                {"id": random_id("oev"), "session_id": session_id, "name": "usage_answers",
                 "payload": db.jdump(responses), "created_at": db.now()},
            )


def base_condition(conn: sqlite3.Connection, session_id: str) -> dict[str, str] | None:
    row = conn.execute(
        "SELECT * FROM owner_condition WHERE session_id = ? AND span_id IS NULL ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return {f: row[f] for f in CONDITION_FIELDS} if row else None


def set_sentence_condition(
    conn: sqlite3.Connection, session_id: str, span_id: str, values: dict[str, str]
) -> None:
    """その対象（言及か文）について思い浮かべた経験の使用条件を，全体の使用条件から変える."""
    session = _require(conn, session_id, "task")
    page = owner_page(conn, session)
    if span_id not in page["role_text"] and span_id not in page["sentence_text"]:
        raise TrialError("このページの反応の対象ではない")
    if not collects_conditions(page["plan"]):
        raise TrialError("この計画では使用条件を尋ねない")
    checked = _check_values(page["plan"], values)
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id, **checked, "created_at": db.now()},
        )


def sentence_conditions(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, str]]:
    """文ごとに保存した使用条件．反応保存時の初期値と，個別に直した値を含む."""
    out: dict[str, dict[str, str]] = {}
    for row in conn.execute(
        "SELECT * FROM owner_condition WHERE session_id = ? AND span_id IS NOT NULL ORDER BY rowid",
        (session_id,),
    ):
        out[row["span_id"]] = {f: row[f] for f in CONDITION_FIELDS}
    return out


def mark_task_shown(conn: sqlite3.Connection, session_id: str) -> None:
    if not _event_time(conn, session_id, "task_shown"):
        _log(conn, session_id, "task_shown")


def mark_brief_shown(conn: sqlite3.Connection, session_id: str) -> None:
    """課題の指示を最初に出した時刻を残す."""
    if not _event_time(conn, session_id, "brief_shown"):
        _log(conn, session_id, "brief_shown")


def brief_done(conn: sqlite3.Connection, session_id: str) -> bool:
    """指示を読んだ操作をしたか．するまで商品ページとレビューを表示しない."""
    return _event_time(conn, session_id, "brief_done") is not None


def complete_brief(conn: sqlite3.Connection, session_id: str) -> None:
    """指示を読んだ操作．この時点でレビューを表示するので，課題の開始時刻もここで残す."""
    if not brief_done(conn, session_id):
        _log(conn, session_id, "brief_done")
    mark_task_shown(conn, session_id)


def save_reaction(
    conn: sqlite3.Connection,
    session_id: str,
    span_id: str,
    consistency: str,
    depends: list[str],
    *,
    condition: dict[str, str] | None = None,
) -> None:
    """反応とその時点の条件を一緒に保存する．consistency を空にすると反応を取り消す.

    回答画面からは save_choice を使う．二つの文を固定した計画では，表示した文の順も記録する．
    depends（以前の問2）は以前の記録との互換のために受け付けるが，本実験の画面からは送らない．
    全体の初期値を後で変えても，保存済みの経験報告の条件は変更しない．
    """
    session = _require(conn, session_id, "task")
    if session["method"] != "role":
        raise TrialError("この方式では使えない操作である")
    page = owner_page(conn, session)
    if span_id not in page["role_text"]:
        raise TrialError("このページの反応の対象ではない")
    if consistency and consistency not in CONSISTENCY:
        raise TrialError("選んだ答えが不正である")
    chosen = [d for d in DEPENDS if d in set(depends)]
    if len(chosen) != len(set(depends)):
        raise TrialError("問2の条件の種類が不正である")
    if not consistency and chosen:
        raise TrialError("問2だけを答えることはできない．問1も選んでください")
    mention = page["mentions"].get(span_id) if page["target_unit"] == "mention" else None
    order = ",".join(choice_order(session_id, span_id)) if consistency and mention and mention.get("content") else ""
    checked = _check_values(page["plan"], condition) if condition is not None else None
    with db.transaction(conn):
        _require(conn, session_id, "task")
        effective = checked or sentence_conditions(conn, session_id).get(span_id) or base_condition(conn, session_id)
        if consistency and effective:
            db.insert(
                conn, "owner_condition",
                {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id,
                 **effective, "created_at": db.now()},
            )
        db.insert(
            conn,
            "owner_reaction",
            {
                "id": random_id("orc"),
                "session_id": session_id,
                "span_id": span_id,
                "consistency": consistency,
                "depends": ",".join(chosen),
                "created_at": db.now(),
                "choice_order": order,
            },
        )


def save_choice(
    conn: sqlite3.Connection, session_id: str, mention_id: str, choice: str,
    *, condition: dict[str, str] | None = None,
) -> None:
    """記述ごとに，経験に近いものとして選んだもの（content，opposite，not_experienced）を保存する.

    content（記述の内容を表す文）は一致，opposite（反対の内容を表す文）は不一致として記録する．
    空にすると答えを取り消す．
    """
    if choice and choice not in CHOICES:
        raise TrialError("選んだ答えが不正である")
    save_reaction(conn, session_id, mention_id, CHOICES.get(choice, ""), [], condition=condition)


def current_reactions(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, Any]]:
    """文ごとの現在の反応と，対応づけた使用条件."""
    latest: dict[str, sqlite3.Row] = {}
    for row in conn.execute(
        "SELECT * FROM owner_reaction WHERE session_id = ? ORDER BY rowid", (session_id,)
    ):
        latest[row["span_id"]] = row
    base = base_condition(conn, session_id) or {}
    per_span = sentence_conditions(conn, session_id)
    return {
        span_id: {
            "consistency": row["consistency"],
            "choice": {v: k for k, v in CHOICES.items()}[row["consistency"]],
            "choice_order": row["choice_order"],
            "depends": [d for d in row["depends"].split(",") if d],
            "condition": per_span.get(span_id, base),
            "condition_changed": per_span.get(span_id, base) != base,
        }
        for span_id, row in latest.items()
        if row["consistency"]
    }


def _note_target(conn: sqlite3.Connection, session_id: str, span_id: str, method: str) -> sqlite3.Row:
    session = _require(conn, session_id, "task")
    if session["method"] != method:
        raise TrialError("この方式では使えない操作である")
    if span_id not in owner_page(conn, session)["sentence_text"]:
        raise TrialError("このページのレビューの文ではない")
    return session


def _note_condition(conn: sqlite3.Connection, session_id: str, span_id: str) -> None:
    """記録した時点の使用条件を，文ごとの条件として残す（立場別の反応と同じ扱い）."""
    effective = sentence_conditions(conn, session_id).get(span_id) or base_condition(conn, session_id)
    if effective:
        db.insert(
            conn, "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id, **effective, "created_at": db.now()},
        )


def set_generic_reaction(conn: sqlite3.Connection, session_id: str, span_id: str, reaction: str, on: bool) -> None:
    """汎用の反応（先行研究の6種類）を付ける・外す．一つの文に複数付けられる."""
    from .trial import REACTIONS

    _note_target(conn, session_id, span_id, "reactions")
    if reaction not in REACTIONS:
        raise TrialError("反応の種類が不正である")
    if (reaction in current_notes(conn, session_id)["reactions"].get(span_id, set())) == on:
        return
    with db.transaction(conn):
        if on:
            _note_condition(conn, session_id, span_id)
        db.insert(
            conn, "owner_note",
            {"id": random_id("ont"), "session_id": session_id, "span_id": span_id, "kind": "reaction",
             "action": "add" if on else "remove", "value": reaction, "text": "", "created_at": db.now()},
        )


def add_unwritten(conn: sqlite3.Connection, session_id: str, topic: str, text: str) -> str:
    """レビューに書かれていない事柄について，自分の経験を書く（立場別の反応の画面の入口）.

    トピックは，記述のないトピック（研究者が原文を確かめたもの）か「ほかのトピック」である．「ほかのトピック」の
    ときは，本文の先頭に何についての経験かを書いてもらう．記録した時点の全体の使用条件を残す．
    """
    session = _require(conn, session_id, "task")
    if session["method"] != "role":
        raise TrialError("この方式では使えない操作である")
    page = owner_page(conn, session)
    if topic != OTHER_TOPIC and topic not in page["absent_topics"]:
        raise TrialError("記述のないトピックから選んでください")
    body = text.strip()
    if not body:
        raise TrialError("経験の内容が空である")
    if len(body) > COMMENT_MAX_CHARS:
        raise TrialError(f"1件は{COMMENT_MAX_CHARS}文字までにする")
    note_id = random_id("ont")
    with db.transaction(conn):
        db.insert(
            conn, "owner_note",
            {"id": note_id, "session_id": session_id, "span_id": None, "topic": topic, "kind": "unwritten",
             "action": "add", "value": db.jdump(base_condition(conn, session_id) or {}), "text": body,
             "created_at": db.now()},
        )
    return note_id


def remove_unwritten(conn: sqlite3.Connection, session_id: str, note_id: str) -> None:
    _require(conn, session_id, "task")
    items = {n["id"]: n for n in current_notes(conn, session_id)["unwritten"]}
    if note_id not in items:
        raise TrialError("取り消す記録が見つからない")
    db.insert(
        conn, "owner_note",
        {"id": random_id("ont"), "session_id": session_id, "span_id": None, "topic": items[note_id]["topic"],
         "kind": "unwritten", "action": "remove", "value": note_id, "text": "", "created_at": db.now()},
    )


def active_unwritten_topic(conn: sqlite3.Connection, session_id: str) -> str:
    row = conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'unwritten_topic' ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_unwritten_topic(conn: sqlite3.Connection, session_id: str, topic: str) -> None:
    session = _require(conn, session_id, "task")
    if topic and topic != OTHER_TOPIC and topic not in owner_page(conn, session)["absent_topics"]:
        raise TrialError("記述のないトピックから選んでください")
    _log(conn, session_id, "unwritten_topic", {"topic": topic})


def active_review_topics(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """レビューごとに選んだトピック（研究2の立場別の反応と同じ操作）."""
    out: dict[str, str] = {}
    for row in conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'review_topic' ORDER BY rowid", (session_id,)
    ):
        payload = db.jload(row["payload"], {})
        out[str(payload.get("review", ""))] = str(payload.get("topic", ""))
    return out


def set_review_topic(conn: sqlite3.Connection, session_id: str, review_id: str, topic: str) -> None:
    from .trial import review_topics

    session = _require(conn, session_id, "task")
    page = owner_page(conn, session)
    if review_id not in {r["id"] for r in page["reviews"]}:
        raise TrialError("このページのレビューではない")
    if topic and topic not in review_topics(page).get(review_id, []):
        raise TrialError("このレビューに言及のないトピックである")
    _log(conn, session_id, "review_topic", {"review": review_id, "topic": topic})


def current_notes(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, Any]]:
    """自由記述のコメントと汎用の反応の現在の状態（文ごと）."""
    reactions: dict[str, set[str]] = {}
    comments: dict[str, list[dict[str, str]]] = {}
    unwritten: list[dict[str, str]] = []
    removed: set[str] = set()
    rows = conn.execute("SELECT * FROM owner_note WHERE session_id = ? ORDER BY rowid", (session_id,)).fetchall()
    for row in rows:
        if row["kind"] in ("comment", "unwritten") and row["action"] == "remove":
            removed.add(row["value"])
    for row in rows:
        if row["kind"] == "reaction":
            keys = reactions.setdefault(row["span_id"], set())
            (keys.add if row["action"] == "add" else keys.discard)(row["value"])
        elif row["action"] == "add" and row["id"] not in removed:
            if row["kind"] == "unwritten":
                unwritten.append({"id": row["id"], "topic": row["topic"], "text": row["text"]})
            else:
                comments.setdefault(row["span_id"], []).append({"id": row["id"], "text": row["text"]})
    return {"reactions": {k: v for k, v in reactions.items() if v}, "comments": comments, "unwritten": unwritten}


def answered_spans(conn: sqlite3.Connection, session: sqlite3.Row) -> set[str]:
    """記録のある文．方式によらず，答えた文の数として数える."""
    if session["method"] == "role":
        return set(current_reactions(conn, session["id"]))
    notes = current_notes(conn, session["id"])
    return set(notes["reactions"]) | set(notes["comments"])


def confirm_owner_task(conn: sqlite3.Connection, session_id: str) -> None:
    session = _require(conn, session_id, "task")
    _log(conn, session_id, "task_confirmed", {"method": session["method"], "answered": len(answered_spans(conn, session))})


def save_owner_reflection(conn: sqlite3.Connection, session_id: str, values: dict[str, str]) -> None:
    """振り返り（任意の自由記述）を保存し，セッションを終える."""
    _require(conn, session_id, "reflection")
    rows = []
    for key, value in values.items():
        if key not in REFLECTION_QUESTIONS:
            raise TrialError(f"質問にない項目: {key}")
        value = str(value).strip()
        if len(value) > REFLECTION_MAX_CHARS:
            raise TrialError(f"1つの欄は{REFLECTION_MAX_CHARS}文字までにする")
        if value:
            rows.append((key, value))
    with db.transaction(conn):
        for key, value in rows:
            db.insert(
                conn,
                "owner_answer",
                {"id": random_id("oan"), "session_id": session_id, "question": key, "value": value, "created_at": db.now()},
            )
    _log(conn, session_id, "reflection_done")
    conn.execute(
        "UPDATE owner_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.now(), session_id)
    )


# --- 第一段階の集計 ------------------------------------------------------------


def owner_rows(
    conn: sqlite3.Connection, experiment_id: str, *, group: str | None = None, finished_only: bool = True
) -> list[dict[str, Any]]:
    """使用経験者1人 × 文1つごとの反応．分析（仮説1）と書き出しに使う."""
    plan = owner_plan(conn, experiment_id)
    out = []
    for session in conn.execute(
        "SELECT * FROM owner_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        if finished_only and not session["ended_at"]:
            continue
        if group and session["grp"] != group:
            continue
        for span_id, r in current_reactions(conn, session["id"]).items():
            out.append(
                {
                    "session_id": session["id"],
                    "group": session["grp"],
                    "span_id": span_id,
                    "consistency": r["consistency"],
                    "choice": r["choice"] if r["choice_order"] else "",
                    "choice_order": r["choice_order"],
                    "depends": r["depends"],
                    "condition_changed": r["condition_changed"],
                    **{f"condition_{f}": r["condition"].get(f, "") for f in CONDITION_FIELDS},
                    "match_value": r["condition"].get(plan["match_on"], ""),
                }
            )
    return out


def aggregate(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """文ごとの集計．問1の件数，問2の件数と種類の内訳，照合に使う条件の値ごとの問1の件数."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        a = out.setdefault(
            r["span_id"],
            {"counts": Counter(), "depends": 0, "depends_types": Counter(), "by_condition": {}},
        )
        a["counts"][r["consistency"]] += 1
        if r["depends"]:
            a["depends"] += 1
            a["depends_types"].update(r["depends"])
        if r["consistency"] != "not_experienced":
            a["by_condition"].setdefault(r["match_value"], Counter())[r["consistency"]] += 1
    return {
        span: {
            "counts": {k: a["counts"].get(k, 0) for k in CONSISTENCY},
            "depends": a["depends"],
            "depends_types": {k: a["depends_types"][k] for k in DEPENDS if a["depends_types"][k]},
            "by_condition": {
                value: {"consistent": c.get("consistent", 0), "inconsistent": c.get("inconsistent", 0)}
                for value, c in sorted(a["by_condition"].items())
            },
        }
        for span, a in out.items()
    }


def _pairs(n: int) -> int:
    return n * (n - 1) // 2


def _disagreement(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """文ごとの，同じ使用条件の組と異なる使用条件の組の不一致率と，「条件によって異なる」の付与率.

    rows の各要素は owner（元の使用経験者の識別子）を持つ．同じ使用経験者どうしの組
    （再標本化で重複したもの）は数えない．同じ使用経験者の組は必ず答えが同じで，使用条件も
    同じなので，同じ使用条件の組の数からだけ引けばよい．組を一つずつ作らず，件数から求める．
    """
    by_span: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_span.setdefault(r["span_id"], []).append(r)
    out = {}
    for span_id, group in by_span.items():
        answered = [r for r in group if r["consistency"] != "not_experienced"]
        by_value: dict[str, Counter] = {}
        owners: dict[str, Counter] = {}
        for r in answered:
            by_value.setdefault(r["match_value"], Counter())[r["consistency"]] += 1
            owners.setdefault(r["match_value"], Counter())[r["owner"]] += 1
        c_all = sum(c["consistent"] for c in by_value.values())
        i_all = sum(c["inconsistent"] for c in by_value.values())
        within_dis = sum(c["consistent"] * c["inconsistent"] for c in by_value.values())
        within_pairs = sum(
            _pairs(sum(c.values())) - sum(_pairs(k) for k in owners[v].values()) for v, c in by_value.items()
        )
        between_pairs = _pairs(len(answered)) - sum(_pairs(sum(c.values())) for c in by_value.values())
        between_dis = c_all * i_all - within_dis
        out[span_id] = {
            "respondents": len(group),
            "answered": len(answered),
            "depends_rate": sum(1 for r in group if r["depends"]) / len(group) if group else None,
            "within_pairs": within_pairs,
            "between_pairs": between_pairs,
            "within_disagreement": within_dis / within_pairs if within_pairs else None,
            "between_disagreement": between_dis / between_pairs if between_pairs else None,
        }
    for v in out.values():
        w, b = v["within_disagreement"], v["between_disagreement"]
        v["excess"] = b - w if w is not None and b is not None else None
    return out


def _slope(points: list[tuple[float, float]]) -> float | None:
    if len(points) < 2:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx


def h1_analysis(
    conn: sqlite3.Connection, experiment_id: str, *, bootstrap: int = 1000, seed: int = 0
) -> dict[str, Any]:
    """仮説1：「条件によって異なる」の付与率が高い文ほど，異なる使用条件の組の不一致率が
    同じ使用条件の組の不一致率を上回る程度（excess）が大きいか.

    文ごとの excess を付与率に回帰した傾きを求める．同じ使用経験者を含む組は独立で
    ないので，使用経験者と文の両方を単位として再標本化し，傾きの95%区間と片側の
    p 値（傾きが0以下になった割合）を求める．
    """
    rows = [{**r, "owner": r["session_id"]} for r in owner_rows(conn, experiment_id)]
    per_span = _disagreement(rows)
    points = [
        (v["depends_rate"], v["excess"]) for v in per_span.values() if v["excess"] is not None
    ]
    observed = _slope(points)
    owners = sorted({r["owner"] for r in rows})
    spans = sorted(per_span)
    rng = random.Random(seed)
    slopes = []
    cell = {(r["owner"], r["span_id"]): r for r in rows}
    for _ in range(bootstrap if owners and spans else 0):
        picked_spans = [rng.choice(spans) for _ in spans]
        picked_owners = [rng.choice(owners) for _ in owners]
        sample = []
        for k, span_id in enumerate(picked_spans):
            for owner in picked_owners:
                r = cell.get((owner, span_id))
                if r is not None:
                    sample.append({**r, "span_id": f"{span_id}#{k}"})
        stats = _disagreement(sample)
        s = _slope([(v["depends_rate"], v["excess"]) for v in stats.values() if v["excess"] is not None])
        if s is not None:
            slopes.append(s)
    slopes.sort()
    ci = (
        (round(slopes[int(0.025 * len(slopes))], 4), round(slopes[min(int(0.975 * len(slopes)), len(slopes) - 1)], 4))
        if slopes
        else None
    )
    return {
        "per_span": per_span,
        "sentences_used": len(points),
        "owners": len(owners),
        "slope": round(observed, 4) if observed is not None else None,
        "bootstrap": len(slopes),
        "ci95": ci,
        "p_one_sided": round(sum(1 for s in slopes if s <= 0) / len(slopes), 4) if slopes else None,
        "note": (
            "excess は，異なる使用条件の組の不一致率から同じ使用条件の組の不一致率を引いた値．"
            "「経験していない・覚えていない」は組に含めない．関連を調べるものであり，使用条件が"
            "原因であることは示さない．"
        ),
    }


def group_counts(conn: sqlite3.Connection, experiment_id: str) -> dict[str, dict[str, int]]:
    """照合に使う条件の値ごと，群ごとの人数（使用条件を入力した人）."""
    out: dict[str, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT stratum, grp, COUNT(*) AS n, SUM(ended_at IS NOT NULL) AS finished FROM owner_session "
        "WHERE experiment_id = ? AND grp IS NOT NULL GROUP BY stratum, grp",
        (experiment_id,),
    ):
        entry = out.setdefault(r["stratum"], {"display": 0, "reference": 0, "display_finished": 0, "reference_finished": 0})
        entry[r["grp"]] = r["n"]
        entry[f"{r['grp']}_finished"] = r["finished"]
    return out


def owner_time(conn: sqlite3.Connection, session_id: str) -> float | None:
    """レビューの初回表示から確定までの課題時間．純粋な入力時間ではない."""
    return _seconds(_event_time(conn, session_id, "task_shown"), _event_time(conn, session_id, "task_confirmed"))


def owner_session_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """反応0件・未完了者も含むセッションごとの時間，参加者の記録，使用確認の回答.

    募集の経路と筆者との関係は招待から，投稿経験と使用期間・使用頻度は本人の回答から取る（D69）．
    研究2の回答とまとめた参加（participation.py）では，参加の id と研究1・研究2の順（study_order）も持つ．
    """
    owner_plan(conn, experiment_id)
    rows = []
    for s in conn.execute(
        "SELECT s.*, i.route, i.relation, p.study_order FROM owner_session s JOIN owner_invite i ON i.id = s.invite_id "
        "LEFT JOIN participation p ON p.id = s.participation_id WHERE s.experiment_id = ? ORDER BY s.rowid",
        (experiment_id,),
    ):
        profile = owner_profile(conn, s["id"]) or {}
        rows.append(
            {"session_id": s["id"], "method": s["method"], "group": s["grp"], "stratum": s["stratum"],
             "finished": bool(s["ended_at"]), "task_sec": owner_time(conn, s["id"]),
             "reactions": len(answered_spans(conn, s)),
             "route": s["route"], "relation": s["relation"],
             "participation_id": s["participation_id"], "study_order": s["study_order"] or "",
             **{key: profile.get(key, "") for key in PROFILE_QUESTIONS},
             "usage_answers": usage_answers(conn, s["id"])}
        )
    return rows


# --- 第二段階 ---------------------------------------------------------------


def create_judge_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    owner_experiment_id: str,
    situations: list[dict[str, str]],
    span_ids: list[str] | None = None,
    helpful: dict[str, int] | None = None,
    min_n: int = REFERENCE_MIN_N,
    share: float = REFERENCE_SHARE,
    note: str = "",
) -> str:
    """第二段階の計画を作る．表示群の集計と，基準群の回答を固定する.

    `situations` の各要素は key，text（状況の文），condition（照合に使う使用条件の値）を持つ．
    `helpful` はレビューの external_id ごとの「役に立った」の件数（データセットの値）．
    省くと D1 は使わない．D1を使う場合は対象レビューすべての票数が必要である．
    `span_ids` を省くと，表示群の反応がある文をすべて使う．
    """
    plan = owner_plan(conn, owner_experiment_id)
    options = plan["conditions"][plan["match_on"]]
    keys = [str(s.get("key", "")).strip() for s in situations]
    if not situations or any(not k for k in keys) or len(set(keys)) != len(keys):
        raise TrialError("状況の key は空にせず，重複させない")
    for s in situations:
        if not str(s.get("text", "")).strip():
            raise TrialError(f"{s.get('key')}：状況の文が空である")
        if s.get("condition") not in options:
            raise TrialError(f"{s.get('key')}：condition は照合に使う使用条件の選択肢から選ぶ（{', '.join(options)}）")
    if not 1 <= int(min_n) or not 0.5 < float(share) <= 1:
        raise TrialError("min_n は1以上，share は0.5より大きく1以下にする")
    page = _page_from_snapshot(conn, plan["snapshot_id"])
    display_rows = owner_rows(conn, owner_experiment_id, group="display")
    display_sessions = sorted({r["session_id"] for r in display_rows})
    agg = aggregate(display_rows)
    targets = list(span_ids) if span_ids else [s for s in page["role_text"] if s in agg]
    if not targets:
        raise TrialError("判断してもらう文がない（表示群の反応がまだない）")
    unknown = [s for s in targets if s not in page["role_text"]]
    if unknown:
        raise TrialError(f"このページのレビューの文ではない: {unknown}")
    if len(set(targets)) != len(targets):
        raise TrialError("判断してもらう文を重複させない")
    if helpful is not None:
        required = {page["role_review"][s]["external_id"] for s in targets}
        if required - helpful.keys():
            raise TrialError("D1の票数がないレビューがある．欠測を0件にせず，対象のレビューすべての票数を指定する")
        if any(type(helpful[k]) is not int or helpful[k] < 0 for k in required):
            raise TrialError("D1の票数は0以上の整数で指定する")
    displays = list(DISPLAYS) if helpful is not None else ["D2", "D3"]
    empty = {"counts": dict.fromkeys(CONSISTENCY, 0), "depends": 0, "depends_types": {}, "by_condition": {}}
    target_rows = []
    for span_id in targets:
        review = page["role_review"][span_id]
        target_rows.append(
            {
                "span_id": span_id,
                "text": page["role_text"][span_id],
                "review_id": review["id"],
                "review_text": review["text"],
                "helpful": helpful[review["external_id"]] if helpful is not None else None,
                "aggregate": agg.get(span_id, empty),
            }
        )
    payload = {
        "kind": "judge_page",
        "material": page["material"],
        "match_on": plan["match_on"],
        "targets": target_rows,
    }
    body = db.jdump(payload)
    experiment_id = content_id("exp", name)
    if conn.execute("SELECT 1 FROM judge_plan WHERE experiment_id = ?", (experiment_id,)).fetchone():
        raise TrialError(f"同じ名前の計画がすでにある: {name}")
    snapshot_id = content_id("snp", experiment_id, plan["material_id"], checksum(body))
    settings = {
        "situations": [{"key": k, "text": str(s["text"]).strip(), "condition": s["condition"]} for k, s in zip(keys, situations, strict=True)],
        "displays": displays,
        "min_n": int(min_n),
        "share": float(share),
        "display_sessions": display_sessions,
        # 表示だけでなく照合先も固定する．後から第一段階の回答が増えても得点を変えない．
        "reference_rows": owner_rows(conn, owner_experiment_id, group="reference"),
    }
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone():
            db.insert(conn, "experiment", {"id": experiment_id, "name": name, "note": note, "created_at": db.now()})
        db.insert(
            conn,
            "snapshot",
            {
                "id": snapshot_id,
                "experiment_id": experiment_id,
                "material_id": plan["material_id"],
                "label": f"{name}：判断してもらう文と表示する集計",
                "payload": body,
                "checksum": checksum(body),
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "judge_plan",
            {
                "experiment_id": experiment_id,
                "owner_experiment_id": owner_experiment_id,
                "snapshot_id": snapshot_id,
                "settings": db.jdump(settings),
                "created_at": db.now(),
            },
        )
    return experiment_id


def judge_plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM judge_plan WHERE experiment_id = ?", (experiment_id,)).fetchone()
    if row is None:
        raise TrialError(f"研究1の第二段階の計画がない: {experiment_id}")
    snap = conn.execute("SELECT * FROM snapshot WHERE id = ?", (row["snapshot_id"],)).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定した集計が見つからないか，内容が保存時と一致しない")
    experiment = conn.execute("SELECT * FROM experiment WHERE id = ?", (experiment_id,)).fetchone()
    return {
        **dict(row),
        "name": experiment["name"],
        "settings": db.jload(row["settings"], {}),
        "page": db.jload(snap["payload"], {}),
    }


def judge_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.owner_experiment_id, "
            "(SELECT COUNT(*) FROM judge_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN judge_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


def _judge_code_hash(code: str) -> str:
    return checksum(f"judge-invite:{code}")


def create_judge_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    display: str,
    situation: str,
    seq: int = 0,
    code: str | None = None,
    reusable: bool = False,
) -> str:
    plan = judge_plan(conn, experiment_id)
    if display not in plan["settings"]["displays"]:
        raise TrialError(f"この計画で使わない表示条件: {display}")
    if situation not in {s["key"] for s in plan["settings"]["situations"]}:
        raise TrialError(f"この計画にない状況: {situation}")
    require_open(conn, experiment_id, "judge")
    code = code or secrets.token_urlsafe(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_invite",
            {
                "id": random_id("jiv"),
                "code_hash": _judge_code_hash(code),
                "experiment_id": experiment_id,
                "display": display,
                "situation": situation,
                "seq": seq,
                "reusable": int(reusable),
                "created_at": db.now(),
            },
        )
    return code


def create_judge_invites(
    conn: sqlite3.Connection, experiment_id: str, *, blocks: int = 1, seed: int | None = None
) -> list[dict[str, Any]]:
    """表示条件と状況の組をそろえた招待のまとまりを作る．まとまりの中の順は無作為."""
    plan = judge_plan(conn, experiment_id)
    if blocks < 1:
        raise TrialError("まとまりの数は1以上")
    start = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS n FROM judge_invite WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()["n"]
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    out = []
    for _ in range(blocks):
        block = [(d, s["key"]) for d in plan["settings"]["displays"] for s in plan["settings"]["situations"]]
        rng.shuffle(block)
        for display, situation in block:
            start += 1
            code = create_judge_invite(conn, experiment_id, display=display, situation=situation, seq=start)
            out.append({"seq": start, "code": code, "display": display, "situation": situation})
    return out


def start_judge_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM judge_invite WHERE code_hash = ?", (_judge_code_hash(code.strip()),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM judge_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1", (invite["id"],)
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "judge")
    session_id = random_id("jss")
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "display": invite["display"],
                "situation": invite["situation"],
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_judge_session(conn, session_id)


def get_judge_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM judge_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _judge_log(conn: sqlite3.Connection, session_id: str, name: str) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_event",
            {"id": random_id("jev"), "session_id": session_id, "name": name, "payload": "{}", "created_at": db.now()},
        )


def _judge_event_time(conn: sqlite3.Connection, session_id: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM judge_event WHERE session_id = ? AND name = ? ORDER BY rowid LIMIT 1",
        (session_id, name),
    ).fetchone()
    return row["created_at"] if row else None


def judge_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_judge_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _judge_event_time(conn, session_id, "intro_done"):
        return "intro"
    return "task"


def complete_judge_intro(conn: sqlite3.Connection, session_id: str) -> None:
    if judge_step(conn, session_id) == "intro":
        _judge_log(conn, session_id, "intro_done")


def judge_view(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    """購入検討者に見せる内容．表示条件ごとに，示す情報を変える."""
    plan = judge_plan(conn, session["experiment_id"])
    situation = next(s for s in plan["settings"]["situations"] if s["key"] == session["situation"])
    targets = []
    for t in plan["page"]["targets"]:
        a = t["aggregate"]
        info: dict[str, Any] = {"display": session["display"]}
        if session["display"] == "D1":
            info["helpful"] = t["helpful"]
        else:
            info["counts"] = a["counts"]
            info["depends"] = a["depends"]
            if session["display"] == "D3":
                info["by_condition"] = a["by_condition"]
                info["depends_types"] = {DEPENDS[k]: v for k, v in a["depends_types"].items()}
        targets.append({"span_id": t["span_id"], "text": t["text"], "review_text": t["review_text"], "info": info})
    return {
        "plan": plan,
        "situation": situation,
        "targets": targets,
        "material": plan["page"]["material"],
        "match_label": CONDITION_FIELDS[plan["page"]["match_on"]],
    }


def save_judgements(
    conn: sqlite3.Connection, session_id: str, answers: dict[str, tuple[str, int]]
) -> None:
    """すべての文の判断と確信度を保存し，セッションを終える."""
    if judge_step(conn, session_id) != "task":
        raise TrialError("いまはこの操作はできない")
    session = get_judge_session(conn, session_id)
    view = judge_view(conn, session)
    expected = {t["span_id"] for t in view["targets"]}
    if set(answers) != expected:
        raise TrialError("すべての文について判断してください")
    for answer, confidence in answers.values():
        if answer not in ANSWERS:
            raise TrialError("判断は「成り立つ」「成り立たない」「判断できない」から選ぶ")
        if int(confidence) not in CONFIDENCE:
            raise TrialError("確信度は1〜5で選ぶ")
    with db.transaction(conn):
        for span_id, (answer, confidence) in answers.items():
            db.insert(
                conn,
                "judgement",
                {
                    "id": random_id("jdg"),
                    "session_id": session_id,
                    "span_id": span_id,
                    "answer": answer,
                    "confidence": int(confidence),
                    "created_at": db.now(),
                },
            )
    _judge_log(conn, session_id, "task_confirmed")
    conn.execute("UPDATE judge_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.now(), session_id))


def reference_judgements(conn: sqlite3.Connection, experiment_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    """計画作成時の基準群の回答から，状況と同じ条件の文の基準を求める."""
    plan = judge_plan(conn, experiment_id)
    settings = plan["settings"]
    rows = settings.get("reference_rows")
    if rows is None:
        # 既存の版7の計画には保存されていない．作成時点で終了していた人に限定して復元する．
        eligible = {r["id"] for r in conn.execute(
            "SELECT id FROM owner_session WHERE experiment_id = ? AND ended_at <= ?",
            (plan["owner_experiment_id"], plan["created_at"]),
        )}
        rows = [r for r in owner_rows(conn, plan["owner_experiment_id"], group="reference")
                if r["session_id"] in eligible]
    out = {}
    for situation in settings["situations"]:
        for t in plan["page"]["targets"]:
            relevant = [
                r
                for r in rows
                if r["span_id"] == t["span_id"]
                and r["match_value"] == situation["condition"]
                and r["consistency"] != "not_experienced"
            ]
            n = len(relevant)
            consistent = sum(1 for r in relevant if r["consistency"] == "consistent")
            reference = None
            if n >= settings["min_n"]:
                if consistent / n >= settings["share"]:
                    reference = "holds"
                elif (n - consistent) / n >= settings["share"]:
                    reference = "not_holds"
            out[(situation["key"], t["span_id"])] = {
                "n": n,
                "consistent_share": round(consistent / n, 4) if n else None,
                "reference": reference,
            }
    return out


def judge_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """判断1件ごとの行．混合モデル（表示条件，参加者と文の変量効果）の分析に書き出す."""
    references = reference_judgements(conn, experiment_id)
    out = []
    for session in conn.execute(
        "SELECT * FROM judge_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        for j in conn.execute(
            "SELECT * FROM judgement WHERE session_id = ? ORDER BY rowid", (session["id"],)
        ):
            ref = references[(session["situation"], j["span_id"])]
            out.append(
                {
                    "session_id": session["id"],
                    "display": session["display"],
                    "situation": session["situation"],
                    "span_id": j["span_id"],
                    "answer": j["answer"],
                    "confidence": j["confidence"],
                    "reference": ref["reference"] or "",
                    "reference_n": ref["n"],
                    "reference_share": ref["consistent_share"],
                    # 「判断できない」は不一致に数える．基準を定めない文は主分析から除く
                    "agree": (int(j["answer"] == ref["reference"]) if ref["reference"] else None),
                }
            )
    return out


def judge_summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """表示条件ごとの記述統計．検定は judge_rows を書き出して行う."""
    plan = judge_plan(conn, experiment_id)
    rows = judge_rows(conn, experiment_id)
    references = reference_judgements(conn, experiment_id)
    by_display = {}
    for display in plan["settings"]["displays"]:
        mine = [r for r in rows if r["display"] == display]
        determined = [r for r in mine if r["agree"] is not None]
        undetermined = [r for r in mine if r["agree"] is None]

        def unknown_rate(group: list[dict[str, Any]]) -> float | None:
            return round(sum(1 for r in group if r["answer"] == "unknown") / len(group), 4) if group else None

        def mean_conf(group: list[dict[str, Any]]) -> float | None:
            return round(statistics.mean(r["confidence"] for r in group), 3) if group else None

        by_display[display] = {
            "label": DISPLAY_LABELS_JA[display],
            "sessions": len({r["session_id"] for r in mine}),
            "judgements": len(mine),
            "agreement": round(statistics.mean(r["agree"] for r in determined), 4) if determined else None,
            "unknown_rate_determined": unknown_rate(determined),
            "unknown_rate_undetermined": unknown_rate(undetermined),
            "confidence_agree": mean_conf([r for r in determined if r["agree"] == 1]),
            "confidence_disagree": mean_conf([r for r in determined if r["agree"] == 0]),
        }
    total = len(references)
    determined_n = sum(1 for v in references.values() if v["reference"])
    return {
        "experiment_id": experiment_id,
        "settings": {k: plan["settings"][k] for k in ("min_n", "share", "displays")},
        "reference_coverage": {"pairs": total, "determined": determined_n, "excluded": total - determined_n},
        "by_display": by_display,
        "note": (
            "agreement は基準群の判断との一致率（基準を定めた文だけ．「判断できない」は不一致）．"
            "基準を定められない文は，「判断できない」の割合（unknown_rate_undetermined）の副次分析に使う．"
            "D1 との比較は表示する情報の単位と内容が同時に異なる総合的な比較である．"
        ),
    }


# --- A1：直接依頼した回答と，投稿済みレビューの言及の集計の比較（研究1の主評価） ---------------

POSTED_LABELS = {"same": "同じ経験", "different": "異なる経験", "undecidable": "判断できない"}
POSTED_PASS_LABELS = {**POSTED_LABELS, "unrelated": "対象の経験について述べていない"}
"""筆者1人の判定（posted_pass）のラベル．unrelated は，同じ商品属性の記述だが対象の経験について述べていないもの．
件数には数えない（そのレビューは対象の経験を述べたレビューに入れない）."""
POSTED_CONSENSUS = "consensus"
POSTED_CODERS = 2
A1_MIN_POSTED = 1
"""言及の集計で割合を計算するのに要る判定（同じ・異なる）の最小数．未確定（Q16．予備調査後に固定する）."""


def _review_docs(conn: sqlite3.Connection, material_id: str) -> tuple[dict[str, str], dict[str, str]]:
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
    conn: sqlite3.Connection, material_id: str, rows: list[dict[str, Any]], *, coder: str = ""
) -> int:
    """以前の手順（2名の判定と協議）の判定を取り込む．戻り値は保存した行数.

    各行は mention（対象の言及の key），review（抽出したレビューの外部IDか文書ID），label
    （same，different，undecidable），excerpt（抽出した記述．任意），coder（行ごとの採点者．
    省略すると引数の coder）を持つ．対象の言及を含むレビュー自身は抽出元にできない．
    筆者1人の判定（import_posted_pass）を取り込んだ商品には取り込まない（判定の手順を混ぜない）．
    """
    if conn.execute("SELECT 1 FROM posted_pass WHERE material_id = ? LIMIT 1", (material_id,)).fetchone():
        raise TrialError("この商品は筆者1人の判定（--pass）で集計している．2名の判定（--coder）は取り込まない")
    mentions = {
        r["key"]: dict(r) for r in conn.execute("SELECT * FROM mention WHERE material_id = ?", (material_id,))
    }
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    docs, _ = _review_docs(conn, material_id)
    out = []
    for i, row in enumerate(rows, start=1):
        who = str(row.get("coder") or coder).strip()
        key, review = str(row.get("mention", "")).strip(), str(row.get("review", "")).strip()
        label = str(row.get("label", "")).strip()
        if not who:
            raise TrialError(f"{i}件目：採点者がない")
        if key not in mentions:
            raise TrialError(f"{i}件目：この商品の言及ではない（{key}）")
        if review not in docs:
            raise TrialError(f"{i}件目：この商品のレビューではない（{review}）")
        if docs[review] == mentions[key]["document_id"]:
            raise TrialError(f"{i}件目：対象の言及を含むレビュー自身は比較用の集計に使わない（{key}）")
        if label not in POSTED_LABELS:
            raise TrialError(f"{i}件目：label は {', '.join(POSTED_LABELS)} のいずれか（{label}）")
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
    if conn.execute("SELECT 1 FROM posted_pass WHERE material_id = ? LIMIT 1", (material_id,)).fetchone():
        return "single"
    if conn.execute("SELECT 1 FROM posted_judgment WHERE material_id = ? LIMIT 1", (material_id,)).fetchone():
        return "legacy"
    return "single"


def _mention_text(conn: sqlite3.Connection, mention_id: str) -> str:
    return "…".join(
        r["text"]
        for r in conn.execute(
            "SELECT text FROM mention_range WHERE mention_id = ? AND role = 'target' ORDER BY start", (mention_id,)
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
        for r in conn.execute("SELECT * FROM mention WHERE material_id = ? ORDER BY ord, key", (material_id,))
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
            if other["topic"] == m["topic"] and other["document_id"] != m["document_id"]:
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
    for r in conn.execute("SELECT * FROM posted_pass WHERE material_id = ? ORDER BY rowid", (material_id,)):
        latest[r["pass"]][(r["mention_id"], r["document_id"])] = r["label"]
    return latest


def _posted_row(unit: dict[str, Any], pass_: str) -> dict[str, Any]:
    return {"pass": pass_, **{k: unit[k] for k in ("mention", "topic", "mention_text", "claim", "review",
                                                    "candidates", "statements")}, "label": ""}


def posted_sheet(conn: sqlite3.Connection, material_id: str, pass_: str = "1") -> list[dict[str, Any]]:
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


def posted_disagreements(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    """1回目と2回目の判定が異なった組の決め直しの表．両方の判定を示し，label に決め直した値を書く."""
    latest = _latest_posted(conn, material_id)
    rows = []
    for u in posted_units(conn, material_id):
        key = (u["mention_id"], u["document_id"])
        state, _ = passes.status(latest, key)
        if state not in ("disagree", "resolved"):
            continue
        rows.append({**_posted_row(u, "final"), "pass1": latest["1"][key], "pass2": latest["2"][key],
                     "label": latest["final"].get(key, "") if state == "resolved" else ""})
    passes.rng("posted", material_id, "final").shuffle(rows)
    return rows


def import_posted_pass(conn: sqlite3.Connection, material_id: str, pass_: str, rows: list[dict[str, Any]]) -> int:
    """筆者1人の判定表（1回目・2回目・決め直し）を取り込む．label が空の行は飛ばす．戻り値は保存した行数.

    label は same，different，undecidable，unrelated（日本語の名前も可）．2回目は1回目を判定した組だけ，
    決め直しは2回の判定が異なった組だけを受け付ける．
    """
    if pass_ not in passes.PASSES:
        raise TrialError(f"判定の回は {', '.join(passes.PASSES)} のいずれか")
    mentions = {r["key"]: r["id"] for r in conn.execute("SELECT id, key FROM mention WHERE material_id = ?", (material_id,))}
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    docs, _ = _review_docs(conn, material_id)
    units = {(u["mention_id"], u["document_id"]) for u in posted_units(conn, material_id)}
    latest = _latest_posted(conn, material_id)
    by_name = {v: k for k, v in POSTED_PASS_LABELS.items()}
    out = []
    for i, row in enumerate(rows, start=2):
        raw = str(row.get("label", "")).strip()
        if not raw:
            continue
        label = by_name.get(raw, raw)
        if label not in POSTED_PASS_LABELS:
            raise TrialError(f"{i}行目：label は {', '.join(POSTED_PASS_LABELS)} のいずれか（{raw}）")
        marked = str(row.get("pass", "")).strip()
        if marked and marked != pass_:
            raise TrialError(f"{i}行目：{marked}回目の判定表の行を {pass_} として取り込もうとしている")
        key, review = str(row.get("mention", "")).strip(), str(row.get("review", "")).strip()
        if key not in mentions:
            raise TrialError(f"{i}行目：この商品の言及ではない（{key}）")
        if review not in docs:
            raise TrialError(f"{i}行目：この商品のレビューではない（{review}）")
        pair = (mentions[key], docs[review])
        if pair not in units:
            raise TrialError(f"{i}行目：判定の対象ではない組である（{key}，{review}）．判定表の行だけを取り込む")
        problem = passes.check(latest, pair, pass_)
        if problem:
            raise TrialError(f"{i}行目：{problem}（{key}，{review}）")
        out.append({"id": random_id("ppj"), "material_id": material_id, "pass": pass_, "mention_id": pair[0],
                    "document_id": pair[1], "label": label, "created_at": db.now()})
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
        out.append({**{k: v for k, v in u.items() if k not in ("mention_id", "document_id")},
                    "pass1": latest["1"].get(key, ""), "pass2": latest["2"].get(key, ""),
                    "final": latest["final"].get(key, ""), "label": label or "", "status": state})
    return out


POSTED_TABLES = {
    "posted-sheet-1": (
        lambda conn, material_id: posted_sheet(conn, material_id, "1"),
        ["pass", "mention", "topic", "mention_text", "claim", "review", "candidates", "statements", "label"],
    ),
    "posted-sheet-2": (
        lambda conn, material_id: posted_sheet(conn, material_id, "2"),
        ["pass", "mention", "topic", "mention_text", "claim", "review", "candidates", "statements", "label"],
    ),
    "posted-final": (
        posted_disagreements,
        ["pass", "mention", "topic", "mention_text", "claim", "review", "candidates", "statements", "pass1", "pass2",
         "label"],
    ),
    "posted": (
        posted_records,
        ["mention", "topic", "review", "candidates", "pass1", "pass2", "final", "label", "status"],
    ),
}
"""投稿済みのレビューの集計の判定表と記録．画面（/research/owner/<exp>/<名前>.csv）と CLI で共通に使う."""


def posted_table(conn: sqlite3.Connection, material_id: str, name: str) -> tuple[list[str], list[dict[str, Any]]]:
    if name not in POSTED_TABLES:
        raise TrialError(f"表の名前は {', '.join(POSTED_TABLES)} のいずれか")
    rows_of, columns = POSTED_TABLES[name]
    return columns, rows_of(conn, material_id)


def _posted_legacy(conn: sqlite3.Connection, material_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    """以前の2名の判定の組ごとの値.

    独立に判定した採点者（consensus 以外）のうち，抽出しなかった人は「抽出なし」とみなす．
    協議後の判定があればそれを使い，なければ全員が抽出して同じ判定なら agreed，そうでなければ
    disagree（協議待ち）とする．採点者が1名なら single とし，集計に使わない．
    """
    latest: dict[tuple[str, str], dict[str, str]] = {}
    coders: set[str] = set()
    for r in conn.execute(
        "SELECT * FROM posted_judgment WHERE material_id = ? ORDER BY rowid", (material_id,)
    ):
        latest.setdefault((r["mention_id"], r["document_id"]), {})[r["coder"]] = r["label"]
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


def posted_consolidated(conn: sqlite3.Connection, material_id: str) -> dict[tuple[str, str], dict[str, Any]]:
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
            "label_agreement": (sum(len(set(p["coders"].values())) == 1 for p in both) / len(both)) if both else None,
            "pending": sum(p["status"] == "disagree" for p in pairs),
        }
    keys = [(u["mention_id"], u["document_id"]) for u in posted_units(conn, material_id)]
    result = passes.agreement(_latest_posted(conn, material_id), keys)
    return {"mode": "single", **result, "pending": result["units"] - result["agreed"] - result["resolved"]}


def a1_analysis(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    min_posted: int = A1_MIN_POSTED,
) -> dict[str, Any]:
    """A1：記述ごとの，使用経験者の直接の回答と，投稿済みレビューの言及の判定の件数.

    直接の回答は一致・異なる・経験していない（覚えていない）の件数を数える．経験していない回答は
    分母から外して数を示す．言及の集計は，対象の言及を含むレビュー以外の同じ商品属性の記述について，
    筆者が2回判定して一致したか決め直した判定（以前の記録は2名の判定がそろったか協議した判定）での，
    同じ経験の割合である．対象の経験について述べていない（unrelated）レビューは数えない．情報源ごとに情報が得られた記述の数を，計画で固定した
    全記述の数を分母にして示す．一人を除いた照合（予測の誤差）は求めない（D77，D79）．
    """
    plan = owner_plan(conn, experiment_id)
    page = _page_from_snapshot(conn, plan["snapshot_id"])
    if page["target_unit"] != "mention":
        raise TrialError("A1は言及を対象にした計画で行う")
    posted = posted_consolidated(conn, plan["material_id"])
    reports: dict[str, list[int]] = {m: [] for m in page["mentions"]}
    not_experienced: Counter[str] = Counter()
    sessions = 0
    for s in conn.execute(
        "SELECT * FROM owner_session WHERE experiment_id = ? AND method = 'role' AND ended_at IS NOT NULL",
        (experiment_id,),
    ):
        sessions += 1
        for mention_id, r in current_reactions(conn, s["id"]).items():
            if mention_id not in reports:
                continue
            if r["consistency"] == "not_experienced":
                not_experienced[mention_id] += 1
            else:
                reports[mention_id].append(int(r["consistency"] == "consistent"))
    mention_rows = []
    for mention_id, m in page["mentions"].items():
        labels = [p for (mid, _), p in posted.items() if mid == mention_id]
        same = sum(p["label"] == "same" for p in labels)
        different = sum(p["label"] == "different" for p in labels)
        posted_n = same + different
        observed = reports[mention_id]
        mention_rows.append(
            {
                "mention_id": mention_id,
                "mention_key": m["key"],
                "topic": m["topic"],
                "reports": len(observed),
                "consistent": sum(observed),
                "inconsistent": len(observed) - sum(observed),
                "not_experienced": not_experienced[mention_id],
                "direct_available": bool(observed),
                "posted_same": same,
                "posted_different": different,
                "posted_undecidable": sum(p["label"] == "undecidable" for p in labels),
                "posted_unrelated": sum(p["label"] == "unrelated" for p in labels),
                "posted_pending": sum(p["label"] is None for p in labels),
                "posted_share": same / posted_n if posted_n >= min_posted and posted_n else None,
                "posted_available": bool(posted_n) and posted_n >= min_posted,
            }
        )
    return {
        "experiment_id": experiment_id,
        "material_id": plan["material_id"],
        "settings": {"min_posted": min_posted},
        "owners": sessions,
        "mentions_total": len(mention_rows),
        "mentions_excluded": len(page["excluded_mentions"]),
        "coverage": {
            "direct": sum(r["direct_available"] for r in mention_rows),
            "posted": sum(r["posted_available"] for r in mention_rows),
            "both": sum(r["direct_available"] and r["posted_available"] for r in mention_rows),
            "posted_no_mention": sum(r["posted_same"] + r["posted_different"] + r["posted_undecidable"] == 0 for r in mention_rows),
        },
        "posted_agreement": posted_agreement(conn, plan["material_id"]),
        "mentions": mention_rows,
    }
