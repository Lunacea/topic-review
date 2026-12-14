from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from review_study.core import db
from review_study.core.config import Settings
from review_study.llm.adapters.offline import HashEmbed


def pytest_addoption(parser):
    parser.addoption(
        "--durable-sqlite",
        action="store_true",
        help="SQLite の同期を本番と同じ設定にして試験する",
    )


@pytest.fixture(autouse=True)
def sqlite_sync(request, monkeypatch):
    """一時DBの同期だけを省く．WAL・外部キー・トランザクションは本番と同じ．

    電源断からの復旧を試すテストはない．各テストの独立したファイルと，Web/CLI が
    開き直す接続にも適用する．--durable-sqlite で本番の設定による検証もできる．
    """
    if request.config.getoption("--durable-sqlite"):
        return
    connect = sqlite3.connect

    def fast_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.execute("PRAGMA synchronous = OFF")
        return connection

    monkeypatch.setattr(sqlite3, "connect", fast_connect)


@pytest.fixture(autouse=True)
def open_research_area(monkeypatch):
    """研究者の画面の試験では合言葉を空にする（合言葉そのものは test_trial_web で確かめる）."""
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(db_path=tmp_path / "study.db", daily_call_limit=10_000)


@pytest.fixture
def conn(settings: Settings):
    connection = db.open_db(settings.db_path)
    yield connection
    connection.close()


@pytest.fixture
def clock(monkeypatch):
    """記録の時刻を1回ごとに1秒進める（確定の順を決めるため）．offset を足すと時計を進められる."""
    start = datetime(2026, 11, 5, tzinfo=UTC)
    ticks = iter(range(10**6))
    state = {"offset": 0}

    def now() -> str:
        at = start + timedelta(seconds=next(ticks) + state["offset"])
        return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    monkeypatch.setattr(db, "now", now)
    return state


@pytest.fixture
def embed() -> HashEmbed:
    return HashEmbed()
