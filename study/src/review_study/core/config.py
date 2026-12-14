"""設定.

環境変数だけで切り替える．接続先やモデルを暗黙に切り替える処理は置かない．
失敗したときに別のモデルへ自動で繋ぎ直すと，どの条件で得た結果かが分からなくなる．
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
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
    """生成の接続方式．`ollama`（Ollamaの /api/chat）か `openai`（OpenAI互換の /v1/chat/completions．vLLMなど）."""
    api_key: str = field(default_factory=lambda: _env("STUDY_API_KEY", ""), repr=False)
    """接続先のAPIキー（`openai` のときに使う）．環境変数からだけ受け取り，記録や表示には出さない."""
    base_url: str = field(
        default_factory=lambda: _env("STUDY_BASE_URL", "http://127.0.0.1:11434")
    )
    chat_model: str = field(
        default_factory=lambda: _env("STUDY_CHAT_MODEL", "qwen3:8b")
    )
    embed_model: str = field(
        default_factory=lambda: _env("STUDY_EMBED_MODEL", "bge-m3")
    )
    embed_provider: str = field(
        default_factory=lambda: _env("STUDY_EMBED_PROVIDER", "ollama")
    )
    """埋め込みの接続先．`hash` にすると，モデルを使わない文字の特徴で代える.

    生成のサーバに埋め込みのモデルがない場合に使う．どちらを使ったかは
    生成の記録（params の embed_model）に残る．
    """
    embed_base_url: str = field(
        default_factory=lambda: _env(
            "STUDY_EMBED_BASE_URL", _env("STUDY_BASE_URL", "http://127.0.0.1:11434")
        )
    )

    llm_allowed: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            p.strip() for p in _env("STUDY_LLM_ALLOWED", "").split(",") if p.strip()
        )
    )
    """生成と埋め込みの接続先として許可する先（endpoint.py）．空なら同じ計算機と研究室の中のアドレスだけ.

    許可していない先には何も送らない．研究室のサーバの接続先とモデル名は STUDY_BASE_URL と STUDY_CHAT_MODEL
    （埋め込みは STUDY_EMBED_BASE_URL と STUDY_EMBED_MODEL）で明示する．
    """

    num_ctx: int = field(default_factory=lambda: _env_int("STUDY_NUM_CTX", 8192))
    num_predict: int = field(
        default_factory=lambda: _env_int("STUDY_NUM_PREDICT", 1600)
    )
    temperature: float = field(
        default_factory=lambda: _env_float("STUDY_TEMPERATURE", 0.0)
    )
    seed: int = field(default_factory=lambda: _env_int("STUDY_SEED", 7))
    request_timeout: float = field(
        default_factory=lambda: _env_float("STUDY_REQUEST_TIMEOUT", 300.0)
    )

    max_material_chars: int = field(
        default_factory=lambda: _env_int("STUDY_MAX_MATERIAL_CHARS", 2400)
    )
    max_span_chars: int = field(
        default_factory=lambda: _env_int("STUDY_MAX_SPAN_CHARS", 120)
    )
    daily_call_limit: int = field(
        default_factory=lambda: _env_int("STUDY_DAILY_CALL_LIMIT", 2000)
    )

    def with_db(self, path: Path | str) -> Settings:
        return replace(self, db_path=Path(path))


def load_settings() -> Settings:
    return Settings()


MIN_PUBLIC_TOKEN_CHARS = 16


def deployment_problems(settings: Settings) -> list[str]:
    """公開用のサーバで起動してはいけない設定．空なら起動してよい.

    - `STUDY_REQUIRE_MOUNT`：データを置くボリュームのマウント先．マウントされていないまま起動すると，
      消える場所に空のデータベースを作って実験を続けてしまうため，止める．STUDY_DB はその中に置く．
    - `STUDY_PUBLIC`：参加者に公開する設定．研究者の画面の合言葉を，既定の値や短い値のままにしない
      （既定の値は公開のリポジトリに書いてある）．
    """
    problems: list[str] = []
    mount = os.environ.get("STUDY_REQUIRE_MOUNT", "")
    if mount:
        if not os.path.ismount(mount):
            problems.append(
                f"{mount} にボリュームがマウントされていない．空のデータベースを作らないよう起動を止める"
            )
        try:
            Path(settings.db_path).resolve().relative_to(Path(mount).resolve())
        except ValueError:
            problems.append(f"STUDY_DB（{settings.db_path}）が {mount} の中にない")
    if os.environ.get("STUDY_PUBLIC", "") not in ("", "0"):
        token = research_token()
        if not token:
            problems.append("公開する設定では STUDY_RESEARCH_TOKEN を空にしない")
        elif token == DEFAULT_RESEARCH_TOKEN:
            problems.append(
                "STUDY_RESEARCH_TOKEN が既定の値のまま（既定の値は公開されている）"
            )
        elif len(token) < MIN_PUBLIC_TOKEN_CHARS:
            problems.append(
                f"STUDY_RESEARCH_TOKEN は {MIN_PUBLIC_TOKEN_CHARS} 文字以上にする"
            )
    return problems
