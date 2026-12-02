"""集成：FastAPI 服务（/api/health、/api/world、/api/data/{band}、/api/annotations/{id}、静态资源）。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from mapcreator.db import repo
from mapcreator.models import Annotation, AnnotationName
from mapcreator.server.app import create_app

MANIFEST = {
    "schema_version": 1,
    "build_version": "0.1.0+test",
    "input_hash": "a" * 64,
    "bounds": [9.95, 6.95, 14.55, 11.05],
    "counts": {"geometry_total": 6, "annotation_total": 8},
    "world": {"id": "aetheria", "name": "Aetheria", "default_lang": "zh"},
    "files": [],
}


def _layout(tmp_path: Path) -> tuple[Path, Path]:
    build = tmp_path / "build"
    (build / "data").mkdir(parents=True)
    (build / "manifest.json").write_text(json.dumps(MANIFEST, ensure_ascii=False), encoding="utf-8")
    (build / "style.json").write_text('{"version": 8}', encoding="utf-8")
    (build / "data" / "labels.z0-3.geojson").write_text(
        '{"type": "FeatureCollection", "features": []}', encoding="utf-8"
    )
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    return build, web


def test_health_and_world(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(create_app(build_dir=build, web_dist=web))

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["build_id"] == "0.1.0+test"

    world = client.get("/api/world")
    assert world.status_code == 200
    body = world.json()
    assert body["bounds"] == [9.95, 6.95, 14.55, 11.05]
    assert len(body["bands"]) == 6
    assert "city" in body["kinds"]
    assert body["kinds"]["city"]["attrs_schema"]["properties"]["population"]["type"] == "integer"
    assert body["typography"]["1"] == [18, 20]

    data = client.get("/api/data/z0-3")
    assert data.status_code == 200
    assert "FeatureCollection" in data.text

    assert client.get("/api/data/z99").status_code == 404
    assert client.get("/map/style.json").status_code == 200
    index = client.get("/")
    assert index.status_code == 200
    assert "ok" in index.text


def test_missing_manifest_returns_503(tmp_path: Path) -> None:
    build = tmp_path / "build"
    build.mkdir()
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")

    client = TestClient(create_app(build_dir=build, web_dist=web))
    response = client.get("/api/world")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "MANIFEST_MISSING"
    assert client.get("/api/health").json()["build_id"] is None


def _database(tmp_path: Path) -> Path:
    path = tmp_path / "annotations.db"
    conn = repo.connect(path, journal_mode="DELETE")
    try:
        repo.init_schema(conn, world_id="aetheria", default_lang="zh")
        repo.upsert_annotation(
            conn,
            Annotation(
                id="anno.city.silverrun",
                kind="city",
                lon=12.0,
                lat=8.5,
                rank=2,
                names=[
                    AnnotationName(lang="zh", name="银流城", is_primary=True),
                    AnnotationName(lang="en", name="Silverrun"),
                ],
            ),
        )
    finally:
        conn.close()
    return path


def test_annotation_detail(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(create_app(build_dir=build, web_dist=web, db_path=_database(tmp_path)))

    response = client.get("/api/annotations/anno.city.silverrun")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "anno.city.silverrun"
    assert body["primary_name"] == "银流城"
    assert body["default_lang"] == "zh"
    # 库里 min_zoom/max_zoom 为 NULL → 详情返回 kind 默认值（D-018，不回写库）
    assert body["min_zoom"] == 4.0
    assert body["max_zoom"] == 13.0
    assert body["color"]
    assert {item["lang"] for item in body["names"]} == {"zh", "en"}

    missing = client.get("/api/annotations/anno.city.nope")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "ANNOTATION_NOT_FOUND"


def test_annotation_detail_without_db(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(create_app(build_dir=build, web_dist=web, db_path=tmp_path / "absent.db"))

    response = client.get("/api/annotations/anno.city.silverrun")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "DB_MISSING"


def _search_database(tmp_path: Path) -> Path:
    path = tmp_path / "search.db"
    conn = repo.connect(path, journal_mode="DELETE")
    try:
        repo.init_schema(conn, world_id="aetheria", default_lang="zh")
        repo.upsert_annotation(
            conn,
            Annotation(
                id="anno.city.silverrun",
                kind="city",
                lon=12.0,
                lat=8.5,
                rank=2,
                names=[
                    AnnotationName(lang="zh", name="银流城", is_primary=True),
                    AnnotationName(lang="en", name="Silverrun"),
                    AnnotationName(lang="en", name="Silvertown", role="alias"),
                ],
            ),
        )
        repo.upsert_annotation(
            conn,
            Annotation(
                id="anno.city.emberhold",
                kind="city",
                lon=13.6,
                lat=9.2,
                rank=1,
                names=[AnnotationName(lang="zh", name="烬堡", is_primary=True)],
            ),
        )
    finally:
        conn.close()
    return path


def test_search_endpoint(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(
        create_app(build_dir=build, web_dist=web, db_path=_search_database(tmp_path))
    )

    # 2 字词走 LIKE
    short = client.get("/api/search", params={"q": "银流"})
    assert short.status_code == 200
    assert [item["id"] for item in short.json()["items"]] == ["anno.city.silverrun"]
    item = short.json()["items"][0]
    assert item["name"] == "银流城"
    assert item["min_zoom"] == 4.0 and item["max_zoom"] == 13.0
    assert item["color"]

    # 3 字以上走 FTS；英文与别名都能命中
    assert client.get("/api/search", params={"q": "银流城"}).json()["total"] == 1
    assert client.get("/api/search", params={"q": "Silver"}).json()["total"] == 1
    assert client.get("/api/search", params={"q": "Silvertown"}).json()["total"] == 1

    # 空查询返回空列表而不是全量
    empty = client.get("/api/search", params={"q": "  "})
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "total": 0}

    # 语种过滤：烬堡只有中文名
    assert client.get("/api/search", params={"q": "烬堡", "lang": "en"}).json()["total"] == 0
    assert client.get("/api/search", params={"q": "烬堡", "lang": "zh"}).json()["total"] == 1

    assert client.get("/api/search", params={"q": "银流", "limit": 0}).status_code == 400


def test_search_without_db(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(create_app(build_dir=build, web_dist=web, db_path=tmp_path / "absent.db"))
    response = client.get("/api/search", params={"q": "银流"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "DB_MISSING"


def test_query_endpoint_disabled_by_default(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(create_app(build_dir=build, web_dist=web))
    response = client.post("/api/query", json={"sql": "SELECT 1"})
    assert response.status_code == 404


def test_query_endpoint_readonly(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(
        create_app(
            build_dir=build,
            web_dist=web,
            db_path=_search_database(tmp_path),
            enable_sql=True,
        )
    )

    ok = client.post("/api/query", json={"sql": "SELECT id FROM annotation ORDER BY rank"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["columns"] == ["id"]
    assert [row["id"] for row in body["items"]] == [
        "anno.city.emberhold",
        "anno.city.silverrun",
    ]
    assert body["truncated"] is False

    write = client.post("/api/query", json={"sql": "UPDATE annotation SET rank = 1"})
    assert write.status_code == 400
    assert write.json()["detail"]["code"] == "SQL_FORBIDDEN"

    multi = client.post("/api/query", json={"sql": "SELECT 1; SELECT 2"})
    assert multi.status_code == 400
    assert multi.json()["detail"]["code"] == "SQL_MULTI_STATEMENT"

    invalid = client.post("/api/query", json={"sql": "SELECT * FROM no_such_table"})
    assert invalid.status_code == 400
    assert invalid.json()["detail"]["code"] == "SQL_INVALID"

    missing_sql = client.post("/api/query", json={})
    assert missing_sql.status_code == 400
    assert missing_sql.json()["detail"]["code"] == "SQL_INVALID"

    bad_limit = client.post("/api/query", json={"sql": "SELECT 1", "limit": "10"})
    assert bad_limit.status_code == 400
    assert bad_limit.json()["detail"]["code"] == "LIMIT_INVALID"


def test_query_endpoint_without_db(tmp_path: Path) -> None:
    build, web = _layout(tmp_path)
    client = TestClient(
        create_app(
            build_dir=build,
            web_dist=web,
            db_path=tmp_path / "absent.db",
            enable_sql=True,
        )
    )
    response = client.post("/api/query", json={"sql": "SELECT 1"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "DB_MISSING"
