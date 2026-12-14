"""購入検討者の反応から，使用経験者への依頼の候補を作る（推定）.

推定は研究の主な対象ではなく，実験の環境である．方式は計画ごとに一つに固定し，
用いた方式と，候補が確認で選ばれた割合を報告する．方式は二つある．

- `template`  反応と足された情報を，決まった型の文に当てはめる．モデルを呼ばない
- `model`     言語モデルに候補を作らせる．使えない出力や接続の失敗のときは，計画の設定
              （on_failure）に従い，失敗として候補なしで残す（`failed:rejected`，`failed:error`，
              `failed:filtered`）か，`template` の候補を使う（`fallback:理由`）

モデルへの入力は，商品情報・全レビュー・言及IDと原文の対応・トピック一覧（共通入力）と，本人が
任意で書き添えた内容（どのような場合について何を知りたいか．修士論文の表4）と，指定した記述の情報
（言及IDと原文の範囲）からなる．以前の画面で選択式に入力した「どの場合について」「どんな情報を」
（cases，forms）は，その記録を生成し直すときだけ入力に入る．
指定した記述の原文だけを空にし，その記述のトピックを残した入力（role_blind）は，以前の第二の群の対照（D57）であり，
指定情報を加えない入力で生成し直す補助分析（D76）に使う．
同じ入力でも保存済みの出力を使い回さない．使い回すと，後の参加者ほど生成待ちが短くなり，
課題時間が参加の順序に依存するためである．

どちらの方式も，入力（選択した場合や書き添えた内容）にない場合（条件の値）を付け加えない．元のレビューに書かれた条件は
解釈の手がかりにはなるが，購入検討者が知りたい場合ではないので，候補に入れない．
候補には，問いの形に応じた選択式の答え（options）を付けられる．使用経験者が答える
画面で，選択式の答えとして示す．
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from review_study.llm import prompts
from review_study.llm.schemas import SCHEMA_VERSION

FORMS = {
    "result": "実際にどうだったか",
    "degree": "どのくらいか（数値や身近な例）",
    "compare": "ほかと比べてどうか",
    "reason": "そう感じた理由",
}
"""「どんな情報を」の選択肢．予備調査で使われ方を確かめてから固定する."""

INFERENCE_METHODS = ("template", "model")
MAX_CANDIDATES = 3
YES_NO_OPTIONS = ["そう言える", "場合による", "そうは言えない"]


def case_phrase(cases: dict[str, str]) -> str:
    """知りたい場合の値を，「寝室・弱運転のとき」のような句にする."""
    from review_study.materials.targets import CASE_FIELDS

    values = [cases[f] for f in CASE_FIELDS if cases.get(f)]
    return f"{'・'.join(values)}のとき" if values else ""


def _dedupe(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    out = []
    for c in candidates:
        if c["text"] in seen:
            continue
        seen.add(c["text"])
        out.append(c)
    return out[:MAX_CANDIDATES]


def template_candidates(
    spec: dict[str, Any], n: int = MAX_CANDIDATES
) -> list[dict[str, Any]]:
    """反応から候補を作る（規則による方式）.

    spec は kind（detail，want_detail，unclear），target_text，topic，note，cases，forms，
    lack_types を持つ．note（書き添えた内容）があれば，それを先頭の候補にする．使用経験者には反応の対象の記述を原文の中で強調して示すので，
    候補の文では記述を引用せず「この記述」と呼ぶ．指定した記述の原文がない入力（role_blind）
    では，記述を指さずにトピックについて尋ねる．トピックもなければ商品について尋ねる．
    """
    return _template_candidates(spec)[:n]


def _template_candidates(spec: dict[str, Any]) -> list[dict[str, Any]]:
    note = " ".join(str(spec.get("note") or "").split())
    if note and spec.get("kind", "detail") == "detail":
        topic = spec.get("topic") or ""
        if spec.get("target_text"):
            head = f"この記述（{topic}）について：" if topic else "この記述について："
        else:
            head = f"この商品の{topic}について：" if topic else "この商品について："
        rest = _template_candidates({**spec, "note": ""})
        return _dedupe([{"text": f"{head}{note}", "options": []}, *rest])
    topic = spec.get("topic") or ""
    about = f"（{topic}）" if topic else ""
    subject = topic or ("この記述の内容" if spec.get("target_text") else "この商品")
    if not spec.get("target_text") and spec.get("kind", "detail") == "detail":
        about_item = f"この商品の{topic}" if topic else "この商品"
        return _dedupe(
            [
                {
                    "text": f"{about_item}について，レビューに書かれていないことを詳しく知りたい",
                    "options": [],
                },
                {
                    "text": f"{about_item}は，どのような場面や設定で使った経験か",
                    "options": [],
                },
                {
                    "text": f"{about_item}は，どのくらいか（数値や身近な例で）",
                    "options": [],
                },
            ]
        )
    cases = spec.get("cases") or {}
    forms = spec.get("forms") or []
    lack = spec.get("lack_types") or []
    kind = spec.get("kind", "detail")
    generic = {"text": f"この記述{about}について，もっと詳しく知りたい", "options": []}
    if kind == "unclear":
        return [
            {
                "text": "この記述の意味が分かりにくいので，言い換えや補足がほしい",
                "options": [],
            }
        ]
    if kind == "want_detail":
        return [generic]
    lack_map = {
        "scene": {
            "text": f"この記述{about}は，どのような場面や設定での経験か",
            "options": [],
        },
        "period": {
            "text": f"この記述{about}は，どのくらいの期間使ったあとの経験か",
            "options": ["使い始めのころ", "数か月使ったあと", "1年以上使ったあと"],
        },
        "numbers": {
            "text": f"{subject}は，どのくらいか（数値や身近な例で）",
            "options": [],
        },
        "reason": {"text": f"この記述{about}のように判断した理由は何か", "options": []},
    }
    if lack:
        return _dedupe([lack_map[t] for t in lack if t in lack_map])
    if cases or forms:
        base = f"{case_phrase(cases)}，" if cases else ""
        out = []
        if not forms or "result" in forms:
            out.append(
                {
                    "text": f"{base}この記述{about}と同じことが言えるか",
                    "options": list(YES_NO_OPTIONS),
                }
            )
        if "degree" in forms or not forms:
            out.append(
                {
                    "text": f"{base}{subject}はどのくらいか（数値や身近な例で）",
                    "options": [],
                }
            )
        if "compare" in forms:
            out.append(
                {
                    "text": f"{base}{subject}は，ほかの製品や設定と比べてどうか",
                    "options": [],
                }
            )
        if "reason" in forms:
            out.append(
                {"text": f"この記述{about}のように感じた理由は何か", "options": []}
            )
        return _dedupe(out)
    # 何も足されていないときは，特定しない依頼を先頭に置き，よくある解釈を続ける．
    return _dedupe([generic, lack_map["scene"], lack_map["numbers"]])


def unwritten_candidates(text: str, topic: str = "") -> list[dict[str, Any]]:
    """書かれていない事柄の依頼．購入検討者が選んだ質問項目か，自分で書いた文をそのまま使う."""
    body = text.strip()
    return [{"text": f"{topic}について：{body}" if topic else body, "options": []}]


class RequestCandidate(BaseModel):
    text: str = Field(description="使用経験者に示す依頼の文．80文字以内")
    options: list[str] = Field(
        default_factory=list, description="選択式の答え．問いの形でなければ空"
    )

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not 4 <= len(v) <= 80:
            raise ValueError("依頼の文は4〜80文字にする")
        return v


class RequestCandidates(BaseModel):
    candidates: list[RequestCandidate]

    @field_validator("candidates")
    @classmethod
    def _count(cls, v: list[RequestCandidate]) -> list[RequestCandidate]:
        if not 1 <= len(v) <= MAX_CANDIDATES:
            raise ValueError("候補は1〜3件にする")
        return v


def _introduces_case(
    text: str, spec: dict[str, Any], vocab: dict[str, list[str]] | None
) -> bool:
    """入力にない場合の値を候補が含むか．元のレビューの条件を写した候補を除くために使う.

    書き添えた内容（note）に含まれる値は，本人が入力した場合として扱う．
    """
    given = set((spec.get("cases") or {}).values())
    note = str(spec.get("note") or "")
    for values in (vocab or {}).values():
        for v in values:
            if v and v not in given and v not in note and v in text:
                return True
    return False


def model_candidates(
    caller: Any,
    spec: dict[str, Any],
    vocab: dict[str, list[str]] | None,
    *,
    n: int = MAX_CANDIDATES,
    attempts: int = 1,
    on_failure: str = "template",
) -> tuple[list[dict[str, Any]], str | None, str]:
    """言語モデルで候補を作る．候補，run_id，実際に使った方式を返す.

    attempts 回まで同じ入力で呼ぶ．使える候補がなければ，on_failure が template なら規則による
    候補を返して方式を `fallback:理由` とし，fail なら空の候補を返して `failed:理由` とする
    （run_id は残す）．保存済みの出力は使わない（use_cache=False）．
    """
    from review_study.llm.client import OutputRejected

    reason, run_id = "error", None
    for _ in range(max(1, attempts)):
        try:
            value, run_id, _ = caller.call(
                kind="request_candidates",
                prompt_version=prompts.REQUEST_VERSION,
                schema_version=SCHEMA_VERSION,
                model_cls=RequestCandidates,
                system=prompts.REQUEST_SYSTEM,
                user=prompts.request_user(spec=spec, forms=FORMS, n=n),
                use_cache=False,
            )
        except OutputRejected as exc:
            reason, run_id = "rejected", exc.run_id
            continue
        except Exception:  # 接続の失敗などでも参加者の操作を止めない
            reason, run_id = "error", None
            continue
        kept = [
            {"text": c.text, "options": c.options}
            for c in value.candidates
            if not _introduces_case(c.text, spec, vocab)
        ]
        if kept:
            return _dedupe(kept)[:n], run_id, "model"
        reason = "filtered"
    if on_failure == "template":
        return template_candidates(spec, n), run_id, f"fallback:{reason}"
    return [], run_id, f"failed:{reason}"


def candidates_for(
    spec: dict[str, Any],
    method: str,
    *,
    caller: Any = None,
    vocab: dict[str, list[str]] | None = None,
    n: int = MAX_CANDIDATES,
    attempts: int = 1,
    on_failure: str = "template",
) -> tuple[list[dict[str, Any]], str, str | None]:
    """候補，実際に使った方式，モデルの呼び出しの記録を返す.

    実際に使った方式は `template`，`model`，`fallback:理由`（モデルを呼んだが規則の候補を
    使った），`failed:理由`（候補なし）のいずれかである．
    """
    if method == "model" and caller is not None:
        candidates, run_id, used = model_candidates(
            caller, spec, vocab, n=n, attempts=attempts, on_failure=on_failure
        )
        return candidates, used, run_id
    return template_candidates(spec, n), "template", None
