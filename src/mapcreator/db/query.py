"""只读 SQL：CLI `query` 与 `POST /api/query` 共用（TASK-0008）。

安全边界（ARCHITECTURE.md §10）：
- 只接受单条 `SELECT` / `WITH` 语句；
- 拒绝多语句与 `ATTACH`/`PRAGMA`/`VACUUM`/`REINDEX` 等可附带副作用的语句；
- 连接以 `mode=ro` + `query_only` 打开，即使校验失效也无法写入；
- 查询超时由 progress handler 中断，结果行数有上限。
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..errors import DataValidationError

MAX_ROWS = 1000
DEFAULT_TIMEOUT_MS = 2000

_LEADING = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(r"\b(attach|detach|pragma|vacuum|reindex)\b", re.IGNORECASE)


def validate_readonly_sql(sql: str) -> str:
    """校验并归一化 SQL（去掉结尾分号）；不合法时抛 `DataValidationError`。"""
    text = sql.strip()
    if not text:
        raise DataValidationError(
            code="SQL_EMPTY",
            message="SQL 不能为空",
            remediation="传入一条 SELECT 查询",
        )
    body = text[:-1].rstrip() if text.endswith(";") else text
    if ";" in body:
        raise DataValidationError(
            code="SQL_MULTI_STATEMENT",
            message="只允许单条 SQL 语句",
            remediation="把多条语句拆成多次调用",
        )
    if not _LEADING.match(body):
        raise DataValidationError(
            code="SQL_FORBIDDEN",
            message="只允许 SELECT 或 WITH 查询",
            remediation="只读接口拒绝写操作、DDL 与事务控制",
        )
    match = _FORBIDDEN.search(body)
    if match is not None:
        raise DataValidationError(
            code="SQL_FORBIDDEN",
            message=f"只读接口不允许 {match.group(0).upper()}",
            remediation="移除该关键字后重试",
        )
    return body


def run_readonly_sql(
    db_path: Path,
    sql: str,
    *,
    limit: int = 100,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """执行只读查询，返回 `{columns, items, total, truncated}`。

    结果按 `limit` 截断；`truncated=True` 表示还有更多行。
    """
    statement = validate_readonly_sql(sql)
    if not 1 <= limit <= MAX_ROWS:
        raise DataValidationError(
            code="LIMIT_INVALID",
            message=f"limit 必须在 1..{MAX_ROWS}：{limit}",
            remediation="调整 limit 后重试",
        )
    if not db_path.is_file():
        raise DataValidationError(
            code="DB_MISSING",
            message=f"标注库不存在：{db_path}",
            path=db_path,
            remediation="先运行 `uv run mapcreator annotations import` 建库",
        )

    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only = ON")
        deadline = time.monotonic() + timeout_ms / 1000
        conn.set_progress_handler(
            lambda: 1 if time.monotonic() > deadline else 0,
            10_000,
        )
        try:
            cursor = conn.execute(statement)
            columns = [item[0] for item in cursor.description or ()]
            rows = cursor.fetchmany(limit + 1) if columns else []
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc).lower():
                raise DataValidationError(
                    code="SQL_TIMEOUT",
                    message=f"查询超过 {timeout_ms} ms 被中断",
                    remediation="缩小结果集或加更严格的 WHERE 条件",
                ) from exc
            raise DataValidationError(
                code="SQL_INVALID",
                message=f"SQL 执行失败：{exc}",
                remediation="检查表名、列名与语法",
            ) from exc
    finally:
        conn.close()

    truncated = len(rows) > limit
    items = [dict(zip(columns, row, strict=True)) for row in rows[:limit]]
    return {"columns": columns, "items": items, "total": len(items), "truncated": truncated}
