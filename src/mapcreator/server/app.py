"""FastAPI 应用装配与运行模式开关。

模式：只读（默认）/ 编辑（--enable-edit）/ 只读 SQL（--enable-sql）/ dev（--dev）。
安全：默认只绑 127.0.0.1；编辑/SQL 端点未开启时不注册。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException

from .. import __version__
from ..config import AppConfig, load_config
from . import static
from .edit_routes import register_edit_routes
from .editing import EditStore, assert_build_matches_db
from .relation_routes import register_relation_write_routes
from .routes import register_routes


def create_app(
    *,
    enable_edit: bool = False,
    editable: bool = False,
    enable_sql: bool = False,
    dev: bool = False,
    root: Path | None = None,
    data_root: Path | None = None,
    build_dir: Path | None = None,
    web_dist: Path | None = None,
    db_path: Path | None = None,
) -> FastAPI:
    """构建应用实例（不在导入期创建全局 app）。"""
    config = load_config(root)
    app = FastAPI(
        title="MapCreator",
        version=__version__,
        docs_url="/api/docs" if dev else None,
        redoc_url=None,
    )
    resolved_build = build_dir or config.root / "build"
    resolved_data = (data_root or config.root / "world").resolve()
    if db_path is not None:
        resolved_db = db_path
    elif editable:
        resolved_db = _editor_db_path(config, resolved_data)
    else:
        resolved_db = resolved_data / "annotations.db"
    register_routes(
        app,
        config=config,
        build_dir=resolved_build,
        db_path=resolved_db,
        enable_edit=enable_edit or editable,
        enable_sql=enable_sql,
    )
    if enable_edit or editable:
        store = EditStore(
            config=config,
            db_path=resolved_db,
            build_dir=resolved_build,
            editable=editable,
            data_root=resolved_data,
        )
        store.prepare()
        store.assert_matches_build()
        app.state.edit_store = store
        register_edit_routes(app, store=store)
        register_relation_write_routes(app, store=store)
    else:
        assert_build_matches_db(config=config, build_dir=resolved_build, db_path=resolved_db)

        @app.api_route(
            "/api/{path:path}", methods=["POST", "PATCH", "DELETE"], include_in_schema=False
        )
        def disabled_write(path: str) -> None:
            raise HTTPException(
                status_code=404, detail={"code": "NOT_FOUND", "message": "Not Found"}
            )

    static.mount(
        app,
        web_dist=web_dist or config.root / "web" / "dist",
        build_dir=resolved_build,
    )
    return app


def _editor_db_path(config: AppConfig, data_root: Path) -> Path:
    """临时库按世界隔离；默认世界保持 var/editor-test/annotations.db。"""
    base = config.root / "var" / "editor-test"
    if data_root == (config.root / "world").resolve():
        return base / "annotations.db"
    return base / data_root.name / "annotations.db"


def run(host: str, port: int, **options: Any) -> None:
    """启动 uvicorn（单 worker，默认仅本机）。"""
    import uvicorn

    uvicorn.run(create_app(**options), host=host, port=port, log_level="info")
