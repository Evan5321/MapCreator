"""审计日志：只追加，记录实体变更的 before/after JSON 快照。

调用方负责在同一事务内调用本函数（``conn`` 已处于 ``BEGIN`` 之后），
与被审计的写操作原子提交。创建时 ``before=None``，删除时 ``after=None``。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def append_audit(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    action: str,
    *,
    before: Any = None,
    after: Any = None,
    actor: str = "local",
) -> None:
    """追加一条审计记录；``before``/``after`` 为任意可 JSON 序列化对象或 ``None``。"""
    ts = datetime.now(UTC).isoformat(timespec="seconds")
    before_json = (
        json.dumps(before, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if before is not None
        else None
    )
    after_json = (
        json.dumps(after, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if after is not None
        else None
    )
    conn.execute(
        "INSERT INTO audit_log(ts, entity_type, entity_id, action, before, after, actor)"
        " VALUES(?,?,?,?,?,?,?)",
        (ts, entity_type, entity_id, action, before_json, after_json, actor),
    )


def list_audit(
    conn: sqlite3.Connection,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """读取审计记录（按 id 倒序），供查询/调试；不传过滤则取最近 ``limit`` 条。"""
    clauses: list[str] = []
    params: list[Any] = []
    if entity_type is not None:
        clauses.append("entity_type = ?")
        params.append(entity_type)
    if entity_id is not None:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT id, ts, entity_type, entity_id, action, before, after, actor"
        f" FROM audit_log{where} ORDER BY id DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    return [dict(row) for row in rows]
