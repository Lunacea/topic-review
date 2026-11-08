"""実験2：購入検討者の立場別の反応，汎用の反応，自由記述の比較.

一人の参加者は一つの方式だけを使い，2件の商品ページを見る．前半は，ある人の
状況と気にしていること（指定要求）を示し，その人の代わりに，商品ページを
読んでもまだ分からないことを，答える人に伝わるように記録してもらう．前半で
測るのは指定要求の伝達であり，参加者自身の関心の網羅ではない．後半は自分が
買うつもりで記録してもらい，自然な関心を探索的に調べる．後半のあとに，商品
ページと記録を伏せた画面で知りたかったことを書き出してもらう．

比べる方式は三つである．立場別の反応（`role`）は，レビューの文に「判断材料に
なった」と「もっと詳しく知りたい」（欠けている情報の種類を添える）を付け，書かれて
いない事柄は質問項目から選ぶ．汎用の反応（`reactions`）は先行研究の6種類を文に
付ける．自由記述（`free_text`）は，文へのコメントと商品への質問を書く．以前の提案で
あった質問項目だけの方式（`items`）も残してあり，計画に加えれば使える．

比べる方式は `arm` として実験ごとに登録し，使う・使わないを `enabled` の
1列で切り替える．先行研究の方式（文への反応）を主比較から外すときは，
その方式を使わない設定にするだけでよい．招待の割り付けも集計の既定も，
使う設定の方式だけを対象にする．すでに集めた記録は消えず，集計で
`methods` を指定すれば読める．

どの方式の商品ページにも，レビューの要約と特徴のボタン（ECサイトの
「お客様のご意見」にあたるもの）を同じように出す．実際のECサイトに
すでにある機能を共通の土台とし，その上で記録のしかただけを変えるためである．

画面の見せ方のうち，予備調査で決めるもの（トピックの開き方，既存の記述の
表示）は計画ごとの設定 `ui` に持つ．本調査では一つに固定する．

前半の記録は，まず課題も指定要求も見ていない受け手が読み，何を尋ねられて
いるかを書く（解釈）．採点者は，その解釈を指定要求と照らし合わせる．
正解を知った人が記録を対応付けられるかではなく，知らない人に伝わったかを
測るためである．

適合率は，解釈に含まれる要求のうち，商品ページで答えの出ない指定要求に当たる
ものの割合である．要求の単位で数えるので，一件にまとめても分けても変わらない．
再現率は，答えの出ない指定要求のうち，いずれかの解釈が当たったものの割合である．
どちらも「一致」だけを数え，「一部一致」は別に数える．商品ページで答えの出る
指定要求は対照とし，記録された割合を別に出す．記録0件で確定した参加者の
再現率は0である（欠測にしない）．

以上は参加者間の旧設計（design = between）である．現在の研究2（D76，D84）は design = within
とし，一人の購入検討者が提案の方式（`role`）と自由記述（`free_text`）を別々の商品で一つずつ使う
参加者内比較である．方式の順と商品の順を組み合わせた四通りを招待のまとまりで均衡化する．前半・
後半とも指定した課題を示し，後半の自由な関心・書き出し・振り返りは行わない．回答を求める枠
（answer_frame）は，招待を作る時点で各相の課題の知りたい情報をすべて登録し，抽出しない（D84(4)）．
採点と集計は scoring.py にある．

以前の第二の群（`g2`．指定情報を渡す条件と，原文を渡さずその記述のトピックだけを渡す条件
`role_blind` の比較，D57）は D76 でなくした．新しい招待では作らないが，作成済みの記録は読み込める．
"""

from __future__ import annotations

import random
import secrets
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from . import db
from . import digest as digest_mod
from .ids import checksum, content_id, random_id
from .schemas import SENTIMENT_LABELS_JA

METHODS = ("role", "free_text", "reactions", "items", "comments")
METHOD_LABELS_JA = {
    "role": "立場別の反応（提案）",
    "free_text": "自由記述（商品への質問）",
    "reactions": "汎用の反応（先行研究の6種類を依頼に使う）",
    "items": "質問項目の選択のみ（以前の提案）",
    "comments": "自由記述と文へのコメント（予備調査だけ）",
}
DEFAULT_METHODS = ("role", "free_text", "reactions")
"""計画を作るときの既定の方式（本実験の三つ）.

質問項目だけの方式と，文へのコメントを加えた自由記述は，指定したときだけ加える．
文へのコメントは，商品への質問だけでは引用先が伝わらない事例が出るか，コメントで
解消するかを予備調査で観察するための方式であり，本実験では比べない．
"""

PRIMARY_CONTRAST = ("role", "free_text")
"""仮説3（回答の充足の非劣性）と仮説4（課題時間）で比べる二つの方式．外せない."""

H1_CONTRAST = ("role", "reactions")
"""仮説2（回答の充足）で比べる二つの方式．汎用の反応を外した計画では求めない."""

DESIGNS = ("between", "within")
"""計画の設計．between は一人が一つの方式を使う旧設計，within は提案の方式と自由記述の参加者内比較（D76）."""

CONDITIONS = ("role", "free_text")
"""参加者内比較の条件（方式）．一人が二つを別々の商品で一つずつ使う."""
CONDITION_METHOD = {"role": "role", "role_blind": "role", "free_text": "free_text"}
"""条件と画面の方式．role_blind は以前の第二の群の対照（D57．D76でなくした）で，作成済みの記録を読むためだけに残す."""

CONDITION_LABELS_JA = {
    "role": "提案の方式",
    "free_text": "自由記述",
    "role_blind": "指定箇所を入力しない（以前の第二の群）",
}

WITHIN_GROUP = "g1"
"""参加者内比較の招待とセッションが持つ群の値．群は一つだけで，空なら参加者間の旧設計である.

以前の第二の群（g2）の記録は読み込めるが，新しく作らず，集計にも含めない（D76）.
"""
WITHIN_PAIR = ("role", "free_text")

FRAME_KINDS = ("insufficient", "unwritten")
"""回答を求める枠に入れる知りたい情報の種類．答えが書かれている対照（answered）は入れない."""

ITEM_METHODS = ("role", "items")
"""質問項目を選べる方式."""

SENTENCE_METHODS = ("role", "reactions", "comments")
"""レビューの文に記録を付けられる方式."""

QUESTION_METHODS = ("free_text", "comments")
"""レビューの上の欄で商品への質問を書く方式."""

BUYER_REACTIONS = {"used": "判断材料になった", "detail": "もっと詳しく知りたい"}
"""立場別の反応の文への反応．同じ文に両方を付けられる."""

LACK_TYPES = {
    "scene": "使用した場面・条件",
    "period": "使用した期間",
    "numbers": "数値や具体例",
    "reason": "理由や根拠",
}
"""「もっと詳しく知りたい」に添える，欠けている情報の種類．複数選べる.

予備調査で理解しやすさと「その他」の要否を確かめ，本実験の前に固定する．
"""

LACK_TYPE_HINTS = {
    "scene": "どこで，どんな環境や設定で使ったか",
    "period": "どれだけの期間使った後か",
    "numbers": "程度が分かる量や例",
    "reason": "そう判断した理由",
}

OTHER_TOPIC = "ほかのトピック"
"""どのトピックにも当てはまらない，書かれていない事柄への要求の入口."""
OTHER_TOPIC_LEGACY = "ほかの話題"
"""2026-10-25より前の記録に残る OTHER_TOPIC の値．集計で同じ扱いにする."""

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
"""対照（答えが書かれている要求）の記述への肯定の反応として数えるもの.

汎用の反応は，先行研究の集計でポジティブ群とした三つを数える．自由記述と
質問項目だけの方式には肯定の反応の操作がない．
"""

REACTIONS = {
    "clear": "わかりやすい",
    "empathy": "共感できる",
    "unclear": "難解／不自然",
    "want_detail": "詳細希望",
    "inappropriate": "不適切",
    "interesting": "興味深い",
}
"""先行研究［CN-02］の6種類．一つの文に複数付けられる."""

NEED_REACTIONS = ("want_detail", "unclear")
"""知りたいことを表しうる反応．採点と適合率の分母には，この二つだけを使う.

「わかりやすい」「共感できる」などは記述への評価であり，知りたいことを表す
ためのものではない．分母に入れると，文への反応だけが評価の多さで不利になる．
"""

RATING_QUESTIONS = {
    "expressive": "知りたいことを質問として表しやすかった",
    "burden": "質問を作るのは負担だった",
    "use": "実際のECサイトでも，この方法で質問を作りたい",
}
"""各課題（相）の直後に尋ねる5段階の質問（D85(3)）．先行研究［CN-02］と同じ観点（表現力，負荷，受容性）.

キーは以前の文言（「知りたいことを表しやすかった」「記録するのは負担だった」「実際のECサイトでも
この方法を使いたい」，両端「全くそう思わない」「強くそう思う」）と同じにしている．どちらの文言で
答えたかは，回答を保存したときの rating_saved の出来事の wording（RATING_WORDING）で分かる．
出来事のない回答は以前の文言である.
"""

RATING_WORDING = "d85"
"""いまの質問紙の文言の版．rating_saved の出来事に残す."""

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
"""課題（相）の終わり方．task_confirmed の出来事の payload の end に残す（D89(3)）.

time_limit は制限時間に達して打ち切った相（未完了）である．end のない以前の行は finished と読む.
"""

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


def method_steps(method: str, ui: dict[str, Any], has_digest: bool) -> list[dict[str, str]]:
    """方式ごとの操作の手順．文は短くし，画面の部品の見本（sample）と並べて示す.

    sample は画面で描く見本の種類である（topic：トピックのボタンと強調，pills：反応のボタン，
    unwritten：記述のないトピック，question：質問の欄，空：見本なし）．手順は実際に表示する
    画面の構成（反応の対象の単位，足せる情報，要約の有無）から組み立てる．
    """
    unwritten = {"text": "レビューに書かれていないことは，レビューの上の欄でトピックを選ぶ", "sample": "unwritten"}
    question = {"text": "確かめたいことは，レビューの上の質問の欄に1件ずつ書いて追加する", "sample": "question"}
    lack = {"text": f"「{BUYER_REACTIONS['detail']}」には，足りない情報の種類を選ぶ", "sample": ""}
    if method == "role":
        if ui.get("target_unit") == "mention":
            pick = "トピックのボタンを押して，そのトピックの記述を強調する"
            if has_digest:
                pick += "（「お客様のご意見」のトピックでも選べる）"
            steps = [{"text": pick, "sample": "topic"}, {"text": "強調された記述を押して，反応を付ける", "sample": "pills"}]
        else:
            steps = [{"text": "レビューの文を押して，反応を付ける", "sample": "pills"}]
        if ui.get("detail_fields") == "lack_types":
            steps.append(lack)
        return [*steps, unwritten]
    if method == "free_text":
        return [question]
    if method == "comments":
        return [{"text": "レビューの文を押して，その文にコメントを書く", "sample": ""}, question]
    if method == "reactions":
        return [{"text": "確かめたいことがある文を押して，当てはまる反応を選ぶ（複数可）", "sample": ""}]
    return [
        {"text": "レビューの下の質問項目から，確かめたいものを選ぶ", "sample": ""},
        {"text": "当てはまるものがなければ「当てはまるものがない」を選ぶ", "sample": ""},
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
}
"""計画ごとの画面の設定．各タプルの先頭が既定値である.

- `topic_layout`  質問項目のトピックを，見出しだけ並べて押すと開く形（accordion）にするか，
                  はじめから全部開いた形（expanded）にするか
- `show_digest`   レビューの要約と特徴のボタンを出すか．本調査ではどの方式にも出す
- `show_existing` 質問項目の下に，レビューや商品説明の関連する記述を出すか．
                  読み方を変える介入なので，本調査では出さず，予備調査で一度だけ効果を見る
- `target_unit`   立場別の反応の対象を，文（sentence）にするか，言及（mention）にするか．
                  言及にするときは，人が確かめた言及の範囲を取り込んでおく
- `detail_fields` 「もっと詳しく知りたい」に添えるものを，欠けている情報の種類（lack_types）に
                  するか，「どの場合について」と「どんな情報を」（cases_forms）にするか
- `confirm`       推定した依頼の候補を購入検討者に確かめてもらうか．新しい計画では常に確かめる（D65）．
                  確かめない値は，以前の試作で作った計画を読むためだけに残している
- `inference`     依頼の候補を作る方式（requests.py）．実験の環境として報告する
- `design`        参加者間の旧設計（between）か，提案の方式と自由記述の参加者内比較（within）か
- `on_failure`    モデルが候補を作れなかったときに，失敗として残す（fail．候補なし，本人は
                  「どれでもない」で書ける）か，規則による候補に切り替える（template）か．
                  切り替えると条件によって生成器が混ざるので，本実験の既定は fail（D49）
- `frame_link`    参加者内比較で，質問を回答枠（知りたい情報）に結びつける方法．attribute は，筆者が
                  質問の尋ねている商品属性で対応づけ，2回の判定と決め直しを終えてから，一つの知りたい
                  情報に最初に確定した質問を一つだけ回す（D84(4)，D90，D92．scoring.mapping_sheet）．
                  score は以前の計画の規則（2名の採点で一致とされた最初の最終質問）で，この設定を持たない
                  以前の計画を読むためだけに残す（LEGACY_UI）．新しい計画では受け付けない

整数の設定は UI_NUMBERS にある．値は予備調査後に固定する未確定値（Q07）である.
"""

UI_NUMBERS = {
    "candidates": (3, 1, 3),
    "attempts": (1, 1, 3),
    "answer_max": (8, 1, 30),
}
"""整数の設定（既定値，最小，最大）．

- `candidates`      生成する候補の数（Q07．未確定）
- `attempts`        失敗したときに同じ入力で呼び直す回数を含む，生成の試行回数（Q07．未確定）
- `answer_max`      一人の使用経験者に割り付ける質問の上限（両商品の合計）．一人あたり平均6問程度になるよう
                    設定する（D84(4)，表4のD3）．この設定がない以前の計画も既定値の8で読む
"""

LEGACY_UI = {"frame_link": "score"}
"""保存した計画に項目がないときに使う値（以前の計画の動作）．新しい計画は既定値（UI_OPTIONS の先頭）で作る."""

RETIRED_UI = ("frame_per_kind",)
"""使わなくなった画面の設定．以前の計画と固定したページに残る値は読むときに捨て，新しい計画では受け付けない.

- `frame_per_kind`  回答枠の抽出数．回答枠は全件とし，抽出しない（D84(4)）
"""

UI_LABELS_JA = {
    "topic_layout": {"accordion": "見出しを押すと開く", "expanded": "はじめから全部開く"},
    "show_digest": {True: "出す", False: "出さない"},
    "show_existing": {True: "出す", False: "出さない"},
    "target_unit": {"sentence": "文", "mention": "言及"},
    "detail_fields": {"lack_types": "欠けている情報の種類", "cases_forms": "どの場合について・どんな情報を"},
    "confirm": {True: "確かめてもらう", False: "確かめない"},
    "inference": {"template": "規則による", "model": "言語モデルによる"},
    "design": {"between": "参加者間（旧設計）", "within": "参加者内比較（提案の方式と自由記述）"},
    "on_failure": {"fail": "失敗として残す", "template": "規則による候補に切り替える"},
    "frame_link": {"attribute": "商品属性による対応づけ（筆者の2回の判定）", "score": "採点による結びつけ（以前の計画）"},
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
"""画面から送られる，記録ではない操作.

トピックと既存の記述の開閉は，予備調査で見方を調べるために残す．文のメニューを
開いたこと（sentence_open）と書き始めたこと（compose_start）は，記録の操作時間を
求めるために使う．画面を離れたこと（page_hidden）と戻ったこと（page_visible）は，
課題時間から画面を離れた時間を除いた感度分析に使う．課題文を画面の下から開いた・閉じた
（scenario_open，scenario_close）は，課題文にどれだけ頼ったかを方式ごとに比べるために残す．
"""

OPERATION_EVENTS = ("sentence_open", "mention_open", "compose_start", "topic_open")
OPERATION_CAP_SEC = 300.0
"""記録の操作時間で，1件の記録に数える時間の上限（秒）．離席などを除くため."""

REFLECTION_HINT = "たとえば，どんな場面を思い浮かべたか，商品ページのどこで何が分からなかったか．"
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
"""事後の振り返りの問い.

記録ごとに理由を尋ねる問いは Sense-Making の三つの観点（状況，分からなかったこと，
答えの使い道）に沿い，Dervin と Dewdney の中立的な質問のしかたにならって，
答えの方向を決めつけない形で尋ねる．理由を尋ねるのは後半の記録だけではなく
前半の記録も含める．使い道は後半（自分の関心）の記録だけで尋ねる．
"""

REFLECTION_ORIGIN = "この点が気になったのは，いつですか．"
REFLECTION_ORIGIN_CHOICES = {
    "role": ("商品ページを見る前から", "商品の説明やレビューを読んで", "質問の一覧を見て", "覚えていない"),
    "items": ("商品ページを見る前から", "商品の説明やレビューを読んで", "質問の一覧を見て", "覚えていない"),
    "free_text": ("商品ページを見る前から", "商品の説明やレビューを読んで", "覚えていない"),
    "comments": ("商品ページを見る前から", "商品の説明やレビューを読んで", "覚えていない"),
    "reactions": ("商品ページを見る前から", "商品の説明やレビューを読んで", "覚えていない"),
}
REFLECTION_IMPORTANCE = "買うかどうかを決めるうえで，この点はどのくらい大事ですか．"
REFLECTION_IMPORTANCE_CHOICES = ("大事", "少し大事", "大事ではない")
"""後半の記録ごとに尋ねる二つの選択式の問い.

候補は関心を表す道具であると同時に，考える内容を示す介入でもある．元からあった
関心を表したのか（表明の支援），候補を見て関心が具体的になったのか（関心の形成）を
分けるために，気になった時点を尋ねる．候補で生まれた関心が本人にとって意味の
あるものか，不要な不安かを見るために，大事さを尋ねる．どちらも後から思い出した
答えであり，発生した時点の正確な証拠としては扱わない．
"""

REFLECTION_MAX_CHARS = 400
GENERAL_MAX_CHARS = 600

PROFILE_QUESTIONS = {
    "age": ("年代", ("10代", "20代", "30代", "40代", "50代", "60代以上", "答えない")),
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
"""参加者の属性．最後に尋ねる.

属性の質問を最初に置くと，AIアシスタントや製品の種類を意識させてから商品ページを
見せることになる．属性の質問は最後に置く（Dillman らの推奨とも合う）．
"""


class TrialError(ValueError):
    pass


def normalize_ui(ui: dict[str, Any] | None) -> dict[str, Any]:
    """画面の設定を既定値で埋め，値を確かめる．使わなくなった設定（RETIRED_UI）は捨てる."""
    out: dict[str, Any] = {key: options[0] for key, options in UI_OPTIONS.items()}
    out |= {key: spec[0] for key, spec in UI_NUMBERS.items()}
    for key, value in (ui or {}).items():
        if key in RETIRED_UI:
            continue
        if key in UI_NUMBERS:
            _, low, high = UI_NUMBERS[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise TrialError(f"{key} は{low}〜{high}の整数にする")
            out[key] = value
            continue
        if key not in UI_OPTIONS:
            raise TrialError(f"画面の設定にない項目: {key}")
        if value not in UI_OPTIONS[key]:
            raise TrialError(f"{key} の値が不正: {value}")
        out[key] = value
    return out


# --- 模擬課題 ------------------------------------------------------------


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
    if not conn.execute("SELECT 1 FROM material WHERE id = ?", (material_id,)).fetchone():
        raise TrialError("模擬課題の商品が見つからない（material_id か productId を指定する）")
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
                raise TrialError(f"{need.get('key')}：1行目（どんな人か）に知りたいことを書かない")
        for line in concerns:
            inside = [str(n.get("key")) for n in needs if str(n["cue"]).strip() in line]
            if len(inside) > 1:
                raise TrialError(f"1行に知りたいことを二つ以上書かない（{'，'.join(inside)}）")
    kinds = [_need_kind(n) for n in needs]
    for need, kind in zip(needs, kinds, strict=True):
        if kind == "insufficient":
            if need.get("lack_type") not in LACK_TYPES:
                raise TrialError(
                    f"{need.get('key')}：書かれているが足りない要求には lack_type"
                    f"（{', '.join(LACK_TYPES)}）を指定する"
                )
            if not str(need.get("related_text", "")).strip():
                raise TrialError(f"{need.get('key')}：書かれているが足りない要求には related_text を指定する")
        elif need.get("condition_value"):
            raise TrialError(f"{need.get('key')}：condition_value は書かれているが足りない要求にだけ付ける")
    main = [n for n in needs if not n.get("answered")]
    if not main:
        raise TrialError("商品ページで答えの出ない指定要求（answered: false）が一つもない")
    unwritten = [n for n, k in zip(needs, kinds, strict=True) if k == "unwritten"]
    if unwritten and all(n.get("in_items") for n in unwritten):
        # 選択式の不利（候補にない要求は表せない）を測るため，候補にない事柄を少なくとも一つ含める．
        raise TrialError("書かれていない指定要求のうち，質問項目にないもの（in_items: false）を一つ以上含める")

    body = db.jdump({"material_id": material_id, "text": text, "needs": needs})
    scenario_id = content_id("scn", material_id, checksum(body))
    with db.transaction(conn):
        if conn.execute("SELECT 1 FROM scenario WHERE id = ?", (scenario_id,)).fetchone():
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
        raise TrialError(f"{need.get('key')}：kind は {', '.join(NEED_KINDS)} のいずれか")
    if (kind == "answered") != bool(need.get("answered")):
        raise TrialError(f"{need.get('key')}：kind と answered が食い違っている")
    return kind


def candidate_coverage(scenario: dict[str, Any]) -> float | None:
    """書かれていない指定要求のうち，質問項目の一覧で表せるものの割合（c）.

    質問項目の選択で記録する場合，書かれていない要求の再現率は原理的に c を超えない．
    仮説の非劣性がどの範囲で成り立ちうるかを見るため，課題を作った時点で報告する．
    """
    unwritten = [n for n in scenario["needs"] if n["kind"] == "unwritten"]
    return round(sum(1 for n in unwritten if n["in_items"]) / len(unwritten), 4) if unwritten else None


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
            "SELECT * FROM scenario_need WHERE scenario_id = ? ORDER BY ord", (scenario_id,)
        )
    ]
    persona, concerns = scenario_lines(row["text"])
    return {**dict(row), "needs": needs, "persona": persona, "concerns": concerns}


# --- 計画 ----------------------------------------------------------------


@dataclass
class SlotSpec:
    material_id: str
    item_set_id: str
    scenario_id: str
    digest_id: str | None = None
    """省略すると，その商品の最新の要約を使う（研究者が直したものを優先する）."""


def _existing_for_items(
    conn: sqlite3.Connection, material_id: str, item_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """質問項目ごとの自動判定と，その根拠の文．判定のない項目があれば止める.

    画面に出すのは自動判定そのものであり，研究者が直したものではない．実際の
    ECサイトで出すものと同じ条件にするためである．判定の精度は参照判定と
    比べて別に求める（`study analyze judge`）．
    """
    from .assess import latest_assessment
    from .ingest import base_corpus

    corpus = base_corpus(material_id)
    out: dict[str, dict[str, Any]] = {}
    missing = []
    for item_id in item_ids:
        a = latest_assessment(conn, item_id, corpus)
        if a is None:
            missing.append(item_id)
            continue
        quotes = []
        for ev in db.jload(a["evidence"], []):
            row = conn.execute(
                "SELECT s.start, s.\"end\" AS \"end\", d.kind, d.external_id, d.text FROM span s "
                "JOIN document d ON d.id = s.document_id WHERE s.id = ?",
                (ev["span_id"],),
            ).fetchone()
            if row is None or any(q["span_id"] == ev["span_id"] for q in quotes):
                continue
            quotes.append(
                {
                    "span_id": ev["span_id"],
                    "source": "review" if row["kind"] == "review" else "product_info",
                    "label": row["external_id"] or "",
                    "text": row["text"][row["start"] : row["end"]],
                }
            )
        out[item_id] = {"assessment_id": a["id"], "status": a["status"], "quotes": quotes}
    if missing:
        raise TrialError(
            f"既存の記述を出す設定だが，判定のない質問項目が{len(missing)}件ある（study assess で判定する）"
        )
    return out


def freeze_page(
    conn: sqlite3.Connection,
    *,
    experiment_id: str,
    material_id: str,
    item_set_id: str,
    label: str = "",
    digest_id: str | None = None,
    ui: dict[str, Any] | None = None,
) -> str:
    """商品ページの内容（商品説明，レビュー，要約，公開済みの質問項目）を固定する."""
    ui = normalize_ui(ui)
    material = conn.execute("SELECT * FROM material WHERE id = ?", (material_id,)).fetchone()
    if material is None:
        raise TrialError(f"商品がない: {material_id}")
    item_set = conn.execute("SELECT * FROM item_set WHERE id = ?", (item_set_id,)).fetchone()
    if item_set is None or item_set["material_id"] != material_id:
        raise TrialError("質問項目の集合が，その商品のものではない")
    documents = [
        dict(d)
        for d in conn.execute(
            "SELECT id, kind, external_id, rating, posted_at, text, ord FROM document "
            "WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
            (material_id,),
        )
    ]
    spans = [
        dict(s)
        for s in conn.execute(
            "SELECT s.id, s.document_id, s.ord, s.start, s.\"end\" AS \"end\" FROM span s "
            "JOIN document d ON d.id = s.document_id "
            "WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' "
            "ORDER BY d.ord, s.ord",
            (material_id,),
        )
    ]
    topics = [
        {"id": r["id"], "name": r["name"], "ord": r["ord"]}
        for r in conn.execute(
            "SELECT * FROM aspect WHERE item_set_id = ? ORDER BY ord", (item_set_id,)
        )
    ]
    items = [
        {"id": r["id"], "topic_id": r["aspect_id"], "ord": r["ord"], "text": r["text"]}
        for r in conn.execute(
            "SELECT * FROM item_current WHERE item_set_id = ? AND published = 1 ORDER BY ord",
            (item_set_id,),
        )
    ]
    if not items:
        raise TrialError("公開済みの質問項目がない")
    digest = None
    if ui["show_digest"] and digest_id:
        loaded = digest_mod.load(conn, digest_id)
        if loaded["material_id"] != material_id:
            raise TrialError("要約が，その商品のものではない")
        digest = {
            "id": loaded["id"],
            "origin": loaded["origin"],
            "summary": loaded["summary"],
            "features": loaded["features"],
        }
    existing = (
        _existing_for_items(conn, material_id, [i["id"] for i in items])
        if ui["show_existing"]
        else {}
    )
    from .targets import absent_topics_of, mentions_of, vocab_of

    mentions = mentions_of(conn, material_id) if ui["target_unit"] == "mention" else []
    if ui["target_unit"] == "mention" and not mentions:
        raise TrialError("言及を反応の対象にする設定だが，商品に言及がない（study mentions で取り込む）")
    if ui["target_unit"] == "mention":
        from .targets import require_full_coverage

        require_full_coverage(conn, material_id)
    if mentions and ui["show_digest"] and digest is not None:
        names = {f["name"] for f in digest["features"]}
        loose = sorted({m["topic"] for m in mentions} - names)
        if loose:
            raise TrialError(
                "言及のトピックは要約のトピックの名前にそろえる（同じボタンで言及を選ぶため）．"
                f"要約にないトピック: {'，'.join(loose)}"
            )
        empty = [f["name"] for f in digest["features"] if f["name"] not in {m["topic"] for m in mentions}]
        if ui["target_unit"] == "mention" and empty:
            raise TrialError(
                "言及を反応の対象にする計画では，要約のどのトピックにも言及が要る（押しても反応できる記述がないため）．"
                f"言及のない要約のトピック: {'，'.join(empty)}"
            )
    absent = absent_topics_of(conn, material_id)
    unknown = sorted(set(absent) - {t["name"] for t in topics})
    if unknown:
        raise TrialError(f"記述のないトピックが，質問項目のトピックにない: {'，'.join(unknown)}")
    vocab = vocab_of(conn, material_id)
    if ui["detail_fields"] == "cases_forms" and not vocab:
        raise TrialError("「どの場合について」を使う設定だが，商品に条件の語彙がない（study vocab で取り込む）")
    payload = {
        "kind": "trial_page",
        "experiment_id": experiment_id,
        "item_set_id": item_set_id,
        "material": {
            "id": material["id"],
            "name": material["name"],
            "category": material["category"],
            "spec_text": material["spec_text"],
            "description": material["description"],
            "source": material["source"],
            "edited": bool(material["edited"]),
        },
        "reviews": documents,
        "spans": spans,
        "topics": topics,
        "items": items,
        "digest": digest,
        "existing": existing,
        "mentions": mentions,
        "absent_topics": absent,
        "vocab": vocab,
        "ui": ui,
    }
    body = db.jdump(payload)
    snapshot_id = content_id("snp", experiment_id, material_id, checksum(body))
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM snapshot WHERE id = ?", (snapshot_id,)).fetchone():
            db.insert(
                conn,
                "snapshot",
                {
                    "id": snapshot_id,
                    "experiment_id": experiment_id,
                    "material_id": material_id,
                    "label": label,
                    "payload": body,
                    "checksum": checksum(body),
                    "created_at": db.now(),
                },
            )
    return snapshot_id


def create_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    slots: list[SlotSpec],
    methods: tuple[str, ...] | list[str] = DEFAULT_METHODS,
    disabled: tuple[str, ...] | list[str] = (),
    time_limit_minutes: int = 8,
    recall_max: int = 20,
    note: str = "",
    ui: dict[str, Any] | None = None,
) -> str:
    """実験を作る．商品は2件，方式は主比較の二つを必ず含める."""
    retired = [key for key in (ui or {}) if key in RETIRED_UI]
    if retired:
        raise TrialError(f"使わなくなった設定は指定しない: {', '.join(retired)}（回答枠は全件とし，抽出しない．D84）")
    ui = normalize_ui(ui)
    if not ui["confirm"]:
        raise TrialError("候補の確認は省けない．送る質問は本人が確認して決める（D65）")
    if len(slots) != 2:
        raise TrialError("商品は2件を指定する（前半と後半で入れ替えるため）")
    if slots[0].material_id == slots[1].material_id:
        raise TrialError("前半と後半で同じ商品を使わない")
    methods = list(dict.fromkeys(methods))
    unknown = [m for m in methods if m not in METHODS]
    if unknown:
        raise TrialError(f"方式が不正: {unknown}")
    if not all(m in methods for m in PRIMARY_CONTRAST):
        raise TrialError("立場別の反応と自由記述は必ず含める（主比較）")
    if ui["design"] == "within":
        if set(methods) != set(PRIMARY_CONTRAST) or disabled:
            raise TrialError("参加者内比較（within）では，方式は立場別の反応と自由記述だけにする")
        if ui["target_unit"] != "mention":
            raise TrialError("参加者内比較では，言及を反応の対象にする（指定情報は言及IDと原文の範囲）")
        if ui["frame_link"] != "attribute":
            raise TrialError("新しい計画では，質問を商品属性で知りたい情報に対応づける（frame_link = score は以前の計画を読むためだけに残す）")
    for ord_, slot in enumerate(slots):
        scenario = load_scenario(conn, slot.scenario_id)
        if scenario["material_id"] != slot.material_id:
            raise TrialError("模擬課題が，その商品のものではない")
        if ui["design"] == "within":
            _check_frame_topics(scenario, ord_)
    if not 1 <= time_limit_minutes <= 60:
        raise TrialError("時間の目安は1〜60分にする")

    experiment_id = content_id("exp", name)
    if conn.execute("SELECT 1 FROM trial_plan WHERE experiment_id = ?", (experiment_id,)).fetchone():
        raise TrialError(f"同じ名前の実験がすでにある: {name}")
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone():
            db.insert(
                conn,
                "experiment",
                {"id": experiment_id, "name": name, "note": note, "created_at": db.now()},
            )
        db.insert(
            conn,
            "trial_plan",
            {
                "experiment_id": experiment_id,
                "time_limit_minutes": int(time_limit_minutes),
                "recall_max": int(recall_max),
                "ui": db.jdump(ui),
                "created_at": db.now(),
            },
        )
        for method in methods:
            db.insert(
                conn,
                "arm",
                {
                    "id": content_id("arm", experiment_id, method),
                    "experiment_id": experiment_id,
                    "method": method,
                    "enabled": 0 if method in disabled else 1,
                    "created_at": db.now(),
                },
            )
    for ord_, slot in enumerate(slots):
        digest_id = slot.digest_id or digest_mod.latest(conn, slot.material_id)
        if ui["show_digest"] and digest_id is None:
            raise TrialError(
                "要約を出す設定だが，商品に要約がない（study digest generate で作るか，"
                "計画の設定で show_digest を外す）"
            )
        snapshot_id = freeze_page(
            conn,
            experiment_id=experiment_id,
            material_id=slot.material_id,
            item_set_id=slot.item_set_id,
            label=f"{name}：商品{ord_ + 1}",
            digest_id=digest_id,
            ui=ui,
        )
        with db.transaction(conn):
            db.insert(
                conn,
                "product_slot",
                {
                    "id": content_id("slt", experiment_id, ord_),
                    "experiment_id": experiment_id,
                    "ord": ord_,
                    "material_id": slot.material_id,
                    "item_set_id": slot.item_set_id,
                    "scenario_id": slot.scenario_id,
                    "snapshot_id": snapshot_id,
                    "digest_id": digest_id if ui["show_digest"] else None,
                    "created_at": db.now(),
                },
            )
    return experiment_id


def _check_frame_topics(scenario: dict[str, Any], ord_: int) -> None:
    """回答枠にする知りたい情報が商品属性を持ち，一つの商品の中で商品属性が重ならないことを確かめる（D92(1)）.

    質問は尋ねている商品属性で知りたい情報に対応づけるので，同じ商品属性の知りたい情報が二つあると，
    どちらに対応するかを決められない．
    """
    frames = [n for n in scenario["needs"] if n["kind"] in FRAME_KINDS]
    missing = [n["key"] for n in frames if not str(n.get("topic") or "").strip()]
    if missing:
        raise TrialError(
            f"商品{ord_ + 1}の知りたい情報（{'，'.join(missing)}）に商品属性（topic）がない．"
            "質問は商品属性で知りたい情報に対応づけるので，課題の取り込みで topic を指定する"
        )
    seen: dict[str, str] = {}
    for n in frames:
        topic = str(n["topic"]).strip()
        if topic in seen:
            raise TrialError(
                f"商品{ord_ + 1}の知りたい情報 {seen[topic]} と {n['key']} が同じ商品属性（{topic}）である．"
                "一つの商品の知りたい情報は異なる商品属性にする（D92(1)）"
            )
        seen[topic] = n["key"]


def arms(conn: sqlite3.Connection, experiment_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM arm WHERE experiment_id = ? ORDER BY "
            "CASE method WHEN 'role' THEN 0 WHEN 'free_text' THEN 1 WHEN 'reactions' THEN 2 ELSE 3 END",
            (experiment_id,),
        )
    )


def enabled_methods(conn: sqlite3.Connection, experiment_id: str) -> list[str]:
    return [a["method"] for a in arms(conn, experiment_id) if a["enabled"]]


def set_arm_enabled(
    conn: sqlite3.Connection, experiment_id: str, method: str, enabled: bool
) -> None:
    """方式を使う・使わないを切り替える．主比較の二つは外せない.

    すでに発行した招待と，始まったセッションには影響しない．切り替えの
    記録は event に残す．
    """
    if method in PRIMARY_CONTRAST and not enabled:
        raise TrialError("主比較の方式（立場別の反応，自由記述）は外せない")
    arm = conn.execute(
        "SELECT * FROM arm WHERE experiment_id = ? AND method = ?", (experiment_id, method)
    ).fetchone()
    if arm is None:
        raise TrialError(f"この実験に方式がない: {method}")
    with db.transaction(conn):
        conn.execute("UPDATE arm SET enabled = ? WHERE id = ?", (int(enabled), arm["id"]))
        db.insert(
            conn,
            "event",
            {
                "id": random_id("evt"),
                "session_id": None,
                "name": "arm_enabled" if enabled else "arm_disabled",
                "target": arm["id"],
                "payload": db.jdump({"experiment_id": experiment_id, "method": method}),
                "client_ms": None,
                "created_at": db.now(),
            },
        )


def plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    experiment = conn.execute(
        "SELECT * FROM experiment WHERE id = ?", (experiment_id,)
    ).fetchone()
    settings = conn.execute(
        "SELECT * FROM trial_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()
    if experiment is None or settings is None:
        raise TrialError(f"実験2の計画がない: {experiment_id}")
    slots = []
    for s in conn.execute(
        "SELECT ps.*, m.name AS material_name, i.label AS item_set_label FROM product_slot ps "
        "JOIN material m ON m.id = ps.material_id JOIN item_set i ON i.id = ps.item_set_id "
        "WHERE ps.experiment_id = ? ORDER BY ps.ord",
        (experiment_id,),
    ):
        slots.append({**dict(s), "scenario": load_scenario(conn, s["scenario_id"])})
    return {
        "experiment": dict(experiment),
        "settings": dict(settings),
        "ui": normalize_ui({**LEGACY_UI, **db.jload(settings["ui"], {})}),
        "slots": slots,
        "arms": [dict(a) for a in arms(conn, experiment_id)],
    }


def trial_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.time_limit_minutes, "
            "(SELECT COUNT(*) FROM trial_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN trial_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


# --- 招待とセッション --------------------------------------------------------


def _code_hash(code: str) -> str:
    return checksum(f"trial-invite:{code}")


def session_conditions(session: sqlite3.Row | dict[str, Any]) -> list[str]:
    """前半・後半の条件．参加者間の旧設計では，両方とも割り付けた方式である."""
    raw = session["conditions"] if "conditions" in session.keys() else ""
    if raw:
        return list(db.jload(raw, []))
    return [session["method"], session["method"]]


def condition_of(session: sqlite3.Row | dict[str, Any], phase: int) -> str:
    return session_conditions(session)[phase - 1]


def method_of(session: sqlite3.Row | dict[str, Any], phase: int) -> str:
    """その相の画面の方式．以前の第二の群の role_blind は role と同じ画面を使う."""
    condition = condition_of(session, phase)
    return CONDITION_METHOD.get(condition, condition)


def is_within(session: sqlite3.Row | dict[str, Any]) -> bool:
    return bool(session["grp"]) if "grp" in session.keys() else False


def _check_order(conditions: list[str] | tuple[str, ...]) -> list[str]:
    pair = list(conditions)
    if sorted(pair) != sorted(WITHIN_PAIR) or len(pair) != 2:
        raise TrialError(f"条件は {'と'.join(WITHIN_PAIR)} を一つずつ前半・後半に割り付ける")
    return pair


def _add_frames(conn: sqlite3.Connection, experiment_id: str, invite_id: str, first_slot: int) -> None:
    """招待に，回答を求める知りたい情報の枠を登録する．生成の前に決めるので，作られた質問から選ばない.

    前半・後半のそれぞれで，課題の知りたい情報（FRAME_KINDS の種類）をすべて枠にする．抽出はしない（D84(4)）．
    """
    rows = []
    for phase in (1, 2):
        ord_ = first_slot if phase == 1 else 1 - first_slot
        slot = conn.execute(
            "SELECT scenario_id FROM product_slot WHERE experiment_id = ? AND ord = ?", (experiment_id, ord_)
        ).fetchone()
        needs = load_scenario(conn, slot["scenario_id"])["needs"]
        rows += [
            {
                "id": random_id("afr"),
                "experiment_id": experiment_id,
                "invite_id": invite_id,
                "phase": phase,
                "need_id": n["id"],
                "created_at": db.now(),
            }
            for kind in FRAME_KINDS
            for n in sorted((n for n in needs if n["kind"] == kind), key=lambda n: n["ord"])
        ]
    with db.transaction(conn):
        db.insert_many(conn, "answer_frame", rows)


def create_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    method: str,
    first_slot: int,
    stratum: str = "",
    seq: int = 0,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
    conditions: list[str] | tuple[str, ...] = (),
) -> str:
    """招待を1件作る．戻り値は招待コード．コードそのものは保存しない.

    `code` と `reusable` はデモ用の決まった入口を作るときだけ使う．
    参加者内比較の計画では前半・後半の `conditions` を指定する．`method` は前半の画面の方式に
    置き換える．回答を求める枠もここで登録する．
    """
    within = plan(conn, experiment_id)["ui"]["design"] == "within"
    require_open(conn, experiment_id, "buyer")
    if within != bool(conditions):
        raise TrialError("参加者内比較の計画では条件の順を指定し，ほかの計画では指定しない")
    pair = _check_order(conditions) if within else []
    if within:
        method = CONDITION_METHOD[pair[0]]
    arm = conn.execute(
        "SELECT * FROM arm WHERE experiment_id = ? AND method = ?", (experiment_id, method)
    ).fetchone()
    if arm is None:
        raise TrialError(f"この実験に方式がない: {method}")
    if not arm["enabled"]:
        raise TrialError(f"使わない設定の方式には招待を出さない: {method}")
    if first_slot not in (0, 1):
        raise TrialError("first_slot は 0 か 1")
    code = code or secrets.token_urlsafe(6)
    invite_id = random_id("tiv")
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_invite",
            {
                "id": invite_id,
                "code_hash": _code_hash(code),
                "experiment_id": experiment_id,
                "arm_id": arm["id"],
                "first_slot": first_slot,
                "stratum": stratum,
                "seq": seq,
                "label": label,
                "reusable": int(reusable),
                "created_at": db.now(),
                "grp": WITHIN_GROUP if within else "",
                "conditions": db.jdump(pair) if pair else "",
            },
        )
    if within:
        _add_frames(conn, experiment_id, invite_id, first_slot)
    return code


def create_invites(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    stratum: str = "",
    blocks: int = 1,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """層ごとに，方式と商品の順をそろえた招待のまとまりを作る.

    1まとまりは「使う設定の方式の数 × 商品の順2通り」件であり，まとまりの
    なかの順番は無作為に入れ替える．同じ層の参加者には上から順に渡せば，
    どの時点で打ち切っても，方式と商品の順の偏りが1まとまり分を超えない．

    参加者内比較の計画では，1まとまりを「方式の順2通り × 商品の順2通り」の4件にする．
    """
    methods = enabled_methods(conn, experiment_id)
    require_open(conn, experiment_id, "buyer")
    if blocks < 1:
        raise TrialError("まとまりの数は1以上")
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    within = plan(conn, experiment_id)["ui"]["design"] == "within"
    start = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS n FROM trial_invite WHERE experiment_id = ? AND stratum = ?",
        (experiment_id, stratum),
    ).fetchone()["n"]
    out: list[dict[str, Any]] = []
    for _ in range(blocks):
        if within:
            block = [(order, f) for order in (list(WITHIN_PAIR), list(reversed(WITHIN_PAIR))) for f in (0, 1)]
        else:
            block = [([m], f) for m in methods for f in (0, 1)]
        rng.shuffle(block)
        for order, first_slot in block:
            start += 1
            code = create_invite(
                conn,
                experiment_id,
                method=CONDITION_METHOD.get(order[0], order[0]),
                first_slot=first_slot,
                stratum=stratum,
                seq=start,
                label=f"{stratum or '層なし'}-{start:03d}",
                conditions=order if within else (),
            )
            row = {"seq": start, "stratum": stratum, "code": code, "method": order[0], "first_slot": first_slot}
            if within:
                row["conditions"] = "→".join(order)
            out.append(row)
    return out


# --- 受付の締め切り ----------------------------------------------------------

CLOSE_ROLES = {
    "buyer": "購入検討者",
    "answer": "使用経験者（回答）",
    "owner": "使用経験者",
    "judge": "購入検討者（判断）",
}
"""締め切る参加者の種類．研究2は buyer と answer，研究1は owner と judge を使う."""

CLOSED_MESSAGE = "この実験の受付は締め切りました"


def closed_at(conn: sqlite3.Connection, experiment_id: str, role: str) -> str | None:
    row = conn.execute(
        "SELECT closed_at FROM recruitment_close WHERE experiment_id = ? AND role = ?", (experiment_id, role)
    ).fetchone()
    return row["closed_at"] if row else None


def close_recruitment(conn: sqlite3.Connection, experiment_id: str, role: str, note: str = "") -> str:
    """受付を締め切る．取り消さない（途中の結果を見て人数を足すことを防ぐ．D54）."""
    if role not in CLOSE_ROLES:
        raise TrialError(f"締め切る対象は {', '.join(CLOSE_ROLES)} のいずれか")
    if conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone() is None:
        raise TrialError("実験が見つからない")
    if closed_at(conn, experiment_id, role):
        raise TrialError("すでに締め切っている")
    at = db.now()
    with db.transaction(conn):
        db.insert(
            conn,
            "recruitment_close",
            {"experiment_id": experiment_id, "role": role, "closed_at": at, "note": note.strip()},
        )
    return at


def require_open(conn: sqlite3.Connection, experiment_id: str, role: str) -> None:
    if closed_at(conn, experiment_id, role):
        raise TrialError(CLOSED_MESSAGE)


def start_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """招待コードからセッションを始める．同じコードなら同じセッションに戻る."""
    invite = conn.execute(
        "SELECT i.*, a.method AS method FROM trial_invite i JOIN arm a ON a.id = i.arm_id "
        "WHERE i.code_hash = ?",
        (_code_hash(code.strip()),),
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM trial_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "buyer")
    session_id = random_id("tss")
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "arm_id": invite["arm_id"],
                "method": invite["method"],
                "first_slot": invite["first_slot"],
                "started_at": db.now(),
                "ended_at": None,
                "grp": invite["grp"],
                "conditions": invite["conditions"],
            },
        )
    return conn.execute("SELECT * FROM trial_session WHERE id = ?", (session_id,)).fetchone()


def get_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM trial_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def log(
    conn: sqlite3.Connection,
    session_id: str,
    name: str,
    *,
    phase: int = 0,
    payload: dict[str, Any] | None = None,
    at: str | None = None,
) -> None:
    """出来事を残す．`at` を渡すとその時刻で残す（制限時間で打ち切った相の終わりの時刻）."""
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_event",
            {
                "id": random_id("tev"),
                "session_id": session_id,
                "phase": phase,
                "name": name,
                "payload": db.jdump(payload or {}),
                "created_at": at or db.now(),
            },
        )


def _event_time(conn: sqlite3.Connection, session_id: str, name: str, phase: int = 0) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM trial_event WHERE session_id = ? AND name = ? AND phase = ? "
        "ORDER BY rowid LIMIT 1",
        (session_id, name, phase),
    ).fetchone()
    return row["created_at"] if row else None


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def task_deadline(conn: sqlite3.Connection, session_id: str, phase: int) -> str | None:
    """その相の制限時間の終わりの時刻．商品ページを表示した時刻（task_shown）から数える.

    商品ページをまだ表示していなければ None（指示を読む時間は制限時間に含めない）.
    """
    shown = _event_time(conn, session_id, "task_shown", phase)
    if not shown:
        return None
    row = conn.execute(
        "SELECT p.time_limit_minutes FROM trial_plan p JOIN trial_session s ON s.experiment_id = p.experiment_id "
        "WHERE s.id = ?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return _iso(datetime.fromisoformat(shown) + timedelta(minutes=int(row["time_limit_minutes"])))


def remaining_seconds(conn: sqlite3.Connection, session_id: str, phase: int) -> int | None:
    """制限時間までの残りの秒数（0以上）．画面で数えるために渡す."""
    deadline = task_deadline(conn, session_id, phase)
    if deadline is None:
        return None
    left = (datetime.fromisoformat(deadline) - datetime.fromisoformat(db.now())).total_seconds()
    return max(0, int(left))


def _expire_task(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """制限時間を過ぎた相を，その時点の記録で終える（未完了，end = time_limit）.

    画面の数え方（JavaScript）に頼らず，次の要求のときにサーバで終える．終わりの時刻は
    気づいた時刻ではなく制限時間の終わりの時刻で残し，作成時間を制限時間で打ち切った値にする．
    制限時間までに確定した質問はそのまま残し，確認していない候補は質問なしのまま残す（D65）.
    """
    deadline = task_deadline(conn, session_id, phase)
    if deadline is None:
        return False
    noticed = db.now()
    if datetime.fromisoformat(noticed) < datetime.fromisoformat(deadline):
        return False
    if _event_time(conn, session_id, "task_confirmed", phase):
        return False
    records = current_records(conn, session_id, phase)
    log(
        conn,
        session_id,
        "task_confirmed",
        phase=phase,
        payload={"records": [r["id"] for r in records], "end": "time_limit", "noticed_at": noticed},
        at=deadline,
    )
    return True


def task_end(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """相の終わり方（TASK_ENDS のキー）．まだ終えていなければ空文字."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'task_confirmed' AND phase = ? "
        "ORDER BY rowid LIMIT 1",
        (session_id, phase),
    ).fetchone()
    if row is None:
        return ""
    return str(db.jload(row["payload"], {}).get("end") or "finished")


def deadline_passed(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """商品ページを表示した相で，制限時間の終わりの時刻を過ぎたか（記録は書かない）."""
    deadline = task_deadline(conn, session_id, phase)
    return bool(deadline) and datetime.fromisoformat(db.now()) >= datetime.fromisoformat(deadline)


def effective_end(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """分析で使う相の終わり方（TASK_ENDS のキーか空）.

    終わり方を記録した相はその値．記録がなくても，商品ページを表示した後に制限時間を過ぎた相は，参加者が
    画面を閉じるなどしてサーバで打ち切る機会がなかった相であり，制限時間で終えた相（time_limit，未完了）と読む．
    制限時間までに確定した質問を使う（制限時間を過ぎた後の要求はまず相を終えるので，それより後の記録はない）．
    どちらでもなければ空（未開始か実施中）．記録は書かない.
    """
    end = task_end(conn, session_id, phase)
    if end:
        return end
    return "time_limit" if deadline_passed(conn, session_id, phase) else ""


def effective_end_time(conn: sqlite3.Connection, session_id: str, phase: int) -> str | None:
    """分析で使う相の終わりの時刻．記録した終わりの時刻か，記録のない time_limit の相では制限時間の終わり."""
    at = _event_time(conn, session_id, "task_confirmed", phase)
    if at:
        return at
    return task_deadline(conn, session_id, phase) if deadline_passed(conn, session_id, phase) else None


def current_step(conn: sqlite3.Connection, session_id: str) -> str:
    """いまどの画面にいるべきか．記録から導く．制限時間を過ぎた相は，ここで終える."""
    step = _derive_step(conn, session_id)
    if step in ("task1", "task2") and _expire_task(conn, session_id, int(step[-1])):
        step = _derive_step(conn, session_id)
    return step


def _derive_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _event_time(conn, session_id, "intro_done"):
        return "intro"
    if not _event_time(conn, session_id, "task_confirmed", 1):
        return "task1"
    if not _rated(conn, session_id, 1):
        return "rating"
    if not _event_time(conn, session_id, "task_confirmed", 2):
        return "task2"
    if is_within(session):
        # 参加者内比較：後半も指定した課題であり，同じ負担の評価を尋ねて属性へ進む．
        return "rating2" if not _rated(conn, session_id, 2) else "profile"
    if not _event_time(conn, session_id, "recall_done"):
        return "recall"
    if not _event_time(conn, session_id, "reflection_done"):
        return "reflection"
    return "profile"


def _rated(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """負担の評価を答えたか．後半の評価は質問のキーに「@2」を付けて保存する."""
    rows = [r["question"] for r in conn.execute("SELECT question FROM trial_rating WHERE session_id = ?", (session_id,))]
    return any(q.endswith("@2") for q in rows) if phase == 2 else any(not q.endswith("@2") for q in rows)


def rating_values(conn: sqlite3.Connection, session_id: str, phase: int) -> dict[str, int]:
    """相ごとの負担の評価（質問のキーから「@2」を除く）."""
    out = {}
    for r in conn.execute("SELECT question, value FROM trial_rating WHERE session_id = ?", (session_id,)):
        if r["question"].endswith("@2") == (phase == 2):
            out[r["question"].removesuffix("@2")] = r["value"]
    return out


def rating_wording(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """その相の質問紙をどの文言で尋ねたか．rating_saved のない以前の回答は legacy."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'rating_saved' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("wording") or "legacy") if row else "legacy"


def require_step(conn: sqlite3.Connection, session_id: str, *expected: str) -> None:
    step = current_step(conn, session_id)
    if step not in expected:
        raise TrialError(f"いまはこの操作はできない（現在：{step}）")


INTRO_CHECKS = (
    {
        "key": "reader",
        "text": "記録したことは，誰が読む想定ですか．",
        "options": ("その商品を使ったことがある人", "その商品を販売している会社", "研究者だけ"),
        "answer": "その商品を使ったことがある人",
        "where": "「読む人」の説明",
    },
    {
        "key": "first",
        "text": "1つめの商品ページでは，誰の立場で記録しますか．",
        "options": ("画面に示される人の代わりに", "あなた自身として", "どちらでもよい"),
        "answer": "画面に示される人の代わりに",
        "where": "実験の流れの1",
    },
    {
        "key": "answers",
        "text": "使用経験者からの回答は，この実験の画面に表示されますか．",
        "options": ("表示されない", "すぐに表示される", "最後にまとめて表示される"),
        "answer": "表示されない",
        "where": "「回答の表示」の説明",
    },
)
"""説明を読み飛ばさずに課題に入ってもらうための確認の設問.

すべての方式に同じ設問を出し，正しく答えるまで課題に進めない．誤答の回数は
trial_event（intro_check）に残し，説明の理解の指標として報告できるようにする．
"""

INTRO_CHECK_ANSWERS = {c["key"]: c["answer"] for c in INTRO_CHECKS}


def check_intro(conn: sqlite3.Connection, session_id: str, answers: dict[str, str]) -> list[dict[str, Any]]:
    """確認の設問の回答を記録し，誤っている設問を返す（空なら全問正解）."""
    require_step(conn, session_id, "intro")
    wrong = [c for c in INTRO_CHECKS if answers.get(c["key"], "") != c["answer"]]
    log(
        conn,
        session_id,
        "intro_check",
        payload={"answers": {c["key"]: answers.get(c["key"], "") for c in INTRO_CHECKS}, "wrong": [c["key"] for c in wrong]},
    )
    return wrong


def complete_intro(conn: sqlite3.Connection, session_id: str) -> None:
    require_step(conn, session_id, "intro")
    log(conn, session_id, "intro_done")


def slot_for_phase(conn: sqlite3.Connection, session: sqlite3.Row, phase: int) -> sqlite3.Row:
    if phase not in (1, 2):
        raise TrialError("phase は 1 か 2")
    ord_ = session["first_slot"] if phase == 1 else 1 - session["first_slot"]
    row = conn.execute(
        "SELECT * FROM product_slot WHERE experiment_id = ? AND ord = ?",
        (session["experiment_id"], ord_),
    ).fetchone()
    if row is None:
        raise TrialError("商品の割り付けがない")
    return row


def page(conn: sqlite3.Connection, session: sqlite3.Row, phase: int) -> dict[str, Any]:
    """参加者に見せる商品ページ．固定した内容から組み立てる."""
    slot = slot_for_phase(conn, session, phase)
    snap = conn.execute("SELECT * FROM snapshot WHERE id = ?", (slot["snapshot_id"],)).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定した商品ページが見つからないか，内容が保存時と一致しない")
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
    topics = []
    for topic in payload["topics"]:
        items = [i for i in payload["items"] if i["topic_id"] == topic["id"]]
        if items:
            topics.append({**topic, "items": items})
    scenario = load_scenario(conn, slot["scenario_id"]) if phase == 1 or is_within(session) else None
    ratings = [r["rating"] for r in reviews if r.get("rating")]
    mention_topics_of: dict[str, list[str]] = {}
    for m in payload.get("mentions") or []:
        mention_topics_of.setdefault(m["topic"], []).append(m["id"])
    digest = payload.get("digest")
    if digest:
        digest = {
            **digest,
            "features": [
                {
                    **f,
                    "sentiment_label": SENTIMENT_LABELS_JA.get(f["sentiment"], ""),
                    "mention_ids": mention_topics_of.get(f["name"], []),
                }
                for f in digest["features"]
            ],
        }
    mentions = {}
    for m in payload.get("mentions") or []:
        mentions[m["id"]] = {
            **m,
            "target_text": "…".join(r["text"] for r in m["targets"]),
            "context_text": "…".join(r["text"] for r in m["contexts"]),
        }
    return {
        "phase": phase,
        "method": method_of(session, phase),
        "condition": condition_of(session, phase),
        "slot": dict(slot),
        "material": payload["material"],
        "mentions": mentions,
        "mention_topics": list(dict.fromkeys(m["topic"] for m in mentions.values())),
        "sentence_offsets": {
            sp["id"]: (sp["document_id"], sp["start"], sp["end"]) for sp in payload["spans"]
        },
        "vocab": payload.get("vocab") or {},
        "spec_rows": spec_rows(payload["material"]["spec_text"]),
        "description_paragraphs": [
            p.strip() for p in payload["material"]["description"].split("\n") if p.strip()
        ],
        "rating_average": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "rating_count": len(ratings),
        "reviews": reviews,
        "topics": topics,
        "item_text": {i["id"]: i["text"] for i in payload["items"]},
        "topic_items": {t["name"]: t["items"] for t in topics},
        "unwritten_topics": [t["name"] for t in topics if t["name"] in set(payload.get("absent_topics") or [])],
        "sentence_text": {
            s["id"]: s["text"] for r in reviews for s in r["sentences"]
        },
        "scenario": scenario,
        "digest": digest,
        "existing": payload.get("existing") or {},
        "ui": normalize_ui({**LEGACY_UI, **(payload.get("ui") or {})}),
    }


def active_feature(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """いま押されている特徴のボタン．最後の操作から導く．空なら絞り込まない."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'feature_filter' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("feature", "")) if row else ""


def apply_feature(view: dict[str, Any], feature_key: str) -> dict[str, Any]:
    """特徴のボタンで絞り込んだレビューと，強調する文の印を返す.

    計画に言及があれば，特徴を言及のトピックとして扱う．絞り込むのはそのトピックの言及を含む
    レビューであり，強調するのは言及の対象の範囲に重なる文である（立場別の反応で言及を
    単位にする計画では，画面で言及の範囲そのものを強調する）．言及がなければ，要約の根拠の
    文で絞り込む．絞り込んでも記録の対象は変わらない．見えるレビューが変わるだけである．
    """
    feature = None
    if view["digest"] and feature_key:
        feature = next((f for f in view["digest"]["features"] if f["key"] == feature_key), None)
    if feature is None:
        return {"feature": None, "reviews": view["reviews"], "highlight": set(), "topic": ""}
    if feature.get("mention_ids"):
        ranges = [
            (view["mentions"][mid]["document_id"], r["start"], r["end"])
            for mid in feature["mention_ids"]
            for r in view["mentions"][mid]["targets"]
        ]
        marked = {
            sid
            for sid, (doc, start, end) in view["sentence_offsets"].items()
            if any(doc == d and start < e and s < end for d, s, e in ranges)
        }
        docs = {view["mentions"][mid]["document_id"] for mid in feature["mention_ids"]}
        shown = [r for r in view["reviews"] if r["id"] in docs]
    else:
        marked = set(feature["span_ids"])
        shown = [r for r in view["reviews"] if any(s["id"] in marked for s in r["sentences"])]
    return {"feature": feature, "reviews": shown, "highlight": marked, "topic": feature["name"]}


def set_feature(conn: sqlite3.Connection, session_id: str, phase: int, feature_key: str) -> None:
    """特徴のボタンを押した（空文字なら絞り込みを解いた）ことを残す."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    keys = {f["key"] for f in (view["digest"] or {}).get("features", [])}
    if feature_key and feature_key not in keys:
        raise TrialError("この商品ページにないトピックである")
    if feature_key and active_unwritten_topic(conn, session_id, phase):
        log(conn, session_id, "unwritten_topic", phase=phase, payload={"topic": ""})
    log(conn, session_id, "feature_filter", phase=phase, payload={"feature": feature_key})


def active_unwritten_topic(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """立場別の反応で選んだ，レビューに記述のないトピック（または「ほかのトピック」）."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'unwritten_topic' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_unwritten_topic(conn: sqlite3.Connection, session_id: str, phase: int, topic: str) -> None:
    """レビューに記述のないトピックを選ぶ（空文字なら閉じる）．特徴の絞り込みは解く."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if topic and topic not in (*view["unwritten_topics"], OTHER_TOPIC):
        raise TrialError("この商品ページにないトピックである")
    if topic and active_feature(conn, session_id, phase):
        log(conn, session_id, "feature_filter", phase=phase, payload={"feature": ""})
    log(conn, session_id, "unwritten_topic", phase=phase, payload={"topic": topic})


def topic_names(view: dict[str, Any]) -> list[str]:
    """立場別の反応で「レビューにないことを知りたい」を付けられるトピック."""
    names = [f["name"] for f in (view["digest"] or {}).get("features", [])] or list(view["mention_topics"])
    return list(dict.fromkeys([*names, *view["unwritten_topics"]]))


def set_topic_want(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    topic: str,
    on: bool,
    *,
    cases: dict[str, str] | None = None,
    forms: list[str] | None = None,
    caller: Any = None,
) -> str | None:
    """立場別の反応：トピック（商品属性）について「レビューにないことを知りたい」を付ける（on が偽なら外す）.

    知りたい情報に対応する記述がないときの起点（修士論文5.5）．付けると，選んだトピックを起点として
    記述を起点にした場合と同じ生成の道具で依頼の候補を作る（起点 attribute．指定した記述は空）．
    「どの場合について」と「どんな情報を」は任意で添えられ（cases_forms の計画だけ），内容を変えると
    新しい記録として付け直し，候補を作り直す．候補は本人が確認して決める（D65）.
    """
    session = _writable(conn, session_id, phase, "role")
    view = page(conn, session, phase)
    if topic not in topic_names(view):
        raise TrialError("この商品ページにないトピックである")
    detail: dict[str, Any] = {"topic": topic}
    if on and (cases or forms):
        if view["ui"]["detail_fields"] != "cases_forms":
            raise TrialError("この計画では，どの場合についてとどんな情報をを使わない")
        case_values, form_values = _check_cases(view, cases, forms)
        if case_values or form_values:
            detail |= {"cases": case_values, "forms": form_values}
    current = next(
        (r for r in current_records(conn, session_id, phase) if r["kind"] == "topic" and r["detail"].get("topic") == topic),
        None,
    )
    if not on and current is None:
        return None
    if on and current is not None and current["detail"] == detail:
        return None
    if on and current is None and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "topic",
            "action": "add" if on else "remove",
            "detail": db.jdump(detail),
            "target": current["id"] if current is not None and not on else "",
        },
    )
    if not on:
        return None
    spec = {
        "kind": "detail",
        "start": "attribute",
        "product": view["material"]["name"],
        "target_id": "",
        "target_text": "",
        "context_text": "",
        "topic": topic,
        "cases": detail.get("cases", {}),
        "forms": detail.get("forms", []),
        "lack_types": [],
    }
    _make_request(conn, session, view, phase, record_id, spec, caller=caller, confirm=view["ui"]["confirm"])
    return record_id


def active_mention_topic(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """反応する言及を探すために選んだトピック．最後の操作から導く."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'mention_topic' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_mention_topic(conn: sqlite3.Connection, session_id: str, phase: int, topic: str) -> None:
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if topic and topic not in view["mention_topics"]:
        raise TrialError("この商品ページにないトピックである")
    log(conn, session_id, "mention_topic", phase=phase, payload={"topic": topic})


def review_topics(view: dict[str, Any]) -> dict[str, list[str]]:
    """レビューごとに，言及のあるトピック（本文での出現順）."""
    out: dict[str, list[tuple[int, str]]] = {}
    for m in view["mentions"].values():
        first = min(r["start"] for r in m["targets"])
        out.setdefault(m["document_id"], []).append((first, m["topic"]))
    return {rid: list(dict.fromkeys(t for _, t in sorted(pairs))) for rid, pairs in out.items()}


def active_review_topics(conn: sqlite3.Connection, session_id: str, phase: int) -> dict[str, str]:
    """レビューごとに選んだトピック．空文字は，そのレビューで強調を外したことを表す.

    特徴のボタン（またはトピックのボタン）を押すと，レビューごとの選択はすべて解除し，
    選んだ特徴のトピックをどのレビューにも強調する．
    """
    reset = conn.execute(
        "SELECT MAX(rowid) FROM trial_event WHERE session_id = ? AND phase = ? "
        "AND name IN ('feature_filter', 'mention_topic')",
        (session_id, phase),
    ).fetchone()[0] or 0
    out: dict[str, str] = {}
    for row in conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'review_topic' "
        "AND rowid > ? ORDER BY rowid",
        (session_id, phase, reset),
    ):
        payload = db.jload(row["payload"], {})
        out[str(payload.get("review", ""))] = str(payload.get("topic", ""))
    return out


def set_review_topic(conn: sqlite3.Connection, session_id: str, phase: int, review_id: str, topic: str) -> None:
    """一つのレビューで，強調するトピックを選ぶ（空文字なら，そのレビューの強調を外す）."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if review_id not in {r["id"] for r in view["reviews"]}:
        raise TrialError("この商品ページのレビューではない")
    if topic and topic not in review_topics(view).get(review_id, []):
        raise TrialError("このレビューに言及のないトピックである")
    log(conn, session_id, "review_topic", phase=phase, payload={"review": review_id, "topic": topic})


def effective_review_topics(view: dict[str, Any], global_topic: str, chosen: dict[str, str]) -> dict[str, str]:
    """レビューごとに強調するトピック．レビューで選んだトピックを優先し，なければ特徴のトピックを使う."""
    topics = review_topics(view)
    out = {}
    for review in view["reviews"]:
        rid = review["id"]
        if rid in chosen:
            out[rid] = chosen[rid]
        elif global_topic in topics.get(rid, []):
            out[rid] = global_topic
        else:
            out[rid] = ""
    return out


def mention_pieces(view: dict[str, Any], topic: str | dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """選んだトピックの言及を強調するための，レビューごとの本文の区切り.

    topic は，すべてのレビューに共通のトピックか，レビューごとのトピック（review_id → トピック）である．
    対象の範囲は反応できる部分，文脈の範囲は弱く強調する部分になる．連続しない範囲を
    持つ言及では，最初の範囲にだけ反応のメニューを付け，ほかの範囲はそこへの案内にする．
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for review in view["reviews"]:
        text = review["text"]
        labels: list[tuple[str, str]] = [("plain", "")] * len(text)
        this = topic.get(review["id"], "") if isinstance(topic, dict) else topic
        chosen = [m for m in view["mentions"].values() if this and m["topic"] == this and m["document_id"] == review["id"]]
        for m in chosen:
            for r in m["contexts"]:
                for i in range(r["start"], r["end"]):
                    if labels[i][0] == "plain":
                        labels[i] = ("context", m["id"])
        for m in chosen:
            for r in m["targets"]:
                for i in range(r["start"], r["end"]):
                    labels[i] = ("target", m["id"])
        pieces: list[dict[str, Any]] = []
        seen: set[str] = set()
        start = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or labels[i] != labels[start]:
                kind, mention_id = labels[start]
                first = kind == "target" and mention_id not in seen
                if kind == "target":
                    seen.add(mention_id)
                pieces.append({"text": text[start:i], "kind": kind, "mention_id": mention_id, "first": first})
                start = i
        out[review["id"]] = pieces
    return out


def log_ui_event(
    conn: sqlite3.Connection, session_id: str, phase: int, name: str, target: str
) -> None:
    """トピックを開いた・閉じた，既存の記述を開いた，を残す．記録には数えない."""
    if name not in UI_EVENTS:
        raise TrialError(f"残せない操作: {name}")
    require_step(conn, session_id, f"task{phase}")
    log(conn, session_id, name, phase=phase, payload={"target": target[:80]})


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


def mark_shown(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """課題の画面を最初に出した時刻を残す．読み込み直しでは上書きしない."""
    if not _event_time(conn, session_id, "task_shown", phase):
        log(conn, session_id, "task_shown", phase=phase)


def mark_brief_shown(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """課題の指示（この画面ですること）を最初に出した時刻を残す."""
    if not _event_time(conn, session_id, "brief_shown", phase):
        log(conn, session_id, "brief_shown", phase=phase)


def brief_done(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """指示を読んだ操作をしたか．するまで商品ページを表示しない."""
    return _event_time(conn, session_id, "brief_done", phase) is not None


def complete_brief(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """指示を読んだ操作．この時点で商品ページを表示するので，課題の開始時刻（task_shown）もここで残す.

    課題時間は「商品ページを表示した時刻から確定した時刻まで」なので，指示を読む時間は
    含めない．指示を読む時間は brief_shown から brief_done までで別に求められる．
    """
    require_step(conn, session_id, f"task{phase}")
    if not brief_done(conn, session_id, phase):
        log(conn, session_id, "brief_done", phase=phase)
    mark_shown(conn, session_id, phase)


# --- 記録 ----------------------------------------------------------------


def _insert_record(conn: sqlite3.Connection, row: dict[str, Any]) -> str:
    record_id = random_id("trc")
    with db.transaction(conn):
        db.insert(conn, "trial_record", {"id": record_id, "created_at": db.now(), **row})
    return record_id


def _writable(
    conn: sqlite3.Connection, session_id: str, phase: int, methods: str | tuple[str, ...]
) -> sqlite3.Row:
    require_step(conn, session_id, f"task{phase}")
    session = get_session(conn, session_id)
    allowed = (methods,) if isinstance(methods, str) else methods
    if method_of(session, phase) not in allowed:
        raise TrialError("この方式では使えない操作である")
    return session


def _count(conn: sqlite3.Connection, session_id: str, phase: int) -> int:
    return len(current_records(conn, session_id, phase))


def set_item(
    conn: sqlite3.Connection, session_id: str, phase: int, item_id: str, selected: bool
) -> None:
    session = _writable(conn, session_id, phase, ITEM_METHODS)
    view = page(conn, session, phase)
    if item_id not in view["item_text"]:
        raise TrialError("この商品ページに出していない質問項目である")
    now_selected = any(
        r["kind"] == "item" and r["item_id"] == item_id
        for r in current_records(conn, session_id, phase)
    )
    if now_selected == selected:
        return
    if selected and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "item",
            "action": "add" if selected else "remove",
            "item_id": item_id,
        },
    )
    if selected:
        _fixed_request(conn, session_id, phase, record_id, view["item_text"][item_id], "confirmed")


def set_no_match(conn: sqlite3.Connection, session_id: str, phase: int, on: bool) -> None:
    _writable(conn, session_id, phase, ITEM_METHODS)
    now_on = any(r["kind"] == "no_match" for r in current_records(conn, session_id, phase))
    if now_on == on:
        return
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "no_match",
            "action": "add" if on else "remove",
        },
    )


def add_free_text(
    conn: sqlite3.Connection, session_id: str, phase: int, text: str, *, topic: str = ""
) -> str:
    """書かれていない事柄を文で書く．自由記述の方式では質問，立場別の反応では属性を添えた短い記述."""
    session = _writable(conn, session_id, phase, ("role", *QUESTION_METHODS))
    body = text.strip()
    if not body:
        raise TrialError("書き込みが空である")
    if len(body) > FREE_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{FREE_TEXT_MAX_CHARS}文字までにする")
    if _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    topic = topic.strip()
    method = method_of(session, phase)
    if topic and method != "role":
        raise TrialError("属性を添えるのは立場別の反応だけである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "free_text",
            "action": "add",
            "text": body,
            "detail": db.jdump({"topic": topic}) if topic else "",
        },
    )
    if method == "role":
        from .requests import unwritten_candidates

        _fixed_request(conn, session_id, phase, record_id, unwritten_candidates(body, topic)[0]["text"], "confirmed")
    else:
        _fixed_request(conn, session_id, phase, record_id, body, "written")
    return record_id


def remove_free_text(conn: sqlite3.Connection, session_id: str, phase: int, record_id: str) -> None:
    _writable(conn, session_id, phase, ("role", *QUESTION_METHODS))
    current = {r["id"] for r in current_records(conn, session_id, phase)}
    if record_id not in current:
        raise TrialError("取り消す書き込みが見つからない")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "free_text",
            "action": "remove",
            "target": record_id,
        },
    )


def set_reaction(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    span_id: str,
    reaction: str,
    *,
    on: bool = True,
    caller: Any = None,
) -> None:
    """文に反応を付ける（on が偽なら外す）．一つの文に複数の反応を付けられる.

    reaction を空文字にすると，その文の反応をすべて外す．要求を表しうる反応
    （詳細希望，難解／不自然）を付けたときは，立場別の反応と同じ推定で依頼を一つ作る．
    汎用の反応には確認の操作がないので，先頭の候補を使う．
    """
    session = _writable(conn, session_id, phase, "reactions")
    view = page(conn, session, phase)
    if span_id not in view["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")
    if reaction and reaction not in REACTIONS:
        raise TrialError(f"反応の種類が不正: {reaction}")
    current = {
        r["reaction"]
        for r in current_records(conn, session_id, phase)
        if r["kind"] == "reaction" and r["span_id"] == span_id
    }
    targets = sorted(current) if not reaction else [reaction]
    for key in targets:
        add = bool(reaction) and on
        if (key in current) == add:
            continue
        if add and _count(conn, session_id, phase) >= RECORDS_MAX:
            raise TrialError(f"記録は{RECORDS_MAX}件までである")
        record_id = _insert_record(
            conn,
            {
                "session_id": session_id,
                "phase": phase,
                "kind": "reaction",
                "action": "add" if add else "remove",
                "span_id": span_id,
                "reaction": key,
            },
        )
        if add and key in NEED_REACTIONS:
            topic, context = _sentence_context(view, span_id)
            spec = {
                "kind": key,
                "product": view["material"]["name"],
                "target_text": view["sentence_text"][span_id],
                "context_text": context,
                "topic": topic,
            }
            _make_request(conn, session, view, phase, record_id, spec, caller=caller, confirm=False)


def _sentence_context(view: dict[str, Any], span_id: str) -> tuple[str, str]:
    """文と重なる言及のトピック（一つに決まるときだけ）と文脈.

    推定に渡す商品とレビューの情報は方式によらず共通にし，方式の差を購入検討者から
    得られる情報に限るため，文への反応にも，言及への反応と同じ注釈の情報を渡す．
    """
    if span_id not in view["sentence_offsets"]:
        return "", ""
    doc, start, end = view["sentence_offsets"][span_id]
    hits = [
        m
        for m in view["mentions"].values()
        if m["document_id"] == doc and any(r["start"] < end and start < r["end"] for r in m["targets"])
    ]
    topics = {m["topic"] for m in hits}
    context = "…".join(m["context_text"] for m in hits if m["context_text"])
    return (next(iter(topics)) if len(topics) == 1 else ""), context


def _sentence(conn: sqlite3.Connection, session: sqlite3.Row, phase: int, span_id: str) -> None:
    if span_id not in page(conn, session, phase)["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")


def _target_column(view: dict[str, Any], target: str) -> str:
    """立場別の反応の対象が，文（span_id）か言及（mention_id）か．計画の設定で決まる."""
    if view["ui"]["target_unit"] == "mention":
        if target not in view["mentions"]:
            raise TrialError("この商品ページの言及ではない")
        return "mention_id"
    if target not in view["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")
    return "span_id"


def _buyer_state(conn: sqlite3.Connection, session_id: str, phase: int, target: str) -> dict[str, dict[str, Any]]:
    return {
        r["reaction"]: r
        for r in current_records(conn, session_id, phase)
        if r["kind"] == "buyer" and target in (r["span_id"], r["mention_id"])
    }


def set_buyer_used(
    conn: sqlite3.Connection, session_id: str, phase: int, target: str, on: bool
) -> None:
    """立場別の反応：文か言及に「判断材料になった」を付ける（on が偽なら外す）."""
    session = _writable(conn, session_id, phase, "role")
    column = _target_column(page(conn, session, phase), target)
    state = _buyer_state(conn, session_id, phase, target)
    if ("used" in state) == on:
        return
    if on and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "buyer",
            "action": "add" if on else "remove",
            column: target,
            "reaction": "used",
        },
    )


def _check_cases(view: dict[str, Any], cases: dict[str, str] | None, forms: list[str] | None) -> tuple[dict[str, str], list[str]]:
    from .requests import FORMS
    from .targets import CASE_FIELDS

    vocab = view["vocab"]
    out = {}
    for field, value in (cases or {}).items():
        value = str(value).strip()
        if not value:
            continue
        if field not in CASE_FIELDS or value not in vocab.get(field, []):
            raise TrialError("「どの場合について」は選択肢から選んでください")
        out[field] = value
    chosen = [f for f in FORMS if f in set(forms or [])]
    if len(chosen) != len(set(forms or [])):
        raise TrialError("「どんな情報を」の選択肢が不正である")
    return out, chosen


def set_buyer_detail(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    target: str,
    types: list[str],
    *,
    cases: dict[str, str] | None = None,
    forms: list[str] | None = None,
    remove: bool = False,
    caller: Any = None,
) -> str | None:
    """立場別の反応：文か言及に「もっと詳しく知りたい」を付ける.

    計画の設定が lack_types なら欠けている情報の種類を一つ以上選ぶ．cases_forms なら，
    「どの場合について」と「どんな情報を」をどちらも任意で添える（何も添えなくてよい）．
    `remove` を真にすると外す．内容を変えると，新しい記録として付け直す．付けたときは
    依頼の候補を作り，記録の識別子を返す．
    """
    session = _writable(conn, session_id, phase, "role")
    view = page(conn, session, phase)
    column = _target_column(view, target)
    mode = view["ui"]["detail_fields"]
    chosen: list[str] = []
    detail: dict[str, Any] = {}
    if not remove:
        if mode == "lack_types":
            chosen = [t for t in LACK_TYPES if t in set(types)]
            if len(chosen) != len(set(types)):
                raise TrialError("欠けている情報の種類が不正である")
            if not chosen:
                raise TrialError("足りない情報の種類を1つ以上選んでください")
        else:
            if types:
                raise TrialError("この計画では欠けている情報の種類を使わない")
            case_values, form_values = _check_cases(view, cases, forms)
            detail = {"cases": case_values, "forms": form_values}
    state = _buyer_state(conn, session_id, phase, target)
    current = state.get("detail")
    text = ",".join(chosen)
    body = db.jdump(detail) if detail else ""
    if remove:
        if current is None:
            return None
    elif current is not None and current["text"] == text and current["detail_raw"] == body:
        return None
    if not remove and current is None and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "buyer",
            "action": "remove" if remove else "add",
            column: target,
            "reaction": "detail",
            "text": text,
            "detail": body,
        },
    )
    if remove:
        return None
    spec = passage_spec(view, column, target, chosen, detail)
    _make_request(conn, session, view, phase, record_id, spec, caller=caller, confirm=view["ui"]["confirm"])
    return record_id


def passage_spec(
    view: dict[str, Any], column: str, target: str, lack_types: list[str], detail: dict[str, Any]
) -> dict[str, Any]:
    """記述箇所を起点にした生成の入力（共通入力を除く）．column は mention_id か span_id.

    本人の入力（cases，forms，lack_types）と，指定した記述のトピックを渡す．指定した記述の原文
    （target_*，context_text）は，以前の第二の群の role_blind の相と，指定情報を加えない入力で生成し直す
    補助分析（regeneration）でだけ空にする（D57，D76）．「判断材料になった」は生成の起点にも入力にもしない．
    """
    mention = view["mentions"][target] if column == "mention_id" else None
    return {
        "kind": "detail",
        "start": "passage",
        "product": view["material"]["name"],
        "target_id": mention["key"] if mention else target,
        "target_text": mention["target_text"] if mention else view["sentence_text"][target],
        "context_text": mention["context_text"] if mention else "",
        "topic": mention["topic"] if mention else "",
        "cases": detail.get("cases", {}),
        "forms": detail.get("forms", []),
        "lack_types": lack_types,
    }


def record_passage_spec(view: dict[str, Any], record: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """記述箇所への「もっと詳しく知りたい」の記録（trial_record の行）から，そのときの生成の入力を組み立て直す."""
    column = "mention_id" if record["mention_id"] else "span_id"
    lack = [t for t in (record["text"] or "").split(",") if t]
    detail = db.jload(record["detail"], {}) if isinstance(record["detail"], str) else (record["detail"] or {})
    return passage_spec(view, column, record[column], lack, detail)


SPEC_FIELDS = ("target_id", "target_text", "context_text")
"""指定した記述の原文の情報．指定情報を加えない入力（role_blind）では渡さず，トピックは渡す（D57）.

以前の第二の群の記録を読むためと，指定情報を加えない入力で生成し直す補助分析（D76）のために残す.
"""


def generation_context(view: dict[str, Any]) -> dict[str, Any]:
    """生成の共通入力．商品情報，全レビューの本文，言及IDと原文の対応，トピック一覧を同じ順で渡す.

    条件によらず同じ内容になる．採点用の課題・質問内容，報告の状態，使用経験者の回答は含めない．
    """
    material = view["material"]
    return {
        "product": material["name"],
        "spec_text": material.get("spec_text", ""),
        "description": material.get("description", ""),
        "reviews": [{"id": r.get("external_id") or r["id"], "text": r["text"]} for r in view["reviews"]],
        "mentions": [
            {
                "id": m["key"],
                "topic": m["topic"],
                "review": next(
                    (r.get("external_id") or r["id"] for r in view["reviews"] if r["id"] == m["document_id"]), ""
                ),
                "target_text": m["target_text"],
                "context_text": m["context_text"],
            }
            for m in view["mentions"].values()
        ],
        "topics": list(dict.fromkeys([*view["mention_topics"], *(t["name"] for t in view["topics"])])),
    }


def generation_input(view: dict[str, Any], spec: dict[str, Any], condition: str) -> dict[str, Any]:
    """条件に応じた生成の入力．role_blind では指定した記述の原文だけを空にし，トピックは残す."""
    out = {**spec, "context": generation_context(view)}
    if condition == "role_blind":
        out |= {field: "" for field in SPEC_FIELDS}
    return out


# --- 依頼 ----------------------------------------------------------------


REQUEST_OWN_TEXT_MAX = 200


def _insert_request(conn: sqlite3.Connection, row: dict[str, Any]) -> str:
    request_id = random_id("req")
    with db.transaction(conn):
        db.insert(conn, "request", {"id": request_id, "created_at": db.now(), "run_id": None, **row})
    return request_id


def _make_request(
    conn: sqlite3.Connection,
    session: sqlite3.Row,
    view: dict[str, Any],
    phase: int,
    record_id: str,
    spec: dict[str, Any],
    *,
    caller: Any = None,
    confirm: bool,
) -> str:
    """反応から依頼の候補を作る．確認する設定なら確認待ち，しなければ先頭の候補を使う.

    生成できなかった場合（on_failure = fail）は候補なしの依頼として残す．本人は「どれでもない」で
    書ける．生成にかかった時間と起点（passage＝記述，attribute＝トピック）は generation の出来事に残し，
    課題時間の内訳と起点ごとの件数に使う．
    """
    import time

    from .requests import candidates_for

    ui = view["ui"]
    condition = condition_of(session, phase)
    started = time.monotonic()
    candidates, method, run_id = candidates_for(
        generation_input(view, spec, condition),
        ui["inference"],
        caller=caller,
        vocab=view["vocab"],
        n=ui["candidates"],
        attempts=ui["attempts"],
        on_failure=ui["on_failure"],
    )
    wait_ms = int((time.monotonic() - started) * 1000)
    top = candidates[0] if candidates else {"text": "", "options": []}
    if not candidates:
        confirm = True  # 候補がないので確認待ちにし，確定時に質問なしとして残す
    request_id = _insert_request(
        conn,
        {
            "session_id": session["id"],
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump(candidates),
            "chosen": None if confirm else 0,
            "text": "" if confirm else top["text"],
            "options": db.jdump([] if confirm else top["options"]),
            "origin": "pending" if confirm else "inferred",
            "inference": method,
            "run_id": run_id,
        },
    )
    log(
        conn,
        session["id"],
        "generation",
        phase=phase,
        payload={"record_id": record_id, "condition": condition, "inference": method, "wait_ms": wait_ms,
                 "candidates": len(candidates), "start": spec.get("start", "passage")},
    )
    return request_id


def _fixed_request(
    conn: sqlite3.Connection, session_id: str, phase: int, record_id: str, text: str, origin: str
) -> str:
    """購入検討者が選んだ質問項目や，書いた文をそのまま使う依頼."""
    return _insert_request(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump([{"text": text, "options": []}]),
            "chosen": 0,
            "text": text,
            "options": "[]",
            "origin": origin,
            "inference": "",
        },
    )


def requests_of(
    conn: sqlite3.Connection, session_id: str, phase: int, *, as_of: str | None = None
) -> dict[str, dict[str, Any]]:
    """いま有効な記録ごとの，最後の依頼．as_of を渡すと，その時刻までの記録と依頼の行だけを使う."""
    current = {r["id"] for r in current_records(conn, session_id, phase, as_of=as_of)}
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT * FROM request WHERE session_id = ? AND phase = ? ORDER BY rowid", (session_id, phase)
    ):
        if r["record_id"] in current and at_or_before(r["created_at"], as_of):
            out[r["record_id"]] = {
                **dict(r),
                "candidates": db.jload(r["candidates"], []),
                "options": db.jload(r["options"], []),
            }
    return out


def confirm_request(
    conn: sqlite3.Connection, session_id: str, phase: int, record_id: str, choice: int, text: str = ""
) -> None:
    """購入検討者が依頼の候補を選ぶ．choice が -1 なら「どれでもない」として自分で書く."""
    require_step(conn, session_id, f"task{phase}")
    request = requests_of(conn, session_id, phase).get(record_id)
    if request is None:
        raise TrialError("確かめる依頼が見つからない")
    if choice == -1:
        body = text.strip()
        if not body:
            raise TrialError("「どれでもない」ときは，知りたいことを短く書いてください")
        if len(body) > REQUEST_OWN_TEXT_MAX:
            raise TrialError(f"{REQUEST_OWN_TEXT_MAX}文字までにしてください")
        row = {"chosen": -1, "text": body, "options": "[]", "origin": "own_text"}
    else:
        if not 0 <= choice < len(request["candidates"]):
            raise TrialError("候補から選んでください")
        c = request["candidates"][choice]
        row = {"chosen": choice, "text": c["text"], "options": db.jdump(c["options"]), "origin": "confirmed"}
    _insert_request(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump(request["candidates"]),
            "inference": request["inference"],
            **row,
        },
    )


def add_comment(
    conn: sqlite3.Connection, session_id: str, phase: int, span_id: str, text: str
) -> str:
    """文へのコメント（予備調査だけの方式）：レビューの文にコメントを書く."""
    session = _writable(conn, session_id, phase, "comments")
    _sentence(conn, session, phase, span_id)
    body = text.strip()
    if not body:
        raise TrialError("コメントが空である")
    if len(body) > FREE_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{FREE_TEXT_MAX_CHARS}文字までにする")
    if _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "comment",
            "action": "add",
            "span_id": span_id,
            "text": body,
        },
    )
    _fixed_request(conn, session_id, phase, record_id, body, "written")
    return record_id


def remove_comment(conn: sqlite3.Connection, session_id: str, phase: int, record_id: str) -> None:
    _writable(conn, session_id, phase, "comments")
    current = {r["id"] for r in current_records(conn, session_id, phase) if r["kind"] == "comment"}
    if record_id not in current:
        raise TrialError("取り消すコメントが見つからない")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "comment",
            "action": "remove",
            "target": record_id,
        },
    )


def at_or_before(created_at: str, cutoff: str | None) -> bool:
    """記録の時刻が cutoff 以前か（cutoff が None なら常に真）."""
    return cutoff is None or datetime.fromisoformat(created_at) <= datetime.fromisoformat(cutoff)


def current_records(
    conn: sqlite3.Connection, session_id: str, phase: int, *, as_of: str | None = None
) -> list[dict[str, Any]]:
    """いま有効な記録．取り消されたものは除く．識別子は有効な追加の行の id.

    as_of を渡すと，その時刻までに書いた行だけで組み立てる（相の終わりの時刻までの記録．confirmed_records）．
    """
    rows = [
        r
        for r in conn.execute(
            "SELECT * FROM trial_record WHERE session_id = ? AND phase = ? ORDER BY rowid",
            (session_id, phase),
        )
        if at_or_before(r["created_at"], as_of)
    ]
    items: dict[str, sqlite3.Row | None] = {}
    reactions: dict[tuple[str, str], sqlite3.Row | None] = {}
    no_match: sqlite3.Row | None = None
    free: dict[str, sqlite3.Row] = {}
    buyer: dict[tuple[str, str], sqlite3.Row | None] = {}
    topic_wants: dict[str, sqlite3.Row | None] = {}
    for r in rows:
        if r["kind"] == "item":
            items[r["item_id"]] = r if r["action"] == "add" else None
        elif r["kind"] == "reaction":
            reactions[(r["span_id"], r["reaction"])] = r if r["action"] == "add" else None
        elif r["kind"] == "buyer":
            buyer[(r["span_id"] or r["mention_id"], r["reaction"])] = r if r["action"] == "add" else None
        elif r["kind"] == "topic":
            topic_wants[db.jload(r["detail"], {}).get("topic", "")] = r if r["action"] == "add" else None
        elif r["kind"] == "no_match":
            no_match = r if r["action"] == "add" else None
        elif r["kind"] in ("free_text", "comment"):
            if r["action"] == "add":
                free[r["id"]] = r
            else:
                free.pop(r["target"], None)
    chosen = [r for r in items.values() if r is not None]
    chosen += [r for r in reactions.values() if r is not None]
    chosen += [r for r in buyer.values() if r is not None]
    chosen += [r for r in topic_wants.values() if r is not None]
    chosen += list(free.values())
    if no_match is not None:
        chosen.append(no_match)
    chosen.sort(key=lambda r: r["created_at"])
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "item_id": r["item_id"],
            "span_id": r["span_id"],
            "reaction": r["reaction"],
            "text": r["text"],
            "mention_id": r["mention_id"],
            "detail_raw": r["detail"],
            "detail": db.jload(r["detail"], {}),
        }
        for r in chosen
    ]


def describe_records(
    records: list[dict[str, Any]], view: dict[str, Any]
) -> list[dict[str, Any]]:
    """記録を人が読める文にする．採点と聞き取りで使う."""
    out = []
    for r in records:
        if r["kind"] == "item":
            text = view["item_text"].get(r["item_id"], "（質問項目）")
        elif r["kind"] == "free_text":
            topic = (r.get("detail") or {}).get("topic", "")
            text = f"{topic}について：{r['text']}" if topic else r["text"]
        elif r["kind"] == "reaction":
            sentence = view["sentence_text"].get(r["span_id"], "")
            text = f"{quote(sentence)}に「{REACTIONS.get(r['reaction'], r['reaction'])}」"
        elif r["kind"] == "buyer":
            if r["mention_id"]:
                sentence = view["mentions"].get(r["mention_id"], {}).get("target_text", "")
            else:
                sentence = view["sentence_text"].get(r["span_id"], "")
            text = f"{quote(sentence)}に「{buyer_label(r)}」"
        elif r["kind"] == "comment":
            sentence = view["sentence_text"].get(r["span_id"], "")
            text = f"{quote(sentence)}へのコメント{quote(r['text'])}"
        elif r["kind"] == "topic":
            text = f"「{r['detail'].get('topic', '')}」について，レビューにないことを知りたい"
        else:
            text = "当てはまるものがない"
        out.append({**r, "display": text, "counts": counts_for_scoring(r)})
    return out


def record_groups(
    records: list[dict[str, Any]], view: dict[str, Any], requests: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """参加者の記録の欄に出す行．同じ記述への反応は一行にまとめ，反応と状態を印で示す.

    excerpt は対象の原文（括弧を付けない），tags は付けた反応，pending は候補を確かめていない
    （確定すると先頭の候補を使う）こと，failed は候補を作れなかったこと，question は使用経験者に
    伝わる質問の文である．
    """
    rows: dict[str, dict[str, Any]] = {}
    for r in records:
        if r["kind"] == "no_match":
            continue
        if r["kind"] in ("buyer", "reaction", "comment"):
            target = r["mention_id"] or r["span_id"]
            excerpt = (
                view["mentions"].get(r["mention_id"], {}).get("target_text", "")
                if r["mention_id"]
                else view["sentence_text"].get(r["span_id"], "")
            )
            key = f"t:{target}"
        elif r["kind"] == "topic":
            excerpt, key = r["detail"].get("topic", ""), f"r:{r['id']}"
        elif r["kind"] == "item":
            excerpt, key = view["item_text"].get(r["item_id"], ""), f"r:{r['id']}"
        else:
            excerpt, key = r["text"], f"r:{r['id']}"
        row = rows.setdefault(
            key,
            {"key": key, "kind": r["kind"], "excerpt": excerpt, "tags": [], "pending": False, "failed": False,
             "question": ""},
        )
        if r["kind"] == "buyer":
            row["tags"].append({"label": buyer_label(r), "tone": "ok" if r["reaction"] == "used" else "detail"})
        elif r["kind"] == "reaction":
            row["tags"].append({"label": REACTIONS.get(r["reaction"], r["reaction"]), "tone": ""})
        elif r["kind"] == "comment":
            row["tags"].append({"label": "コメント", "tone": ""})
        elif r["kind"] == "topic":
            row["tags"].append({"label": "レビューにないことを知りたい", "tone": "detail"})
        elif r["kind"] == "free_text" and (r.get("detail") or {}).get("topic"):
            row["tags"].append({"label": r["detail"]["topic"], "tone": ""})
        request = requests.get(r["id"])
        if request is not None and r["kind"] in ("buyer", "topic"):
            row["pending"] = row["pending"] or request["origin"] == "pending"
            row["failed"] = row["failed"] or request["inference"].startswith("failed")
            row["question"] = request["text"] or row["question"]  # 確認していない候補は質問として示さない
    return list(rows.values())


def buyer_label(record: dict[str, Any]) -> str:
    """立場別の反応の文への反応を，画面と受け手に示す言い方にする."""
    if record["reaction"] == "used":
        return BUYER_REACTIONS["used"]
    types = [LACK_TYPES[t] for t in record["text"].split(",") if t in LACK_TYPES]
    detail = record.get("detail") or {}
    if detail:
        from .requests import FORMS, case_phrase

        parts = []
        if detail.get("cases"):
            parts.append(case_phrase(detail["cases"]))
        parts += [FORMS[f] for f in detail.get("forms", []) if f in FORMS]
        types = types + parts
    return f"{BUYER_REACTIONS['detail']}：{'，'.join(types)}" if types else BUYER_REACTIONS["detail"]


def counts_for_scoring(record: dict[str, Any]) -> bool:
    """採点と適合率の分母に入る記録か.

    「判断材料になった」は要求を表すものではないので，受け手に解釈させない．
    対照（答えが書かれている要求）への肯定の反応として別に数える．
    """
    if record["kind"] in ("item", "free_text", "comment", "topic"):
        return True
    if record["kind"] == "reaction":
        return record["reaction"] in NEED_REACTIONS
    if record["kind"] == "buyer":
        return record["reaction"] == "detail"
    return False


def confirm_task(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """「終了」のボタンで相を終える（end = finished）．本人が確認していない依頼は確認待ち（pending）のまま残し，質問なしとして扱う.

    確認なしに先頭の候補を送らない（D65）．以前の試作が残した unconfirmed の行は読めるようにしておく.
    """
    require_step(conn, session_id, f"task{phase}")
    records = current_records(conn, session_id, phase)
    log(
        conn,
        session_id,
        "task_confirmed",
        phase=phase,
        payload={"records": [r["id"] for r in records], "end": "finished"},
    )


def save_ratings(
    conn: sqlite3.Connection,
    session_id: str,
    values: dict[str, int],
    reasons: dict[str, str] | None = None,
    *,
    phase: int = 1,
) -> None:
    """5段階の評価と，そう答えた理由（任意）を保存する.

    理由は，選んだ段階が何を指しているか（例えば「負担だった」の中身が時間か，
    言葉にすることか）を知るために尋ねる．答える負担を増やしすぎないよう任意にする．
    参加者内比較では後半のあとにも尋ね（phase = 2），質問のキーに「@2」を付ける．
    """
    require_step(conn, session_id, "rating" if phase == 1 else "rating2")
    suffix = "@2" if phase == 2 else ""
    reasons = {k: str(v).strip() for k, v in (reasons or {}).items()}
    if set(values) != set(RATING_QUESTIONS):
        raise TrialError("すべての質問に答える")
    if any(int(v) not in RATING_SCALE for v in values.values()):
        raise TrialError("回答は1〜5で選ぶ")
    if set(reasons) - set(RATING_QUESTIONS):
        raise TrialError("質問にない理由がある")
    if any(len(v) > RATING_REASON_MAX_CHARS for v in reasons.values()):
        raise TrialError(f"理由は{RATING_REASON_MAX_CHARS}文字までにする")
    with db.transaction(conn):
        for key, value in values.items():
            db.insert(
                conn,
                "trial_rating",
                {
                    "id": random_id("trt"),
                    "session_id": session_id,
                    "question": key + suffix,
                    "value": int(value),
                    "reason": reasons.get(key, ""),
                    "created_at": db.now(),
                },
            )
    log(conn, session_id, "rating_saved", phase=phase, payload={"wording": RATING_WORDING})


def recall_items(conn: sqlite3.Connection, session_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM recall_item WHERE session_id = ? ORDER BY ord", (session_id,)
        )
    )


def add_recall(conn: sqlite3.Connection, session_id: str, text: str) -> str:
    """後半のあとに，思い出して書き出したことを1件保存する."""
    require_step(conn, session_id, "recall")
    session = get_session(conn, session_id)
    limit = conn.execute(
        "SELECT recall_max FROM trial_plan WHERE experiment_id = ?", (session["experiment_id"],)
    ).fetchone()["recall_max"]
    body = text.strip()
    if not body:
        raise TrialError("書き出しが空である")
    if len(body) > RECALL_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{RECALL_TEXT_MAX_CHARS}文字までにする")
    rows = recall_items(conn, session_id)
    if len(rows) >= limit:
        raise TrialError(f"書き出せるのは{limit}件までである")
    recall_id = random_id("rcl")
    with db.transaction(conn):
        db.insert(
            conn,
            "recall_item",
            {
                "id": recall_id,
                "session_id": session_id,
                "ord": len(rows) + 1,
                "text": body,
                "created_at": db.now(),
            },
        )
    return recall_id


def finish_recall(conn: sqlite3.Connection, session_id: str) -> None:
    require_step(conn, session_id, "recall")
    log(conn, session_id, "recall_done")


def reflection_targets(conn: sqlite3.Connection, session_id: str) -> list[dict[str, Any]]:
    """理由を尋ねる記録．前半と後半の確定した記録から「当てはまるものがない」を除いたもの."""
    session = get_session(conn, session_id)
    out = []
    for phase in (1, 2):
        view = page(conn, session, phase)
        records = [r for r in confirmed_records(conn, session_id, phase) if r["kind"] != "no_match"]
        for r in describe_records(records, view):
            out.append({**r, "phase": phase, "ask_use": phase == 2})
    return out


def reflection_questions(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """全体についての問い．要約を出していない計画では，要約についての問いを出さない."""
    session = get_session(conn, session_id)
    questions = {
        "hard": REFLECTION_GENERAL["hard"],
        "missing": REFLECTION_GENERAL["missing"][session["method"]],
    }
    if any(page(conn, session, phase)["digest"] for phase in (1, 2)):
        questions["digest"] = REFLECTION_GENERAL["digest"]
    return questions


def save_reflection(
    conn: sqlite3.Connection,
    session_id: str,
    per_record: dict[str, dict[str, str]],
    general: dict[str, str],
) -> None:
    """記録ごとの理由（必須）と使い道（後半だけ，任意），全体の感想（任意）を保存する."""
    require_step(conn, session_id, "reflection")
    targets = reflection_targets(conn, session_id)
    method = get_session(conn, session_id)["method"]
    rows = []
    for t in targets:
        answer = per_record.get(t["id"], {})
        reason = str(answer.get("reason", "")).strip()
        if not reason:
            raise TrialError("記録ごとに理由を書いてください")
        use = str(answer.get("use", "")).strip() if t["ask_use"] else ""
        if len(reason) > REFLECTION_MAX_CHARS or len(use) > REFLECTION_MAX_CHARS:
            raise TrialError(f"1つの欄は{REFLECTION_MAX_CHARS}文字までにする")
        rows.append(("reason", t["id"], reason))
        if use:
            rows.append(("use", t["id"], use))
        if t["ask_use"]:
            origin = str(answer.get("origin", ""))
            importance = str(answer.get("importance", ""))
            if origin not in REFLECTION_ORIGIN_CHOICES[method]:
                raise TrialError("後半の記録ごとに，気になった時点を選んでください")
            if importance not in REFLECTION_IMPORTANCE_CHOICES:
                raise TrialError("後半の記録ごとに，大事さを選んでください")
            rows.append(("origin", t["id"], origin))
            rows.append(("importance", t["id"], importance))
    allowed = reflection_questions(conn, session_id)
    for key, value in general.items():
        if key not in allowed:
            raise TrialError(f"質問にない項目: {key}")
        value = str(value).strip()
        if len(value) > GENERAL_MAX_CHARS:
            raise TrialError(f"1つの欄は{GENERAL_MAX_CHARS}文字までにする")
        if value:
            rows.append((key, None, value))
    with db.transaction(conn):
        for question, record_id, value in rows:
            db.insert(
                conn,
                "trial_answer",
                {
                    "id": random_id("tan"),
                    "session_id": session_id,
                    "stage": "reflection",
                    "question": question,
                    "record_id": record_id,
                    "value": value,
                    "created_at": db.now(),
                },
            )
    log(conn, session_id, "reflection_done")


def profile_questions(conn: sqlite3.Connection, session_id: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    """属性の質問．商品ごとの使用経験の質問を加える."""
    session = get_session(conn, session_id)
    questions = dict(PROFILE_QUESTIONS)
    for phase in (1, 2):
        name = page(conn, session, phase)["material"]["name"]
        questions[f"own_{phase}"] = (
            f"「{name}」と同じ種類の製品を使ったことがありますか",
            PRODUCT_EXPERIENCE,
        )
    return questions


def save_profile(conn: sqlite3.Connection, session_id: str, values: dict[str, str]) -> None:
    """属性を保存し，セッションを終える."""
    require_step(conn, session_id, "profile")
    questions = profile_questions(conn, session_id)
    if set(values) != set(questions):
        raise TrialError("すべての質問に答える（答えたくない場合は「答えない」を選ぶ）")
    for key, value in values.items():
        if value not in questions[key][1]:
            raise TrialError(f"選択肢にない回答: {key}")
    with db.transaction(conn):
        for key, value in values.items():
            db.insert(
                conn,
                "trial_answer",
                {
                    "id": random_id("tan"),
                    "session_id": session_id,
                    "stage": "profile",
                    "question": key,
                    "record_id": None,
                    "value": value,
                    "created_at": db.now(),
                },
            )
    log(conn, session_id, "profile_done")
    conn.execute(
        "UPDATE trial_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (db.now(), session_id),
    )


def answers(conn: sqlite3.Connection, session_id: str, stage: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM trial_answer WHERE session_id = ? AND stage = ? ORDER BY rowid",
            (session_id, stage),
        )
    )


def add_interview_note(conn: sqlite3.Connection, session_id: str, text: str, author: str = "") -> None:
    get_session(conn, session_id)
    body = text.strip()
    if not body:
        raise TrialError("メモが空である")
    with db.transaction(conn):
        db.insert(
            conn,
            "interview_note",
            {
                "id": random_id("int"),
                "session_id": session_id,
                "author": author.strip(),
                "text": body,
                "created_at": db.now(),
            },
        )


# --- 採点 ----------------------------------------------------------------


def confirmed_records(conn: sqlite3.Connection, session_id: str, phase: int) -> list[dict[str, Any]]:
    """相を終えた時点の記録．終えていない相は空.

    終えた時刻（終了のボタンか制限時間．終わり方の記録がなくても制限時間を過ぎた相は制限時間の終わり．
    effective_end_time）より後に書いた行は使わない．通常の操作は制限時間を過ぎるとまず相を終えるので
    後の行はできないが，その手順を通らない経路で書いた行があっても分析・対応づけ・割り当てに入れない．
    """
    if not effective_end(conn, session_id, phase):
        return []
    return current_records(conn, session_id, phase, as_of=effective_end_time(conn, session_id, phase))


def confirmed_requests(conn: sqlite3.Connection, session_id: str, phase: int) -> dict[str, dict[str, Any]]:
    """相を終えた時点の記録ごとの最後の依頼（終えた時刻より後に確定した依頼は使わない）．終えていない相は空."""
    if not effective_end(conn, session_id, phase):
        return {}
    return requests_of(conn, session_id, phase, as_of=effective_end_time(conn, session_id, phase))


REQUIRED_CODERS = 2
"""本分析に使うのに要る採点者の数．足りない参加者の値にも印を付けて出す."""

INTERPRETATION_MAX_CHARS = 300


def _phase1_targets(
    conn: sqlite3.Connection, experiment_id: str, methods: list[str] | None
) -> list[tuple[sqlite3.Row, dict[str, Any], dict[str, Any]]]:
    """（セッション，前半の商品ページ，採点の対象になる記録）の並び."""
    methods = methods or [a["method"] for a in arms(conn, experiment_id)]
    out = []
    for session in conn.execute(
        "SELECT * FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
        (experiment_id,),
    ):
        if session["method"] not in methods:
            continue
        records = confirmed_records(conn, session["id"], 1)
        if not records:
            continue
        view = page(conn, session, 1)
        for r in describe_records(records, view):
            if r["counts"]:
                out.append((session, view, r))
    return out


def _check_person(name: str, role: str) -> str:
    name = name.strip()
    if not name:
        raise TrialError(f"{role}の名前が要る")
    return name


def interpretation_queue(
    conn: sqlite3.Connection,
    experiment_id: str,
    receiver: str,
    *,
    methods: list[str] | None = None,
) -> list[dict[str, Any]]:
    """受け手が解釈する前半の記録．状況の文と指定要求は渡さず，商品名と記録だけを渡す."""
    receiver = _check_person(receiver, "受け手")
    done = {
        r["record_id"]
        for r in conn.execute(
            "SELECT DISTINCT record_id FROM interpretation WHERE receiver = ?", (receiver,)
        )
    }
    out = [
        {"record_id": r["id"], "display": r["display"], "product": view["material"]["name"]}
        for _, view, r in _phase1_targets(conn, experiment_id, methods)
        if r["id"] not in done
    ]
    seed = int(checksum(f"{experiment_id}:receiver:{receiver}")[:12], 16)
    random.Random(seed).shuffle(out)
    return out


def save_interpretation(conn: sqlite3.Connection, receiver: str, record_id: str, text: str) -> str:
    receiver = _check_person(receiver, "受け手")
    record = conn.execute("SELECT * FROM trial_record WHERE id = ?", (record_id,)).fetchone()
    if record is None or record["phase"] != 1 or record["action"] != "add":
        raise TrialError("解釈の対象ではない記録である")
    body = text.strip()
    if not body:
        raise TrialError("解釈が空である")
    if len(body) > INTERPRETATION_MAX_CHARS:
        raise TrialError(f"解釈は{INTERPRETATION_MAX_CHARS}文字までにする")
    interpretation_id = random_id("itp")
    with db.transaction(conn):
        db.insert(
            conn,
            "interpretation",
            {
                "id": interpretation_id,
                "receiver": receiver,
                "record_id": record_id,
                "text": body,
                "created_at": db.now(),
            },
        )
    return interpretation_id


def _latest_interpretations(
    conn: sqlite3.Connection, record_ids: list[str]
) -> dict[tuple[str, str], sqlite3.Row]:
    """（受け手，記録）ごとの最後の解釈."""
    if not record_ids:
        return {}
    marks = ", ".join("?" for _ in record_ids)
    out: dict[tuple[str, str], sqlite3.Row] = {}
    for r in conn.execute(
        f"SELECT * FROM interpretation WHERE record_id IN ({marks}) ORDER BY rowid",
        tuple(record_ids),
    ):
        out[(r["receiver"], r["record_id"])] = r
    return out


def coding_queue(
    conn: sqlite3.Connection,
    experiment_id: str,
    coder: str,
    *,
    include_done: bool = False,
    methods: list[str] | None = None,
) -> list[dict[str, Any]]:
    """採点する解釈．元の記録と方式は伏せ，採点者ごとに決まった順に並べる.

    採点者は自分の書いた解釈を採点しない．
    """
    coder = _check_person(coder, "採点者")
    done = {
        r["interpretation_id"]
        for r in conn.execute(
            "SELECT DISTINCT interpretation_id FROM coding_extra WHERE coder = ?", (coder,)
        )
    }
    targets = _phase1_targets(conn, experiment_id, methods)
    latest = _latest_interpretations(conn, [r["id"] for _, _, r in targets])
    scenario_of = {r["id"]: view["slot"]["scenario_id"] for _, view, r in targets}
    out = []
    for (receiver, record_id), itp in latest.items():
        if receiver == coder or (itp["id"] in done and not include_done):
            continue
        out.append(
            {
                "interpretation_id": itp["id"],
                "text": itp["text"],
                "scenario_id": scenario_of[record_id],
            }
        )
    seed = int(checksum(f"{experiment_id}:{coder}")[:12], 16)
    out.sort(key=lambda x: x["interpretation_id"])
    random.Random(seed).shuffle(out)
    return out


def save_coding(
    conn: sqlite3.Connection,
    coder: str,
    interpretation_id: str,
    levels: dict[str, str],
    extra: int,
    conditions: dict[str, bool] | None = None,
) -> None:
    """1件の解釈について，指定要求ごとの判断と，指定要求に当たらない要求の数を保存する.

    `levels` は種類の水準（一致，一部一致，当たらない）．`conditions` は条件の値を持つ
    指定要求について，条件の値まで一致したか．条件の値まで一致したものは，種類の水準でも
    一致としなければならない（採点の規則）．
    """
    coder = _check_person(coder, "採点者")
    itp = conn.execute(
        "SELECT * FROM interpretation WHERE id = ?", (interpretation_id,)
    ).fetchone()
    if itp is None:
        raise TrialError("採点の対象ではない解釈である")
    if itp["receiver"] == coder:
        raise TrialError("自分の書いた解釈は採点しない")
    record = conn.execute("SELECT * FROM trial_record WHERE id = ?", (itp["record_id"],)).fetchone()
    session = get_session(conn, record["session_id"])
    slot = slot_for_phase(conn, session, 1)
    with_condition = {
        n["id"]: bool(n["condition_value"])
        for n in conn.execute(
            "SELECT id, condition_value FROM scenario_need WHERE scenario_id = ?",
            (slot["scenario_id"],),
        )
    }
    needs = set(with_condition)
    if set(levels) != needs:
        raise TrialError("課題に含めたすべての知りたいことについて判断する")
    if any(v not in LEVELS for v in levels.values()):
        raise TrialError("判断は「一致」「一部一致」「当たらない」から選ぶ")
    conditions = conditions or {}
    if any(not with_condition.get(k, False) for k in conditions):
        raise TrialError("条件の値を持たない指定要求に，条件の水準の判断はない")
    if any(on and levels[k] != "match" for k, on in conditions.items()):
        raise TrialError("条件の値まで一致した解釈は，種類の水準でも「一致」にする")
    if int(extra) < 0:
        raise TrialError("指定要求に当たらない要求の数は0以上")
    with db.transaction(conn):
        for need_id, level in levels.items():
            db.insert(
                conn,
                "coding",
                {
                    "id": random_id("cod"),
                    "coder": coder,
                    "interpretation_id": interpretation_id,
                    "record_id": itp["record_id"],
                    "need_id": need_id,
                    "level": level,
                    "condition": (
                        ("match" if conditions.get(need_id) else "none")
                        if with_condition[need_id]
                        else "na"
                    ),
                    "created_at": db.now(),
                },
            )
        db.insert(
            conn,
            "coding_extra",
            {
                "id": random_id("cex"),
                "coder": coder,
                "interpretation_id": interpretation_id,
                "extra": int(extra),
                "created_at": db.now(),
            },
        )


def _latest_codes(
    conn: sqlite3.Connection, interpretation_ids: list[str]
) -> tuple[dict[tuple[str, str, str], str], dict[tuple[str, str], int], dict[tuple[str, str, str], str]]:
    """（採点者，解釈，知りたいこと）ごとの最後の判断，（採点者，解釈）ごとの最後の要求数，
    （採点者，解釈，知りたいこと）ごとの最後の条件の水準の判断."""
    if not interpretation_ids:
        return {}, {}, {}
    marks = ", ".join("?" for _ in interpretation_ids)
    levels: dict[tuple[str, str, str], str] = {}
    conditions: dict[tuple[str, str, str], str] = {}
    for r in conn.execute(
        f"SELECT * FROM coding WHERE interpretation_id IN ({marks}) ORDER BY rowid",
        tuple(interpretation_ids),
    ):
        levels[(r["coder"], r["interpretation_id"], r["need_id"])] = r["level"]
        conditions[(r["coder"], r["interpretation_id"], r["need_id"])] = r["condition"]
    extras: dict[tuple[str, str], int] = {}
    for r in conn.execute(
        f"SELECT * FROM coding_extra WHERE interpretation_id IN ({marks}) ORDER BY rowid",
        tuple(interpretation_ids),
    ):
        extras[(r["coder"], r["interpretation_id"])] = r["extra"]
    return levels, extras, conditions


# --- 集計 ----------------------------------------------------------------


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return round(
        (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 1
    )


LOSS_KINDS = ("vague", "not_in_candidates", "not_selected", "not_written", "not_expressible")
LOSS_LABELS_JA = {
    "vague": "あいまいで伝わらなかった（一部一致だけ）",
    "not_in_candidates": "質問項目の一覧になかった",
    "not_selected": "一覧にあったが選ばれなかった",
    "not_written": "書かれなかった（反応が付かなかった）",
    "not_expressible": "方式の操作では表せない",
}
"""伝わらなかった指定要求の分け方.

選択式は一覧にない要求を失い，自由記述はあいまいな書き方で要求を失う，という
違いを数で示すために分ける．候補と書き込みを併せた方式を設計するときの手がかりになる．
"""


def _losses(
    method: str, main: list[dict[str, Any]], matched: set[str], partial: set[str]
) -> dict[str, int]:
    out = dict.fromkeys(LOSS_KINDS, 0)
    for n in main:
        if n["id"] in matched:
            continue
        if n["id"] in partial:
            out["vague"] += 1
        elif n["kind"] == "unwritten" and method in ITEM_METHODS:
            out["not_selected" if n["in_items"] else "not_in_candidates"] += 1
        elif (n["kind"] == "unwritten" and method == "reactions") or (
            n["kind"] == "insufficient" and method == "items"
        ):
            # 汎用の反応には書かれていない事柄を記録する操作がなく，質問項目だけの方式には
            # 文に記録する操作がない．
            out["not_expressible"] += 1
        else:
            out["not_written"] += 1
    return out


def _scores(
    method: str,
    records: list[dict[str, Any]],
    needs: list[dict[str, Any]],
    itp_of: dict[str, str],
    coder: str,
    levels: dict[tuple[str, str, str], str],
    extras: dict[tuple[str, str], int],
    conditions: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    """受け手1人と採点者1人の組での値."""
    main = [n for n in needs if not n["answered"]]
    answered = [n for n in needs if n["answered"]]

    def level(record_id: str, need_id: str) -> str:
        return levels[(coder, itp_of[record_id], need_id)]

    units = 0
    hits = 0
    partial_records = 0
    for r in records:
        matched = [n for n in needs if level(r["id"], n["id"]) == "match"]
        # 要求の単位で数える．どれにも当たらず，数も0とされた記録も1単位とする．
        units += max(1, len(matched) + extras[(coder, itp_of[r["id"]])])
        hits += sum(1 for n in matched if not n["answered"])
        if not matched and any(level(r["id"], n["id"]) == "partial" for n in needs):
            partial_records += 1

    def recall(group: list[dict[str, Any]]) -> float | None:
        if not group:
            return None
        got = [n for n in group if any(level(r["id"], n["id"]) == "match" for r in records)]
        return len(got) / len(group)

    def condition_met(need_id: str) -> bool:
        return any(conditions.get((coder, itp_of[r["id"]], need_id)) == "match" for r in records)

    with_condition = [n for n in needs if n["kind"] == "insufficient" and n["condition_value"]]
    matched_ids = {n["id"] for n in main if any(level(r["id"], n["id"]) == "match" for r in records)}
    partial_ids = {n["id"] for n in main if any(level(r["id"], n["id"]) == "partial" for r in records)}
    per_need = {}
    for n in needs:
        levels_n = {level(r["id"], n["id"]) for r in records}
        per_need[n["id"]] = "match" if "match" in levels_n else ("partial" if "partial" in levels_n else "none")
    unwritten = [n for n in main if n["kind"] == "unwritten"]
    insufficient = [n for n in main if n["kind"] == "insufficient"]
    return {
        "per_need": per_need,
        "per_need_condition": {n["id"]: condition_met(n["id"]) for n in with_condition},
        "conveyed": len(matched_ids),
        "losses": _losses(method, main, matched_ids, partial_ids),
        "precision": hits / units if units else None,
        "recall": recall(main),
        "recall_insufficient": recall(insufficient),
        "recall_insufficient_condition": (
            sum(1 for n in with_condition if condition_met(n["id"])) / len(with_condition)
            if with_condition
            else None
        ),
        "recall_unwritten": recall(unwritten),
        "recall_in_items": recall([n for n in unwritten if n["in_items"]]),
        "recall_not_in_items": recall([n for n in unwritten if not n["in_items"]]),
        "answered_recorded": recall(answered),
        "partial_records": partial_records,
    }


def _hidden_seconds(conn: sqlite3.Connection, session_id: str, phase: int) -> float | None:
    """課題の画面を出してから確定するまでに，画面を離れていた時間（秒）."""
    shown = _event_time(conn, session_id, "task_shown", phase)
    confirmed = _event_time(conn, session_id, "task_confirmed", phase)
    if not shown or not confirmed:
        return None
    total = 0.0
    hidden_at: str | None = None
    for r in conn.execute(
        "SELECT name, created_at FROM trial_event WHERE session_id = ? AND phase = ? "
        "AND name IN ('page_hidden', 'page_visible') AND created_at >= ? AND created_at <= ? "
        "ORDER BY rowid",
        (session_id, phase, shown, confirmed),
    ):
        if r["name"] == "page_hidden" and hidden_at is None:
            hidden_at = r["created_at"]
        elif r["name"] == "page_visible" and hidden_at is not None:
            total += _seconds(hidden_at, r["created_at"]) or 0.0
            hidden_at = None
    if hidden_at is not None:
        total += _seconds(hidden_at, confirmed) or 0.0
    return round(total, 1)


SENTENCE_KINDS = ("buyer", "reaction", "comment")
UNWRITTEN_KINDS = ("item", "no_match", "free_text", "topic")


def _operation_seconds(conn: sqlite3.Connection, session_id: str, phase: int) -> dict[str, float]:
    """記録の操作時間（秒）．文への記録，書かれていない事柄の記録，依頼の確認に分けて合計する.

    操作の終わりは，記録の追加と，依頼の候補の確認（候補を選んだ，自分で書いた）である．
    1件の操作時間は，直前の「操作の始まり」（文のメニューを開いた，書き始めた，
    トピックを開いた）か直前の操作の終わりのうち遅いほうから，その操作の終わりまでの
    時間とする．1件あたり OPERATION_CAP_SEC を上限とする概算であり，離席を正確に除く量
    ではない．開始イベントがなければ直前の操作の終わり（最初はページ表示）を使うため，
    読解時間も含みうる．主要な時間の指標は課題時間であり，この値は内訳の参考に使う．
    """
    shown = _event_time(conn, session_id, "task_shown", phase)
    out = {"sentence": 0.0, "unwritten": 0.0, "confirm": 0.0}
    if not shown:
        return out
    marks = ", ".join("?" for _ in OPERATION_EVENTS)
    starts = [
        r["created_at"]
        for r in conn.execute(
            f"SELECT created_at FROM trial_event WHERE session_id = ? AND phase = ? "
            f"AND name IN ({marks}) ORDER BY created_at",
            (session_id, phase, *OPERATION_EVENTS),
        )
    ]
    ends = [
        (r["created_at"], "sentence" if r["kind"] in SENTENCE_KINDS else "unwritten")
        for r in conn.execute(
            "SELECT kind, created_at FROM trial_record WHERE session_id = ? AND phase = ? AND action = 'add'",
            (session_id, phase),
        )
    ] + [
        (r["created_at"], "confirm")
        for r in conn.execute(
            "SELECT created_at FROM request WHERE session_id = ? AND phase = ? AND origin IN ('confirmed','own_text')",
            (session_id, phase),
        )
    ]
    last_end = shown
    for at, bucket in sorted(ends):
        opened = [t for t in starts if t <= at]
        begin = max([last_end, *opened[-1:]])
        out[bucket] += min(_seconds(begin, at) or 0.0, OPERATION_CAP_SEC)
        last_end = at
    return {k: round(v, 1) for k, v in out.items()}


def _norm(text: str) -> str:
    return "".join(text.split())


def _control_affirmed(
    method: str, needs: list[dict[str, Any]], records: list[dict[str, Any]], view: dict[str, Any]
) -> float | None:
    """対照（答えが書かれている要求）のうち，関連する記述に肯定の反応が付いた割合.

    反応の対象が文でも言及でも，反応した対象の本文に関連する記述が含まれていれば数える．
    肯定の反応の操作がない方式と，関連する記述を指定していない課題では求めない．
    """
    positive = POSITIVE_REACTIONS.get(method)
    targets = [n for n in needs if n["kind"] == "answered" and n["related_text"]]
    if not positive or not targets:
        return None
    marked = []
    for r in records:
        if r["kind"] not in ("buyer", "reaction") or r["reaction"] not in positive:
            continue
        if r.get("mention_id"):
            marked.append(view["mentions"].get(r["mention_id"], {}).get("target_text", ""))
        else:
            marked.append(view["sentence_text"].get(r["span_id"], ""))
    hit = sum(1 for n in targets if any(_norm(n["related_text"]) in _norm(t) for t in marked))
    return round(hit / len(targets), 4)


def session_metrics(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    """参加者1人分の値.

    受け手と採点者の組ごとに求め，すべての記録について解釈と採点がそろった組の
    平均をとる．前半を記録0件で確定した参加者は，採点を待たずに再現率0とする．
    """
    session = get_session(conn, session_id)
    slot1 = slot_for_phase(conn, session, 1)
    needs = [
        dict(n)
        for n in conn.execute(
            "SELECT * FROM scenario_need WHERE scenario_id = ? ORDER BY ord",
            (slot1["scenario_id"],),
        )
    ]
    main = [n for n in needs if not n["answered"]]
    confirmed = bool(_event_time(conn, session_id, "task_confirmed", 1))
    all_records = confirmed_records(conn, session_id, 1)
    records = [r for r in all_records if counts_for_scoring(r)]
    latest = _latest_interpretations(conn, [r["id"] for r in records])
    receivers = sorted({k[0] for k in latest})
    levels, extras, conditions = _latest_codes(conn, [i["id"] for i in latest.values()])
    coders = sorted({k[0] for k in extras})

    def zero_recall(group: list[dict[str, Any]]) -> float | None:
        return 0.0 if group else None

    pairs: dict[str, dict[str, Any]] = {}
    if confirmed and not records:
        unwritten = [n for n in main if n["kind"] == "unwritten"]
        insufficient = [n for n in main if n["kind"] == "insufficient"]
        with_condition = [n for n in insufficient if n["condition_value"]]
        pairs["（記録なし）"] = {
            "precision": None,
            "recall": zero_recall(main),
            "recall_insufficient": zero_recall(insufficient),
            "recall_insufficient_condition": zero_recall(with_condition),
            "recall_unwritten": zero_recall(unwritten),
            "recall_in_items": zero_recall([n for n in unwritten if n["in_items"]]),
            "recall_not_in_items": zero_recall([n for n in unwritten if not n["in_items"]]),
            "answered_recorded": zero_recall([n for n in needs if n["answered"]]),
            "partial_records": 0,
            "conveyed": 0,
            "losses": _losses(session["method"], main, set(), set()),
            "per_need": {n["id"]: "none" for n in needs},
            "per_need_condition": {n["id"]: False for n in with_condition},
        }
    for receiver in receivers:
        if not all((receiver, r["id"]) in latest for r in records):
            continue
        itp_of = {r["id"]: latest[(receiver, r["id"])]["id"] for r in records}
        for coder in coders:
            if coder == receiver:
                continue
            complete = all(
                (coder, itp_of[r["id"]], n["id"]) in levels and (coder, itp_of[r["id"]]) in extras
                for r in records
                for n in needs
            )
            if complete:
                pairs[f"{receiver}|{coder}"] = _scores(
                    session["method"], records, needs, itp_of, coder, levels, extras, conditions
                )
    complete_receivers = sorted({k.split("|")[0] for k in pairs if "|" in k})
    complete_coders = sorted({k.split("|")[1] for k in pairs if "|" in k})

    def avg(key: str) -> float | None:
        values = [v[key] for v in pairs.values() if v.get(key) is not None]
        return round(statistics.mean(values), 4) if values else None

    time_1 = _seconds(
        _event_time(conn, session_id, "task_shown", 1),
        _event_time(conn, session_id, "task_confirmed", 1),
    )
    hidden_1 = _hidden_seconds(conn, session_id, 1)
    operation_1 = _operation_seconds(conn, session_id, 1)
    conveyed = avg("conveyed")

    rating_rows = list(
        conn.execute("SELECT * FROM trial_rating WHERE session_id = ?", (session_id,))
    )
    ratings = {r["question"]: r["value"] for r in rating_rows}
    rating_reasons = {r["question"]: r["reason"] for r in rating_rows if r["reason"]}
    profile = {r["question"]: r["value"] for r in answers(conn, session_id, "profile")}
    feature_clicks = {
        phase: conn.execute(
            "SELECT COUNT(*) AS n FROM trial_event WHERE session_id = ? AND phase = ? "
            "AND name = 'feature_filter' AND payload != '{\"feature\":\"\"}'",
            (session_id, phase),
        ).fetchone()["n"]
        for phase in (1, 2)
    }
    view1 = page(conn, session, 1)
    return {
        "session_id": session_id,
        "method": session["method"],
        "first_slot": session["first_slot"],
        "stratum": conn.execute(
            "SELECT stratum FROM trial_invite WHERE id = ?", (session["invite_id"],)
        ).fetchone()["stratum"],
        "finished": bool(session["ended_at"]),
        "confirmed_1": confirmed,
        "end_1": task_end(conn, session_id, 1),
        "end_2": task_end(conn, session_id, 2),
        "records_1": len(records),
        "no_match_1": sum(1 for r in all_records if r["kind"] == "no_match"),
        "used_1": sum(1 for r in all_records if r["kind"] == "buyer" and r["reaction"] == "used"),
        "records_2": len(confirmed_records(conn, session_id, 2)),
        "recall_items": len(recall_items(conn, session_id)),
        "time_1_sec": time_1,
        "hidden_1_sec": hidden_1,
        "time_1_active_sec": (
            round(time_1 - hidden_1, 1) if time_1 is not None and hidden_1 is not None else None
        ),
        "op_sentence_1_sec": operation_1["sentence"] if confirmed else None,
        "op_unwritten_1_sec": operation_1["unwritten"] if confirmed else None,
        "op_confirm_1_sec": operation_1["confirm"] if confirmed else None,
        "time_2_sec": _seconds(
            _event_time(conn, session_id, "task_shown", 2),
            _event_time(conn, session_id, "task_confirmed", 2),
        ),
        "rating": ratings,
        "rating_reasons": rating_reasons,
        "profile": profile,
        "feature_clicks_1": feature_clicks[1],
        "feature_clicks_2": feature_clicks[2],
        "receivers": complete_receivers,
        "coders": complete_coders,
        "meets_required": bool(pairs) and (
            not records or len(complete_coders) >= REQUIRED_CODERS
        ),
        "precision": avg("precision"),
        "recall": avg("recall"),
        "recall_insufficient": avg("recall_insufficient"),
        "recall_insufficient_condition": avg("recall_insufficient_condition"),
        "recall_unwritten": avg("recall_unwritten"),
        "recall_in_items": avg("recall_in_items"),
        "recall_not_in_items": avg("recall_not_in_items"),
        "answered_recorded": avg("answered_recorded"),
        "control_affirmed": (
            _control_affirmed(session["method"], needs, all_records, view1) if confirmed else None
        ),
        "partial_records": avg("partial_records"),
        "conveyed": conveyed,
        "sec_per_conveyed": (
            round(time_1 / conveyed, 1) if time_1 is not None and conveyed else None
        ),
        "losses": {
            k: round(statistics.mean(v["losses"][k] for v in pairs.values()), 4) if pairs else None
            for k in LOSS_KINDS
        },
        "pairs": pairs,
        "needs": needs,
        "product": slot1["material_id"],
    }


def need_rows(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> list[dict[str, Any]]:
    """指定要求1件ごとの行．要求の単位のモデル（方法と一覧にあるかの交互作用，参加者の
    ランダム切片）で分析するために書き出す．値は受け手と採点者の組の平均である.
    """
    methods = methods or enabled_methods(conn, experiment_id)
    out = []
    for s in conn.execute(
        "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        m = session_metrics(conn, s["id"])
        if m["method"] not in methods or not m["confirmed_1"] or not m["pairs"]:
            continue
        for n in m["needs"]:
            levels_n = [pair["per_need"][n["id"]] for pair in m["pairs"].values()]
            has_condition = n["kind"] == "insufficient" and bool(n["condition_value"])
            cond_n = [pair["per_need_condition"][n["id"]] for pair in m["pairs"].values()] if has_condition else []
            out.append(
                {
                    "session_id": m["session_id"],
                    "method": m["method"],
                    "product": m["product"],
                    "first_slot": m["first_slot"],
                    "stratum": m["stratum"],
                    "need_key": n["key"],
                    "kind": n["kind"],
                    "lack_type": n["lack_type"],
                    "answered": n["answered"],
                    "in_items": n["in_items"],
                    "conveyed": round(sum(v == "match" for v in levels_n) / len(levels_n), 4),
                    "partial": round(sum(v == "partial" for v in levels_n) / len(levels_n), 4),
                    "conveyed_condition": (
                        round(sum(cond_n) / len(cond_n), 4) if has_condition else None
                    ),
                    "pairs": len(levels_n),
                    "meets_required": m["meets_required"],
                }
            )
    return out


def need_pair_rows(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> list[dict[str, Any]]:
    """指定要求1件 × 受け手と採点者の組1つごとの行.

    受け手ごとの解釈を別の観測として残す分析（受け手を固定効果とするモデル）に使う．
    need_rows は組の平均であり，こちらは平均する前の値である．
    """
    methods = methods or enabled_methods(conn, experiment_id)
    out = []
    for s in conn.execute(
        "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        m = session_metrics(conn, s["id"])
        if m["method"] not in methods or not m["confirmed_1"] or not m["pairs"]:
            continue
        for pair_key, pair in m["pairs"].items():
            receiver, _, coder = pair_key.partition("|")
            for n in m["needs"]:
                out.append(
                    {
                        "session_id": m["session_id"],
                        "method": m["method"],
                        "product": m["product"],
                        "stratum": m["stratum"],
                        "receiver": receiver if coder else "",
                        "coder": coder,
                        "need_key": n["key"],
                        "kind": n["kind"],
                        "in_items": n["in_items"],
                        "level": pair["per_need"][n["id"]],
                        "condition": (
                            int(pair["per_need_condition"][n["id"]])
                            if n["id"] in pair["per_need_condition"]
                            else None
                        ),
                        "meets_required": m["meets_required"],
                    }
                )
    return out


def coder_agreement(
    conn: sqlite3.Connection, experiment_id: str, coder_a: str, coder_b: str
) -> dict[str, Any]:
    """二人の採点者の一致度（Cohen の κ）．両者が判断した（解釈，知りたいこと）の組で求める."""
    from .analysis import cohen_kappa

    rows = list(
        conn.execute(
            "SELECT c.* FROM coding c JOIN trial_record r ON r.id = c.record_id "
            "JOIN trial_session s ON s.id = r.session_id WHERE s.experiment_id = ? ORDER BY c.rowid",
            (experiment_id,),
        )
    )
    latest: dict[tuple[str, str, str], str] = {}
    latest_condition: dict[tuple[str, str, str], str] = {}
    for r in rows:
        latest[(r["coder"], r["interpretation_id"], r["need_id"])] = r["level"]
        latest_condition[(r["coder"], r["interpretation_id"], r["need_id"])] = r["condition"]
    pairs = sorted(
        {(k[1], k[2]) for k in latest if k[0] == coder_a}
        & {(k[1], k[2]) for k in latest if k[0] == coder_b}
    )
    a = [latest[(coder_a, *p)] for p in pairs]
    b = [latest[(coder_b, *p)] for p in pairs]
    kappa = cohen_kappa(a, b, labels=LEVELS)
    cond_pairs = [p for p in pairs if latest_condition[(coder_a, *p)] != "na"]
    ca = [latest_condition[(coder_a, *p)] for p in cond_pairs]
    cb = [latest_condition[(coder_b, *p)] for p in cond_pairs]
    kappa_condition = cohen_kappa(ca, cb, labels=("match", "none")) if cond_pairs else None
    extra: dict[tuple[str, str], int] = {}
    for r in conn.execute(
        "SELECT x.* FROM coding_extra x JOIN interpretation i ON i.id = x.interpretation_id "
        "JOIN trial_record r ON r.id = i.record_id JOIN trial_session s ON s.id = r.session_id "
        "WHERE s.experiment_id = ? ORDER BY x.rowid",
        (experiment_id,),
    ):
        extra[(r["coder"], r["interpretation_id"])] = r["extra"]
    shared = sorted({k[1] for k in extra if k[0] == coder_a} & {k[1] for k in extra if k[0] == coder_b})
    return {
        "extra_items": len(shared),
        "extra_agreement": (
            round(sum(1 for i in shared if extra[(coder_a, i)] == extra[(coder_b, i)]) / len(shared), 4)
            if shared
            else None
        ),
        "coders": [coder_a, coder_b],
        "pairs": len(pairs),
        "observed_agreement": (
            round(sum(1 for x, y in zip(a, b, strict=True) if x == y) / len(pairs), 4)
            if pairs
            else None
        ),
        "kappa": round(kappa, 4) if kappa is not None else None,
        "condition_pairs": len(cond_pairs),
        "condition_agreement": (
            round(sum(1 for x, y in zip(ca, cb, strict=True) if x == y) / len(cond_pairs), 4)
            if cond_pairs
            else None
        ),
        "kappa_condition": round(kappa_condition, 4) if kappa_condition is not None else None,
    }


def _describe(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "mean": None, "sd": None}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 4),
        "sd": round(statistics.stdev(values), 4) if len(values) > 1 else None,
    }


METRICS = (
    "time_1_sec",
    "time_1_active_sec",
    "op_sentence_1_sec",
    "op_unwritten_1_sec",
    "op_confirm_1_sec",
    "time_2_sec",
    "precision",
    "recall",
    "recall_insufficient",
    "recall_insufficient_condition",
    "recall_unwritten",
    "recall_in_items",
    "recall_not_in_items",
    "answered_recorded",
    "control_affirmed",
    "records_1",
    "sec_per_conveyed",
)


UNSCORED_METRICS = (
    "time_1_sec",
    "time_1_active_sec",
    "op_sentence_1_sec",
    "op_unwritten_1_sec",
    "op_confirm_1_sec",
    "time_2_sec",
    "records_1",
    "control_affirmed",
)


def comparison_summary(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> dict[str, Any]:
    """方式ごとの記述統計．既定では，使う設定の方式だけを対象にする.

    時間と件数は前半を確定した全員で，適合率・再現率などの採点による値は，
    要る数の採点者がそろった参加者（meets_required）だけで求める．
    検定はここでは行わない．参加者ごとの値（participants）を書き出して行う．
    """
    plan(conn, experiment_id)
    methods = methods or enabled_methods(conn, experiment_id)
    participants = [
        session_metrics(conn, s["id"])
        for s in conn.execute(
            "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
            (experiment_id,),
        )
    ]
    # 前半を確定していない参加者には，比べる値がない．
    participants = [p for p in participants if p["method"] in methods and p["confirmed_1"]]
    by_method: dict[str, dict[str, Any]] = {}
    for method in methods:
        rows = [p for p in participants if p["method"] == method]
        by_method[method] = {
            "label": METHOD_LABELS_JA[method],
            "sessions": len(rows),
            "finished": sum(1 for p in rows if p["finished"]),
            "scored": sum(1 for p in rows if p["meets_required"]),
            **{
                m: _describe(
                    [
                        p[m]
                        for p in rows
                        if p[m] is not None and (m in UNSCORED_METRICS or p["meets_required"])
                    ]
                )
                for m in METRICS
            },
            "rating": {
                q: _describe([p["rating"][q] for p in rows if q in p["rating"]])
                for q in RATING_QUESTIONS
            },
        }
    for method in methods:
        rows = [p for p in participants if p["method"] == method and p["meets_required"]]
        by_method[method]["losses"] = {
            k: _describe([p["losses"][k] for p in rows if p["losses"][k] is not None])
            for k in LOSS_KINDS
        }
    def contrast_of(a: str, b: str) -> dict[str, float | None]:
        out = {}
        for m in METRICS:
            ma = by_method.get(a, {}).get(m, {}).get("mean")
            mb = by_method.get(b, {}).get(m, {}).get("mean")
            out[m] = round(ma - mb, 4) if ma is not None and mb is not None else None
        return out

    a, b = PRIMARY_CONTRAST
    contrast = contrast_of(a, b)
    h1a, h1b = H1_CONTRAST
    coders = sorted(
        {
            r["coder"]
            for r in conn.execute(
                "SELECT DISTINCT c.coder AS coder FROM coding c JOIN trial_record r ON r.id = c.record_id "
                "JOIN trial_session s ON s.id = r.session_id WHERE s.experiment_id = ?",
                (experiment_id,),
            )
        }
    )
    agreement = coder_agreement(conn, experiment_id, coders[0], coders[1]) if len(coders) >= 2 else None
    r_in = by_method.get(a, {}).get("recall_in_items", {}).get("mean")
    r_free = by_method.get("free_text", {}).get("recall", {}).get("mean")
    return {
        "experiment_id": experiment_id,
        "methods": methods,
        # 一覧にない要求は必ず失うと仮定すると，選択式の全体の再現率は c × r_in になる．
        # これが自由記述の再現率に並ぶ網羅率が c* = r_free / r_in である．
        "required_coverage": (
            round(min(r_free / r_in, 1.0), 4) if r_in and r_free is not None else None
        ),
        "excluded_methods": [a["method"] for a in arms(conn, experiment_id) if a["method"] not in methods],
        "by_method": by_method,
        "primary_contrast": {"minuend": a, "subtrahend": b, "difference_of_means": contrast},
        "h1_contrast": (
            {"minuend": h1a, "subtrahend": h1b, "difference_of_means": contrast_of(h1a, h1b)}
            if h1b in by_method
            else None
        ),
        "coders": coders,
        "agreement": agreement,
        "participants": participants,
        "note": (
            "適合率と再現率は，受け手の解釈を採点した値で，「一致」だけを数える．"
            "受け手と採点者の組のうち，すべてそろった組の平均をとる．"
            "適合率は要求の単位，再現率は商品ページで答えの出ない指定要求が分母．"
            "recall_insufficient は書かれているが足りない要求の種類の水準，"
            "recall_insufficient_condition は条件の値まで一致した割合（条件の水準）．"
            "recall_in_items は書かれていない要求のうち質問項目にあるもの（仮説2）．"
            "記録0件で確定した参加者の再現率は0．meets_required が偽の参加者は本分析に使わない．"
            "汎用の反応では詳細希望と難解／不自然，立場別の反応では「もっと詳しく知りたい」だけを"
            "記録として数える．「判断材料になった」は対照への肯定の反応（control_affirmed）として数える．"
            "time_1_active_sec は画面を離れた時間を除いた課題時間（感度分析用）．"
            "検定は participants と need_pairs を書き出して行う．"
        ),
    }
