"""编辑端点；只由 create_app 在显式开启编辑模式时注册。"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException

from ..errors import DataValidationError
from .editing import EditStore


def register_edit_routes(app: FastAPI, *, store: EditStore) -> None:
    """注册编辑读写集合；未调用本函数时所有路径保持 404。"""

    @app.get("/api/annotations")
    def list_annotations() -> dict[str, Any]:
        try:
            return store.list_payload()
        except DataValidationError as exc:
            raise _http(exc) from exc
        except sqlite3.Error as exc:
            raise _db_unreadable(exc) from exc

    @app.post("/api/annotations")
    def create_annotation(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        try:
            return store.save_annotation(payload, create=True)
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.patch("/api/annotations/{annotation_id}")
    def patch_annotation(
        annotation_id: str, payload: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        try:
            return store.save_annotation(payload, annotation_id=annotation_id)
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.delete("/api/annotations/{annotation_id}")
    def delete_annotation(
        annotation_id: str,
        payload: Annotated[dict[str, Any], Body()],
        restore: bool = False,
    ) -> dict[str, Any]:
        try:
            revision = _revision(payload)
            saved = store.delete_annotation(annotation_id, revision, restore=restore)
            return {"annotation": saved.model_dump(mode="json")}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.post("/api/geometry")
    def save_geometry(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        try:
            feature = store.parse_geometry(payload)
            saved = store.save_geometry(feature)
            return {"geometry": saved.model_dump(mode="json")}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc

    @app.delete("/api/geometry/{geometry_id}")
    def delete_geometry(geometry_id: str, cascade: bool = False) -> dict[str, Any]:
        try:
            store.delete_geometry(geometry_id, cascade=cascade)
            return {"ok": True, "id": geometry_id, "cascade": cascade}
        except DataValidationError as exc:
            raise _http(exc) from exc
        except (sqlite3.Error, OSError) as exc:
            raise _internal(exc) from exc


def _revision(payload: dict[str, Any]) -> int:
    revision = payload.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise DataValidationError(
            code="REVISION_REQUIRED",
            message="删除或恢复必须带正整数 revision",
            remediation="先读取最新标注详情，再提交其 revision",
        )
    return revision


def _http(exc: DataValidationError) -> HTTPException:
    if exc.code == "REVISION_CONFLICT" or exc.code in {
        "DUPLICATE_ANNOTATION_ID",
        "DUPLICATE_FEATURE_ID",
        "GEOMETRY_REFERENCED",
        "RELATION_ALREADY_EXISTS",
    }:
        status = 409
    elif exc.code in {"ANNOTATION_NOT_FOUND", "GEOMETRY_NOT_FOUND", "RELATION_NOT_FOUND"}:
        status = 404
    elif exc.code in {"DB_MISSING", "DB_UNREADABLE"}:
        status = 503
    else:
        status = 400
    return HTTPException(status_code=status, detail=exc.to_dict())


def _db_unreadable(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "DB_UNREADABLE",
            "message": f"编辑库读取失败：{exc}",
            "path": None,
            "feature_id": None,
            "details": {},
            "remediation": "检查数据库是否损坏；必要时重新播种临时库",
        },
    )


def _internal(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=500,
        detail={
            "code": "EDIT_WRITE_FAILED",
            "message": f"编辑写入失败：{exc}",
            "path": None,
            "feature_id": None,
            "details": {},
            "remediation": "检查目标库与几何目录的权限和磁盘状态后重试",
        },
    )
