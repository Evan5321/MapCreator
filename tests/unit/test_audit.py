"""annotation 每次写操作都留一条 audit（M4 / TASK-0010 Task 2）。全部内存库。"""

from __future__ import annotations

import sqlite3

from mapcreator.db import repo
from mapcreator.models import Annotation, AnnotationName


def _mem_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    repo.init_schema(conn)
    return conn


def _make_annotation(annotation_id: str, *, zh: str = "测试") -> Annotation:
    return Annotation(
        id=annotation_id,
        kind="city",
        lon=1.0,
        lat=2.0,
        rank=3,
        names=[AnnotationName(lang="zh", name=zh, is_primary=True)],
    )


def test_each_annotation_write_leaves_one_audit() -> None:
    conn = _mem_conn()
    try:
        # create
        repo.upsert_annotation(conn, _make_annotation("anno.city.test"))
        audits = repo.list_audit(conn, entity_type="annotation", entity_id="anno.city.test")
        assert len(audits) == 1
        assert audits[0]["action"] == "create"
        assert audits[0]["before"] is None
        assert audits[0]["after"] is not None

        # update
        fetched = repo.get_annotation(conn, "anno.city.test")
        assert fetched is not None
        repo.upsert_annotation(conn, fetched.model_copy(update={"description": "新描述"}))
        audits = repo.list_audit(conn, entity_type="annotation", entity_id="anno.city.test")
        assert len(audits) == 2
        assert audits[0]["action"] == "update"  # 倒序，最新在前
        assert audits[0]["before"] is not None
        assert audits[0]["after"] is not None

        # soft delete
        latest = repo.get_annotation(conn, "anno.city.test")
        assert latest is not None
        repo.soft_delete(conn, "anno.city.test", revision=latest.revision)
        actions = [
            a["action"]
            for a in repo.list_audit(conn, entity_type="annotation", entity_id="anno.city.test")
        ]
        assert actions[:3] == ["delete", "update", "create"]

        # restore
        repo.restore(conn, "anno.city.test")
        audits = repo.list_audit(conn, entity_type="annotation", entity_id="anno.city.test")
        assert audits[0]["action"] == "restore"
        assert len(audits) == 4
    finally:
        conn.close()
