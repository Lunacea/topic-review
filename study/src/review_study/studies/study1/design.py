"""研究1の設問，参加者の背景，記述箇所の採用の基準．"""

from __future__ import annotations

CONSISTENCY = {
    "consistent": "経験と一致する",
    "inconsistent": "経験と異なる",
    "not_experienced": "経験していない・覚えていない",
}

CHOICE_STEM = "あなたの経験に近いものを選んでください．"

CHOICES = {
    "content": "consistent",
    "opposite": "inconsistent",
    "not_experienced": "not_experienced",
}

NOT_EXPERIENCED_TEXT = CONSISTENCY["not_experienced"]

CRITERIA = {
    "1": "商品について何がどうであるかを具体的に述べている",
    "2": "扱う主張が一つである",
    "3": "条件のもとでの経験なら，その条件が記述に含まれる",
    "4": "記述の内容と反対の内容の二つの文で使用経験を分けられる",
}

DECISIONS = {"adopted": "採用", "excluded": "除外"}

DEPENDS = {
    "scene": "使用場面・環境",
    "period": "使用した期間",
    "usage": "使い方・設定",
    "person": "使用する人の特性",
}

CONDITION_FIELDS = {
    "period": "使用した期間",
    "scene": "主な使用場面と環境",
    "usage": "主な使い方と設定",
}

PROFILE_QUESTIONS = {
    "posted_review": (
        "この商品のレビューを，ネットショップなどに投稿したことがありますか．",
        {"yes": "ある", "no": "ない"},
    ),
    "usage_period": (
        "この商品をどのくらいの期間使っていますか．使うのをやめた場合は，使っていた期間を選んでください．",
        {
            "lt_1m": "1か月未満",
            "1m_6m": "1か月以上半年未満",
            "6m_1y": "半年以上1年未満",
            "1y_3y": "1年以上3年未満",
            "ge_3y": "3年以上",
        },
    ),
    "usage_frequency": (
        "この商品をどのくらいの頻度で使っていますか．使うのをやめた場合は，使っていたころの頻度を選んでください．",
        {
            "daily": "ほぼ毎日",
            "weekly_some": "週に数回",
            "weekly": "週に1回くらい",
            "monthly": "月に数回",
            "rarely": "月に1回より少ない",
        },
    ),
}

INVITE_RELATIONS = {"yes": "あり", "no": "なし"}

INVITE_ROUTE_MAX_CHARS = 100

PERSON_QUESTIONS = {
    "gender": (
        "性別を選んでください．",
        {"female": "女性", "male": "男性", "other": "その他", "no_answer": "答えない"},
    ),
    "age": ("年齢を数字で入力してください．", None),
}
"""参加者ごとに一度だけ尋ねる属性（修士論文7.3.1の人数と平均年齢）．保存は商品ごとの owner_answer（同じ値）."""

AGE_RANGE = (18, 99)

SURVEY_QUESTIONS = {
    "burden": "選択肢から自分の経験に近いものを選ぶのは負担だった",
    "expressible": "自分の経験を選択肢で表せた",
    "use": "実際のECサイトでも，この方法で自分の経験を伝えたい",
}
"""商品ごとの投稿の後に尋ねる5段階の質問（修士論文7.4．評価実験4の RATING_QUESTIONS と同じ尺度）."""

SURVEY_SCALE = {
    1: "まったくそう思わない",
    2: "あまりそう思わない",
    3: "どちらともいえない",
    4: "ややそう思う",
    5: "とてもそう思う",
}

SURVEY_COMMENT = (
    "選択肢では表せなかったことや，答えにくかったことがあれば書いてください．"
)

REFLECTION_QUESTIONS = {"comment": SURVEY_COMMENT}
"""任意の自由記述（以前の3問の振り返りは，5段階の質問と1つの自由記述に改めた）."""

HIGHLIGHT_ALL_TARGETS = True
"""対象のレビュー要素を，商品属性のボタンを押さなくてもすべて強調して示す（修士論文5.4，7.3.3）."""

SHOW_UNWRITTEN = False
"""レビューに書かれていない経験を書く欄．修士論文の手順にないため出さない（以前の計画の記録は読める）."""

REFLECTION_MAX_CHARS = 600

OWNER_METHODS = ("role", "reactions")

OWNER_METHOD_LABELS_JA = {
    "role": "立場別の反応（提案）",
    "reactions": "汎用の反応（先行研究の6種類）",
}

TARGET_UNITS = ("mention", "sentence")

OTHER_TOPIC = "ほかのトピック"

COMMENT_MAX_CHARS = 300

CONFIDENCE = {
    1: "まったく自信がない",
    2: "あまり自信がない",
    3: "どちらともいえない",
    4: "やや自信がある",
    5: "とても自信がある",
}

A1_MIN_POSTED = 1

A1_ANSWERABLE_MEDIAN_MIN: float | None = None
"""判断基準1：レビュー要素ごとの回答できた者の割合の中央値の下限（0〜1）．投稿を集める前に決める．未定は None."""

A1_TIME_MEDIAN_MAX_SECONDS: float | None = None
"""判断基準2：実験参加者の間でのレビュー要素1件あたりの投稿時間の中央値の上限（秒）．未定は None."""
