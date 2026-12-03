"""relation CRUD 与成员校验（M4 / TASK-0010 Task 2）。全部内存库，避开沙箱文件型 SQLite 问题。"""

from __future__ import annotations

import sqlite3

import pytest
from pydantic import ValidationError

from mapcreator.db import repo
from mapcreator.errors import DataValidationError
from mapcreator.models import Annotation, AnnotationName, Relation, RelationMember


def _mem_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    repo.init_schema(conn)
    return conn


def _make_annotation(annotation_id: str, *, kind: str = "city", zh: str = "站") -> Annotation:
    return Annotation(
        id=annotation_id,
        kind=kind,
        lon=1.0,
        lat=2.0,
        rank=3,
        names=[AnnotationName(lang="zh", name=zh, is_primary=True)],
    )


def _seed_stops(conn: sqlite3.Connection, ids: list[str]) -> None:
    for aid in ids:
        repo.upsert_annotation(conn, _make_annotation(aid, zh=aid))


def test_relation_crud_members_ordered_and_audit_trail() -> None:
    conn = _mem_conn()
    try:
        _seed_stops(conn, ["anno.stop.s1", "anno.stop.s2", "anno.stop.s3"])
        rel = Relation(
            id="rel.metro.line1",
            kind="metro_line",
            name="1号线",
            attrs={"color": "red"},
            members=[
                RelationMember(member_id="anno.stop.s2", role="stop", seq=2),
                RelationMember(member_id="anno.stop.s1", role="stop", seq=1),
                RelationMember(member_id="anno.stop.s3", role="stop", seq=3),
            ],
        )
        created = repo.create_relation(conn, rel)
        assert created.id == "rel.metro.line1"
        # 成员按 seq 升序返回
        assert [m.member_id for m in created.members] == [
            "anno.stop.s1",
            "anno.stop.s2",
            "anno.stop.s3",
        ]
        assert [r.id for r in repo.list_relations(conn)] == ["rel.metro.line1"]

        # 更新：替换成员集合
        updated = repo.update_relation(
            conn,
            Relation(
                id="rel.metro.line1",
                kind="metro_line",
                name="1号线",
                members=[RelationMember(member_id="anno.stop.s1", role="stop", seq=1)],
            ),
        )
        assert len(updated.members) == 1

        # 删除后物理消失，但 audit 留痕
        repo.delete_relation(conn, "rel.metro.line1")
        assert repo.get_relation(conn, "rel.metro.line1") is None
        audits = repo.list_audit(conn, entity_type="relation")
        assert [a["action"] for a in audits] == ["delete", "update", "create"]  # id 倒序
    finally:
        conn.close()


def test_relation_rejects_invalid_members() -> None:
    conn = _mem_conn()
    try:
        _seed_stops(conn, ["anno.stop.s1"])

        # 1) stop 成员不存在
        with pytest.raises(DataValidationError) as exc:
            repo.create_relation(
                conn,
                Relation(
                    id="rel.metro.x",
                    kind="metro_line",
                    name="X",
                    members=[RelationMember(member_id="anno.stop.missing", role="stop", seq=1)],
                ),
            )
        assert exc.value.code == "RELATION_MEMBER_NOT_FOUND"

        # 2) 非法 role（模型层拦截）
        with pytest.raises(ValidationError):
            Relation(
                id="rel.metro.x",
                kind="metro_line",
                name="X",
                members=[RelationMember(member_id="anno.stop.s1", role="bogus", seq=1)],
            )

        # 3) seq 重复
        with pytest.raises(DataValidationError) as exc:
            repo.create_relation(
                conn,
                Relation(
                    id="rel.metro.y",
                    kind="metro_line",
                    name="Y",
                    members=[
                        RelationMember(member_id="anno.stop.s1", role="stop", seq=1),
                        RelationMember(member_id="anno.stop.s1", role="platform", seq=1),
                    ],
                ),
            )
        assert exc.value.code == "RELATION_MEMBER_SEQ_DUPLICATE"

        # 4) section 几何不在已知集合
        with pytest.raises(DataValidationError) as exc:
            repo.create_relation(
                conn,
                Relation(
                    id="rel.metro.z",
                    kind="metro_line",
                    name="Z",
                    members=[RelationMember(member_id="geo.line.l1", role="section", seq=1)],
                ),
                known_feature_ids=set(),
            )
        assert exc.value.code == "RELATION_MEMBER_NOT_FOUND"

        # 5) kind 未注册
        with pytest.raises(DataValidationError) as exc:
            repo.create_relation(
                conn,
                Relation(id="rel.foo.x", kind="not_registered", name="X", members=[]),
                kinds={"metro_line"},
            )
        assert exc.value.code == "KIND_NOT_REGISTERED"
    finally:
        conn.close()


def test_relation_update_and_delete_not_found() -> None:
    conn = _mem_conn()
    try:
        with pytest.raises(DataValidationError) as exc:
            repo.update_relation(conn, Relation(id="rel.metro.nope", kind="metro_line", name="N"))
        assert exc.value.code == "RELATION_NOT_FOUND"

        with pytest.raises(DataValidationError) as exc:
            repo.delete_relation(conn, "rel.metro.nope")
        assert exc.value.code == "RELATION_NOT_FOUND"
    finally:
        conn.close()


def test_get_relations_for_member() -> None:
    conn = _mem_conn()
    try:
        _seed_stops(conn, ["anno.stop.s1", "anno.stop.s2"])
        repo.create_relation(
            conn,
            Relation(
                id="rel.metro.a",
                kind="metro_line",
                name="A",
                members=[RelationMember(member_id="anno.stop.s1", role="stop", seq=1)],
            ),
        )
        result = repo.get_relations_for_member(conn, "anno.stop.s1")
        assert len(result) == 1
        assert result[0]["id"] == "rel.metro.a"
        assert result[0]["role"] == "stop"
        assert repo.get_relations_for_member(conn, "anno.stop.s2") == []
    finally:
        conn.close()
