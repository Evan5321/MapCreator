"""编辑模式的唯一服务端写路径：标注入库，线面几何按图层原子写回。"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from shapely.geometry import shape

from ..build import manifest as manifest_mod
from ..config import AppConfig
from ..data.annotations import load_export, read_attrs_schema, validate_attrs
from ..data.geometry import (
    LAYER_KINDS,
    LAYER_PROPERTIES,
    dump_layer,
    iter_points,
    load_layer,
    normalize,
    validate_geometry,
)
from ..data.world import load_features, load_world
from ..db import repo
from ..errors import DataValidationError, MapCreatorError, data_error_from
from ..models import Annotation, GeometryFeature


class EditStore:
    """编辑存储；临时模式先播种，且路径被限制在项目 var/ 内。"""

    def __init__(
        self,
        *,
        config: AppConfig,
        db_path: Path,
        build_dir: Path,
        editable: bool = False,
        data_root: Path | None = None,
    ) -> None:
        self.config = config
        self.db_path = db_path.resolve()
        self.build_dir = build_dir
        self.editable = editable
        self.data_root = self.db_path.parent
        self.geometry_root = self.data_root / "geometry"
        self.source_root = (data_root or config.root / "world").resolve()
        self.document = load_world(self.source_root)

    def prepare(self) -> None:
        """临时库跨重启保留；构建版本变化时按当前构建重建，避免混入旧世界数据。"""
        if not self.editable:
            return
        var_root = (self.config.root / "var").resolve()
        in_var = self.db_path.is_relative_to(var_root) or any(
            part.name == "var" for part in self.db_path.parents
        )
        if not in_var or self.db_path == (self.source_root / "annotations.db").resolve():
            raise DataValidationError(
                code="EDITOR_DB_OUTSIDE_VAR",
                message=f"临时编辑库必须位于 var/：{self.db_path}",
                path=self.db_path,
                remediation="使用 --editor-db var/editor-test/annotations.db",
            )
        self.data_root.mkdir(parents=True, exist_ok=True)
        exported = self.build_dir / "annotations.export.json"
        version = self._seed_version()
        reset = False
        with closing(repo.connect(self.db_path)) as conn:
            repo.init_schema(
                conn, world_id=self.config.world.id, default_lang=self.config.world.default_lang
            )
            current = repo.get_meta(conn, "editor_seed_version")
            reset = current is not None and current != version and exported.is_file()
            if reset:
                conn.execute("DELETE FROM annotation")
                conn.commit()
            if exported.is_file():
                existing = {item.id for item in repo.all_annotations(conn, include_deleted=True)}
                for annotation in load_export(exported):
                    if annotation.id not in existing:
                        repo.upsert_annotation(conn, annotation)
                conn.execute(
                    """INSERT INTO meta(key, value) VALUES('editor_seed_version', ?)
                       ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                    (version,),
                )
                conn.commit()
        has_geometry = any(
            (self.geometry_root / f"{layer.id}.geojson").is_file() for layer in self.document.layers
        )
        if reset or not has_geometry:
            self._seed_geometry()

    def assert_matches_build(self) -> None:
        """正式库与构建完全无交集时拒绝启动；临时库允许编辑后与构建不同。"""
        if self.editable:
            return
        assert_build_matches_db(config=self.config, build_dir=self.build_dir, db_path=self.db_path)

    def _seed_version(self) -> str:
        """播种来源标识：优先构建版本，缺失时退化为导出文件内容哈希。"""
        try:
            payload = manifest_mod.read(self.build_dir / "manifest.json")
            version = payload.get("build_version")
            if isinstance(version, str) and version:
                return version
        except MapCreatorError:
            pass
        exported = self.build_dir / "annotations.export.json"
        if exported.is_file():
            return "sha256:" + hashlib.sha256(exported.read_bytes()).hexdigest()
        return "none"

    def list_payload(self) -> dict[str, Any]:
        """进入编辑模式时返回全部可改标注及其线面几何。"""
        with closing(self._connect()) as conn:
            annotations = repo.all_annotations(conn)
        features = [feature for layer in self._layers().values() for feature in layer]
        return {
            "annotations": [item.model_dump(mode="json") for item in annotations],
            "geometry": {
                "type": "FeatureCollection",
                "features": [item.model_dump(mode="json") for item in features],
            },
        }

    def browse_data(self) -> dict[str, Any]:
        """浏览态实时数据：全部标注（含已软删过滤）与按图层分组的几何。"""
        with closing(self._connect()) as conn:
            annotations = repo.all_annotations(conn)
        return {"annotations": annotations, "layers": self._layers()}

    def save_annotation(
        self, payload: dict[str, Any], *, annotation_id: str | None = None, create: bool = False
    ) -> dict[str, Any]:
        """创建或修改标注；PATCH 支持部分字段，revision 是并发令牌。"""
        body = dict(payload)
        geometry_payload = body.pop("geometry", None)
        if "revision" not in body:
            raise _error("REVISION_REQUIRED", "写接口必须带 revision", annotation_id)
        with closing(self._connect()) as conn:
            current = repo.get_annotation(conn, annotation_id or "", include_deleted=True)
            if create and current is not None:
                raise _error("DUPLICATE_ANNOTATION_ID", f"标注已存在：{current.id}", current.id)
            if not create and current is None:
                raise _error("ANNOTATION_NOT_FOUND", f"标注不存在：{annotation_id}", annotation_id)
            if current is not None and not create:
                merged = current.model_dump(mode="json")
                merged.update(body)
                body = merged
            if annotation_id is not None:
                if "id" in body and body["id"] != annotation_id:
                    raise _error("ID_IMMUTABLE", "路径与载荷的标注 ID 不一致", annotation_id)
                body["id"] = annotation_id
            feature = self.parse_geometry(geometry_payload) if geometry_payload else None
            if feature is not None and body.get("geometry_id") is None:
                body["geometry_id"] = feature.id
            body["updated_at"] = None
            body["deleted_at"] = None
            annotation = self._parse_annotation(body)
            self._validate_annotation(conn, annotation, feature)
            if feature is not None:
                self.save_geometry(feature)
            saved = repo.upsert_annotation(conn, annotation)
        result: dict[str, Any] = {"annotation": saved.model_dump(mode="json")}
        if feature is not None:
            result["geometry"] = feature.model_dump(mode="json")
        return result

    def delete_annotation(self, annotation_id: str, revision: int, *, restore: bool) -> Annotation:
        """软删除或恢复；级联删除的几何在恢复标注时一并还原。"""
        with closing(self._connect()) as conn:
            if restore:
                repo.restore(conn, annotation_id, revision=revision)
            else:
                repo.soft_delete(conn, annotation_id, revision=revision)
            saved = repo.get_annotation(conn, annotation_id, include_deleted=True)
            assert saved is not None
        if restore and saved.geometry_id and self._find_geometry(saved.geometry_id) is None:
            trashed = self._read_trash(saved.geometry_id)
            if trashed is not None:
                self.save_geometry(trashed)
        return saved

    def save_geometry(self, feature: GeometryFeature) -> GeometryFeature:
        """按 kind 定位唯一图层，完整校验后替换或追加要素。"""
        layer_id, path = self._layer_for(feature)
        features = load_layer(
            path,
            allowed=LAYER_KINDS[layer_id],
            geometry_types=frozenset(self._layer(layer_id).geometry),
            allowed_properties=LAYER_PROPERTIES[layer_id],
        )
        for other_id, items in self._layers().items():
            if other_id != layer_id and any(item.id == feature.id for item in items):
                raise _error(
                    "DUPLICATE_FEATURE_ID", f"几何 ID 已在 {other_id}：{feature.id}", feature.id
                )
        features = [item for item in features if item.id != feature.id] + [feature]
        dump_layer(path, features)
        return feature

    def delete_geometry(self, geometry_id: str, *, cascade: bool) -> None:
        """删除几何；有引用时默认 409，显式 cascade 才软删引用标注。"""
        found = self._find_geometry(geometry_id)
        if found is None:
            raise _error("GEOMETRY_NOT_FOUND", f"几何不存在：{geometry_id}", geometry_id)
        layer_id, _, feature = found
        with closing(self._connect()) as conn:
            references = [a for a in repo.all_annotations(conn) if a.geometry_id == geometry_id]
            if references and not cascade:
                raise DataValidationError(
                    code="GEOMETRY_REFERENCED",
                    message=f"几何仍被 {len(references)} 个标注引用：{geometry_id}",
                    feature_id=geometry_id,
                    details={"references": [_reference(a) for a in references]},
                    remediation="先解除引用，或显式使用 ?cascade=true",
                )
            for annotation in references:
                repo.soft_delete(conn, annotation.id, revision=annotation.revision)
        self._write_trash(feature)
        layer = self.document.layers[[item.id for item in self.document.layers].index(layer_id)]
        path = self.data_root / layer.file
        features = load_layer(path, allowed=LAYER_KINDS[layer_id])
        dump_layer(path, [item for item in features if item.id != geometry_id])

    def _validate_annotation(
        self, conn: sqlite3.Connection, annotation: Annotation, feature: GeometryFeature | None
    ) -> None:
        if annotation.kind not in self.config.kinds:
            raise _error("KIND_NOT_REGISTERED", f"未注册的 kind：{annotation.kind}", annotation.id)
        kind = self.config.kinds[annotation.kind]
        if kind.attrs_schema:
            schema_path = self.config.root / kind.attrs_schema
            schema = read_attrs_schema(schema_path)
            if schema is not None:
                problems = validate_attrs(annotation.attrs, schema)
                if problems:
                    raise DataValidationError(
                        code="ATTRS_INVALID",
                        message="；".join(problems),
                        path=schema_path,
                        feature_id=annotation.id,
                        details={"problems": problems, "kind": annotation.kind},
                        remediation="按该 kind 的 attrs_schema 修正属性，或删除不合法的键",
                    )
        if feature is not None and feature.id != annotation.geometry_id:
            raise _error("GEOMETRY_ID_MISMATCH", "标注与几何的 ID 引用不一致", annotation.id)
        if (
            annotation.geometry_id
            and feature is None
            and self._find_geometry(annotation.geometry_id) is None
        ):
            raise _error(
                "GEOMETRY_NOT_FOUND", f"几何不存在：{annotation.geometry_id}", annotation.id
            )
        if annotation.parent_id and repo.get_annotation(conn, annotation.parent_id) is None:
            raise _error("PARENT_NOT_FOUND", f"父标注不存在：{annotation.parent_id}", annotation.id)

    def _connect(self) -> sqlite3.Connection:
        """正式库缺失时报 503，避免 SQLite 静默创建空库。"""
        if not self.db_path.is_file():
            raise DataValidationError(
                code="DB_MISSING",
                message=f"标注库不存在：{self.db_path}",
                path=self.db_path,
                remediation="先运行 `mapcreator annotations import`，或改用 `serve --editable`",
            )
        return repo.connect(self.db_path)

    def _layers(self) -> dict[str, list[GeometryFeature]]:
        return load_features(self.data_root, self.document)

    def _layer(self, layer_id: str) -> Any:
        return next(item for item in self.document.layers if item.id == layer_id)

    def _layer_for(self, feature: GeometryFeature) -> tuple[str, Path]:
        kind = feature.properties["kind"]
        if not isinstance(kind, str):
            raise _error("KIND_NOT_ALLOWED", "properties.kind 必须是字符串", feature.id)
        matches = [layer for layer, kinds in LAYER_KINDS.items() if kind in kinds]
        if not matches:
            raise _error("KIND_NOT_ALLOWED", f"几何 kind 无对应图层：{kind}", feature.id)
        layer_id = matches[0]
        layer = self._layer(layer_id)
        if feature.geometry_type not in layer.geometry:
            raise _error(
                "GEOMETRY_TYPE_NOT_ALLOWED",
                f"{layer_id} 不允许 {feature.geometry_type}",
                feature.id,
            )
        extra = set(feature.properties) - {"kind"} - LAYER_PROPERTIES[layer_id]
        if extra:
            raise _error("PROPERTY_NOT_ALLOWED", f"属性不在白名单：{sorted(extra)}", feature.id)
        problems = validate_geometry(feature)
        points = list(iter_points(feature))
        if shape(feature.geometry).is_empty or not points:
            problems.append("几何不能为空")
        if any(
            not math.isfinite(v) or abs(v) > (180 if i == 0 else 90)
            for p in points
            for i, v in enumerate(p)
        ):
            problems.append("坐标必须是有限数值，且经纬度不得越界")
        if problems:
            raise DataValidationError(
                code="GEOMETRY_INVALID",
                message="；".join(problems),
                feature_id=feature.id,
                remediation="修正几何拓扑、类型与坐标后重试",
            )
        normalized = normalize(feature)
        feature.geometry = normalized.geometry
        return layer_id, self.data_root / layer.file

    def _parse_annotation(self, body: dict[str, Any]) -> Annotation:
        try:
            return Annotation.model_validate(body)
        except ValidationError as exc:
            raise data_error_from(exc, path=self.db_path, feature_id=body.get("id")) from exc

    def parse_geometry(self, payload: Any) -> GeometryFeature:
        try:
            return GeometryFeature.model_validate(payload)
        except ValidationError as exc:
            raise data_error_from(exc, path=self.geometry_root) from exc

    def _find_geometry(self, geometry_id: str) -> tuple[str, Path, GeometryFeature] | None:
        for layer_id, features in self._layers().items():
            for feature in features:
                if feature.id == geometry_id:
                    return layer_id, self.data_root / self._layer(layer_id).file, feature
        return None

    def _seed_geometry(self) -> None:
        seeded: dict[str, list[GeometryFeature]] = {layer.id: [] for layer in self.document.layers}
        source = self.build_dir / "unified.geojson"
        if source.is_file():
            payload = json.loads(source.read_text(encoding="utf-8"))
            for raw in payload.get("features", []):
                if not str(raw.get("id", "")).startswith("geo."):
                    continue
                layer_id = raw.get("properties", {}).get("layer")
                if layer_id not in seeded:
                    continue
                properties = {
                    k: v
                    for k, v in raw["properties"].items()
                    if k == "kind" or k in LAYER_PROPERTIES[layer_id]
                }
                seeded[layer_id].append(
                    GeometryFeature.model_validate({**raw, "properties": properties})
                )
        else:
            seeded = load_features(self.source_root, self.document)
        for layer in self.document.layers:
            dump_layer(self.data_root / layer.file, seeded[layer.id])

    def _trash_path(self, geometry_id: str) -> Path:
        return self.geometry_root / ".deleted" / f"{geometry_id}.json"

    def _write_trash(self, feature: GeometryFeature) -> None:
        path = self._trash_path(feature.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(feature.model_dump(mode="json"), ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )

    def _read_trash(self, geometry_id: str) -> GeometryFeature | None:
        path = self._trash_path(geometry_id)
        if not path.is_file():
            return None
        return GeometryFeature.model_validate(json.loads(path.read_text(encoding="utf-8")))


def assert_build_matches_db(*, config: AppConfig, build_dir: Path, db_path: Path) -> None:
    """构建与库的标注 ID 完全无交集时视为两个世界，拒绝启动（只读模式同样适用）。"""
    exported = build_dir / "annotations.export.json"
    db_path = db_path.resolve()
    if not exported.is_file() or not db_path.is_file():
        return
    build_ids = {item.id for item in load_export(exported)}
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT id FROM annotation WHERE deleted_at IS NULL").fetchall()
    finally:
        conn.close()
    db_ids = {row[0] for row in rows}
    if not build_ids and not db_ids:
        return
    if build_ids & db_ids:
        return
    missing_in_db = sorted(build_ids - db_ids)
    missing_in_build = sorted(db_ids - build_ids)
    matching = _matching_data_roots(config, db_path, build_ids)
    remediation = "运行 `uv run mapcreator build` 重建产物，使地图与数据来自同一世界"
    if matching:
        remediation = f"使用 `--root {matching[0]}`（该世界库与当前构建一致），或先重建构建"
    first = (
        missing_in_db[0] if missing_in_db else (missing_in_build[0] if missing_in_build else None)
    )
    raise DataValidationError(
        code="BUILD_DB_MISMATCH",
        message=(
            f"构建产物与数据不一致：build {len(build_ids)} 条，库 {len(db_ids)} 条；"
            f"库中多出 {len(missing_in_build)} 条、缺少 {len(missing_in_db)} 条"
        ),
        path=db_path,
        feature_id=first,
        details={
            "missing_in_db": missing_in_db[:10],
            "missing_in_build": missing_in_build[:10],
            "matching_data_roots": matching,
        },
        remediation=remediation,
    )


def _matching_data_roots(config: AppConfig, db_path: Path, build_ids: set[str]) -> list[str]:
    """找出与构建标注集合一致的世界目录，供错误信息直接给出修复参数。"""
    worlds = config.root / "worlds"
    if not worlds.is_dir():
        return []
    matches: list[str] = []
    for candidate in sorted(worlds.glob("*/annotations.db")):
        if candidate.resolve() == db_path:
            continue
        try:
            conn = sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)
            try:
                rows = conn.execute("SELECT id FROM annotation WHERE deleted_at IS NULL").fetchall()
            finally:
                conn.close()
        except (sqlite3.Error, OSError):
            continue
        if {row[0] for row in rows} == build_ids:
            matches.append(candidate.parent.relative_to(config.root).as_posix())
    return matches


def _error(code: str, message: str, feature_id: str | None = None) -> DataValidationError:
    return DataValidationError(
        code=code, message=message, feature_id=feature_id, remediation="修正请求后重试"
    )


def _reference(annotation: Annotation) -> dict[str, Any]:
    primary = annotation.primary_name
    return {"id": annotation.id, "name": primary.name if primary else None}
