"""TASK-0008：只读 SQL 的校验、执行与 CLI。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mapcreator.cli import app
from mapcreator.db import repo
from mapcreator.errors import DataValidationError
from mapcreator.models import Annotation, AnnotationName

runner = CliRunner()


@pytest.fixture()
def db_path(tmp_path: Path) -> Iterator[Path]:
    """两条标注的只读测试库（DELETE journal，便于只读连接）。"""
    path = tmp_path / "annotations.db"
    conn = repo.connect(path, journal_mode="DELETE")
    try:
        repo.init_schema(conn, world_id="aetheria", default_lang="zh")
        repo.upsert_annotation(
            conn,
            Annotation(
                id="anno.city.silverrun",
                kind="city",
                lon=12.0,
                lat=8.5,
                rank=2,
                names=[
                    AnnotationName(lang="zh", name="银流城", is_primary=True),
                    AnnotationName(lang="en", name="Silverrun"),
                ],
            ),
        )
        repo.upsert_annotation(
            conn,
            Annotation(
                id="anno.city.emberhold",
                kind="city",
                lon=13.6,
                lat=9.2,
                rank=1,
                names=[AnnotationName(lang="zh", name="烬堡", is_primary=True)],
            ),
        )
    finally:
        conn.close()
    yield path


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "  select id from annotation  ",
        "WITH x AS (SELECT 1 AS n) SELECT n FROM x",
        "SELECT id FROM annotation;",
    ],
)
def test_validate_accepts_select(sql: str) -> None:
    assert repo.validate_readonly_sql(sql)


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("", "SQL_EMPTY"),
        ("   ", "SQL_EMPTY"),
        ("UPDATE annotation SET rank = 1", "SQL_FORBIDDEN"),
        ("DELETE FROM annotation", "SQL_FORBIDDEN"),
        ("DROP TABLE annotation", "SQL_FORBIDDEN"),
        ("PRAGMA table_info('annotation')", "SQL_FORBIDDEN"),
        ("ATTACH DATABASE 'x.db' AS x", "SQL_FORBIDDEN"),
        ("SELECT 1; SELECT 2", "SQL_MULTI_STATEMENT"),
    ],
)
def test_validate_rejects(sql: str, code: str) -> None:
    with pytest.raises(DataValidationError) as excinfo:
        repo.validate_readonly_sql(sql)
    assert excinfo.value.code == code


def test_run_readonly_sql_returns_rows(db_path: Path) -> None:
    result = repo.run_readonly_sql(db_path, "SELECT id, rank FROM annotation ORDER BY rank")
    assert result["columns"] == ["id", "rank"]
    assert result["total"] == 2
    assert result["truncated"] is False
    assert result["items"][0] == {"id": "anno.city.emberhold", "rank": 1}


def test_run_readonly_sql_truncates(db_path: Path) -> None:
    result = repo.run_readonly_sql(db_path, "SELECT id FROM annotation ORDER BY id", limit=1)
    assert result["total"] == 1
    assert result["truncated"] is True


def test_run_readonly_sql_rejects_write(db_path: Path) -> None:
    with pytest.raises(DataValidationError) as excinfo:
        repo.run_readonly_sql(db_path, "DELETE FROM annotation")
    assert excinfo.value.code == "SQL_FORBIDDEN"

    with pytest.raises(DataValidationError) as invalid:
        repo.run_readonly_sql(db_path, "SELECT * FROM no_such_table")
    assert invalid.value.code == "SQL_INVALID"


def test_run_readonly_sql_requires_database(tmp_path: Path) -> None:
    with pytest.raises(DataValidationError) as excinfo:
        repo.run_readonly_sql(tmp_path / "absent.db", "SELECT 1")
    assert excinfo.value.code == "DB_MISSING"


def test_run_readonly_sql_limit_range(db_path: Path) -> None:
    with pytest.raises(DataValidationError) as excinfo:
        repo.run_readonly_sql(db_path, "SELECT 1", limit=0)
    assert excinfo.value.code == "LIMIT_INVALID"
    assert repo.MAX_ROWS == 1000


def test_cli_query_json(db_path: Path) -> None:
    result = runner.invoke(
        app,
        ["query", "--sql", "SELECT id FROM annotation ORDER BY id", "--db", str(db_path), "--json"],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["command"] == "query"
    assert [row["id"] for row in payload["items"]] == [
        "anno.city.emberhold",
        "anno.city.silverrun",
    ]


def test_cli_query_rejects_write(db_path: Path) -> None:
    result = runner.invoke(
        app,
        ["query", "--sql", "UPDATE annotation SET rank = 1", "--db", str(db_path), "--json"],
    )
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["errors"][0]["code"] == "SQL_FORBIDDEN"


def test_readonly_connection_is_actually_readonly(db_path: Path) -> None:
    """即使绕过语句校验，只读连接也写不进去。"""
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("UPDATE annotation SET rank = 1")
    finally:
        conn.close()
