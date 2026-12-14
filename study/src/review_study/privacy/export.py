"""実験記録の書き出し.

二つある．

- 全件の書き出し（export_bundle）：研究者だけが参照する．表ごとのCSVを加工せずそのまま出し，撤回した参加者の
  記録にも行を残して withdrawn.csv で印を付ける．
- 分析用の書き出し（analysis_bundle）：分析と共有に使う．直接の識別子（招待のメモ，招待コードのハッシュ値，
  募集の経路の自由記述）と，分析に要らない自由記述（メモ，回答の自由記述，理由，生成の入力と出力）を除き，
  撤回した参加者の行を含めない．参加者は無作為なID（仮名）で表す．質問の文は，使用経験者に示す前の確認で
  置き換えた文に代え，示さないとした文は空にする（採点は元の文で行い，置き換えたことを列に残す）．

どの列が何を指すかを添えないと，数か月後に自分でも読めなくなる．
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from review_study.core import db
from review_study.privacy import withdrawal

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
    "regeneration",
    "regeneration_judgment",
    "question_presentation",
    "answer_presentation",
    "withdrawal",
    "consent",
    "prestudy",
    "prestudy_product",
    "prestudy_invite",
    "prestudy_session",
    "prestudy_need",
    "prestudy_event",
    "prestudy_check",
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
        "使用経験者の参加者の記録（本人の回答）．posted_review=その商品のレビューの投稿経験（yes/no．no を潜在的レビュアーとする．以前の版は商品を問わない投稿経験），"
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
    "llm_run.endpoint": "接続先（方式://名前:ポート．利用者名とパスワードは含めない）．offline は接続しない仮の生成．空は版19までの行",
    "llm_run.error": "採用しなかった理由．許可していない接続先の場合は，何も送らずに止めたことを記す",
    "question_presentation": (
        "使用経験者に示す前の個人の情報の確認．decision=as_is（そのまま示す），redact（presentation_text を示す），"
        "withhold（示さない．割り当てない）．original_text は元の文．質問ごとに最後の行を使う．採点は元の文で行う"
    ),
    "withdrawal": (
        "撤回．kind=buyer（trial_session），participation（研究1と研究2をまとめた参加），owner_session，answer_session．"
        "reason=participant_request（本人の申し出），consent_issue（同意の確認の不備），ineligible（参加の条件を満たさない），other．"
        "撤回した参加者の記録は消さず，分析・判定表・割り当て・アンケート・分析用の書き出しから除く"
    ),
    "consent": (
        "画面での同意（STUDY_CONSENT=screen のとき）．kind=buyer（trial_session），participation（研究1と研究2をまとめた参加），"
        "prestudy（予備調査の prestudy_session）．"
        "version は説明文の版．紙で同意を得た場合は記録しない"
    ),
    "prestudy_need": (
        "予備調査で書き出された知りたいこと（自由記述）．step は何番目に見た商品か（0か1），mention_id は書いたときに見ていた"
        "レビュー要素，removed_at は調査参加者が取り消した時刻"
    ),
    "prestudy_check": (
        "予備調査の聞き取りと確認（修士論文の表14）．最後の行が現在の内容．written=info（商品情報に書かれている），"
        "review（レビューや既存の商品Q&Aに書かれている），insufficient（関連する記述はあるが足りない），absent（関連する記述がない）．"
        "experience=needed（使用経験が必要），seller（販売事業者の回答や商品情報で答えられる），unknown（判断できない）．"
        "influence=stop（購入をやめる），hesitate（迷う），none（影響しない）．rubric_ok=1は回答に含まれるべき情報と条件を書ける．"
        "adopted=yes／no／空（未定）"
    ),
    "prestudy_event": "予備調査の画面の操作（start，add，remove，pick，next，end）",
    "withdrawn.csv": "全件の書き出しだけにある．撤回した参加者と，その参加に含まれるセッション（表:id）",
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
                ""
                if row[c] is None
                else ("<binary>" if isinstance(row[c], bytes) else row[c])
                for c in columns
            ]
        )
    return buffer.getvalue().encode("utf-8")


def _rows_csv(columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if row.get(c) is None else row.get(c) for c in columns])
    return buffer.getvalue().encode("utf-8")


def export_bundle(conn: sqlite3.Connection, out_path: Path | str) -> Path:
    """全件の書き出し（研究者用）．撤回した参加者の行も残し，withdrawn.csv で印を付ける."""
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
        gone = withdrawal.rows(conn)
        zf.writestr("withdrawn.csv", _rows_csv(withdrawal.ROW_COLUMNS, gone))
        manifest = {
            "exported_at": conn.execute("SELECT datetime('now')").fetchone()[0],
            "schema_version": conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()[0],
            "kind": "full",
            "withdrawn": len(gone),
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
            "これは研究者だけが参照する全件の書き出しである．直接の識別子と自由記述を含む．\n"
            "撤回した参加者の記録も残っており，withdrawn.csv に撤回した参加者とそのセッションを示す．\n"
            "分析と共有には，撤回した参加者と識別子・自由記述を除いた分析用の書き出し（study export --analysis）を使う．\n\n"
            "注意．画面の表示ログは，実際に読んだことの証拠ではない．\n"
            "自動判定の精度を出すときは，研究者が訂正した後の表示ではなく\n"
            "assessment の元の出力を使い，失敗率を併記すること．\n",
        )
    return out_path


# --- 分析用の書き出し ---------------------------------------------------------------


class _Excluded:
    """撤回した参加者の記録の id（表の行を除くために使う）."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        from review_study.studies.study2.scoring import question_id

        w = withdrawal.withdrawn(conn)
        self.buyer_sessions = w.buyer_sessions
        self.answer_sessions = w.answer_sessions
        self.owner_sessions = w.owner_sessions
        self.participations = w.participations

        def ids(sql: str, values: set[str]) -> set[str]:
            if not values:
                return set()
            marks = ", ".join("?" for _ in values)
            return {
                r[0]
                for r in conn.execute(sql.format(marks=marks), list(values))
                if r[0]
            }

        self.trial_invites = ids(
            "SELECT invite_id FROM trial_session WHERE id IN ({marks})",
            self.buyer_sessions,
        )
        self.answer_invites = ids(
            "SELECT invite_id FROM answer_session WHERE id IN ({marks})",
            self.answer_sessions,
        )
        self.owner_invites = ids(
            "SELECT invite_id FROM owner_session WHERE id IN ({marks})",
            self.owner_sessions,
        )
        self.participation_invites = ids(
            "SELECT invite_id FROM participation WHERE id IN ({marks})",
            self.participations,
        )
        for invite_id in self.participation_invites:
            parts = conn.execute(
                "SELECT parts FROM participation_invite WHERE id = ?", (invite_id,)
            ).fetchone()
            for part in db.jload(parts[0], []):
                self.answer_invites.add(part["answer_invite_id"])
                self.owner_invites.add(part["owner_invite_id"])
        self.records = ids(
            "SELECT id FROM trial_record WHERE session_id IN ({marks})",
            self.buyer_sessions,
        )
        self.requests: set[str] = set()
        self.question_ids: set[str] = set()
        self.runs: set[str] = set()
        if self.buyer_sessions:
            marks = ", ".join("?" for _ in self.buyer_sessions)
            for r in conn.execute(
                f"SELECT * FROM request WHERE session_id IN ({marks})",
                list(self.buyer_sessions),
            ):
                self.requests.add(r["id"])
                if r["run_id"]:
                    self.runs.add(r["run_id"])
                texts = [r["text"] or ""] + [
                    c.get("text", "") for c in (db.jload(r["candidates"], []) or [])[:1]
                ]
                self.question_ids |= {
                    question_id(r["session_id"], r["phase"], t)
                    for t in texts
                    if t.strip()
                }
        self.regenerations = ids(
            "SELECT id FROM regeneration WHERE session_id IN ({marks})",
            self.buyer_sessions,
        )
        self.runs |= ids(
            "SELECT run_id FROM regeneration WHERE session_id IN ({marks})",
            self.buyer_sessions,
        )
        self.answers = ids(
            "SELECT id FROM answer WHERE session_id IN ({marks})", self.answer_sessions
        )
        self.answers |= ids(
            "SELECT id FROM answer WHERE request_id IN ({marks})", self.requests
        )


def _payload_request(row: dict[str, Any]) -> str:
    try:
        return str(
            (json.loads(row.get("payload") or "{}") or {}).get("request_id") or ""
        )
    except (ValueError, AttributeError):
        return ""


def _analysis_tables(x: _Excluded) -> dict[str, dict[str, Any]]:
    """分析用の書き出しに含める表 → 除く列（drop），行を残す条件（keep），列の置き換え（transform）."""
    by_buyer = {"keep": lambda r: r["session_id"] not in x.buyer_sessions}
    by_owner = {"keep": lambda r: r["session_id"] not in x.owner_sessions}
    return {
        "material": {},
        "document": {},
        "span": {},
        "mention": {},
        "mention_range": {},
        "absent_topic": {},
        "condition_vocab": {},
        "review_digest": {},
        "scenario": {},
        "scenario_need": {},
        "experiment": {"drop": ("note",)},
        "trial_plan": {},
        "arm": {},
        "product_slot": {},
        "recruitment_close": {"drop": ("note",)},
        "llm_run": {
            "drop": ("output", "error"),
            "keep": lambda r: r["id"] not in x.runs,
        },
        "trial_invite": {
            "drop": ("code_hash", "label"),
            "keep": lambda r: r["id"] not in x.trial_invites,
        },
        "trial_session": {"keep": lambda r: r["id"] not in x.buyer_sessions},
        "trial_record": {
            "drop": ("text",),
            "transform": {"detail": "topic"},
            **by_buyer,
        },
        "trial_event": by_buyer,
        "trial_rating": {"drop": ("reason",), **by_buyer},
        "trial_answer": {
            "keep": lambda r: (
                r["session_id"] not in x.buyer_sessions and r["stage"] == "profile"
            )
        },
        "request": {
            "drop": ("candidates", "options"),
            "transform": {"text": "checked"},
            **by_buyer,
        },
        "answer_frame": {"keep": lambda r: r["invite_id"] not in x.trial_invites},
        "answer_invite": {
            "drop": ("code_hash", "label"),
            "keep": lambda r: r["id"] not in x.answer_invites,
        },
        "answer_session": {"keep": lambda r: r["id"] not in x.answer_sessions},
        "answer_assignment": {
            "keep": lambda r: (
                r["session_id"] not in x.answer_sessions
                and r["request_id"] not in x.requests
            )
        },
        "answer": {
            "drop": ("text", "choice"),
            "keep": lambda r: r["id"] not in x.answers,
        },
        "answer_event": {
            "keep": lambda r: (
                r["session_id"] not in x.answer_sessions
                and _payload_request(r) not in x.requests
            )
        },
        "answer_decline": {
            "keep": lambda r: (
                r["session_id"] not in x.answer_sessions
                and r["request_id"] not in x.requests
            )
        },
        "score": {
            "keep": lambda r: (
                r["unit_id"]
                not in (x.question_ids if r["unit"] == "question" else x.answers)
            )
        },
        "frame_mapping": {"keep": lambda r: r["question_id"] not in x.question_ids},
        "need_rubric": {},
        "rubric_freeze": {"drop": ("note",)},
        "answer_judgment": {"keep": lambda r: r["answer_id"] not in x.answers},
        "question_adequacy": {"keep": lambda r: r["question_id"] not in x.question_ids},
        "question_presentation": {
            "drop": ("original_text", "presentation_text"),
            "keep": lambda r: r["question_id"] not in x.question_ids,
        },
        "buyer_survey": {},
        "buyer_feedback": {
            "keep": lambda r: (
                r["session_id"] not in x.buyer_sessions
                and r["answer_id"] not in x.answers
            )
        },
        "buyer_feedback_event": by_buyer,
        "regeneration": {"drop": ("spec", "candidates"), **by_buyer},
        "regeneration_judgment": {
            "keep": lambda r: r["regeneration_id"] not in x.regenerations
        },
        "participation_invite": {
            "drop": ("code_hash", "label", "route"),
            "keep": lambda r: r["id"] not in x.participation_invites,
        },
        "participation": {"keep": lambda r: r["id"] not in x.participations},
        "owner_plan": {},
        "owner_invite": {
            "drop": ("code_hash", "label", "route"),
            "keep": lambda r: r["id"] not in x.owner_invites,
        },
        "owner_session": {"keep": lambda r: r["id"] not in x.owner_sessions},
        "owner_condition": by_owner,
        "owner_reaction": by_owner,
        "owner_note": {"drop": ("text", "value"), **by_owner},
        "owner_event": by_owner,
        "owner_profile": by_owner,
        "mention_choice": {},
        "posted_judgment": {},
        "posted_pass": {},
    }


ANALYSIS_EXCLUDED_TABLES = {
    "withdrawal": "撤回した参加者の一覧（分析用の書き出しには撤回した参加者の行がない．件数は manifest.json の withdrawn）",
    "owner_answer": (
        "使用経験者の回答．question が gender（female，male，other，no_answer）と age（数字）は参加者の属性（商品ごとに同じ値），"
        "burden，expressible，use は投稿の後の5段階の質問（1＝まったくそう思わない，5＝とてもそう思う），"
        "comment は任意の自由記述．以前の版の missing，hard，unwritten は振り返りの自由記述"
    ),
    "interview_note": "聞き取りのメモ（自由記述）",
    "recall_item": "以前の設計の書き出しの自由記述",
    "interpretation": "以前の設計の受け手の解釈（自由記述）",
    "invite": "以前の実験基盤の招待（メモを含む）",
    "session": "以前の実験基盤の参加者の記録",
    "snapshot": "参加者が見た内容の写し（素材の表から復元できる）",
}
"""分析用の書き出しに含めない表と理由．ここにない以前の設計の表（質問項目の評定，判定など）も含めない."""

ANALYSIS_TRANSFORMS = {
    "trial_record.detail": "生成への任意の追加情報（どの場合について，どんな情報を）の自由記述を除き，選んだ商品属性（topic）だけを残す",
    "request.text": (
        "使用経験者に示す前の確認で置き換えた質問は提示用の文，示さないとした質問と未確認の質問は空．"
        "text_checked に as_is／redact／withhold／unchecked を示す．採点（score，answer_judgment など）は元の文で行った"
    ),
}

# 自由記述を入れられる UI イベントの target や，将来追加するキーをそのまま共有しない．
EVENT_FIELDS = {
    "trial_event": {
        "generation": (
            "record_id",
            "condition",
            "inference",
            "wait_ms",
            "candidates",
            "start",
        ),
        "task_confirmed": ("records", "end", "noticed_at"),
        "rating_saved": ("wording",),
    },
    "answer_event": {"request_shown": ("request_id",), "assigned": ("requests",)},
    "owner_event": {"task_confirmed": ("method", "answered")},
    "buyer_feedback_event": {"shown": ("frames",)},
}


def _transform(
    conn: sqlite3.Connection,
    table: str,
    row: dict[str, Any],
    spec: dict[str, str],
    checked: Callable[[str, int, str], tuple[str, str]],
) -> dict[str, Any]:
    out = dict(row)
    for column, how in spec.items():
        if how == "topic":
            detail = db.jload(row.get(column) or "", {}) or {}
            out[column] = (
                db.jdump({"topic": detail["topic"]})
                if isinstance(detail, dict) and detail.get("topic")
                else ""
            )
        elif how == "checked":
            text, state = checked(
                row["session_id"], row["phase"], row.get("text") or ""
            )
            out[column] = text
            out["text_checked"] = state
    return out


def analysis_bundle(conn: sqlite3.Connection, out_path: Path | str) -> Path:
    """分析用の書き出し．撤回した参加者の行と，直接の識別子・分析に要らない自由記述を除く.

    参加者は無作為なID（trial_session，participation，owner_session，answer_session の id）だけで表す．
    元の記録は消さない（全件の書き出しは export_bundle）．
    """
    from review_study.privacy import presentation
    from review_study.studies.study2.scoring import question_id

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    excluded = _Excluded(conn)
    shown: dict[str, sqlite3.Row] = {}
    for r in conn.execute("SELECT * FROM question_presentation ORDER BY rowid"):
        shown[r["question_id"]] = r

    def checked(session_id: str, phase: int, text: str) -> tuple[str, str]:
        if not text.strip():
            return text, ""
        current = shown.get(question_id(session_id, phase, text))
        if current is None:
            return "", "unchecked"
        if current["decision"] == "redact":
            return current["presentation_text"], "redact"
        return ("" if current["decision"] == "withhold" else text), current["decision"]

    tables = _analysis_tables(excluded)
    counts: dict[str, int] = {}
    layout: dict[str, Any] = {}
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for table, spec in tables.items():
            columns = [
                d[0] for d in conn.execute(f"SELECT * FROM {table} LIMIT 0").description
            ]
            drop = set(spec.get("drop", ())) | {"note", "author_note"}
            keep = spec.get("keep", lambda r: True)
            transform = spec.get("transform", {})
            kept = [c for c in columns if c not in drop]
            if "checked" in transform.values():
                kept.append("text_checked")
            rows = []
            for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                row = {
                    c: ("<binary>" if isinstance(r[c], bytes) else r[c])
                    for c in columns
                }
                if not keep(row):
                    continue
                if table in EVENT_FIELDS:
                    payload = db.jload(row["payload"], {})
                    fields = EVENT_FIELDS[table].get(row["name"], ())
                    payload = {key: payload[key] for key in fields if key in payload}
                    if table == "answer_event" and "requests" in payload:
                        payload["requests"] = [
                            rid
                            for rid in payload["requests"]
                            if rid not in excluded.requests
                        ]
                    row["payload"] = db.jdump(payload)
                rows.append(_transform(conn, table, row, transform, checked))
            zf.writestr(f"tables/{table}.csv", _rows_csv(kept, rows))
            counts[table] = len(rows)
            layout[table] = {
                "columns": kept,
                "dropped": sorted(drop & set(columns)),
                "transformed": {
                    f"{table}.{c}": ANALYSIS_TRANSFORMS[f"{table}.{c}"]
                    for c in transform
                },
            }
        withdrawn_count = conn.execute("SELECT COUNT(*) FROM withdrawal").fetchone()[0]
        manifest = {
            "exported_at": conn.execute("SELECT datetime('now')").fetchone()[0],
            "schema_version": conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()[0],
            "kind": "analysis",
            "withdrawn": withdrawn_count,
            "row_counts": counts,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        dictionary = {
            "tables": layout,
            "excluded_tables": ANALYSIS_EXCLUDED_TABLES,
            "columns": {
                k: v
                for k, v in DICTIONARY.items()
                if k.split(".")[0] in layout
                and (
                    "." not in k
                    or k.split(".", 1)[1] in layout[k.split(".")[0]]["columns"]
                )
            },
            "presentation": {k: v for k, v in presentation.DECISIONS.items()},
        }
        zf.writestr(
            "data-dictionary.json", json.dumps(dictionary, ensure_ascii=False, indent=2)
        )
        zf.writestr(
            "README.txt",
            "分析用の書き出し．\n\n"
            "撤回した参加者の行を含めない（件数は manifest.json の withdrawn）．元の記録は消していない．\n"
            "参加者は無作為なID（仮名）で表す．招待のメモ，招待コードのハッシュ値，募集の経路，メモ，回答の自由記述，\n"
            "理由の自由記述，生成の入力と出力は除いた．除いた列と置き換えた列は data-dictionary.json の tables に，\n"
            "含めない表は excluded_tables に示す．\n\n"
            "質問の文（request.text）は，使用経験者に示す前の確認で置き換えた文に代えてある（text_checked）．\n"
            "採点は元の文で行った．回答枠の行（score table --name frames）の presentation は，使用経験者に示した\n"
            "時点の示し方（as_is／redact）である．\n",
        )
    return out_path
