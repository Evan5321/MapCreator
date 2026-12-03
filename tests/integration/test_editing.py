"""TASK-0009 B/C：编辑写端点、revision、软删除与几何引用。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mapcreator.data.geometry import dump_layer, load_layer
from mapcreator.db import repo
from mapcreator.errors import DataValidationError
from mapcreator.models import Annotation, AnnotationName
from mapcreator.server.app import create_app

LAYERS = ("land", "water", "parks", "terrain", "landuse", "buildings", "rivers", "roads", "transit")


def _client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    build = tmp_path / "build"
    (build / "data").mkdir(parents=True)
    (build / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "build_version": "test",
                "input_hash": "a" * 64,
                "bounds": [0, 0, 20, 20],
                "counts": {},
                "world": {"id": "aetheria", "name": "Test", "default_lang": "zh"},
                "files": [],
            }
        ),
        encoding="utf-8",
    )
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("ok", encoding="utf-8")
    data = tmp_path / "world"
    for layer in LAYERS:
        dump_layer(data / "geometry" / f"{layer}.geojson", [])
    db = data / "annotations.db"
    conn = repo.connect(db, journal_mode="DELETE")
    try:
        repo.init_schema(conn, world_id="aetheria", default_lang="zh")
        repo.upsert_annotation(conn, _annotation("anno.city.silverrun"))
    finally:
        conn.close()
    app = create_app(build_dir=build, web_dist=web, db_path=db, enable_edit=True)
    return TestClient(app), db, data


def _annotation(annotation_id: str, *, name: str = "银流城") -> Annotation:
    return Annotation(
        id=annotation_id,
        kind="city",
        lon=12,
        lat=8,
        names=[AnnotationName(lang="zh", name=name, is_primary=True)],
    )


def _point(annotation_id: str = "anno.city.newtown") -> dict[str, object]:
    return {
        "id": annotation_id,
        "kind": "city",
        "lon": 12.12345678,
        "lat": 8.5,
        "rank": 3,
        "label_mode": "point",
        "revision": 1,
        "names": [{"lang": "zh", "name": "新城", "is_primary": True}],
    }


def _line() -> dict[str, object]:
    return {
        "id": "anno.road.newroad",
        "kind": "road",
        "geometry_id": "geo.road.newroad",
        "lon": 12,
        "lat": 8,
        "rank": 3,
        "label_mode": "line",
        "revision": 1,
        "names": [{"lang": "zh", "name": "新路", "is_primary": True}],
        "geometry": {
            "type": "Feature",
            "id": "geo.road.newroad",
            "properties": {"kind": "road"},
            "geometry": {
                "type": "LineString",
                "coordinates": [[12.0, 8.0], [12.123456789, 8.25]],
            },
        },
    }


def test_edit_routes_disabled_by_default(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    readonly = TestClient(create_app(build_dir=tmp_path / "build", web_dist=tmp_path / "dist"))
    assert readonly.get("/api/annotations").status_code == 404
    assert readonly.post("/api/annotations", json=_point()).status_code == 404
    assert client.get("/api/annotations").status_code == 200


def test_editor_db_scoped_by_data_root(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from mapcreator.server.app import _editor_db_path

    config = SimpleNamespace(root=tmp_path)
    assert _editor_db_path(config, (tmp_path / "world").resolve()) == (
        tmp_path / "var" / "editor-test" / "annotations.db"
    )
    assert _editor_db_path(config, (tmp_path / "worlds" / "metro").resolve()) == (
        tmp_path / "var" / "editor-test" / "metro" / "annotations.db"
    )


def _area_polygon(kind: str, slug: str) -> dict[str, object]:
    return {
        "id": f"anno.{kind}.{slug}",
        "kind": kind,
        "geometry_id": f"geo.{kind}.{slug}",
        "lon": 12.1,
        "lat": 8.1,
        "rank": 4,
        "label_mode": "none",
        "revision": 1,
        "names": [],
        "geometry": {
            "type": "Feature",
            "id": f"geo.{kind}.{slug}",
            "properties": {"kind": kind},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [12.09, 8.09],
                        [12.11, 8.09],
                        [12.11, 8.11],
                        [12.09, 8.11],
                        [12.09, 8.09],
                    ]
                ],
            },
        },
    }


def test_nameless_building_and_area_saved_to_new_layers(tmp_path: Path) -> None:
    client, _, data = _client(tmp_path)

    building = client.post("/api/annotations", json=_area_polygon("building", "house1"))
    assert building.status_code == 200, building.text
    assert building.json()["annotation"]["label_mode"] == "none"
    assert building.json()["annotation"]["names"] == []

    area = client.post("/api/annotations", json=_area_polygon("landuse_area", "bluezone"))
    assert area.status_code == 200, area.text

    buildings = load_layer(data / "geometry" / "buildings.geojson", allowed=frozenset({"building"}))
    assert [feature.id for feature in buildings] == ["geo.building.house1"]
    landuse = load_layer(data / "geometry" / "landuse.geojson", allowed=frozenset({"landuse_area"}))
    assert [feature.id for feature in landuse] == ["geo.landuse_area.bluezone"]


def _write_export(build: Path, annotation_ids: list[str]) -> None:
    payload = {
        "annotations": [
            _annotation(annotation_id).model_dump(mode="json") for annotation_id in annotation_ids
        ]
    }
    (build / "annotations.export.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_build_from_other_world_blocks_formal_edit(tmp_path: Path) -> None:
    _client(tmp_path)
    _write_export(tmp_path / "build", ["anno.city.first", "anno.city.second"])
    with pytest.raises(DataValidationError) as excinfo:
        create_app(
            build_dir=tmp_path / "build",
            web_dist=tmp_path / "dist",
            db_path=tmp_path / "world" / "annotations.db",
            enable_edit=True,
        )
    assert excinfo.value.code == "BUILD_DB_MISMATCH"
    assert excinfo.value.details["missing_in_db"] == ["anno.city.first", "anno.city.second"]


def test_editable_reseeds_when_build_version_changes(tmp_path: Path) -> None:
    _client(tmp_path)
    build = tmp_path / "build"
    manifest_path = build / "manifest.json"
    editor_db = tmp_path / "var" / "editor-test" / "annotations.db"
    _write_export(build, ["anno.city.first"])
    app = create_app(build_dir=build, web_dist=tmp_path / "dist", db_path=editor_db, editable=True)
    with TestClient(app) as client:
        first = {item["id"] for item in client.get("/api/annotations").json()["annotations"]}
    assert first == {"anno.city.first"}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["build_version"] = "test-next"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _write_export(build, ["anno.city.second"])
    app = create_app(build_dir=build, web_dist=tmp_path / "dist", db_path=editor_db, editable=True)
    with TestClient(app) as client:
        second = {item["id"] for item in client.get("/api/annotations").json()["annotations"]}
    assert second == {"anno.city.second"}


def test_formal_edit_without_db_returns_503(tmp_path: Path) -> None:
    _client(tmp_path)
    missing = tmp_path / "missing.db"
    client = TestClient(
        create_app(
            build_dir=tmp_path / "build",
            web_dist=tmp_path / "dist",
            db_path=missing,
            enable_edit=True,
        )
    )
    response = client.get("/api/annotations")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "DB_MISSING"
    assert not missing.exists()


def test_load_create_patch_and_conflict(tmp_path: Path) -> None:
    client, db, _ = _client(tmp_path)
    listed = client.get("/api/annotations").json()
    assert [item["id"] for item in listed["annotations"]] == ["anno.city.silverrun"]
    assert listed["geometry"]["features"] == []

    created = client.post("/api/annotations", json=_point())
    assert created.status_code == 200, created.text
    assert created.json()["annotation"]["revision"] == 1
    assert created.json()["annotation"]["lon"] == 12.12345678

    patched = client.patch(
        "/api/annotations/anno.city.newtown",
        json={"revision": 1, "rank": 2, "attrs": {"population": 12000}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["annotation"]["revision"] == 2
    assert patched.json()["annotation"]["names"][0]["name"] == "新城"
    stale = client.patch("/api/annotations/anno.city.newtown", json={"revision": 1, "rank": 4})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "REVISION_CONFLICT"
    duplicate = client.post("/api/annotations", json=_point())
    assert duplicate.status_code == 409

    conn = repo.connect(db, journal_mode="DELETE")
    try:
        stored = repo.get_annotation(conn, "anno.city.newtown")
        assert stored is not None
        assert stored.rank == 2
        assert stored.attrs == {"population": 12000}
    finally:
        conn.close()


def test_soft_delete_restore_and_geometry_cascade(tmp_path: Path) -> None:
    client, _, data = _client(tmp_path)
    deleted = client.request("DELETE", "/api/annotations/anno.city.silverrun", json={"revision": 1})
    assert deleted.status_code == 200
    assert deleted.json()["annotation"]["deleted_at"] is not None
    assert client.get("/api/annotations/anno.city.silverrun").status_code == 404
    restored = client.request(
        "DELETE", "/api/annotations/anno.city.silverrun?restore=true", json={"revision": 2}
    )
    assert restored.status_code == 200
    assert restored.json()["annotation"]["revision"] == 3
    assert restored.json()["annotation"]["deleted_at"] is None

    created = client.post("/api/annotations", json=_line())
    assert created.status_code == 200, created.text
    road_file = data / "geometry" / "roads.geojson"
    features = load_layer(road_file, allowed=frozenset({"road", "street", "trail"}))
    assert features[0].geometry["coordinates"][1] == [12.123457, 8.25]
    blocked = client.delete("/api/geometry/geo.road.newroad")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["details"]["references"][0]["name"] == "新路"
    cascaded = client.delete("/api/geometry/geo.road.newroad?cascade=true")
    assert cascaded.status_code == 200, cascaded.text
    assert client.get("/api/annotations/anno.road.newroad").status_code == 404
    assert client.get("/api/annotations").json()["geometry"]["features"] == []

    restored_line = client.request(
        "DELETE", "/api/annotations/anno.road.newroad?restore=true", json={"revision": 2}
    )
    assert restored_line.status_code == 200, restored_line.text
    geometries = client.get("/api/annotations").json()["geometry"]["features"]
    assert [item["id"] for item in geometries] == ["geo.road.newroad"]


def test_invalid_geometry_and_temporary_path_guard(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    payload = _line()
    payload["geometry"]["geometry"]["coordinates"] = [[200, 8], [12, 8]]  # type: ignore[index]
    response = client.post("/api/annotations", json=payload)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "GEOMETRY_INVALID"
    with pytest.raises(Exception, match="临时编辑库必须位于"):
        create_app(
            build_dir=tmp_path / "build",
            web_dist=tmp_path / "dist",
            db_path=tmp_path / "outside.db",
            editable=True,
        )


def test_invalid_attrs_rejected(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    payload = _point("anno.city.badattrs")
    payload["attrs"] = {"population": "很多"}
    response = client.post("/api/annotations", json=payload)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "ATTRS_INVALID"

    payload = _point("anno.city.unknownattr")
    payload["attrs"] = {"unknown": 1}
    response = client.post("/api/annotations", json=payload)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "ATTRS_INVALID"


def test_dump_layer_is_deterministic(tmp_path: Path) -> None:
    client, _, data = _client(tmp_path)
    assert client.post("/api/annotations", json=_line()).status_code == 200
    path = data / "geometry" / "roads.geojson"
    first = path.read_bytes()
    feature = load_layer(path, allowed=frozenset({"road", "street", "trail"}))[0]
    dump_layer(path, [feature])
    assert path.read_bytes() == first
