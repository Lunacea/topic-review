"""領域の分離と接続の寿命を，今後の変更でも保つ．"""

import ast
import sqlite3
from importlib import resources
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_study.analysis import time_model
from review_study.core import db
from review_study.demo import setup as demo
from review_study.studies.study2 import power
from review_study.web.app import create_app

PACKAGE = Path(str(resources.files("review_study")))


def test_common_modules_do_not_depend_on_experiment_or_interface_modules():
    forbidden = (
        "review_study.studies",
        "review_study.web",
        "review_study.cli",
        "review_study.legacy",
        "review_study.participants",
        "review_study.privacy",
    )
    for area in ("core", "materials", "llm", "analysis"):
        for path in (PACKAGE / area).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith(forbidden), path


def test_shared_test_preparation_never_imports_a_test_or_conftest():
    for path in (Path(__file__).parent / "support").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("test_", "conftest")), path


def test_request_connections_are_reused_and_closed_on_success_and_failure(
    settings, monkeypatch
):
    connections = []
    connect = db.connect

    def track(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connections.append(connection)
        return connection

    monkeypatch.setattr(db, "connect", track)
    app = create_app(settings)
    context = app.state.context

    @app.get("/test/database")
    def database(fail: bool = False):
        connection = context.connection()
        assert connection is context.connection()
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        if fail:
            raise RuntimeError("試験用の例外")
        return {"ok": True}

    with TestClient(app) as client:
        assert client.get("/test/database").json() == {"ok": True}
        with pytest.raises(RuntimeError, match="試験用の例外"):
            client.get("/test/database?fail=true")
    assert len(connections) == 3  # 起動時に1回，各リクエストに1回．
    for connection in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def test_demo_materials_are_not_shared_mutable_state():
    data = demo.demo_data()
    original = data["materials"][0]["name"]
    data["materials"][0]["name"] = "ほかの試験の変更"
    assert demo.demo_data()["materials"][0]["name"] == original


def test_time_effect_is_undetermined_when_method_and_product_are_confounded():
    fit = time_model.effect([-0.3] * 8, [1] * 8, [-1, 1] * 4)
    assert (
        not fit["identified"]
        and fit["significant_shorter"] is None
        and fit["p"] is None
    )


def test_power_includes_questions_the_capacity_cannot_allocate():
    import numpy as np

    scenario = power.WithinScenario(owners=2, answer_max=1)
    data = power.simulate_dataset(scenario, 12, 1, np.random.default_rng(1))
    _, frames = power.frames_for_study2(data, 0, scenario.time_limit_sec)
    assert sum(f["status"] == "not_assigned" for f in frames) == 46
    assert all(
        not f["owner"] and f["seconds"] is None
        for f in frames
        if f["status"] == "not_assigned"
    )
    assert len(power.cgm_intervals(data)["info"]) == 1


def test_cli_and_endpoint_can_load_in_fresh_processes():
    import subprocess
    import sys

    for arguments in (
        ["-m", "review_study.cli", "power", "--help"],
        [
            "-c",
            "import review_study.llm.endpoint; from review_study.web.app import create_app",
        ],
    ):
        result = subprocess.run(
            [sys.executable, *arguments], capture_output=True, text=True, timeout=30
        )
        assert result.returncode == 0, result.stderr


def test_version_20_migrates_without_rewriting_existing_records(conn, settings):
    db.insert(
        conn,
        "llm_run",
        {
            "id": "run_before_migration",
            "kind": "migration_test",
            "input_hash": "h",
            "created_at": "before",
        },
    )
    before = [tuple(row) for row in conn.execute("SELECT * FROM llm_run")]
    conn.execute("DROP TABLE answer_presentation")
    conn.execute("UPDATE schema_meta SET value = '20' WHERE key = 'version'")
    migrated = db.open_db(settings.db_path)
    try:
        assert (
            migrated.execute(
                "SELECT value FROM schema_meta WHERE key = 'version'"
            ).fetchone()[0]
            == "23"
        )
        assert (
            migrated.execute("SELECT COUNT(*) FROM answer_presentation").fetchone()[0]
            == 0
        )
        assert before == [
            tuple(row) for row in migrated.execute("SELECT * FROM llm_run")
        ]
        assert migrated.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        migrated.close()
