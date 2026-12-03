"""relation 的加载与校验（M4 / TASK-0010 Task 3）。

relation 只存于工作库（`annotations.db` 的 relation / relation_member 表），
不来自 `annotations.json`；无库时视为空世界。
校验在此返回**问题清单**，由 build/validate 汇总为统一错误体。
"""

from __future__ import annotations

from pathlib import Path

from ..db import repo
from ..models import Relation


def load_relations(data_root: Path) -> list[Relation]:
    """从工作库读取全部 relation（成员按 seq 升序）；无库返回空列表。"""
    database = data_root / "annotations.db"
    if not database.is_file():
        return []
    conn = repo.connect(database)
    try:
        return repo.list_relations(conn)
    finally:
        conn.close()


def validate_relations(
    relations: list[Relation],
    *,
    kinds: set[str],
    annotation_ids: set[str],
    feature_ids: set[str],
) -> list[str]:
    """返回问题清单（ID 唯一、kind 注册、seq 唯一、成员存在）。

    - stop/platform → 必须在 ``annotation_ids``（未删除的标注）
    - section → 必须在 ``feature_ids``（世界几何）
    - child → 暂不校验（后续任务再定语义）
    """
    problems: list[str] = []
    seen_relation_ids: set[str] = set()
    for relation in relations:
        if relation.id in seen_relation_ids:
            problems.append(f"{relation.id}: relation ID 重复")
        seen_relation_ids.add(relation.id)

        if relation.kind not in kinds:
            problems.append(f"{relation.id}: kind {relation.kind!r} 未在 kinds.toml 注册")

        seen_seq: set[int] = set()
        for member in relation.members:
            if member.seq in seen_seq:
                problems.append(f"{relation.id}: 成员 seq={member.seq} 重复")
            seen_seq.add(member.seq)

            if member.role in {"stop", "platform"}:
                if member.member_id not in annotation_ids:
                    problems.append(
                        f"{relation.id}: {member.role} 成员不存在：{member.member_id}"
                    )
            elif member.role == "section" and member.member_id not in feature_ids:
                problems.append(f"{relation.id}: section 几何不存在：{member.member_id}")
    return problems
