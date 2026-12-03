"""relation 写端点；只由 create_app 在编辑模式注册（只读 GET 见 routes.py）。

relation 表无 revision / deleted_at（docs/DATA_SPEC.md §4）：
- PATCH 为直接覆盖（无乐观锁 409）；
- DELETE 为物理删除（ON DELETE CASCADE 清成员），审计由 db.repo 同事务写入。
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from typing import Annotated, Any

from fastapi import Body, FastAPI
from pydantic import ValidationError

from ..db import repo
from ..errors import DataValidationError
from ..models import Relation
from .edit_routes import _http, _internal
from .editing import EditStore

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def register_relation_write_routes(app: FastAPI, *, store: EditStore) -> None:
    """注册 relation 写端点；未开启编辑模式时不会被调用（路径保持 404）。"""
    kinds = set(store.config.kinds)

    @app.post("/api/relations")
    def create_relation(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        try:
            with closing(repo.connect(store.db_path)) as conn:
                relation_id = _resolve_id(conn, payload)
                relation = _parse(payload, relation_id=relation_id)
                saved = repo.create_relation(conn, relation, kinds=kinds)
            return {"relation": saved.model_dump(mode="json")}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.patch("/api/relations/{relation_id}")
    def update_relation(
        relation_id: str, payload: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        try:
            with closing(repo.connect(store.db_path)) as conn:
                current = repo.get_relation(conn, relation_id)
                if current is None:
                    raise _not_found(relation_id)
                merged = current.model_dump(mode="json")
                merged.update({key: value for key, value in payload.items() if key != "id"})
                relation = _parse(merged, relation_id=relation_id)
                saved = repo.update_relation(conn, relation, kinds=kinds)
            return {"relation": saved.model_dump(mode="json")}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.delete("/api/relations/{relation_id}")
    def delete_relation(relation_id: str) -> dict[str, Any]:
        try:
            with closing(repo.connect(store.db_path)) as conn:
                repo.delete_relation(conn, relation_id)
            return {"ok": True, "id": relation_id}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc


def _resolve_id(conn: sqlite3.Connection, payload: dict[str, Any]) -> str:
    """客户端指定 id 则沿用；否则按 `rel.<kind>.<slug>` 生成并保证唯一。"""
    provided = payload.get("id")
    if isinstance(provided, str) and provided:
        return provided
    kind = str(payload.get("kind") or "")
    name = str(payload.get("name") or "")
    if not kind:
        raise DataValidationError(
            code="RELATION_KIND_REQUIRED",
            message="创建 relation 必须提供 kind",
            remediation="提交 {kind, name, members}",
        )
    base = f"rel.{kind}.{_slugify(name)}"
    candidate = base
    index = 2
    while repo.get_relation(conn, candidate, include_members=False) is not None:
        candidate = f"{base}_{index}"
        index += 1
    return candidate


def _slugify(text: str) -> str:
    slug = _SLUG_RE.sub("_", text.strip().lower()).strip("_")
    return slug or "item"


def _parse(payload: dict[str, Any], *, relation_id: str) -> Relation:
    body = {key: value for key, value in payload.items() if key != "id"}
    body["id"] = relation_id
    try:
        return Relation.model_validate(body)
    except ValidationError as exc:
        issues = [
            {
                "loc": ".".join(str(part) for part in err["loc"]),
                "msg": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors(include_url=False)
        ]
        first = issues[0] if issues else {"loc": "", "msg": "校验失败"}
        raise DataValidationError(
            code="SCHEMA_INVALID",
            message=f"{relation_id}:{first['loc']}: {first['msg']}",
            feature_id=relation_id,
            details={"issues": issues},
            remediation="按 docs/DATA_SPEC.md 修正 relation 的 kind / name / members",
        ) from exc


def _not_found(relation_id: str) -> DataValidationError:
    return DataValidationError(
        code="RELATION_NOT_FOUND",
        message=f"relation 不存在：{relation_id}",
        feature_id=relation_id,
        remediation="核对 id，或先 GET /api/relations 查看列表",
    )
