"""schema 迁移：v1 → v2（新增 audit_log），幂等可重放，数据不丢。

全部用内存库，不触发沙箱文件型 SQLite 的热日志问题。
"""

from __future__ import annotations

import sqlite3

from mapcreator.db import repo


def _memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _simulate_v1_old_db(conn: sqlite3.Connection) -> None:
    """用最新 schema 建库后，删掉 audit_log 并把 meta 降回 1，模拟 v1 老库。"""
    repo.init_schema(conn)
    conn.execute("DROP TABLE IF EXISTS audit_log")
    conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    conn.commit()
    assert repo.schema_version(conn) == 1
    cols = [row[1] for row in conn.execute("PRAGMA table_info(audit_log)")]
    assert cols == []


def test_migrate_v1_to_v2_creates_audit_log() -> None:
    conn = _memory_conn()
    try:
        _simulate_v1_old_db(conn)
        # 塞一行 relation，验证迁移不丢数据（relation NOT NULL 列少，便于直接插入）
        conn.execute(
            "INSERT INTO relation(id, kind, name) VALUES('rel.metro_line.a', 'metro_line', 'A线')"
        )
        conn.commit()
        relation_count = conn.execute("SELECT count(*) FROM relation").fetchone()[0]

        version = repo.migrate(conn)

        assert version == 2
        assert repo.schema_version(conn) == 2
        cols = [row[1] for row in conn.execute("PRAGMA table_info(audit_log)")]
        assert {
            "id",
            "ts",
            "entity_type",
            "entity_id",
            "action",
            "before",
            "after",
            "actor",
        } <= set(cols)
        assert conn.execute("SELECT count(*) FROM relation").fetchone()[0] == relation_count
    finally:
        conn.close()


def test_migrate_is_idempotent() -> None:
    conn = _memory_conn()
    try:
        _simulate_v1_old_db(conn)
        assert repo.migrate(conn) == 2
        # 再跑一次：不报错、不重复建、版本不变
        assert repo.migrate(conn) == 2
        assert repo.schema_version(conn) == 2
        # audit_log 仍只有一份列
        cols = [row[1] for row in conn.execute("PRAGMA table_info(audit_log)")]
        assert cols.count("id") == 1
    finally:
        conn.close()


def test_migrate_noop_when_already_current() -> None:
    conn = _memory_conn()
    try:
        repo.init_schema(conn)  # 新库直接是 v2
        assert repo.schema_version(conn) == 2
        # migrate 不应改动版本、不报错
        assert repo.migrate(conn) == 2
    finally:
        conn.close()
