"""公開用サーバの起動前の検査と，データベースのコピー."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from review_study import cli
from review_study.core import backup, db
from review_study.core.config import Settings, deployment_problems
from review_study.materials.ingest import import_material_file

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample-material.json"


def test_no_checks_without_settings(settings: Settings, monkeypatch):
    monkeypatch.delenv("STUDY_REQUIRE_MOUNT", raising=False)
    monkeypatch.delenv("STUDY_PUBLIC", raising=False)
    assert deployment_problems(settings) == []


def test_mount_must_exist_and_hold_db(tmp_path: Path, monkeypatch):
    mount = tmp_path / "data"
    mount.mkdir()
    monkeypatch.setenv("STUDY_REQUIRE_MOUNT", str(mount))
    inside = Settings(db_path=mount / "study.sqlite3")
    monkeypatch.setattr("os.path.ismount", lambda p: False)
    assert any("マウントされていない" in p for p in deployment_problems(inside))
    monkeypatch.setattr("os.path.ismount", lambda p: str(p) == str(mount))
    assert deployment_problems(inside) == []
    outside = Settings(db_path=tmp_path / "study.sqlite3")
    assert any("の中にない" in p for p in deployment_problems(outside))


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("", "空にしない"),
        ("review-study", "既定の値"),
        ("short-token", "16 文字以上"),
        ("a-long-enough-research-token", None),
    ],
)
def test_public_needs_own_token(settings: Settings, monkeypatch, token, expected):
    monkeypatch.delenv("STUDY_REQUIRE_MOUNT", raising=False)
    monkeypatch.setenv("STUDY_PUBLIC", "1")
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", token)
    problems = deployment_problems(settings)
    if expected is None:
        assert problems == []
    else:
        assert any(expected in p for p in problems)


def test_serve_refuses_unsafe_settings(settings: Settings, monkeypatch, capsys):
    monkeypatch.setenv("STUDY_DB", str(settings.db_path))
    monkeypatch.setenv("STUDY_PUBLIC", "1")
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "review-study")
    monkeypatch.setattr(
        "uvicorn.run", lambda *a, **k: pytest.fail("起動してはいけない")
    )
    assert cli.main(["serve"]) == 2
    assert "既定の値" in capsys.readouterr().err


def test_backup_copies_and_checks(conn: sqlite3.Connection, tmp_path: Path):
    import_material_file(conn, SAMPLE)
    dest = tmp_path / "backups" / "copy.sqlite3"
    result = backup.make_backup(conn, dest)
    assert result["ok"], result["problems"]
    assert result["version"] == db.SCHEMA_VERSION
    assert result["rows"]["material"] == 1
    assert "削除が拒まれた" in result["frozen_check"]
    with pytest.raises(FileExistsError):
        backup.make_backup(conn, dest)
    # 検証はコピーを書き換えない
    assert backup.check_copy(dest)["rows"]["material"] == 1


def test_check_reports_missing_triggers(conn: sqlite3.Connection, tmp_path: Path):
    import_material_file(conn, SAMPLE)
    dest = tmp_path / "copy.sqlite3"
    backup.make_backup(conn, dest)
    raw = sqlite3.connect(dest)
    raw.execute("DROP TRIGGER material_no_delete")
    raw.commit()
    raw.close()
    result = backup.check_copy(dest)
    assert not result["ok"]
    assert any("material" in p for p in result["problems"])


def test_backup_cli(settings: Settings, monkeypatch, tmp_path: Path, capsys):
    monkeypatch.setenv("STUDY_DB", str(settings.db_path))
    db.open_db(settings.db_path).close()
    out = tmp_path / "b.sqlite3"
    assert cli.main(["backup", "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert cli.main(["backup-check", str(out)]) == 0
