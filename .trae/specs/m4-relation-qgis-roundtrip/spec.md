# M4 relation 与 QGIS 往返 - 产品需求文档

## Overview
- **Summary**: 激活已存在的 `relation` / `relation_member` schema（`db/schema.sql`、`docs/DATA_SPEC.md` §4 已有定义，但无任何业务代码），实现 relation 的 CRUD API 与导入导出、线路渲染语义、QGIS 往返（`export --qgis` / `geometry import` / `format`），并新增完整审计日志。
- **Purpose**: 让地铁/公交线路能表达"线路 → 有序站点"语义，支持用 QGIS 批量编辑几何与标注后往返不丢字段，并为数据变更留痕。
- **Target Users**: 地图作者（用 API / 导入管理线路与数据）、用 QGIS 做批量 / 拓扑编辑的用户。

## Goals
- `relation` / `relation_member` 可经 REST API 与文件导入完成创建 / 修改 / 删除 / 查询，服务端校验成员存在性与合法性。
- 构建产出 relation 数据；前端站点详情能显示所属线路、左栏能列出线路；线路的"线"仍由 transit 几何渲染（relation 不派生新几何）。
- QGIS 往返闭环：`export --qgis` 导出 `geometry/*.geojson` + `annotations.geojson`（`attrs` / `names` 为 JSON），`geometry import` / `annotations import` 回写，`format` 规范化；往返不丢 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom`（golden 守）。
- 新增 `audit_log` 表，记录 `annotation` 与 `relation` 的 create / update / delete / restore 的 before / after 快照；只追加、进 dump。
- `meta.schema_version` 升到 2，提供幂等迁移脚本。

## Non-Goals
- 不做 Web 图形化 relation 编辑面板（创建走 API / 导入）。
- 不做 relation 多语言名称（保持单 `name` 字段）。
- 不做 relation 按站点坐标派生折线（渲染靠 `section` 几何）。
- 不修复默认 `world/annotations.json` 的悬空引用（验收用 `worlds/metro`）。
- 不做 geometry 改动的审计（geometry 经文件版本追踪，不进 audit_log）。
- 不做 `check --full` / `screenshot` / `openapi` / `backup`（属 TASK-0011）。
- 不做性能优化（属 TASK-0012）。

## Background & Context
- `relation` / `relation_member` 表已存在于 `src/mapcreator/db/schema.sql`（L97–L110）与 `docs/DATA_SPEC.md` §4（L115–L122）：`relation(id, kind, name, attrs)`，`relation_member(relation_id, member_id, role, seq)`，主键 `(relation_id, member_id, role)`；`member_id` 中 stop/platform → `annotation.id`，section → `geo.*`；`role` ∈ {stop, platform, section, child}；ID 契约 `rel.<kind>.<slug>`（DATA_SPEC §2）。
- `db/dump.py` 的 `LOGICAL_TABLES` 已含 `relation` / `relation_member`，`dump` / `restore` / `verify-dump` 已支持这两张表。
- QGIS 往返格式已定：`docs/EDITOR.md` §8 与 `DEVELOPMENT_PREP.md` §8.3 —— `export --qgis` → `build/qgis/geometry/*.geojson` + `build/qgis/annotations.geojson`（点 + 全部字段；`attrs` 为业务属性 JSON、`names` 为多语言名称 JSON）；回写用 `geometry import --dir` / `annotations import --geojson`；导入后必须 `format` 规范化；往返保 `attrs` / `names` / `rank` / `min/max_zoom`。
- 当前 `SCHEMA_VERSION = 1`，硬编码于 `db/core.py` 与 `build/pipeline.py`。
- 已定决策：D-007（Terra Draw 编辑 / QGIS 批量拓扑）、D-015（点不建几何）、D-016（名称只在 SQLite，渲染分片构建期生成）、D-021（跨模块载荷以 ID 为准）。
- 用户已确认（2026-12-03）：① 线路渲染 = 几何主渲染 + relation 语义；② 创建入口只做 API + 导入；③ 审计 = 完整 before / after；④ relation 保持单 `name`。
- Agent 沙箱拦截文件型 SQLite 写入（`os.unlink` 空操作 → 热日志残留），故写库真实路径测试须由人类终端执行；Agent 用内存库 / 临时库 + 已验证的 repo 层覆盖逻辑。

## Functional Requirements

- **FR-1 relation CRUD API**：`GET /api/relations`（列表，含成员，按 seq 排序）、`GET /api/relations/{id}`（详情）、`POST /api/relations`（创建，服务端生成 `rel.*` ID 并校验全局唯一）、`PATCH /api/relations/{id}`（改 `name` / `attrs` / 成员，`revision` 乐观锁，冲突 409）、`DELETE /api/relations/{id}`。仅编辑服务（`--enable-edit` / `--editable`）注册写端点；未开启返回 404。
- **FR-2 relation 校验**：`kind` 必须在 `kinds.toml` 注册；`member_id` 必须存在（stop/platform → 未删除的 `annotation.id`；section → 存在的 `geo.*`）；`role` ∈ {stop, platform, section, child}；同一 relation 内 `seq` 不重复；`id` 符合 `rel.*` 正则。`validate` 检出 `relation 成员不存在` / 非法 role / seq 冲突（DATA_SPEC §9 已列）。
- **FR-3 relation 构建与渲染语义**：`build` 从工作库读 relation，产出 `build/relations.json`（relation + 成员，按 `id` / `seq` 稳定排序，无时间戳）；`manifest.json` 增加 `relation_total` 计数；不派生新几何，线路仍由 transit 层渲染。`GET /api/annotations/{id}` 响应增加 `relations` 字段（该标注作为成员所属的线路列表，含 `id` / `name` / `role` / `seq`）。新增 `GET /api/relations`（只读模式可用）供左栏线路列表。
- **FR-4 QGIS 导出**：`mapcreator export --qgis [--out <dir>]` → `<out>/geometry/*.geojson`（每层一个文件，从世界几何目录复制并经 `format` 规范化）+ `<out>/annotations.geojson`（点 FeatureCollection，properties 含 `id` / `kind` / `parent_id` / `rank` / `min_zoom` / `max_zoom` / `icon` / `description` / `attrs`（JSON 字符串）/ `names`（JSON 对象））。坐标来自 DB `lon` / `lat`。
- **FR-5 QGIS 导入**：`mapcreator geometry import --dir <dir>` 导入目录下 `*.geojson` 几何，按 kind → 文件名映射写回世界几何目录，校验后原子替换，返回变更要素数；`mapcreator annotations import --geojson <file>` 从 GeoJSON 导入标注到工作库（保留 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom`，`revision` 冲突处理同现有 import）。
- **FR-6 format 命令**：`mapcreator format [--dir <dir>] [--check]` 规范化 GeoJSON（键稳定排序、坐标 6 位小数、去 `-0.0`、一个要素一行）；默认目标 `world/geometry`；`--check` 只校验不写，未规范化时退出码非 0。
- **FR-7 审计日志**：新增 `audit_log(id, ts, entity_type, entity_id, action, before, after, actor)` 表；`annotation` 与 `relation` 的 create / update / delete / restore 在同一事务写入一条 audit，`before` / `after` 为实体 JSON 快照（删除时 after 为 null，创建时 before 为 null）；`actor` 默认 `'local'`；只追加（不 update / 不 delete audit 行）；`audit_log` 进 `LOGICAL_TABLES`（dump / restore 携带）；可经 `mapcreator query --sql` 查询。
- **FR-8 迁移与版本**：`meta.schema_version` → 2；新增迁移脚本 `src/mapcreator/db/migrations/0002_audit_log.sql`（`CREATE TABLE IF NOT EXISTS`，幂等）；`init_schema` 在新库建表时包含 `audit_log`；老库 `db migrate` 执行迁移到 v2；`db/core.py`、`build/pipeline.py` 的 `SCHEMA_VERSION` 同步为 2。

## Non-Functional Requirements
- **NFR-1 确定性**：relation 导出与构建产物稳定排序、无时间戳、坐标 6 位小数；同输入同版本 → 字节级一致。
- **NFR-2 单一写路径**：所有 relation / audit 写入经 Python 校验层（FastAPI 或 CLI），浏览器不直写文件 / 数据库（AGENTS.md §2 规则 1）。
- **NFR-3 往返不丢字段**：`export --qgis` → `annotations import` 回写后，`attrs` / `names` / `rank` / `min_zoom` / `max_zoom` 与原值逐字段相等。
- **NFR-4 门禁**：`ruff check` / `ruff format --check` / `mypy` / `npm run check` 全绿；新增单元 / 集成测试；不破坏现有构建与测试。

## Constraints
- **Technical**: 不新增 Python / JS 依赖（复用 `sqlite3` / `pydantic` / `shapely` / `geojson-pydantic` / 现有前端栈）；不引入 i18n 框架。
- **Business**: 不擅自变更 D-001 ~ D-024；relation 保持单 `name`；relation 采用**物理删除**（schema 无 `deleted_at` 字段），删除经 audit 留痕，不做软删除 / 恢复。
- **Dependencies**: 依赖 TASK-0009（编辑存储 / API 模式 / 实时数据出口可复用）；验收使用演示世界 `worlds/metro`。

## Assumptions
- relation 物理删除可接受（audit 留痕即可）；若后续需软删除再加 `deleted_at` 字段。
- `audit_log` 进 dump 作为逻辑表的一部分，随真源版本化。
- 演示世界 `worlds/metro` 可用于构造 5 站线路验收。
- Agent 沙箱无法写文件型 SQLite，DB 写入真实路径测试由人类终端执行；Agent 用内存库 / 临时库覆盖逻辑。

## Acceptance Criteria

### AC-1: relation API CRUD
- **Type**: `rule`
- **Given**: 编辑服务运行（`--editable --root worlds/metro`），工作库已播种
- **When**: `POST /api/relations` 创建一条 5 站线路（5 个 stop 成员 + 1 个 section 几何成员，seq 1–6），随后 `GET /api/relations`、`GET /api/relations/{id}`、`PATCH` 改 `name`、`DELETE` 删除
- **Then**: 创建返回 2xx 且生成的 ID 符合 `rel.*`；列表 / 详情返回成员按 `seq` 升序；`PATCH` 成功且校验通过；`DELETE` 后列表不再含该条，`audit_log` 有 action=delete 记录；非法请求（成员不存在 / 非法 role / seq 重复）返回 4xx 且不写入
- **Pass Condition**: 所有 HTTP 状态码与返回体符合预期，无未处理异常
- **Evidence**: `tests/integration/test_relations.py`

### AC-2: relation 校验
- **Type**: `rule`
- **Given**: 构造三类非法 relation（member_id 不存在、role 非法、同 relation 内 seq 重复）
- **When**: 运行 `mapcreator validate` 或服务端写入校验
- **Then**: 三类非法各被检出，错误含路径 / 修复建议，退出码非 0
- **Pass Condition**: 三类各至少一条用例通过
- **Evidence**: 单元 / 集成测试

### AC-3: relation 构建产物确定性
- **Type**: `rule`
- **Given**: 工作库含 5 站线路
- **When**: `mapcreator build --root worlds/metro` 连续执行两次
- **Then**: 产出 `build/relations.json`，`manifest.json` 的 `counts.relation_total` 正确；两次构建 `relations.json` 字节一致，产物无时间戳
- **Pass Condition**: 两次 `relations.json` 哈希相同
- **Evidence**: 集成测试 + golden

### AC-4: 站点详情显示所属线路
- **Type**: `rule`
- **Given**: 某 annotation 是某 relation 的 stop 成员（seq=2）
- **When**: `GET /api/annotations/{id}`
- **Then**: 响应含 `relations` 数组，元素含 `id` / `name` / `role` / `seq`，该条 seq=2
- **Pass Condition**: 字段存在且值正确
- **Evidence**: `tests/integration/test_server.py` 或 relations 测试

### AC-5: QGIS 往返不丢字段
- **Type**: `rule`
- **Given**: 含非空 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom` 的标注（临时库）
- **When**: `export --qgis` 导出 → `annotations import --geojson` 回写临时库
- **Then**: 回写库中标注的 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom` 与原值逐字段相等
- **Pass Condition**: 逐字段比对全部相等
- **Evidence**: golden 往返测试（`tests/integration`）

### AC-6: format 规范化
- **Type**: `rule`
- **Given**: 一个被重排 / 坐标精度不一 / 含 `-0.0` 的 GeoJSON 文件
- **When**: `mapcreator format --dir <dir>` 后再 `--check`
- **Then**: 格式化后文件为稳定排序、6 位小数、一个要素一行、无 `-0.0`；`--check` 对已规范化文件退出码 0，对未规范化文件退出码非 0
- **Pass Condition**: 格式化结果与 golden 字节一致；--check 行为正确
- **Evidence**: 单元测试

### AC-7: 审计日志
- **Type**: `rule`
- **Given**: 编辑服务运行
- **When**: 对一个 annotation 执行 create / update / delete，对一个 relation 执行 create / delete
- **Then**: `audit_log` 表对应每条写操作有一条记录，`entity_type` / `entity_id` / `action` 正确，`before` / `after` 为合法 JSON（创建时 before 为 null、删除时 after 为 null）；`mapcreator query --sql "SELECT * FROM audit_log"` 可查
- **Pass Condition**: 每次写操作恰好一条 audit，字段正确
- **Evidence**: 集成测试

### AC-8: 迁移幂等
- **Type**: `rule`
- **Given**: 一个 `schema_version=1` 的老库（含现有数据）
- **When**: `mapcreator db migrate` 执行两次
- **Then**: 两次都成功（幂等），`schema_version` 升为 2，新增 `audit_log` 表，原有 annotation / relation 数据行数不变
- **Pass Condition**: 第二次 migrate 不报错，数据不丢
- **Evidence**: 迁移测试

### AC-9: 质量门禁
- **Type**: `rule`
- **Given**: 全部实现完成
- **When**: `ruff check .` / `ruff format --check .` / `mypy src` / `npm run check` / `uv run pytest tests -q`（非 DB 沙箱失败项除外）
- **Then**: 全部通过，无新增失败
- **Pass Condition**: 各命令退出码 0；pytest 无新增产品回归（已知沙箱 DB 失败项除外）
- **Evidence**: 命令输出

### AC-10: 5 站线路端到端可创建并渲染
- **Type**: `rubric`
- **Dimension**: 从 relation 创建到渲染的端到端完整性
- **Scale**: 1–5
- **Anchors**: 1 = relation 无法创建或构建不产出；3 = 能创建并构建出 relations.json，但站点详情不显示所属线路；5 = 创建 5 站线路 → 构建 → transit 几何正确渲染、站点详情显示所属线路与 seq 顺序、删除后 relations.json 与详情同步消失
- **Pass Threshold**: >= 4
- **Evidence**: 临时库 + build + API / 浏览器验证（`worlds/metro`）

## Open Questions
- [ ] relation 采用物理删除（schema 无 `deleted_at`）是否可接受？当前默认物理删除 + audit 留痕。若无异议按此实现。
