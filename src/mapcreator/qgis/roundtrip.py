"""QGIS 导出/导入（TASK-0010）。

要点：QGIS 会重排 GeoJSON 文本，导入后必须 format；往返不得丢 attrs/names；
     QGIS 是 GPL 外部工具，不链接、不捆绑。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..config import AppConfig
from ..data.annotations import load_annotations
from ..data.geometry import (
    LAYER_KINDS,
    LAYER_PROPERTIES,
    dump_layer,
    load_layer,
    round_coord,
)
from ..data.world import load_features, load_world
from ..db import repo
from ..errors import DataValidationError, data_error_from
from ..models import Annotation

TASK = "TASK-0010"


def export(config: AppConfig, out_dir: Path) -> dict[str, Path]:
    """导出 `geometry/*.geojson`（按图层）与 `annotations.geojson`（点）。"""
    data_root = config.root / "world"
    document = load_world(data_root)
    layers = load_features(data_root, document)
    geometry_dir = out_dir / "geometry"
    for layer in document.layers:
        dump_layer(geometry_dir / f"{layer.id}.geojson", layers[layer.id])

    annotations = load_annotations(data_root)
    features = [
        _annotation_feature(annotation)
        for annotation in sorted(annotations, key=lambda item: item.id)
    ]
    target = out_dir / "annotations.geojson"
    _write_json(target, {"type": "FeatureCollection", "features": features})
    return {"geometry": geometry_dir, "annotations": target}


def import_geometry(config: AppConfig, directory: Path) -> int:
    """读目录下 `<layer.id>.geojson`，校验后原子写回世界几何目录；返回要素总数。"""
    data_root = config.root / "world"
    document = load_world(data_root)
    by_id = {layer.id: layer for layer in document.layers}
    count = 0
    for path in sorted(directory.glob("*.geojson")):
        layer = by_id.get(path.stem)
        if layer is None:
            raise DataValidationError(
                code="QGIS_LAYER_UNKNOWN",
                message=f"无法匹配图层：{path.name}",
                path=path,
                remediation=f"文件名须为 world.json 中的图层 id：{sorted(by_id)}",
            )
        features = load_layer(
            path,
            allowed=LAYER_KINDS[layer.id],
            geometry_types=frozenset(layer.geometry),
            allowed_properties=LAYER_PROPERTIES[layer.id],
        )
        dump_layer(data_root / layer.file, features)
        count += len(features)
    return count


def import_annotations(
    config: AppConfig, path: Path, *, db_path: Path | None = None
) -> int:
    """从 `annotations.geojson` 导入标注（保留 attrs/names/rank/zoom）；返回条数。"""
    payload = _read_json(path)
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        raise DataValidationError(
            code="QGIS_ANNOTATIONS_INVALID",
            message=f"{path.name}: 需要含 features 数组的 FeatureCollection",
            path=path,
            remediation="用 `mapcreator export --qgis` 生成后再导入",
        )
    target_db = db_path or config.root / "world" / "annotations.db"
    target_db.parent.mkdir(parents=True, exist_ok=True)
    conn = repo.connect(target_db)
    try:
        repo.init_schema(
            conn, world_id=config.world.id, default_lang=config.world.default_lang
        )
        for index, feature in enumerate(features):
            annotation = _parse_annotation(feature, path, index)
            repo.upsert_annotation(conn, annotation)
    finally:
        conn.close()
    return len(features)


def _annotation_feature(annotation: Annotation) -> dict[str, Any]:
    """properties 用扁平 JSON 字符串承载 attrs/names（QGIS 不擅长嵌套对象）。"""
    return {
        "type": "Feature",
        "id": annotation.id,
        "geometry": {
            "type": "Point",
            "coordinates": [round_coord(annotation.lon), round_coord(annotation.lat)],
        },
        "properties": {
            "id": annotation.id,
            "kind": annotation.kind,
            "parent_id": annotation.parent_id,
            "geometry_id": annotation.geometry_id,
            "label_mode": annotation.label_mode,
            "rank": annotation.rank,
            "min_zoom": annotation.min_zoom,
            "max_zoom": annotation.max_zoom,
            "icon": annotation.icon,
            "description": annotation.description,
            "attrs": json.dumps(annotation.attrs, ensure_ascii=False, sort_keys=True),
            "names": json.dumps(
                [name.model_dump() for name in annotation.names],
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    }


def _parse_annotation(feature: Any, path: Path, index: int) -> Annotation:
    if not isinstance(feature, dict):
        raise DataValidationError(
            code="QGIS_ANNOTATIONS_INVALID",
            message=f"{path.name}#{index}: feature 必须是对象",
            path=path,
            remediation="检查 QGIS 导出的 GeoJSON",
        )
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise DataValidationError(
            code="QGIS_ANNOTATIONS_INVALID",
            message=f"{path.name}#{index}: 缺少 properties",
            path=path,
            remediation="确保导出时保留属性字段",
        )
    geometry = feature.get("geometry")
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not (
        isinstance(coordinates, list)
        and len(coordinates) >= 2
        and all(isinstance(value, int | float) for value in coordinates[:2])
    ):
        raise DataValidationError(
            code="QGIS_ANNOTATIONS_INVALID",
            message=f"{path.name}#{index}: 需要 Point 几何的 coordinates",
            path=path,
            remediation="标注必须是点要素",
        )
    body: dict[str, Any] = {
        "id": properties.get("id") or feature.get("id"),
        "kind": properties.get("kind"),
        "lon": float(coordinates[0]),
        "lat": float(coordinates[1]),
        "parent_id": properties.get("parent_id"),
        "geometry_id": properties.get("geometry_id"),
        "label_mode": properties.get("label_mode") or "point",
        "rank": properties.get("rank", 3),
        "min_zoom": properties.get("min_zoom"),
        "max_zoom": properties.get("max_zoom"),
        "icon": properties.get("icon"),
        "description": properties.get("description"),
        "attrs": _json_object(properties.get("attrs")),
        "names": _json_array(properties.get("names")),
    }
    try:
        return Annotation.model_validate(body)
    except ValidationError as exc:
        raise data_error_from(exc, path=path, feature_id=body.get("id"), index=index) from exc


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _json_array(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    return []


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise DataValidationError(
            code="QGIS_FILE_MISSING",
            message=f"文件不存在：{path}",
            path=path,
            remediation="先运行 `mapcreator export --qgis` 生成",
        )
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DataValidationError(
            code="QGIS_INVALID_JSON",
            message=f"{path.name}: JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）",
            path=path,
            remediation="修复 JSON 语法后重试",
        ) from exc


def _write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
