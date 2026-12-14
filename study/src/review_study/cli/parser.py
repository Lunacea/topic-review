"""CLIの引数の定義．処理はcommandsの各領域へ渡す．"""

from __future__ import annotations

import argparse

from review_study.analysis import passes, stats
from review_study.cli.commands.accuracy import (
    cmd_accuracy_draft,
    cmd_accuracy_export,
    cmd_accuracy_prepare,
)
from review_study.cli.commands.legacy import (
    cmd_analyze,
    cmd_assess,
    cmd_diagnose,
    cmd_generate,
    cmd_judge_create,
    cmd_judge_invites,
    cmd_judge_summary,
    cmd_owner_h1,
    cmd_publish,
)
from review_study.cli.commands.materials import (
    cmd_digest_generate,
    cmd_digest_import,
    cmd_digest_show,
    cmd_import,
    cmd_materials,
    cmd_mentions,
    cmd_vocab,
)
from review_study.cli.commands.operations import (
    cmd_backup,
    cmd_backup_check,
    cmd_demo,
    cmd_export,
    cmd_init,
    cmd_llm_check,
    cmd_serve,
    cmd_withdraw,
    cmd_withdrawals,
)
from review_study.cli.commands.study1 import (
    cmd_owner_a1,
    cmd_owner_choices,
    cmd_owner_create,
    cmd_owner_invites,
    cmd_owner_posted,
    cmd_owner_posted_table,
)
from review_study.cli.commands.study2 import (
    cmd_answer_invites,
    cmd_compare,
    cmd_plan_arm,
    cmd_plan_create,
    cmd_plan_invites,
    cmd_plan_show,
    cmd_power,
    cmd_scenario,
    cmd_score_adequacy,
    cmd_score_analysis,
    cmd_score_answers,
    cmd_score_auxiliary,
    cmd_score_freeze,
    cmd_score_import,
    cmd_score_mapping,
    cmd_score_regenerate,
    cmd_score_regeneration,
    cmd_score_rubric,
    cmd_score_summary,
    cmd_score_table,
    cmd_survey_close,
    cmd_survey_open,
    cmd_survey_review_import,
    cmd_survey_review_table,
    cmd_survey_summary,
)
from review_study.legacy import generation as generate
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.privacy import withdrawal
from review_study.studies.study1 import analysis as study1
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import power, regeneration, scoring


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="study", description="レビュー研究の実験システム（CLI）"
    )
    parser.add_argument("--db", help="SQLiteファイルの場所（既定は環境変数 STUDY_DB）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="データベースを作る").set_defaults(func=cmd_init)

    p = sub.add_parser("import", help="素材JSONを取り込む")
    p.add_argument("path")
    p.set_defaults(func=cmd_import)

    sub.add_parser("materials", help="素材の一覧").set_defaults(func=cmd_materials)

    accuracy = sub.add_parser("accuracy", help="精度確認").add_subparsers(
        dest="accuracy_command", required=True
    )
    p = accuracy.add_parser("prepare", help="商品ごとの判定対象を生成する")
    p.add_argument(
        "--material", required=True, help="study materials に表示される商品ID"
    )
    p.add_argument("--kind", required=True, choices=("questions", "mentions"))
    p.add_argument("--model", help="環境変数 STUDY_CHAT_MODEL の設定を上書きする")
    p.add_argument("--candidates", type=int, default=3, help="質問の候補数（既定は3）")
    p.add_argument("--label", default="", help="課題の名前")
    p.add_argument(
        "--offline", action="store_true", help="モデルに接続しない（動作確認用）"
    )
    p.set_defaults(func=cmd_accuracy_prepare)
    p = accuracy.add_parser("export", help="判定をCSVに書き出す")
    p.add_argument(
        "--task",
        action="append",
        required=True,
        help="課題ID（同じ種類なら複数指定できる）",
    )
    p.add_argument("--out", required=True, help="CSVの保存先")
    p.set_defaults(func=cmd_accuracy_export)
    p = accuracy.add_parser(
        "draft",
        help="記述箇所の提案を，study mentions で取り込むJSONの下書きにする（筆者が確認・修正してから取り込む）",
    )
    p.add_argument("--task", required=True, help="記述箇所の課題ID（--kind mentions）")
    p.add_argument("--out", required=True, help="JSONの保存先")
    p.set_defaults(func=cmd_accuracy_draft)

    p = sub.add_parser("generate", help="質問項目を作る")
    p.add_argument("material")
    p.add_argument(
        "--source",
        choices=generate.SOURCES,
        default="product_info",
        help="モデルに渡す内容．指示文は三つとも同じ",
    )
    p.add_argument("--aspects", type=int, default=6)
    p.add_argument("--items", type=int, default=3)
    p.add_argument("--label", default="")
    p.add_argument(
        "--offline", action="store_true", help="モデルに接続しない（動作確認用）"
    )
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("publish", help="質問項目を公開する")
    p.add_argument("--item-set", required=True)
    p.add_argument("--items", nargs="*")
    p.add_argument("--actor", default="researcher")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("assess", help="回答可能性を判定する")
    p.add_argument("--item-set", required=True)
    p.add_argument("--corpus")
    p.add_argument("--top-k", type=int, default=12)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--published-only", action="store_true")
    p.add_argument(
        "--full-sweep",
        action="store_true",
        help="必要な要素が揃っても残りの区間を確かめる（反例や条件の違いを見る）",
    )
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_assess)

    digest_parser = sub.add_parser(
        "digest", help="レビューの要約と特徴（どの方式にも出す共通の土台）"
    )
    digest_sub = digest_parser.add_subparsers(dest="digest_command", required=True)
    p = digest_sub.add_parser("generate", help="モデルで作る．使う前に研究者が確かめる")
    p.add_argument("material")
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_digest_generate)
    p = digest_sub.add_parser(
        "import", help="研究者が書いたか直した要約を取り込む（JSON）"
    )
    p.add_argument("material")
    p.add_argument("path")
    p.add_argument("--note", default="", help="直した点")
    p.set_defaults(func=cmd_digest_import)
    p = digest_sub.add_parser("show", help="要約の一覧と，根拠の文を表示する")
    p.add_argument("material")
    p.set_defaults(func=cmd_digest_show)

    p = sub.add_parser("mentions", help="言及（反応の対象の範囲）を取り込む（JSON）")
    p.add_argument("path")
    p.set_defaults(func=cmd_mentions)

    p = sub.add_parser(
        "vocab",
        help="条件の語彙（どの場合について／使用経験者の使用条件）を取り込む（JSON）",
    )
    p.add_argument("path")
    p.set_defaults(func=cmd_vocab)

    answer_parser = sub.add_parser(
        "answer", help="研究2の第二段階（使用経験者が依頼に答える）"
    )
    answer_sub = answer_parser.add_subparsers(dest="answer_command", required=True)
    p = answer_sub.add_parser("invites", help="使用経験者の招待コードを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--slot",
        type=int,
        choices=(0, 1),
        required=True,
        help="商品の番号（計画の1件目が0）",
    )
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--label", default="")
    p.set_defaults(func=cmd_answer_invites)

    p = sub.add_parser("scenario", help="状況の文と指定要求を取り込む（JSON）")
    p.add_argument("path")
    p.set_defaults(func=cmd_scenario)

    plan_parser = sub.add_parser("plan", help="実験2の計画")
    plan_sub = plan_parser.add_subparsers(dest="plan_command", required=True)
    p = plan_sub.add_parser("create", help="実験2を作る．商品は2件")
    p.add_argument("--name", required=True)
    p.add_argument(
        "--slot",
        action="append",
        required=True,
        help="商品ID:質問項目の集合ID:状況の文のID[:要約ID]．2回指定する．要約IDを省くと最新の要約を使う",
    )
    p.add_argument(
        "--methods",
        nargs="+",
        default=list(study2_design.DEFAULT_METHODS),
        choices=study2_design.METHODS,
    )
    p.add_argument(
        "--disable",
        nargs="*",
        default=[],
        choices=study2_design.METHODS,
        help="作った時点で使わない設定にする方式（例：reactions）",
    )
    p.add_argument(
        "--time-limit",
        type=int,
        default=8,
        help="1つの商品ページの制限時間（分）．商品ページを表示してから数え，達したら未完了として終える",
    )
    p.add_argument("--recall-max", type=int, default=20)
    p.add_argument("--note", default="")
    p.add_argument(
        "--topic-layout",
        choices=study2_design.UI_OPTIONS["topic_layout"],
        default=study2_design.UI_OPTIONS["topic_layout"][0],
        help="質問項目のトピックの見せ方（予備調査で決める）",
    )
    p.add_argument(
        "--no-digest", action="store_true", help="レビューの要約と特徴を出さない"
    )
    p.add_argument(
        "--show-existing",
        action="store_true",
        help="質問項目の下に既存の記述を出す（予備調査で効果を一度だけ見るためのもの）",
    )
    p.add_argument(
        "--target-unit",
        choices=study2_design.UI_OPTIONS["target_unit"],
        default="sentence",
        help="立場別の反応の対象（文か言及）．言及にするときは study mentions で取り込んでおく",
    )
    p.add_argument(
        "--detail-fields",
        choices=study2_design.UI_OPTIONS["detail_fields"],
        default="lack_types",
        help="「もっと詳しく知りたい」に添えるもの．cases_forms にするときは study vocab で取り込んでおく",
    )
    p.add_argument(
        "--inference",
        choices=study2_design.UI_OPTIONS["inference"],
        default="template",
        help="依頼の候補を作る方式（実験の環境として報告する）",
    )
    p.add_argument(
        "--design",
        choices=study2_design.DESIGNS,
        default="between",
        help="within は提案の方式と自由記述の参加者内比較（現在の研究2の本実験．D76）．方式は role と free_text になる",
    )
    p.add_argument(
        "--on-failure",
        choices=study2_design.UI_OPTIONS["on_failure"],
        default="fail",
        help="モデルが候補を作れなかったとき．fail は失敗として残す（本実験の既定．D49）",
    )
    p.add_argument(
        "--candidates",
        type=int,
        default=study2_design.UI_NUMBERS["candidates"][0],
        help="候補の数（未確定．Q07で予備調査後に固定）",
    )
    p.add_argument(
        "--attempts",
        type=int,
        default=study2_design.UI_NUMBERS["attempts"][0],
        help="生成の試行回数（未確定．Q07で予備調査後に固定）",
    )
    p.add_argument(
        "--answer-max",
        type=int,
        default=study2_design.UI_NUMBERS["answer_max"][0],
        help="使用経験者一人に割り付ける質問の上限（両商品の合計．一人あたり平均6問程度になるよう設定する）",
    )
    p.add_argument(
        "--agreement-display",
        action="store_true",
        help="商品ページの記述の近くに研究1の回答の集計を出す（デモ用．研究2の実験では商品ページを方式によらず同じにするため使わない）",
    )
    p.set_defaults(func=cmd_plan_create)

    p = plan_sub.add_parser("show", help="計画を表示する")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_plan_show)

    p = plan_sub.add_parser("arm", help="方式を使う・使わないを切り替える")
    p.add_argument("--experiment", required=True)
    p.add_argument("--method", required=True, choices=study2_design.METHODS)
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(func=cmd_plan_arm)

    p = plan_sub.add_parser("invites", help="層ごとに招待のまとまりを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--stratum", default="", help="層の名前（例：ECサイトの利用が週1回以上）"
    )
    p.add_argument("--blocks", type=int, default=1)
    p.add_argument(
        "--seed", type=int, default=None, help="割り付けの順の乱数の種（記録用）"
    )
    p.set_defaults(func=cmd_plan_invites)

    score_parser = sub.add_parser(
        "score", help="研究2（参加者内比較）の採点表と主要な集計"
    )
    score_sub = score_parser.add_subparsers(dest="score_command", required=True)
    p = score_sub.add_parser(
        "table",
        help="判定表・採点表（mapping-sheet-1／2，mapping-final，rubric，answer-sheet-1／2，answer-final，adequacy-sheet．"
        "以前の計画は question-sheet，answer-sheet）か記録と集計表（mapping，answer-scores，adequacy，feedback，frames，phases），"
        "分析の表（analysis-time，analysis-info，analysis-burden，analysis-decision など．S10.8），"
        "補助分析の判定表と表（regeneration-sheet，regeneration-runs，regeneration-targets，analysis-regeneration）をCSVに書く",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--name", required=True, choices=scoring.table_names())
    p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=None, help="採点表の並びの乱数の種")
    p.set_defaults(func=cmd_score_table)
    p = score_sub.add_parser(
        "import", help="記入した採点表を取り込む（協議後の判定は --coder consensus）"
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--unit", required=True, choices=scoring.UNITS)
    p.add_argument("--coder", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_import)
    p = score_sub.add_parser(
        "mapping",
        help="質問と知りたい情報の対応づけの判定表を取り込む（判定表は score table --name mapping-sheet-1 / "
        "mapping-sheet-2 / mapping-final で書き出す）．任意の欄 personal_info（no＝そのまま示す，redact＝presentation_text "
        "の文を示す，withhold＝示さない）で，使用経験者に示す前の個人の情報の確認も記録する",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--pass",
        dest="pass_",
        required=True,
        choices=scoring.MAPPING_PASSES,
        help="1＝1回目，2＝1回目を伏せ順序を改めた2回目，final＝2回の判定が異なった質問の決め直し",
    )
    p.add_argument("path")
    p.set_defaults(func=cmd_score_mapping)
    p = score_sub.add_parser(
        "rubric",
        help="知りたい情報ごとの必須情報と採点の例を登録する（表は score table --name rubric で書き出す．"
        "列：need_id，required，examples）．固定した後は登録しない",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_rubric)
    p = score_sub.add_parser(
        "freeze",
        help="必須情報と採点の例を固定し，日時を記録する．固定する前は回答の採点を取り込まない",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_score_freeze)
    p = score_sub.add_parser(
        "answers",
        help="回答の採点表（筆者1人）を取り込む（採点表は score table --name answer-sheet-1 / answer-sheet-2 / "
        "answer-final で書き出す）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--pass",
        dest="pass_",
        required=True,
        choices=scoring.ANSWER_PASSES,
        help="1＝1回目，2＝1回目を伏せ順序を改めた2回目，final＝2回の採点が異なった回答の決め直し",
    )
    p.add_argument("path")
    p.set_defaults(func=cmd_score_answers)
    p = score_sub.add_parser(
        "adequacy",
        help="質問の適切さ（補助指標）の判定表を取り込む（判定表は score table --name adequacy-sheet で書き出す．"
        "adequate に yes／no）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_adequacy)
    p = score_sub.add_parser("summary", help="方式ごとの記述統計と採点者間の一致")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_score_summary)
    p = score_sub.add_parser(
        "analysis",
        help="研究2の分析（作成時間の検定と打ち切りの感度分析，必要な情報が得られた割合と回答時間の差と区間，三つの条件による判断，"
        "補助指標）．表は score table --name analysis-* で書き出す",
    )
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_score_analysis)

    p = score_sub.add_parser(
        "regenerate",
        help="補助分析：提案の方式で最初の生成の起点が記述箇所だった課題の最初の記述箇所について，記述箇所の情報を入力する・"
        "入力しない入力で，設定した生成の接続を使って候補を3回ずつ生成し直して記録する（記録済みの分は飛ばす）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--repeats", type=int, default=regeneration.REPEATS, help="条件ごとの生成の回数"
    )
    p.add_argument(
        "--offline",
        action="store_true",
        help="外部に接続しない仮の生成を使う（動作の確認用）",
    )
    p.set_defaults(func=cmd_score_regenerate)
    p = score_sub.add_parser(
        "regeneration",
        help="補助分析の判定表を取り込む（判定表は score table --name regeneration-sheet で書き出す．"
        "条件を伏せて無作為に並べた表で，1位の候補が知りたい情報を尋ねているかを asks に yes／no．1回だけ判定する）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_regeneration)
    p = score_sub.add_parser(
        "auxiliary",
        help="補助分析の結果（条件ごとの割合と件数，対象ごとの差の平均と対象のブートストラップの区間）．"
        "表は score table --name analysis-regeneration，regeneration-runs，regeneration-targets",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--replicates",
        type=int,
        default=stats.BOOTSTRAP_REPLICATES,
        help="ブートストラップの反復回数",
    )
    p.add_argument(
        "--seed",
        type=int,
        default=stats.BOOTSTRAP_SEED,
        help="ブートストラップの乱数の種",
    )
    p.set_defaults(func=cmd_score_auxiliary)

    survey_parser = sub.add_parser(
        "survey",
        help="研究2：すべての回答が得られた後の，購入検討者への回答の提示（入口は /f）",
    )
    survey_sub = survey_parser.add_subparsers(dest="survey_command", required=True)
    for name, func, text in (
        ("open", cmd_survey_open, "アンケートを開く（使用経験者の受付を締め切った後）"),
        ("close", cmd_survey_close, "アンケートを閉じる"),
        (
            "summary",
            cmd_survey_summary,
            "示した件数と回収した件数（方式ごと・購入検討者ごと）．行は score table --name feedback",
        ),
    ):
        p = survey_sub.add_parser(name, help=text)
        p.add_argument("--experiment", required=True)
        p.set_defaults(func=func)

    p = survey_sub.add_parser(
        "review-table", help="本人評価に示す回答の個人情報の確認表"
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_survey_review_table)
    p = survey_sub.add_parser("review-import", help="確認した回答の提示文を取り込む")
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_survey_review_import)

    p = sub.add_parser(
        "compare", help="実験2の集計（方式ごとの記述統計と参加者ごとの値）"
    )
    p.add_argument("--experiment", required=True)
    p.add_argument(
        "--all-methods", action="store_true", help="使わない設定の方式も含める"
    )
    p.set_defaults(func=cmd_compare)

    power_help = (
        "研究2の本実験の規模の試算（購入検討者が2商品で提案の方式と自由記述を一つずつ使う設計．三つの条件がそろう確率と"
        "区間の半幅．データベースを使わない．仮定は予備実験の前の仮の値）"
    )
    p = sub.add_parser("power", help=power_help, description=power_help)
    p.add_argument(
        "--within",
        action="store_true",
        help="互換のための指定（現在の設計の試算は指定しなくても行う）",
    )
    p.add_argument(
        "--n",
        type=int,
        nargs="+",
        default=list(power.WITHIN_NS),
        help="購入検討者の数（4の倍数で順序が釣り合う）",
    )
    p.add_argument("--reps", type=int, default=500, help="シミュレーションの反復回数")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument(
        "--owners",
        type=int,
        help="使用経験者の数（省くと質問の総数 ÷ 一人の質問数の切り上げ．12名で8名）",
    )
    p.add_argument(
        "--questions-per-owner", type=int, help="使用経験者一人の質問数の目安（既定 6）"
    )
    p.add_argument(
        "--answer-max", type=int, help="一人への割り付けの上限（計画と同じ値．既定8）"
    )
    p.add_argument(
        "--free-time", type=float, help="自由記述の作成時間の幾何平均（秒．既定 300）"
    )
    p.add_argument(
        "--time-ratio", type=float, help="提案の方式の作成時間の比（既定 0.75）"
    )
    p.add_argument(
        "--sd-time-buyer",
        type=float,
        help="作成時間の対数の購入検討者の標準偏差（既定 0.25）",
    )
    p.add_argument(
        "--sd-time-resid",
        type=float,
        help="作成時間の対数の残差の標準偏差（既定 0.25）",
    )
    p.add_argument("--time-limit", type=float, help="制限時間（秒．既定 480）")
    p.add_argument(
        "--p-role", type=float, help="提案の方式で必要な情報が得られる確率（既定 0.55）"
    )
    p.add_argument(
        "--p-free", type=float, help="自由記述で必要な情報が得られる確率（既定 0.55）"
    )
    p.add_argument(
        "--sd-buyer",
        type=float,
        help="必要な情報が得られるかの購入検討者の変量効果（ロジット．既定 0.8）",
    )
    p.add_argument(
        "--sd-owner", type=float, help="同じく使用経験者の変量効果（既定 0.5）"
    )
    p.add_argument(
        "--sd-item", type=float, help="同じく知りたい情報の変量効果（既定 0.5）"
    )
    p.add_argument(
        "--answer-mean",
        type=float,
        help="自由記述の質問1問の回答時間の平均（秒．既定 120）",
    )
    p.add_argument(
        "--answer-diff", type=float, help="提案の方式の回答時間の平均の差（秒．既定 0）"
    )
    p.add_argument(
        "--answer-sd-log", type=float, help="回答時間の対数の残差の標準偏差（既定 0.6）"
    )
    p.add_argument(
        "--sd-owner-time",
        type=float,
        help="回答時間の対数の使用経験者の標準偏差（既定 0.3）",
    )
    p.set_defaults(func=cmd_power)

    p = sub.add_parser("analyze", help="集計する")
    p.add_argument(
        "what",
        choices=("exp1", "judge"),
        help="exp1＝実験1（質問項目の作り方），judge＝付録Aの判定の精度",
    )
    p.add_argument("--item-sets", nargs="*", default=[])
    p.add_argument("--item-set")
    p.add_argument("--items", nargs="*")
    p.add_argument(
        "--corpus", help="exp1 では必須．judge では省くと質問項目の集合の商品になる"
    )
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser(
        "export",
        help="実験記録をZIPに書き出す．既定は研究者用の全件（撤回した参加者に印を付ける）．--analysis は分析用"
        "（撤回した参加者，直接の識別子，分析に要らない自由記述を除き，表の説明を付ける）",
    )
    p.add_argument("--out", default="export.zip")
    p.add_argument("--analysis", action="store_true", help="分析用の書き出しにする")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser(
        "withdraw",
        help="参加者の撤回を記録する（記録は消さず，分析・判定表・割り当て・アンケート・分析用の書き出しから除く．"
        "取り消せない）．撤回した参加者を除いたデータは export --analysis で作る",
    )
    p.add_argument(
        "--kind",
        choices=tuple(withdrawal.KINDS),
        help="buyer（購入検討者．trial_session の id），participation（研究1と研究2をまとめた参加），"
        "owner_session（研究1だけの招待），answer_session（研究2の回答だけの招待）",
    )
    p.add_argument("--id", help="撤回する参加者の記録の id")
    p.add_argument("--code", help="参加者の招待コード（--kind と --id の代わり）")
    p.add_argument(
        "--reason",
        required=True,
        choices=tuple(withdrawal.REASONS),
        help="participant_request（本人の申し出），consent_issue（同意の確認の不備），"
        "ineligible（参加の条件を満たさない），other（その他）",
    )
    p.set_defaults(func=cmd_withdraw)
    sub.add_parser("withdrawals", help="撤回の一覧").set_defaults(func=cmd_withdrawals)

    llm_parser = sub.add_parser(
        "llm", help="言語モデルの接続先（研究室のサーバ）の確認"
    )
    llm_sub = llm_parser.add_subparsers(dest="llm_command", required=True)
    p = llm_sub.add_parser(
        "check",
        help="生成と埋め込みの接続先とモデル名，許可した先か（STUDY_LLM_ALLOWED）を表示する．接続はしない．"
        "許可していない接続先があれば終了コード2",
    )
    p.add_argument(
        "--connect", action="store_true", help="許可した接続先に実際に接続して確かめる"
    )
    p.set_defaults(func=cmd_llm_check)

    p = sub.add_parser("demo", help="決まった招待コードで開けるデモ一式を用意する")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_demo)

    owner_parser = sub.add_parser("owner", help="研究1の第一段階（使用経験者の反応）")
    owner_sub = owner_parser.add_subparsers(dest="owner_command", required=True)
    p = owner_sub.add_parser(
        "create", help="第一段階の計画を作る．見せるレビューを固定する"
    )
    p.add_argument("--name", required=True)
    p.add_argument("--material", required=True, help="商品の material_id")
    p.add_argument(
        "--conditions",
        help="使用条件の選択肢（JSON：period，scene，usage の各一覧）．省くと使用条件を尋ねない（A1の主評価）",
    )
    p.add_argument(
        "--usage-questions", help="使用確認の質問（JSON：key，textを持つ質問の一覧）"
    )
    p.add_argument(
        "--match-on", default="scene", choices=list(study1_design.CONDITION_FIELDS)
    )
    p.add_argument("--note", default="")
    p.add_argument(
        "--target-unit",
        default="mention",
        choices=study1_design.TARGET_UNITS,
        help="立場別の反応の対象の単位（既定は言及．先に study mentions で取り込む）",
    )
    p.set_defaults(func=cmd_owner_create)
    p = owner_sub.add_parser("invites", help="招待コードを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--label", default="")
    p.add_argument(
        "--method",
        default="role",
        choices=study1_design.OWNER_METHODS,
        help="第一段階の方式．本実験は role．reactions は予備調査で試す",
    )
    p.add_argument("--route", default="", help="募集の経路（例：大学の掲示）")
    p.add_argument(
        "--relation",
        default="",
        choices=["", *study1_design.INVITE_RELATIONS],
        help="筆者との関係の有無（yes か no）",
    )
    p.add_argument(
        "--answer-experiment",
        default="",
        help="研究2の計画（参加者内比較）．指定すると，研究1と研究2の回答を一つのコードで続けて行う招待を作る（入口は /u）",
    )
    p.add_argument(
        "--with",
        dest="with_owner",
        action="append",
        default=[],
        help="もう一方の商品の研究1の計画（--answer-experiment と使う．省くとこの商品だけ）",
    )
    p.set_defaults(func=cmd_owner_invites)
    p = owner_sub.add_parser(
        "choices",
        help="言及ごとの二つの文（記述の内容を表す文と反対の内容を表す文）と採否を取り込む（CSVかJSON）．計画の作成前に行う",
    )
    p.add_argument("--material", required=True)
    p.add_argument(
        "path",
        help="列：mention，decision（adopted／excluded），content，opposite，failed（1〜4），note",
    )
    p.set_defaults(func=cmd_owner_choices)
    p = owner_sub.add_parser("h1", help="仮説1の集計（不一致率の差と付与率の関連）")
    p.add_argument("--experiment", required=True)
    p.add_argument("--bootstrap", type=int, default=1000)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_owner_h1)
    p = owner_sub.add_parser(
        "posted-table",
        help="A1：投稿済みのレビューの集計の判定表（posted-sheet-1，posted-sheet-2，posted-final）か判定の記録（posted）をCSVに書く",
    )
    p.add_argument("--material", required=True)
    p.add_argument("--name", required=True, choices=list(study1_posted.POSTED_TABLES))
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_owner_posted_table)
    p = owner_sub.add_parser(
        "posted", help="A1：投稿済みのレビューの集計の判定表を取り込む（CSVかJSON）"
    )
    p.add_argument("--material", required=True)
    p.add_argument(
        "--pass",
        dest="pass_",
        default=None,
        choices=passes.PASSES,
        help="筆者1人の判定の回（1，2＝1回目を伏せ順序を改めた2回目，final＝決め直し）",
    )
    p.add_argument(
        "--coder",
        default="",
        help="以前の2名の判定の採点者（行に coder がなければ使う．協議後は consensus）",
    )
    p.add_argument("path")
    p.set_defaults(func=cmd_owner_posted)
    p = owner_sub.add_parser(
        "a1",
        help="研究1の集計（A4）：同じ経験をしたと回答した人の割合と区間，投稿済みのレビューの集計との差，情報が得られた"
        "記述箇所の割合，主な結果の二つの数，分布，研究1と研究2の順で分けた割合．両商品の計画は --experiment を二つ指定する",
    )
    p.add_argument(
        "--experiment",
        required=True,
        action="append",
        help="研究1の計画（商品ごと）．繰り返して指定できる",
    )
    p.add_argument(
        "--min-posted",
        type=int,
        default=study1_design.A1_MIN_POSTED,
        help="投稿済みのレビューで情報が得られたとする件数（既定は回答と同じ1件．D85(2)）",
    )
    p.add_argument("--mentions-out", help="記述箇所ごとの行をCSVに書く")
    p.add_argument(
        "--table", choices=list(study1.TABLES), help="書き出す集計の表（--out と使う）"
    )
    p.add_argument("--out", help="--table の書き出し先")
    p.set_defaults(func=cmd_owner_a1)

    judge_parser = sub.add_parser(
        "judge", help="研究1の第二段階（購入検討者による当てはまりの判断）"
    )
    judge_sub = judge_parser.add_subparsers(dest="judge_command", required=True)
    p = judge_sub.add_parser(
        "create", help="第二段階の計画を作る．表示群の反応から表示する集計を固定する"
    )
    p.add_argument("--name", required=True)
    p.add_argument("--owner-experiment", required=True)
    p.add_argument(
        "--situations", required=True, help="状況の一覧（JSON：key，text，condition）"
    )
    p.add_argument(
        "--spans",
        nargs="*",
        default=[],
        help="判断してもらう文の id．省くと表示群の反応がある文すべて",
    )
    p.add_argument(
        "--helpful",
        help="レビューの external_id ごとの「役に立った」の件数（JSON）．省くと D1 を使わない",
    )
    p.add_argument("--min-n", type=int, default=legacy_owner_judging.REFERENCE_MIN_N)
    p.add_argument("--share", type=float, default=legacy_owner_judging.REFERENCE_SHARE)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_judge_create)
    p = judge_sub.add_parser(
        "invites", help="表示条件と状況をそろえた招待のまとまりを作る"
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--blocks", type=int, default=1)
    p.set_defaults(func=cmd_judge_invites)
    p = judge_sub.add_parser("summary", help="表示条件ごとの基準一致率など")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_judge_summary)

    sub.add_parser(
        "diagnose", help="モデル接続を確かめる（study llm check --connect と同じ）"
    ).set_defaults(func=cmd_diagnose)

    p = sub.add_parser(
        "backup", help="稼働中のデータベースの整合したコピーを作り，検証する"
    )
    p.add_argument("--out", required=True, help="コピーの保存先（既にあれば止める）")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser(
        "backup-check", help="データベースのコピーから戻せるかを確かめる"
    )
    p.add_argument("path")
    p.set_defaults(func=cmd_backup_check)

    p = sub.add_parser("serve", help="画面を起動する")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    return parser
