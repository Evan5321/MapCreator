"""relation / relation_member 的 CRUD 与成员校验（``db.repo`` 的实现拆分）。

校验分层：
- ID 格式 / role 枚举 / seq 唯一 / attrs 结构 → 模型层（``models.Relation``）。
- kind 注册、成员存在性 → 本层；``kinds``/``known_feature_ids`` 由调用方传入，
  避免 db 层依赖 config 或几何文件。传 ``None`` 时跳过该项（纯 db 测试用）。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..errors import DataValidationError
from ..models import Relation, RelationMember
from .audit import append_audit

VALID_ROLES = {"stop", "platform", "section", "child"}


def _row_to_relation(
    conn: sqlite3.Connection, row: sqlite3.Row, *, include_members: bool
) -> Relation:
    attrs = json.loads(row["attrs"]) if row["attrs"] else {}
    members: list[RelationMember] = []
    if include_members:
        member_rows = conn.execute(
            "SELECT member_id, role, seq FROM relation_member"
            " WHERE relation_id = ? ORDER BY seq ASC, member_id ASC",
            (row["id"],),
        ).fetchall()
        members = [
            RelationMember(member_id=r["member_id"], role=r["role"], seq=int(r["seq"]))
            for r in member_rows
        ]
    return Relation(id=row["id"], kind=row["kind"], name=row["name"], attrs=attrs, members=members)


def list_relations(conn: sqlite3.Connection, *, include_members: bool = True) -> list[Relation]:
    rows = conn.execute("SELECT id, kind, name, attrs FROM relation ORDER BY id ASC").fetchall()
    return [_row_to_relation(conn, r, include_members=include_members) for r in rows]


def get_relation(
    conn: sqlite3.Connection, relation_id: str, *, include_members: bool = True
) -> Relation | None:
    row = conn.execute(
        "SELECT id, kind, name, attrs FROM relation WHERE id = ?", (relation_id,)
    ).fetchone()
    return None if row is None else _row_to_relation(conn, row, include_members=include_members)


def get_relations_for_member(conn: sqlite3.Connection, member_id: str) -> list[dict[str, Any]]:
    """返回某成员所属的 relation 摘要（含其 role/seq），按 seq 排序；用于标注详情。"""
    rows = conn.execute(
        "SELECT r.id AS id, r.kind AS kind, r.name AS name, m.role AS role, m.seq AS seq"
        " FROM relation_member m JOIN relation r ON r.id = m.relation_id"
        " WHERE m.member_id = ? ORDER BY m.seq ASC, r.id ASC",
        (member_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _validate_members(
    conn: sqlite3.Connection,
    relation: Relation,
    *,
    known_feature_ids: set[str] | None,
    kinds: set[str] | None,
) -> None:
    if kinds is not None and relation.kind not in kinds:
        raise DataValidationError(
            code="KIND_NOT_REGISTERED",
            message=f"relation {relation.id} 的 kind={relation.kind!r} 未在 config/kinds.toml 注册",
            feature_id=relation.id,
            remediation="在 kinds.toml 注册该 kind，或修正 relation.kind",
        )
    seen_seq: set[int] = set()
    for member in relation.members:
        if member.role not in VALID_ROLES:
            raise DataValidationError(
                code="RELATION_MEMBER_INVALID_ROLE",
                message=f"relation {relation.id}: 成员 {member.member_id} 的 role={member.role!r} 非法",
                feature_id=relation.id,
                remediation=f"role 必须是 {sorted(VALID_ROLES)} 之一",
            )
        if member.seq in seen_seq:
            raise DataValidationError(
                code="RELATION_MEMBER_SEQ_DUPLICATE",
                message=f"relation {relation.id}: seq={member.seq} 重复",
                feature_id=relation.id,
                remediation="同一 relation 内 seq 必须唯一",
            )
        seen_seq.add(member.seq)
        if member.role in {"stop", "platform"}:
            exists = conn.execute(
                "SELECT 1 FROM annotation WHERE id = ? AND deleted_at IS NULL",
                (member.member_id,),
            ).fetchone()
            if exists is None:
                raise DataValidationError(
                    code="RELATION_MEMBER_NOT_FOUND",
                    message=f"relation {relation.id}: {member.role} 成员不存在：{member.member_id}",
                    feature_id=relation.id,
                    remediation="确认标注已创建且未删除，或修正 member_id",
                )
        elif (
            member.role == "section"
            and known_feature_ids is not None
            and member.member_id not in known_feature_ids
        ):
            raise DataValidationError(
                code="RELATION_MEMBER_NOT_FOUND",
                message=f"relation {relation.id}: section 几何不存在：{member.member_id}",
                feature_id=relation.id,
                remediation="确认 world/geometry 中存在该 geo.*，或修正 member_id",
            )


def _upsert_members(
    conn: sqlite3.Connection, relation_id: str, members: list[RelationMember]
) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO relation_member(relation_id, member_id, role, seq) VALUES(?,?,?,?)",
        [(relation_id, m.member_id, m.role, m.seq) for m in members],
    )
    # 删除不在新成员列表里的旧成员（全量替换语义）
    if members:
        placeholders = ",".join("(?,?)" for _ in members)
        params: list[Any] = [relation_id]
        for member in members:
            params.extend([member.member_id, member.role])
        conn.execute(
            f"DELETE FROM relation_member WHERE relation_id = ?"
            f" AND (member_id, role) NOT IN ({placeholders})",
            params,
        )
    else:
        conn.execute("DELETE FROM relation_member WHERE relation_id = ?", (relation_id,))


def _attrs_json(attrs: dict[str, Any]) -> str:
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot(relation: Relation) -> dict[str, Any]:
    return relation.model_dump(mode="json")


def create_relation(
    conn: sqlite3.Connection,
    relation: Relation,
    *,
    known_feature_ids: set[str] | None = None,
    kinds: set[str] | None = None,
) -> Relation:
    if get_relation(conn, relation.id, include_members=False) is not None:
        raise DataValidationError(
            code="RELATION_ALREADY_EXISTS",
            message=f"relation 已存在：{relation.id}",
            feature_id=relation.id,
            remediation="用 PATCH 更新，或换一个 id",
        )
    _validate_members(conn, relation, known_feature_ids=known_feature_ids, kinds=kinds)
    try:
        conn.execute("BEGIN")
        conn.execute(
            "INSERT INTO relation(id, kind, name, attrs) VALUES(?,?,?,?)",
            (relation.id, relation.kind, relation.name, _attrs_json(relation.attrs)),
        )
        _upsert_members(conn, relation.id, relation.members)
        append_audit(conn, "relation", relation.id, "create", after=_snapshot(relation))
        conn.execute("COMMIT")
    except BaseException:
        conn.rollback()
        raise
    result = get_relation(conn, relation.id)
    assert result is not None
    return result


def update_relation(
    conn: sqlite3.Connection,
    relation: Relation,
    *,
    known_feature_ids: set[str] | None = None,
    kinds: set[str] | None = None,
) -> Relation:
    existing = get_relation(conn, relation.id)
    if existing is None:
        raise DataValidationError(
            code="RELATION_NOT_FOUND",
            message=f"relation 不存在：{relation.id}",
            feature_id=relation.id,
            remediation="先用 POST 创建，或修正 id",
        )
    _validate_members(conn, relation, known_feature_ids=known_feature_ids, kinds=kinds)
    try:
        conn.execute("BEGIN")
        before = _snapshot(existing)
        conn.execute(
            "UPDATE relation SET kind = ?, name = ?, attrs = ? WHERE id = ?",
            (relation.kind, relation.name, _attrs_json(relation.attrs), relation.id),
        )
        _upsert_members(conn, relation.id, relation.members)
        append_audit(
            conn, "relation", relation.id, "update", before=before, after=_snapshot(relation)
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.rollback()
        raise
    result = get_relation(conn, relation.id)
    assert result is not None
    return result


def delete_relation(conn: sqlite3.Connection, relation_id: str) -> None:
    existing = get_relation(conn, relation_id)
    if existing is None:
        raise DataValidationError(
            code="RELATION_NOT_FOUND",
            message=f"relation 不存在：{relation_id}",
            feature_id=relation_id,
            remediation="该 relation 可能已被删除",
        )
    try:
        conn.execute("BEGIN")
        append_audit(conn, "relation", relation_id, "delete", before=_snapshot(existing))
        # ON DELETE CASCADE 会清理 relation_member
        conn.execute("DELETE FROM relation WHERE id = ?", (relation_id,))
        conn.execute("COMMIT")
    except BaseException:
        conn.rollback()
        raise
