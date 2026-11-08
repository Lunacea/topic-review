"""実験記録の書き出し.

表ごとのCSVと，読み方を記した説明を一つのZIPにまとめる．分析は別の道具で
行うため，ここでは加工せずそのまま出す．どの列が何を指すかを添えないと，
数か月後に自分でも読めなくなる．
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import zipfile
from pathlib import Path

TABLES = (
    "material",
    "document",
    "span",
    "item_set",
    "aspect",
    "item",
    "item_publication",
    "corpus",
    "assessment",
    "reference_judgment",
    "item_rating",
    "llm_run",
    "experiment",
    "condition",
    "snapshot",
    "invite",
    "session",
    "demand_event",
    "reaction_event",
    "supplement",
    "event",
    "review_digest",
    "scenario",
    "scenario_need",
    "trial_plan",
    "arm",
    "product_slot",
    "trial_invite",
    "trial_session",
    "trial_record",
    "trial_event",
    "trial_rating",
    "recall_item",
    "trial_answer",
    "interpretation",
    "coding",
    "coding_extra",
    "interview_note",
    "mention",
    "mention_range",
    "absent_topic",
    "condition_vocab",
    "request",
    "answer_invite",
    "answer_session",
    "answer_assignment",
    "answer",
    "answer_event",
    "answer_decline",
    "answer_frame",
    "score",
    "frame_mapping",
    "need_rubric",
    "rubric_freeze",
    "answer_judgment",
    "question_adequacy",
    "buyer_survey",
    "buyer_feedback",
    "buyer_feedback_event",
    "participation_invite",
    "participation",
    "owner_plan",
    "owner_invite",
    "owner_session",
    "owner_condition",
    "owner_reaction",
    "owner_note",
    "owner_event",
    "owner_answer",
    "owner_profile",
    "mention_choice",
    "posted_judgment",
    "posted_pass",
    "recruitment_close",
    "judge_plan",
    "judge_invite",
    "judge_session",
    "judgement",
    "judge_event",
)

DICTIONARY = {
    "assessment.status": (
        "answerable=全部回答できる, partial=一部しか回答できない, "
        "not_found=対象の資料のなかに回答を確認できない, undetermined=判定できない"
    ),
    "assessment.coverage": "確認した区間数・全区間数・段階・全区間を確認できたか",
    "assessment.failure": "空でなければ確認を完了できていない．not_found と混ぜない",
    "item.attribute_type": "search=探索属性, experience=経験属性（モデルによる分類）",
    "item.flags": "unsupported_number は資料にない数値が質問文に含まれることを示す",
    "item_rating.attribute_type": "人手による属性の評定（search/experience/unclear）",
    "item_rating.answerable": "人手による回答可能性の見立て（yes/partial/no/unsure）",
    "item_rating.relevance": "購買判断への有用性 1〜5",
    "item_rating.grounded": "1 なら資料から離れた推測を含まない",
    "demand_event.state": "pending=まだ知りたい, resolved=解決した, withdrawn=取り下げた",
    "demand_event": "行の追加で状態を表す．最後の行が現在の状態になる",
    "invite.code_hash": "招待コードそのものは保存していない",
    "snapshot.payload": "参加者が見た内容の写し．checksum で改変の有無を確かめられる",
    "llm_run.valid": "0 は形が条件を満たさず採用しなかった出力．記録だけ残している",
    "scenario_need.in_items": "1 なら，実験で見せる質問項目の一覧にその事柄がある",
    "scenario_need.answered": "1 なら，商品ページ（説明，要約，レビュー）で十分に答えられると人手で確かめた指定要求．主の再現率の分母から外し，対照として数える",
    "scenario_need.cue": "状況の文のなかで，その指定要求を参加者に示した言葉",
    "interpretation": "受け手（課題と指定要求を見ていない人）が，前半の記録を読んで何を尋ねられていると受け取ったかを書いたもの",
    "coding_extra.extra": "解釈に含まれる要求のうち，指定要求のどれにも当たらないものの数．適合率を要求の単位で数えるために使う",
    "arm.enabled": "0 の方式は新しい招待と集計の既定から外している．切り替えは event に残る",
    "trial_invite.first_slot": "前半（模擬課題つき）に見る商品．0 なら商品1，1 なら商品2",
    "trial_invite.grp": "参加者内比較の招待なら g1（提案の方式と自由記述）．空なら参加者間の旧設計．g2 は以前の第二の群（D76でなくした）の記録",
    "trial_invite.conditions": "前半・後半の方式のJSON配列（role，free_text）．以前の第二の群の記録には role_blind（role と同じ画面で，生成に指定した記述の原文を入力しない条件）がある",
    "answer_frame": "回答枠．招待を作る時点（生成の前）に登録した，回答を求める知りたい情報（各相のすべて）",
    "score.level": "match=一致（回答なら必須情報をすべて含む），partial=一部，none=当たらない．coder=consensus は協議後",
    "scenario_need.topic": "知りたい情報の商品属性．質問を知りたい情報に対応づける判定に使う．空は版16までの行",
    "frame_mapping": (
        "質問と知りたい情報の対応づけ（筆者1人の判定）．pass=1 は1回目，2 は1回目を伏せ順序を改めた2回目，final は2回の判定が異なった質問の決め直し．"
        "question_id は scoring.question_id，need_id が空ならどの知りたい情報にも対応しない．同じ pass・質問の最後の行を使う"
    ),
    "need_rubric": "知りたい情報ごとの必須情報（required）と採点の例（examples）．知りたい情報ごとに最後の行を使う",
    "rubric_freeze": "必須情報と採点の例を固定した日時（frozen_at）と内容のハッシュ値（digest）．固定する前は回答の採点を取り込まない",
    "answer_judgment": (
        "回答の採点（筆者1人）．pass=1 は1回目，2 は1回目を伏せ順序を改めた2回目，final は2回の採点が異なった回答の決め直し．"
        "level は match／partial／none．2回が一致した値か決め直した値を使う"
    ),
    "question_adequacy": "質問の適切さ（補助指標．1回の判定）．対応づけた知りたい情報について，必要な情報と条件を表していれば adequate=1",
    "buyer_survey": "購入検討者への回答の提示のアンケートを開いた（open）・閉じた（close）時刻．最後の行で状態を決める",
    "buyer_feedback": "購入検討者本人の判断．judgment=obtained（得られた）／partial（一部だけ得られた）／not_obtained（得られなかった）．回答枠ごとに最後の行を使う",
    "buyer_feedback_event": "アンケートの出来事．shown の payload.frames は示した回答枠（最初の行で示した件数を決める），submitted は送信",
    "posted_pass": (
        "投稿済みのレビューの集計の判定（筆者1人）．採用した言及と，同じ商品属性の言及を含むほかのレビューの組ごとに，"
        "label=same／different／undecidable／unrelated（対象の経験について述べていない）．pass は 1，2，final．この表に行がある商品では posted_judgment を読まない"
    ),
    "score.unit_id": "unit=question なら質問文の識別子（scoring.question_id），answer なら answer.id",
    "posted_judgment.label": "same=同じ経験，different=異なる経験，undecidable=判断できない．coder=consensus は協議後（以前の2名の判定）",
    "mention_choice": (
        "研究1の言及ごとの回答の選択肢と採否．decision=adopted は content（記述の内容を表す文）と opposite（反対の内容を表す文）を持つ．"
        "excluded は failed（満たさなかった基準．1 具体的，2 主張が一つ，3 条件が含まれる，4 二つの文で経験を分けられる）か note を持つ．"
        "言及ごとに最後の行を使う．計画は作成した時点の内容を snapshot に固定する"
    ),
    "owner_reaction.choice_order": "二つの文を表示した順（content,opposite か opposite,content）．content を選んだ回答は consistency=consistent，opposite は inconsistent．空は版14までの行か文を対象にした行",
    "owner_reaction.depends": "以前の任意の設問（使用条件の種類）．本実験の画面には出さない",
    "owner_invite.route": "募集の経路（研究者が招待の作成時に記入）",
    "owner_invite.relation": "筆者との関係の有無．yes=あり，no=なし，空=未記入",
    "owner_profile": (
        "使用経験者の参加者の記録（本人の回答）．posted_review=レビューの投稿経験（yes/no），"
        "usage_period（lt_1m，1m_6m，6m_1y，1y_3y，ge_3y），usage_frequency（daily，weekly_some，weekly，monthly，rarely）．"
        "セッションごとに最後の行を使う"
    ),
    "participation_invite": (
        "使用経験者の1回の参加の招待．一つのコードで，研究1の記述への回答（商品ごと）と研究2の質問への回答を続けて行う．"
        "study_order=owner_first は研究1が先，answer_first は研究2が先（同じ研究2の計画の招待の中で半数ずつ）．"
        "parts は商品ごとの owner_experiment_id，slot_ord，owner_invite_id，answer_invite_id（子の招待のコードは配らない）"
    ),
    "participation": "1回の参加．owner_session と answer_session の participation_id がこの id を指す．ended_at は全部を終えた時刻",
    "owner_session.participation_id": "研究1と研究2をまとめた参加の id．空は単独の招待（版15まで）",
    "answer_session.participation_id": "研究1と研究2をまとめた参加の id．空は単独の招待（版15まで）．同じ参加の商品ごとのセッションに，質問を合わせて割り付ける",
    "answer.gate": "can=回答した，unknown=回答できない（経験していない・分からない），differs=自分の使い方は違う（以前の画面だけ）",
    "answer_decline": "使用経験者が「回答しない」を選んだ質問．回答できない（answer.gate=unknown）と，回収されなかったもの（行がない）と区別する",
    "answer_event.name": (
        "request_shown（質問を示した時刻．回答・回答できない・回答しないの時間の起点），assigned（割り付けた質問），"
        "skipped（割り付けられる質問がなく，研究2の部分を飛ばした），brief_shown，brief_done"
    ),
    "recruitment_close": "受付の締め切り．role（buyer，answer，owner，judge）ごとに一行．締め切り後は招待とセッションを作らない（D54）",
    "request.inference": "template / model / fallback:理由（規則の候補に切り替えた）/ failed:理由（候補なしで残した）",
    "trial_record": "参加者の記録．追加と取り消しを行の追加で表す．有効な記録は追加の行の id で指す",
    "trial_record.kind": "item=質問項目の選択, free_text=自由記述, reaction=文への反応, no_match=当てはまるものがない",
    "trial_event.name": (
        "intro_done, task_shown, task_confirmed, recall_done, reflection_done, profile_done．"
        "task_shown から task_confirmed までが記録にかかった時間．"
        "task_confirmed の payload の end は相の終わり方（finished＝終了のボタン，time_limit＝制限時間に達して"
        "打ち切った未完了の相．時刻は制限時間の終わりで，noticed_at は打ち切りに気づいた時刻．end のない以前の行は finished）．"
        "generation の payload の start は候補の生成の起点（passage＝記述，attribute＝トピック．start のない以前の行は passage）．"
        "rating_saved の payload の wording は質問紙の文言の版（d85．出来事のない回答は以前の文言）．"
        "feature_filter は特徴のボタン（payload の feature が空なら絞り込みを解いた），"
        "topic_open・topic_close はトピックの開閉，existing_open は既存の記述を開いたこと"
    ),
    "trial_plan.ui": "画面の設定．topic_layout（accordion／expanded），show_digest，show_existing",
    "product_slot.digest_id": "その商品ページに出した要約．要約を出さない計画では空",
    "trial_rating.question": (
        "相ごとの5段階（1＝まったくそう思わない，5＝とてもそう思う）．expressive＝知りたいことを質問として表しやすかった，"
        "burden＝質問を作るのは負担だった，use＝実際のECサイトでも，この方法で質問を作りたい．"
        "後半（相2）はキーに@2を付ける．以前の文言（expressive＝知りたいことを表しやすかった，burden＝記録するのは負担だった，"
        "use＝実際のECサイトでもこの方法を使いたい，両端は全くそう思わない／強くそう思う）の回答は，"
        "trial_event に rating_saved（wording＝d85）がない"
    ),
    "trial_rating.reason": "その段階を選んだ理由（任意の自由記述）",
    "review_digest": "レビューの要約と特徴（どの方式の商品ページにも同じものを出す）．features の span_ids が根拠の文．origin は model／manual／demo",
    "trial_answer": "質問紙の回答．stage=reflection は記録ごとの理由（question=reason），後半の記録ごとの気になった時点（origin）・大事さ（importance）・使い道（use），全体の感想．stage=profile は参加者の属性",
    "recall_item": "後半のあとに，商品ページと記録を伏せて書き出した知りたかったこと．聞き取りの手がかり",
    "coding.level": "match=一致, partial=一部一致, none=当たらない．受け手の解釈に対する判断．同じ採点者・解釈・知りたいことの最後の行を使う",
}


def _csv_bytes(conn: sqlite3.Connection, table: str) -> bytes:
    buffer = io.StringIO()
    rows = list(conn.execute(f"SELECT * FROM {table}"))
    columns = [d[0] for d in conn.execute(f"SELECT * FROM {table} LIMIT 0").description]
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(
            [
                "" if row[c] is None else ("<binary>" if isinstance(row[c], bytes) else row[c])
                for c in columns
            ]
        )
    return buffer.getvalue().encode("utf-8")


def export_bundle(conn: sqlite3.Connection, out_path: Path | str) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for table in TABLES:
            data = _csv_bytes(conn, table)
            zf.writestr(f"tables/{table}.csv", data)
            counts[table] = max(0, len(data.decode("utf-8").splitlines()) - 1)
        for row in conn.execute("SELECT id, payload FROM snapshot"):
            zf.writestr(f"snapshots/{row['id']}.json", row["payload"])
        manifest = {
            "exported_at": conn.execute("SELECT datetime('now')").fetchone()[0],
            "schema_version": conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()[0],
            "row_counts": counts,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr(
            "data-dictionary.json", json.dumps(DICTIONARY, ensure_ascii=False, indent=2)
        )
        zf.writestr(
            "README.txt",
            "実験記録の書き出し．\n\n"
            "tables/ に表ごとのCSV，snapshots/ に参加者が見た内容の写しが入っている．\n"
            "列の意味は data-dictionary.json を参照．\n\n"
            "注意．画面の表示ログは，実際に読んだことの証拠ではない．\n"
            "自動判定の精度を出すときは，研究者が訂正した後の表示ではなく\n"
            "assessment の元の出力を使い，失敗率を併記すること．\n",
        )
    return out_path
