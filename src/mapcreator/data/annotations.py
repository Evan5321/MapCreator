"""标注与多语言名称的加载、校验、归一化。

约束：名称必有一个主名；点标注 geometry_id 恒为 NULL（D-015）；
      attrs 受 kind 的 attrs_schema 约束。

数据来源（按优先级）：
1. `<data_root>/annotations.json`：测试夹具与早期导入快照；
2. `<data_root>/annotations.db`：M0 之后的 SQLite 工作库（TASK-0004 接入）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..errors import DataValidationError, data_error_from
from ..models import Annotation

TASK = "TASK-0004"


def read_attrs_schema(path: Path) -> dict[str, Any] | None:
    """读取 kind 的 attrs JSON Schema；文件缺失或非法时返回 None（配置加载已校验存在性）。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def validate_attrs(attrs: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """按 kind 的 attrs_schema 校验业务属性，返回问题清单（前端只做提示，这里才是防线）。

    只覆盖 `schemas/kinds/` 实际用到的 JSON Schema 子集：
    type（object/integer/number/boolean/string/array）、properties、
    additionalProperties=false、enum、minimum/maximum、pattern、items、uniqueItems。
    """
    schema_type = schema.get("type")
    if schema_type not in (None, "object"):
        return [f"attrs: schema 只接受 object，当前声明 {schema_type}"]
    properties = schema.get("properties")
    rules = properties if isinstance(properties, dict) else {}
    problems: list[str] = []
    if schema.get("additionalProperties") is False:
        for key in sorted(set(attrs) - set(rules)):
            problems.append(f"attrs.{key}: 不在该 kind 允许的属性列表")
    for key, value in attrs.items():
        rule = rules.get(key)
        if isinstance(rule, dict):
            problems.extend(_validate_attr_value(value, rule, f"attrs.{key}"))
    return problems


def _validate_attr_value(value: Any, rule: dict[str, Any], where: str) -> list[str]:
    problems: list[str] = []
    expected = rule.get("type")
    if expected == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            problems.append(f"{where}: 必须是整数")
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problems.append(f"{where}: 必须是数字")
    elif expected == "boolean":
        if not isinstance(value, bool):
            problems.append(f"{where}: 必须是布尔值")
    elif expected == "string":
        if not isinstance(value, str):
            problems.append(f"{where}: 必须是字符串")
        elif isinstance(rule.get("pattern"), str) and re.search(rule["pattern"], value) is None:
            problems.append(f"{where}: 不匹配 {rule['pattern']}")
    elif expected == "array":
        if not isinstance(value, list):
            problems.append(f"{where}: 必须是数组")
        else:
            item_rule = rule.get("items")
            if isinstance(item_rule, dict):
                for index, item in enumerate(value):
                    problems.extend(_validate_attr_value(item, item_rule, f"{where}[{index}]"))
            if rule.get("uniqueItems") and len({json.dumps(item) for item in value}) != len(value):
                problems.append(f"{where}: 数组元素必须唯一")
    enum = rule.get("enum")
    if isinstance(enum, list) and value not in enum:
        problems.append(f"{where}: 必须是 {enum} 之一")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = rule.get("minimum")
        maximum = rule.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            problems.append(f"{where}: 不能小于 {minimum}")
        if isinstance(maximum, (int, float)) and value > maximum:
            problems.append(f"{where}: 不能大于 {maximum}")
    return problems


def load_export(path: Path) -> list[Annotation]:
    """读取 annotations.json / annotations.export.json。

    接受 `{"annotations": [...]}` 或裸数组两种形态。
    """
    if not path.is_file():
        raise DataValidationError(
            code="ANNOTATIONS_MISSING",
            message=f"标注文件不存在：{path.name}",
            path=path,
            remediation="先用 `mapcreator db dump` 生成，或检查 --root 指向的目录",
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DataValidationError(
            code="ANNOTATIONS_INVALID_JSON",
            message=f"{path.name}: JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）",
            path=path,
            remediation="修复该文件的 JSON 语法后重试",
        ) from exc

    items = payload.get("annotations") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise DataValidationError(
            code="ANNOTATIONS_INVALID_ROOT",
            message=f"{path.name}: 必须是数组，或含 annotations 数组的对象",
            path=path,
            remediation='写成 {"annotations": [...]} 或 [...]',
        )

    annotations: list[Annotation] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        annotation_id = item.get("id") if isinstance(item, dict) else None
        try:
            annotation = Annotation.model_validate(item)
        except ValidationError as exc:
            raise data_error_from(exc, path=path, feature_id=annotation_id, index=index) from exc
        if annotation.id in seen:
            raise DataValidationError(
                code="DUPLICATE_ANNOTATION_ID",
                message=f"{path.name}: 重复的标注 ID {annotation.id}",
                path=path,
                feature_id=annotation.id,
                remediation="标注 ID 必须全局唯一（anno.<kind>.<slug>）",
            )
        seen.add(annotation.id)
        annotations.append(annotation)
    return annotations


def load_annotations(data_root: Path) -> list[Annotation]:
    """按优先级读取数据目录中的标注；都没有则视为空世界。"""
    exported = data_root / "annotations.json"
    if exported.is_file():
        return load_export(exported)
    database = data_root / "annotations.db"
    if database.is_file():
        return _load_from_database(database)
    return []


def _load_from_database(path: Path) -> list[Annotation]:
    """从工作库读取标注：只经 `db/repo.py` 这一条读取路径。"""
    from ..db import repo

    conn = repo.connect(path)
    try:
        rows = repo.export_annotations(conn)
    finally:
        conn.close()

    annotations: list[Annotation] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        annotation_id = row.get("id") if isinstance(row, dict) else None
        try:
            annotation = Annotation.model_validate(row)
        except ValidationError as exc:
            raise data_error_from(exc, path=path, feature_id=annotation_id, index=index) from exc
        if annotation.id in seen:
            raise DataValidationError(
                code="DUPLICATE_ANNOTATION_ID",
                message=f"{path.name}: 重复的标注 ID {annotation.id}",
                path=path,
                feature_id=annotation.id,
                remediation="检查工作库中的 annotation 表主键",
            )
        seen.add(annotation.id)
        annotations.append(annotation)
    return annotations


def validate_annotation(annotation: Annotation, *, kinds: dict[str, Any]) -> list[str]:
    """返回问题清单（引用完整性、kind 合法性、主名、zoom 区间）。"""
    raise NotImplementedError(TASK)


def normalize(annotation: Annotation) -> Annotation:
    """坐标 6 位小数；名称按 (lang, role) 稳定排序。"""
    raise NotImplementedError(TASK)


def to_export(annotation: Annotation) -> dict[str, Any]:
    """导出为 AI/人类友好的 JSON 形态。"""
    raise NotImplementedError(TASK)
