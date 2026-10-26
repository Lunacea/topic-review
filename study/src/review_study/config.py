"""設定.

環境変数だけで切り替える．接続先やモデルを暗黙に切り替える処理は置かない．
失敗したときに別のモデルへ自動で繋ぎ直すと，どの条件で得た結果かが分からなくなる．
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_RESEARCH_TOKEN = "review-study"
"""研究者・評価者・採点者の画面の既定の合言葉．`STUDY_RESEARCH_TOKEN` で変える．空にすると誰でも開ける.

既定の値は公開された文書に書かれているので，参加者と同じサーバで運用するときは必ず変える．
"""


def research_token() -> str:
    return os.environ.get("STUDY_RESEARCH_TOKEN", DEFAULT_RESEARCH_TOKEN)


def site_password() -> str:
    """サイト全体の合言葉．設定したときだけ，全ての画面でHTTPの基本認証を求める.

    デモを研究室の外のサーバに置くときに使う（素材の利用条件に合わせ，研究室の中だけで使う）．
    """
    return os.environ.get("STUDY_SITE_PASSWORD", "")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: Path(_env("STUDY_DB", "study.db")))

    provider: str = field(default_factory=lambda: _env("STUDY_PROVIDER", "ollama"))
    base_url: str = field(default_factory=lambda: _env("STUDY_BASE_URL", "http://127.0.0.1:11434"))
    chat_model: str = field(default_factory=lambda: _env("STUDY_CHAT_MODEL", "qwen3:8b"))
    embed_model: str = field(default_factory=lambda: _env("STUDY_EMBED_MODEL", "bge-m3"))
    embed_provider: str = field(default_factory=lambda: _env("STUDY_EMBED_PROVIDER", "ollama"))
    """埋め込みの接続先．`hash` にすると，モデルを使わない文字の特徴で代える.

    生成のサーバに埋め込みのモデルがない場合に使う．どちらを使ったかは
    生成の記録（params の embed_model）に残る．
    """
    embed_base_url: str = field(
        default_factory=lambda: _env("STUDY_EMBED_BASE_URL", _env("STUDY_BASE_URL", "http://127.0.0.1:11434"))
    )

    num_ctx: int = field(default_factory=lambda: _env_int("STUDY_NUM_CTX", 8192))
    num_predict: int = field(default_factory=lambda: _env_int("STUDY_NUM_PREDICT", 1600))
    temperature: float = field(default_factory=lambda: _env_float("STUDY_TEMPERATURE", 0.0))
    seed: int = field(default_factory=lambda: _env_int("STUDY_SEED", 7))
    request_timeout: float = field(default_factory=lambda: _env_float("STUDY_REQUEST_TIMEOUT", 300.0))

    max_material_chars: int = field(default_factory=lambda: _env_int("STUDY_MAX_MATERIAL_CHARS", 2400))
    max_span_chars: int = field(default_factory=lambda: _env_int("STUDY_MAX_SPAN_CHARS", 120))
    daily_call_limit: int = field(default_factory=lambda: _env_int("STUDY_DAILY_CALL_LIMIT", 2000))

    def with_db(self, path: Path | str) -> Settings:
        return Settings(
            db_path=Path(path),
            provider=self.provider,
            base_url=self.base_url,
            chat_model=self.chat_model,
            embed_model=self.embed_model,
            embed_provider=self.embed_provider,
            embed_base_url=self.embed_base_url,
            num_ctx=self.num_ctx,
            num_predict=self.num_predict,
            temperature=self.temperature,
            seed=self.seed,
            request_timeout=self.request_timeout,
            max_material_chars=self.max_material_chars,
            max_span_chars=self.max_span_chars,
            daily_call_limit=self.daily_call_limit,
        )


def load_settings() -> Settings:
    return Settings()
