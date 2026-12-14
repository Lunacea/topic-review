"""研究2の方式，画面の設定，設問と入力の規則．"""

from __future__ import annotations

from typing import Any

from review_study.core.errors import TrialError

METHODS = ("role", "free_text", "reactions", "items", "comments")

METHOD_LABELS_JA = {
    "role": "立場別の反応（提案）",
    "free_text": "自由記述（商品への質問）",
    "reactions": "汎用の反応（先行研究の6種類を依頼に使う）",
    "items": "質問項目の選択のみ（以前の提案）",
    "comments": "自由記述と文へのコメント（予備調査だけ）",
}

DEFAULT_METHODS = ("role", "free_text", "reactions")

PRIMARY_CONTRAST = ("role", "free_text")

H1_CONTRAST = ("role", "reactions")

DESIGNS = ("between", "within")

CONDITIONS = ("role", "free_text")

CONDITION_METHOD = {"role": "role", "role_blind": "role", "free_text": "free_text"}

CONDITION_LABELS_JA = {
    "role": "提案の方式",
    "free_text": "自由記述",
    "role_blind": "指定箇所を入力しない（以前の第二の群）",
}

WITHIN_GROUP = "g1"

WITHIN_PAIR = ("role", "free_text")

FRAME_KINDS = ("insufficient", "unwritten")

ITEM_METHODS = ("role", "items")

SENTENCE_METHODS = ("role", "reactions", "comments")

QUESTION_METHODS = ("free_text", "comments")

BUYER_REACTIONS = {"used": "判断材料になった", "detail": "もっと詳しく知りたい"}

LACK_TYPES = {
    "scene": "使用した場面・条件",
    "period": "使用した期間",
    "numbers": "数値や具体例",
    "reason": "理由や根拠",
}

LACK_TYPE_HINTS = {
    "scene": "どこで，どんな環境や設定で使ったか",
    "period": "どれだけの期間使った後か",
    "numbers": "程度が分かる量や例",
    "reason": "そう判断した理由",
}

OTHER_TOPIC = "ほかのトピック"

OTHER_TOPIC_LEGACY = "ほかの話題"

NEED_KINDS = ("answered", "insufficient", "unwritten")

NEED_KIND_LABELS_JA = {
    "answered": "答えが書かれている（対照）",
    "insufficient": "書かれているが足りない",
    "unwritten": "書かれていない",
}

POSITIVE_REACTIONS = {
    "role": ("used",),
    "reactions": ("clear", "empathy", "interesting"),
}

REACTIONS = {
    "clear": "わかりやすい",
    "empathy": "共感できる",
    "unclear": "難解／不自然",
    "want_detail": "詳細希望",
    "inappropriate": "不適切",
    "interesting": "興味深い",
}

NEED_REACTIONS = ("want_detail", "unclear")

RATING_QUESTIONS = {
    "expressive": "知りたいことを質問として表しやすかった",
    "burden": "質問を作るのは負担だった",
    "use": "実際のECサイトでも，この方法で質問を作りたい",
}

RATING_WORDING = "d85"

RATING_REASON = "そう答えた理由があれば書いてください．"

RATING_REASON_MAX_CHARS = 300

RATING_SCALE = {
    1: "まったくそう思わない",
    2: "あまりそう思わない",
    3: "どちらともいえない",
    4: "ややそう思う",
    5: "とてもそう思う",
}

TASK_ENDS = {"finished": "終了のボタン", "time_limit": "制限時間"}

LEVELS = ("match", "partial", "none")

LEVEL_LABELS_JA = {"match": "一致", "partial": "一部一致", "none": "当たらない"}

STEPS = ("intro", "task1", "rating", "task2", "recall", "reflection", "profile", "done")

FREE_TEXT_MAX_CHARS = 300

RECORDS_MAX = 40

RECALL_TEXT_MAX_CHARS = 200

COMMON_INSTRUCTION = (
    "購入の判断に使えた記述と，商品ページを読んでもまだ分からないことを，"
    "答える人に伝わるように記録してください．"
)

QUESTION_INSTRUCTION = (
    "確かめたいことは，レビューの上の「この商品について質問する」の欄に，"
    "質問の形で1件ずつ書き，そのつど「追加」を押してください．"
)


def quote(text: str) -> str:
    """「」で囲む．原文の中の「」は『』にして，括弧が二重にならないようにする."""
    body = str(text).replace("「", "『").replace("」", "』")
    return f"「{body}」"


def method_steps(
    method: str, ui: dict[str, Any], has_digest: bool
) -> list[dict[str, str]]:
    """方式ごとの操作の手順．文は短くし，画面の部品の見本（sample）と並べて示す.

    sample は画面で描く見本の種類である（topic：トピックのボタンと強調，pills：反応のボタン，
    unwritten：記述のないトピック，question：質問の欄，空：見本なし）．手順は実際に表示する
    画面の構成（反応の対象の単位，足せる情報，要約の有無）から組み立てる．
    """
    unwritten = {
        "text": "レビューに書かれていないことは，レビューの上の欄でトピックを選ぶ",
        "sample": "unwritten",
    }
    question = {
        "text": "確かめたいことは，レビューの上の質問の欄に1件ずつ書いて追加する",
        "sample": "question",
    }
    lack = {
        "text": f"「{BUYER_REACTIONS['detail']}」には，足りない情報の種類を選ぶ",
        "sample": "",
    }
    if method == "role":
        if ui.get("target_unit") == "mention":
            pick = "トピックのボタンを押して，そのトピックの記述を強調する"
            if has_digest:
                pick += "（「お客様のご意見」のトピックでも選べる）"
            steps = [
                {"text": pick, "sample": "topic"},
                {"text": "強調された記述を押して，反応を付ける", "sample": "pills"},
            ]
        else:
            steps = [{"text": "レビューの文を押して，反応を付ける", "sample": "pills"}]
        if ui.get("detail_fields") == "lack_types":
            steps.append(lack)
        return [*steps, unwritten]
    if method == "free_text":
        return [question]
    if method == "comments":
        return [
            {"text": "レビューの文を押して，その文にコメントを書く", "sample": ""},
            question,
        ]
    if method == "reactions":
        return [
            {
                "text": "確かめたいことがある文を押して，当てはまる反応を選ぶ（複数可）",
                "sample": "",
            }
        ]
    return [
        {"text": "レビューの下の質問項目から，確かめたいものを選ぶ", "sample": ""},
        {
            "text": "当てはまるものがなければ「当てはまるものがない」を選ぶ",
            "sample": "",
        },
    ]


def method_instruction(method: str, ui: dict[str, Any], has_digest: bool) -> str:
    """方式ごとの操作の教示を文にしたもの．画面では method_steps を見本と並べて示す."""
    return "".join(f"{step['text']}．" for step in method_steps(method, ui, has_digest))


PHASE_INSTRUCTIONS = {
    1: "次の人の代わりに商品ページを見てください．この人が気にしていることが書いてあります．",
    2: "今度は，あなた自身がこの商品を買うかどうかを考えるつもりで見てください．",
}

UI_OPTIONS = {
    "topic_layout": ("accordion", "expanded"),
    "show_digest": (True, False),
    "show_existing": (False, True),
    "target_unit": ("sentence", "mention"),
    "detail_fields": ("lack_types", "cases_forms"),
    "confirm": (True, False),
    "inference": ("template", "model"),
    "design": ("between", "within"),
    "on_failure": ("fail", "template"),
    "frame_link": ("attribute", "score"),
    "agreement_display": (False, True),
}
"""画面の設定と，とりうる値（先頭が既定値）.

agreement_display は，研究1の回答（経験が一致するか）の集計を商品ページの記述箇所の近くに出すか
（修士論文5.4の機能A）．研究2の実験では，方式によらず同じ商品ページを示し（修士論文8.3.3），参加の間は
ほかの参加者の回答や集計結果を示さない（7.3.3，rebuild-plan の B1）ので，既定は出さない．デモでだけ出す．
"""

UI_NUMBERS = {
    "candidates": (3, 1, 3),
    "attempts": (1, 1, 3),
    "answer_max": (8, 1, 30),
}

LEGACY_UI = {"frame_link": "score"}

RETIRED_UI = ("frame_per_kind",)

UI_LABELS_JA = {
    "topic_layout": {
        "accordion": "見出しを押すと開く",
        "expanded": "はじめから全部開く",
    },
    "show_digest": {True: "出す", False: "出さない"},
    "show_existing": {True: "出す", False: "出さない"},
    "target_unit": {"sentence": "文", "mention": "言及"},
    "detail_fields": {
        "lack_types": "欠けている情報の種類",
        "cases_forms": "どのような場合について何を知りたいかの書き添え（任意の自由記述）",
    },
    "confirm": {True: "確かめてもらう", False: "確かめない"},
    "inference": {"template": "規則による", "model": "言語モデルによる"},
    "design": {
        "between": "参加者間（旧設計）",
        "within": "参加者内比較（提案の方式と自由記述）",
    },
    "on_failure": {"fail": "失敗として残す", "template": "規則による候補に切り替える"},
    "frame_link": {
        "attribute": "商品属性による対応づけ（筆者の2回の判定）",
        "score": "採点による結びつけ（以前の計画）",
    },
    "agreement_display": {
        False: "出さない（実験の既定）",
        True: "出す（デモ用．実験では使わない）",
    },
}

UI_EVENTS = (
    "topic_open",
    "topic_close",
    "existing_open",
    "sentence_open",
    "compose_start",
    "page_hidden",
    "page_visible",
    "mention_open",
    "scenario_open",
    "scenario_close",
)

OPERATION_EVENTS = ("sentence_open", "mention_open", "compose_start", "topic_open")

OPERATION_CAP_SEC = 300.0

REFLECTION_HINT = (
    "たとえば，どんな場面を思い浮かべたか，商品ページのどこで何が分からなかったか．"
)

REFLECTION_REASON = {
    "role": "この記録を付けた理由を教えてください．",
    "items": "この質問を選んだ理由を教えてください．",
    "free_text": "この質問を書いた理由を教えてください．",
    "comments": "この質問やコメントを書いた理由を教えてください．",
    "reactions": "この反応を付けた理由を教えてください．",
}

REFLECTION_USE = "答えが分かったら，どう役立ちますか．"

REFLECTION_USE_HINT = "たとえば，買うかどうか，ほかの商品とどう比べるか，どう使うか．"

REFLECTION_GENERAL = {
    "hard": "記録するときに，迷ったことややりにくかったことがあれば書いてください．",
    "missing": {
        "role": "反応の種類や質問の一覧では表せなかったことはありましたか．あれば書いてください．",
        "items": "選びたい質問が一覧になかったことはありましたか．あれば，どんなことだったかを書いてください．",
        "free_text": "書こうとしてやめたことや，うまく言葉にできなかったことはありましたか．あれば書いてください．",
        "comments": "書こうとしてやめたことや，うまく言葉にできなかったことはありましたか．あれば書いてください．",
        "reactions": "反応の種類では表せなかったことはありましたか．あれば書いてください．",
    },
    "digest": "「お客様のご意見」（要約とトピックのボタン）を使いましたか．役に立った点や気になった点があれば書いてください．",
}

REFLECTION_ORIGIN = "この点が気になったのは，いつですか．"

REFLECTION_ORIGIN_CHOICES = {
    "role": (
        "商品ページを見る前から",
        "商品の説明やレビューを読んで",
        "質問の一覧を見て",
        "覚えていない",
    ),
    "items": (
        "商品ページを見る前から",
        "商品の説明やレビューを読んで",
        "質問の一覧を見て",
        "覚えていない",
    ),
    "free_text": (
        "商品ページを見る前から",
        "商品の説明やレビューを読んで",
        "覚えていない",
    ),
    "comments": (
        "商品ページを見る前から",
        "商品の説明やレビューを読んで",
        "覚えていない",
    ),
    "reactions": (
        "商品ページを見る前から",
        "商品の説明やレビューを読んで",
        "覚えていない",
    ),
}

REFLECTION_IMPORTANCE = "買うかどうかを決めるうえで，この点はどのくらい大事ですか．"

REFLECTION_IMPORTANCE_CHOICES = ("大事", "少し大事", "大事ではない")

REFLECTION_MAX_CHARS = 400

GENERAL_MAX_CHARS = 600

PROFILE_QUESTIONS = {
    "gender": ("性別", ("女性", "男性", "その他", "答えない")),
    "age": ("年齢（数字で入力）", ()),
    "ec_freq": (
        "ECサイト（通販サイト）で買い物をする頻度",
        ("週に2回以上", "週に1回くらい", "月に1〜3回", "月に1回より少ない"),
    ),
    "review_freq": (
        "買う前にカスタマーレビューを読む頻度",
        ("ほぼ毎回読む", "ときどき読む", "ほとんど読まない"),
    ),
    "qa_post": (
        "ECサイトの商品のQ＆Aに，質問を書き込んだことがありますか",
        ("ある", "ない", "覚えていない"),
    ),
    "ai_assistant": (
        "ECサイトのAIアシスタント（例：AmazonのRufus）を使ったことがありますか",
        ("よく使う", "数回使った", "知っているが使ったことはない", "知らない"),
    ),
}

PRODUCT_EXPERIENCE = ("いま使っている", "以前使っていた", "使ったことはない")

AGE_RANGE = (18, 99)
"""年齢の範囲．選択肢が空の質問（age）は数字で受け取る（修士論文8.3.1・8.4.1の平均年齢）."""


def normalize_ui(ui: dict[str, Any] | None) -> dict[str, Any]:
    """画面の設定を既定値で埋め，値を確かめる．使わなくなった設定（RETIRED_UI）は捨てる."""
    out: dict[str, Any] = {key: options[0] for key, options in UI_OPTIONS.items()}
    out |= {key: spec[0] for key, spec in UI_NUMBERS.items()}
    for key, value in (ui or {}).items():
        if key in RETIRED_UI:
            continue
        if key in UI_NUMBERS:
            _, low, high = UI_NUMBERS[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not low <= value <= high
            ):
                raise TrialError(f"{key} は{low}〜{high}の整数にする")
            out[key] = value
            continue
        if key not in UI_OPTIONS:
            raise TrialError(f"画面の設定にない項目: {key}")
        if value not in UI_OPTIONS[key]:
            raise TrialError(f"{key} の値が不正: {value}")
        out[key] = value
    return out


INTRO_CHECKS = (
    {
        "key": "reader",
        "text": "記録したことは，誰が読む想定ですか．",
        "options": (
            "その商品を使ったことがある人",
            "その商品を販売している会社",
            "研究者だけ",
        ),
        "answer": "その商品を使ったことがある人",
        "where": "「読む人」の説明",
    },
    {
        "key": "first",
        "text": "1つめの商品ページでは，誰の立場で質問を作りますか．",
        "options": ("画面に示される人の立場で", "あなた自身として", "どちらでもよい"),
        "answer": "画面に示される人の立場で",
        "where": "実験の流れの1",
    },
    {
        "key": "answers",
        "text": "この商品を使った人からの回答は，この実験の画面に表示されますか．",
        "options": ("表示されない", "すぐに表示される", "最後にまとめて表示される"),
        "answer": "表示されない",
        "where": "「回答の表示」の説明",
    },
)

INTRO_CHECK_ANSWERS = {c["key"]: c["answer"] for c in INTRO_CHECKS}


def spec_rows(spec_text: str) -> list[tuple[str, str]]:
    """仕様の文を表の行にする．「項目：値」なら二つに分け，分けられなければ値だけにする."""
    rows = []
    for part in spec_text.split("／"):
        part = part.strip()
        if not part:
            continue
        for sep in ("：", ": "):
            if sep in part:
                key, value = part.split(sep, 1)
                rows.append((key.strip(), value.strip()))
                break
        else:
            rows.append(("", part))
    return rows
