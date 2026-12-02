"""编辑模式的实时浏览数据：直接从编辑库与几何生成，避免等待构建产物更新。"""

from __future__ import annotations

from typing import Any

from ..build.bands import labels_for_band
from ..build.pipeline import _annotation_feature, _label_properties
from ..config import AppConfig
from .editing import EditStore

NO_STORE = {"Cache-Control": "no-store"}


def unified_geojson(config: AppConfig, store: EditStore) -> dict[str, Any]:
    """等价于 build/unified.geojson，但数据来自编辑库与编辑几何。"""
    data = store.browse_data()
    features: list[dict[str, Any]] = []
    for layer_id, items in data["layers"].items():
        for feature in sorted(items, key=lambda item: item.id):
            payload = feature.model_dump(mode="json")
            properties = dict(payload.get("properties") or {})
            properties["layer"] = layer_id
            features.append(
                {
                    "type": "Feature",
                    "id": payload["id"],
                    "geometry": payload["geometry"],
                    "properties": properties,
                }
            )
    for annotation in sorted(data["annotations"], key=lambda item: item.id):
        features.append(_annotation_feature(config, annotation))
    return {"type": "FeatureCollection", "features": features}


def labels_geojson(config: AppConfig, store: EditStore, band_name: str) -> dict[str, Any]:
    """等价于 build/data/labels.<band>.geojson，但数据来自编辑库。"""
    band = next((item for item in config.bands if item.name == band_name), None)
    if band is None:
        raise KeyError(band_name)
    annotations = store.browse_data()["annotations"]
    visible = labels_for_band(config, annotations, band)
    features = [
        {
            "type": "Feature",
            "id": annotation.id,
            "geometry": {
                "type": "Point",
                "coordinates": [annotation.lon, annotation.lat],
            },
            "properties": _label_properties(config, annotation),
        }
        for annotation in visible
    ]
    return {"type": "FeatureCollection", "features": features}
