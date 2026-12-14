"""モデル接続の設定と疎通の確認．"""

from __future__ import annotations

from typing import Any

from review_study.core.config import Settings
from review_study.llm import endpoint as endpoint_mod
from review_study.llm.factory import build_chat, build_embed


def llm_report(settings: Settings, *, connect: bool = False) -> dict[str, Any]:
    """生成と埋め込みの接続先・モデル名と，許可した先か．connect のときだけ，許可した先に接続して確かめる."""
    chat_check = endpoint_mod.check(settings.base_url, settings.llm_allowed)
    report: dict[str, Any] = {
        "chat": {
            "provider": settings.provider,
            "base_url": chat_check.url,
            "model": settings.chat_model,
            "allowed": chat_check.allowed,
            "reason": chat_check.reason,
        },
    }
    if settings.embed_provider == "hash":
        report["embed"] = {
            "provider": "hash",
            "base_url": "",
            "model": "offline-bigram",
            "allowed": True,
            "reason": "モデルを使わない（接続しない）",
        }
    else:
        embed_check = endpoint_mod.check(settings.embed_base_url, settings.llm_allowed)
        report["embed"] = {
            "provider": settings.embed_provider,
            "base_url": embed_check.url,
            "model": settings.embed_model,
            "allowed": embed_check.allowed,
            "reason": embed_check.reason,
        }
    report["allowlist"] = list(settings.llm_allowed) or endpoint_mod.DEFAULT_LABEL
    report["note"] = (
        "サーバ側での外部への転送とログの保存の有無は，ここでは確かめられない．研究室のサーバの設定で確認して記録する．"
        "接続を試すのは --connect を付けたときだけ"
    )
    if connect:
        result: dict[str, Any] = {}
        if report["chat"]["allowed"]:
            try:
                result["chat"] = build_chat(settings).describe()
            except Exception as exc:  # noqa: BLE001 - 確認なので理由をそのまま出す
                result["chat_error"] = str(exc)
        if report["embed"]["allowed"]:
            try:
                vectors = build_embed(settings).embed(["接続の確認"])
                result["embed_dim"] = int(vectors.shape[1])
            except Exception as exc:  # noqa: BLE001
                result["embed_error"] = str(exc)
        report["connection"] = result
    return report
