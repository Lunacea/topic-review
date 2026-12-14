"""Webの画面名，入力欄と静的ファイルの場所．"""

from pathlib import Path

from fastapi import Form

HERE = Path(__file__).parent

FORM_ITEM_IDS = Form(default=[])

FORM_LACK_TYPES = Form(default=[])

STEP_URLS = {
    "intro": "/p/intro",
    "task1": "/p/task/1",
    "rating": "/p/rating",
    "task2": "/p/task/2",
    "rating2": "/p/rating/2",
    "recall": "/p/recall",
    "reflection": "/p/reflection",
    "profile": "/p/profile",
    "done": "/p/done",
}

STEP_LABELS_JA = {
    "intro": "説明",
    "task1": "前半",
    "rating": "前半のアンケート",
    "task2": "後半",
    "rating2": "後半のアンケート",
    "recall": "書き出し",
    "reflection": "振り返り",
    "profile": "あなたについて",
    "done": "終了",
}

INTERVIEW_QUESTIONS = (
    "書き出したことのうち，記録しなかったものはありますか．それはなぜですか．",
    "質問項目（または書き込み欄，反応）で迷ったことはありますか．",
    "候補やレビューを見て，初めて気になったことはありますか．",
)
