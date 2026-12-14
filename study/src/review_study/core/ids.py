"""識別子の生成.

同じ入力から同じ識別子が得られることを優先する．実験記録を後から突き合わせる
ときに，再生成した行と保存済みの行が一致するかを識別子だけで判定できる．
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time

_B32 = "0123456789abcdefghjkmnpqrstvwxyz"


def invitation_code(nbytes: int = 6) -> str:
    """CLI のオプションと区別できる招待コード．ハイフンで始まる値は作り直す．"""
    while True:
        code = secrets.token_urlsafe(nbytes)
        if not code.startswith("-"):
            return code


def content_id(prefix: str, *parts: object) -> str:
    """内容から決まる識別子．同じ内容なら常に同じ値になる."""
    joined = "\x1f".join("" if p is None else str(p) for p in parts)
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


def random_id(prefix: str) -> str:
    """時刻順に並ぶ乱数識別子．セッションやイベントなど一度きりの記録に使う."""
    now_ms = int(time.time() * 1000)
    head = ""
    for shift in range(40, -1, -5):
        head += _B32[(now_ms >> shift) & 0x1F]
    tail = os.urandom(8).hex()
    return f"{prefix}_{head}{tail}"


def checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_payload(*parts: object) -> str:
    joined = "\x1f".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
