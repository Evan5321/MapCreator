"""API 端点（契约见 docs/ARCHITECTURE.md §6）。

只读端点：`/api/health`、`/api/world`、`/api/data/{band}`、`/api/annotations/{id}`、
`/api/search`；`/api/query` 仅在 `--enable-sql` 时注册。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

from .. import __version__
from ..build import manifest as manifest_mod
from ..config import AppConfig
from ..data.annotations import read_attrs_schema
from ..db import repo
from ..errors import DataValidationError, MapCreatorError
from . import live_data
from .editing import EditStore


def register_routes(
    app: FastAPI,
    *,
    config: AppConfig,
    build_dir: Path,
    db_path: Path,
    enable_edit: bool,
    enable_sql: bool,
) -> None:
    """注册只读端点；写端点未开启时保持 404。"""
    band_names = [band.name for band in config.bands]

    def edit_store() -> EditStore | None:
        return getattr(app.state, "edit_store", None)

    @app.get("/map/unified.geojson")
    def unified_geojson() -> Response:
        store = edit_store()
        if store is not None:
            return JSONResponse(
                live_data.unified_geojson(config, store),
                headers=live_data.NO_STORE,
            )
        path = build_dir / "unified.geojson"
        if not path.is_file():
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "BUILD_MISSING",
                    "message": "构建产物缺失：unified.geojson",
                    "remediation": "运行 `mapcreator build`",
                },
            )
        return FileResponse(path)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": __version__,
            "build_id": _build_id(build_dir),
            "edit": enable_edit,
            "sql": enable_sql,
        }

    @app.get("/api/world")
    def world() -> dict[str, Any]:
        manifest = _manifest(build_dir)
        return {
            "world": {
                "id": config.world.id,
                "name": config.world.name,
                "default_lang": config.world.default_lang,
                "languages": list(config.world.languages),
            },
            "bounds": manifest["bounds"],
            "bands": [
                {
                    "name": band.name,
                    "min_zoom": band.min_zoom,
                    "max_zoom": band.max_zoom,
                }
                for band in config.bands
            ],
            "kinds": {
                name: {
                    "label_mode": kind.label_mode,
                    "rank": kind.default_rank,
                    "min_zoom": kind.default_min_zoom,
                    "max_zoom": kind.default_max_zoom,
                    "icon": kind.icon,
                    "color": config.palette.label_tokens[kind.color_token].color,
                    "attrs_schema": read_attrs_schema(config.root / kind.attrs_schema)
                    if kind.attrs_schema
                    else None,
                }
                for name, kind in sorted(config.kinds.items())
            },
            "typography": {
                str(rank): list(sizes)
                for rank, sizes in sorted(
                    {
                        1: config.palette.typography.rank1,
                        2: config.palette.typography.rank2,
                        3: config.palette.typography.rank3,
                        4: config.palette.typography.rank4,
                        5: config.palette.typography.rank5,
                    }.items()
                )
            },
            "build_id": manifest["build_version"],
        }

    @app.get("/api/data/{band}")
    def band_data(band: str) -> Response:
        if band not in band_names:
            raise HTTPException(
                status_code=404,
                detail={"code": "BAND_UNKNOWN", "message": f"未知缩放带：{band}"},
            )
        store = edit_store()
        if store is not None:
            return JSONResponse(
                live_data.labels_geojson(config, store, band),
                headers=live_data.NO_STORE,
            )
        path = build_dir / "data" / f"labels.{band}.geojson"
        if not path.is_file():
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "BAND_NOT_BUILT",
                    "message": f"分片未生成：{path.name}",
                    "remediation": "运行 `mapcreator build`",
                },
            )
        return FileResponse(path, media_type="application/geo+json")

    @app.get("/api/annotations/{annotation_id}")
    def annotation_detail(annotation_id: str) -> dict[str, Any]:
        """标注详情（名称 + attrs + 有效 zoom + 所属 relation）。名称只从 SQLite 读（D-016）。"""
        with _db_session(db_path) as conn:
            annotation = repo.get_annotation(conn, annotation_id)
            relations = (
                repo.get_relations_for_member(conn, annotation_id)
                if annotation is not None
                else []
            )
        if annotation is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "ANNOTATION_NOT_FOUND",
                    "message": f"标注不存在或已删除：{annotation_id}",
                    "feature_id": annotation_id,
                    "remediation": "核对 ID 是否来自 /api/data/{band} 的 feature.id",
                },
            )
        kind = config.kinds.get(annotation.kind)
        min_zoom = annotation.min_zoom
        max_zoom = annotation.max_zoom
        if kind is not None:
            if min_zoom is None:
                min_zoom = kind.default_min_zoom
            if max_zoom is None:
                max_zoom = kind.default_max_zoom
        primary = annotation.primary_name
        return {
            "id": annotation.id,
            "kind": annotation.kind,
            "lon": annotation.lon,
            "lat": annotation.lat,
            "rank": annotation.rank,
            "label_mode": annotation.label_mode,
            "min_zoom": min_zoom,
            "max_zoom": max_zoom,
            "icon": annotation.icon,
            "description": annotation.description,
            "attrs": annotation.attrs,
            "parent_id": annotation.parent_id,
            "geometry_id": annotation.geometry_id,
            "revision": annotation.revision,
            "names": [name.model_dump() for name in annotation.names],
            "primary_name": primary.name if primary is not None else None,
            "relations": relations,
            "default_lang": config.world.default_lang,
            "color": config.palette.label_tokens[kind.color_token].color
            if kind is not None
            else None,
        }

    @app.get("/api/relations")
    def list_relations() -> dict[str, Any]:
        """全部 relation（只读与编辑模式均可用）；成员按 seq 升序。"""
        with _db_session(db_path) as conn:
            try:
                relations = repo.list_relations(conn)
            except DataValidationError as exc:
                raise HTTPException(status_code=400, detail=exc.to_dict()) from exc
        return {
            "items": [relation.model_dump(mode="json") for relation in relations],
            "total": len(relations),
        }

    @app.get("/api/relations/{relation_id}")
    def relation_detail(relation_id: str) -> dict[str, Any]:
        with _db_session(db_path) as conn:
            relation = repo.get_relation(conn, relation_id)
        if relation is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "RELATION_NOT_FOUND",
                    "message": f"relation 不存在：{relation_id}",
                    "feature_id": relation_id,
                    "remediation": "核对 id，或先 GET /api/relations 查看列表",
                },
            )
        return {"relation": relation.model_dump(mode="json")}

    @app.get("/api/search")
    def search_annotations(
        q: str = "",
        lang: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """名称/别名/描述搜索：>=3 字符走 FTS trigram，1-2 字符回退 LIKE（D-017）。"""
        text = q.strip()
        if not text:
            return {"items": [], "total": 0}
        with _db_session(db_path) as conn:
            try:
                rows = repo.search(conn, text, lang=lang, limit=limit)
            except DataValidationError as exc:
                raise HTTPException(status_code=400, detail=exc.to_dict()) from exc
        items = [_search_item(config, row) for row in rows]
        return {"items": items, "total": len(items)}

    @app.post("/api/query")
    def readonly_query(payload: dict[str, Any]) -> dict[str, Any]:
        """只读 SQL（仅 `--enable-sql`）：单条 SELECT/WITH，超时与行数受限。"""
        if not enable_sql:
            # 未开启时与其它未注册端点一致，返回 404 而不是暴露能力。
            raise HTTPException(
                status_code=404, detail={"code": "NOT_FOUND", "message": "Not Found"}
            )
        sql = payload.get("sql")
        if not isinstance(sql, str):
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "SQL_INVALID",
                    "message": "请求体需要字符串字段 sql",
                    "remediation": '提交 {"sql": "SELECT ..."}',
                },
            )
        limit = payload.get("limit", 100)
        if not isinstance(limit, int) or isinstance(limit, bool):
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "LIMIT_INVALID",
                    "message": "limit 必须是整数",
                    "remediation": f"取值 1..{repo.MAX_ROWS}",
                },
            )
        try:
            return repo.run_readonly_sql(db_path, sql, limit=limit)
        except DataValidationError as exc:
            status = 503 if exc.code == "DB_MISSING" else 400
            raise HTTPException(status_code=status, detail=exc.to_dict()) from exc


@contextmanager
def _db_session(db_path: Path) -> Iterator[sqlite3.Connection]:
    """打开只读库连接，统一映射 503 错误（缺失 / 损坏）。"""
    if not db_path.is_file():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "DB_MISSING",
                "message": f"标注库不存在：{db_path}",
                "path": str(db_path),
                "remediation": "先运行 `uv run mapcreator annotations import` 建库",
            },
        )
    try:
        with closing(repo.connect(db_path)) as conn:
            yield conn
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "DB_UNREADABLE",
                "message": f"标注库读取失败：{exc}",
                "path": str(db_path),
                "remediation": "检查数据库是否损坏；必要时从 world/annotations.sql 重建",
            },
        ) from exc


def _search_item(config: AppConfig, row: dict[str, Any]) -> dict[str, Any]:
    """补上 kind 默认 zoom 与颜色（库里 NULL 时回填，不写库）。"""
    kind = config.kinds.get(row["kind"])
    min_zoom = row["min_zoom"]
    max_zoom = row["max_zoom"]
    if kind is not None:
        if min_zoom is None:
            min_zoom = kind.default_min_zoom
        if max_zoom is None:
            max_zoom = kind.default_max_zoom
    return {
        "id": row["id"],
        "kind": row["kind"],
        "rank": row["rank"],
        "lon": row["lon"],
        "lat": row["lat"],
        "min_zoom": min_zoom,
        "max_zoom": max_zoom,
        "name": row["name"],
        "lang": row["lang"],
        "color": config.palette.label_tokens[kind.color_token].color if kind is not None else None,
    }


def _build_id(build_dir: Path) -> str | None:
    try:
        value = manifest_mod.read(build_dir / "manifest.json")["build_version"]
    except MapCreatorError:
        return None
    return value if isinstance(value, str) else None


def _manifest(build_dir: Path) -> dict[str, Any]:
    try:
        return manifest_mod.read(build_dir / "manifest.json")
    except MapCreatorError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": exc.code,
                "message": "构建产物缺失，无法提供地图数据",
                "remediation": "先运行 `uv run mapcreator build`",
            },
        ) from exc
