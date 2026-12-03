# M4 relation 与 QGIS 往返 - 实现计划

## 分支
- 实现分支：`feat/task-0010-relation-qgis`（从 `master` 切出，Approve 后创建）
- spec / tasks 文档位于 `.trae/specs/m4-relation-qgis-roundtrip/`

## Task 1: audit_log schema + 迁移 + schema_version 升到 2
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 在 `src/mapcreator/db/schema.sql` 新增 `audit_log` 表（`id INTEGER PRIMARY KEY, ts TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, action TEXT NOT NULL, before TEXT, after TEXT, actor TEXT NOT NULL DEFAULT 'local'`），并加索引 `idx_audit_log_entity`、`idx_audit_log_ts`。
  - `src/mapcreator/db/core.py` 的 `SCHEMA_VERSION` 升到 2；`init_schema` 含 audit_log。
  - 新增幂等迁移脚本 `src/mapcreator/db/migrations/0002_audit_log.sql`（`CREATE TABLE IF NOT EXISTS` + 索引）。
  - 确认 `db migrate` 能把 v1 库升到 v2 且可重放。
- **Acceptance Criteria Addressed**: AC-8
- **Test Requirements**:
  - `rule` TR-1.1: v1 老库跑一次 `db migrate` → `schema_version=2`、`audit_log` 表存在、原表行数不变；再跑一次不报错。证据：`tests/unit/test_db_migrate.py`（内存库或 tmp 库）。
- **Completion Evidence**:
  - 代码：`db/schema.sql` 加 `audit_log` 表 + 2 索引；`db/core.py` `SCHEMA_VERSION=2` + 新增 `migrate()`；`db/migrations/0002_audit_log.sql`（幂等）；`db/repo.py` 导出 `migrate`/`MIGRATIONS_DIR`；`cli_db.py` `db migrate` 接入；`build/pipeline.py` `SCHEMA_VERSION=2`；`db/dump.py` `LOGICAL_TABLES` 纳入 `audit_log`。
  - 测试：`tests/unit/test_db_migrate.py` 3/3 通过（v1→v2 建表+数据不丢、幂等、已是最新时 no-op）。
  - 门禁：`ruff check`/`ruff format --check` 对 `src/mapcreator/db` 通过。

## Task 2: relation 与 audit 的 store / repo 层
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 在 `db/store.py`（或新增 `db/relation_store.py` 经 `repo.py` 重导出）实现 relation CRUD：`list_relations` / `get_relation` / `create_relation` / `update_relation` / `delete_relation`（含成员 upsert，事务内写）。
  - 实现 `validate_relation_members(conn, relation)`：成员存在性（stop/platform → 未删除 annotation；section → 存在的 geometry 记录或构建几何）、`role` 白名单、`seq` 唯一、ID 正则、kind 注册。
  - 实现 `db/audit.py` 的 `append_audit(conn, entity_type, entity_id, action, before, after)`，在 relation 与现有 annotation 写路径的同一事务内调用（annotation 写入在 `store.py` 的 upsert / delete / restore 处接入）。
  - `dump.py` 的 `LOGICAL_TABLES` 增加 `audit_log`（按 `id` 排序），restore 后 verify-dump 覆盖。
- **Acceptance Criteria Addressed**: AC-2（校验逻辑）、AC-7（audit 写入）
- **Test Requirements**:
  - `rule` TR-2.1: 创建 relation 后 `get_relation` 返回成员按 seq 排序；删除后 `list_relations` 不含它且 `audit_log` 有 delete 行。证据：`tests/unit/test_relation_store.py`。
  - `rule` TR-2.2: 三类非法（成员不存在 / 非法 role / seq 重复）各被 `validate_relation_members` 拒绝。证据：同上。
  - `rule` TR-2.3: annotation create/update/delete 各写一条 audit，before/after 为合法 JSON。证据：`tests/unit/test_audit.py`。
- **Completion Evidence**:
  - 代码：
    - `models.py` 新增 `RelationMember`（role 枚举 stop/platform/section/child，seq≥0）与 `Relation`（`id/kind/name/attrs/members`，`extra=forbid`，ID 用已有 `REL_ID_RE` 校验）。
    - 新增 `db/audit.py`：`append_audit(conn, entity_type, entity_id, action, before=None, after=None, actor='local')` 写 `audit_log`（JSON `sort_keys`、紧凑分隔符、UTC 秒级 ts）；`list_audit(...)` 查询（id 倒序）。
    - 新增 `db/relation_store.py`：`list_relations` / `get_relation(include_members=)` / `get_relations_for_member`（Task 6 用）/ `create_relation` / `update_relation` / `delete_relation`。单事务 `BEGIN…COMMIT`（异常 `rollback`）；成员全量替换（`INSERT OR REPLACE` + `NOT IN` 删除剩余），按 `seq ASC, member_id ASC` 读取；create 时 before=null、delete 时 after=null，均写 audit。
    - 成员校验 `_validate_members`：kind 注册（传 `kinds` 时）、role 白名单、seq 唯一、stop/platform 需存在且未删除 annotation、section 需在 `known_feature_ids`（传时）。错误码：`KIND_NOT_REGISTERED` / `RELATION_MEMBER_INVALID_ROLE` / `RELATION_MEMBER_SEQ_DUPLICATE` / `RELATION_MEMBER_NOT_FOUND` / `RELATION_ALREADY_EXISTS` / `RELATION_NOT_FOUND`。
    - `db/store.py` 接入 audit：`upsert_annotation`（create/update，含 before 快照）、`soft_delete`（delete）、`restore`（restore）、`_mutate_live` 新增 `audit_action` 参数；均在原事务内 `append_audit`。
    - `db/repo.py` 导出 `append_audit`/`list_audit`/`create_relation`/`delete_relation`/`get_relation`/`get_relations_for_member`/`list_relations`/`update_relation`，`__all__` 已按字母序整理。
  - 测试：`tests/unit/test_relation_store.py`（4 个：CRUD+seq 排序+audit 动作序列、5 类非法拒绝、update/delete not-found、get_relations_for_member）、`tests/unit/test_audit.py`（annotation create/update/delete/restore 各 1 条）。全部内存库。
  - 命令与结果：`uv run pytest tests/unit/test_relation_store.py tests/unit/test_audit.py tests/unit/test_db_migrate.py -q` → **8 passed**；`uv run ruff check src tests` → All checks passed；`uv run ruff format --check src tests` → 57 files already formatted。
  - **未验证**：`uv run mypy src` 尚未跑（token 中断）。
- **设计偏差记录（重要，后续 Task 4/5 需遵循）**：`docs/DATA_SPEC.md` §4 定 relation 表**无 `revision`、无 `deleted_at`** → relation 不支持乐观锁 409，`PATCH` 为直接覆盖；删除为**物理删除**（`ON DELETE CASCADE` 清成员），audit 留痕。原 Task 4 描述中的「`revision` 冲突 → 409」不适用于 relation，实现时去掉该条。

## Task 3: relation 数据加载 + validate 接入
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: high
- **Depends On**: Task 2
- **Description**:
  - 新增 `data/relation.py`：`load_relations(conn_or_root)` 从工作库读 relation + 成员，返回稳定排序结构；`validate_relations(...)` 复用 Task 2 校验并转成 `DataValidationError`（含 `code` / `path` / `remediation`）。
  - `validate` 命令与 build 前校验接入 relation 校验（成员不存在等 → 中止，符合 DATA_SPEC §9）。
  - `describe --json` 可选输出 relation 计数。
- **Acceptance Criteria Addressed**: AC-2
- **Test Requirements**:
  - `rule` TR-3.1: 构造含非法 relation 的世界，`validate --json` 报对应错误且退出码 1。证据：集成测试用 tmp 世界。
- **Completion Evidence（仅编码，待验证）**:
  - 新增 `src/mapcreator/data/relation.py`：
    - `load_relations(data_root)`：`annotations.db` 存在则经 `repo.list_relations` 读取（成员按 seq 升序），否则返回 `[]`。
    - `validate_relations(relations, *, kinds, annotation_ids, feature_ids)`：返回问题清单（relation ID 重复 / kind 未注册 / seq 重复 / stop·platform 成员不在未删除标注集合 / section 不在几何集合）；`child` 暂不校验。
  - `build/pipeline.py`：`_collect` 加载 `relations` 并调用 `validate_relations` 并入统一 `problems`（失败 → `BUILD_VALIDATION_FAILED`）；返回 dict 新增 `relations` 键（供 Task 5）。
  - `build/pipeline.py` `validate()` 的 `counts` 新增 `relation_total`。
  - `cli.py` `validate` 非 JSON 输出追加「关系 N 条」。
  - **未做**：`describe --json` 的 relation 计数（原为可选）；`tests/integration` 的 TR-3.1 测试未写；未跑 ruff/mypy/pytest（按用户要求本次不测试）。

## Task 4: relation REST API
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: high
- **Depends On**: Task 2, Task 3
- **Description**:
  - 新增 `server/relation_routes.py`：`GET /api/relations`、`GET /api/relations/{id}`（只读模式可用）；`POST /api/relations`、`PATCH /api/relations/{id}`、`DELETE /api/relations/{id}`（仅编辑模式注册，未开启 → 404）。
  - 错误体复用 `edit_routes.py` 的统一格式（`code/message/path/feature_id/details/remediation`）；`revision` 冲突 → 409 `REVISION_CONFLICT`；成员不存在 / 非法 → 400；未找到 → 404。
  - `app.py` 按 `--enable-edit` / `--editable` 注册写端点；写操作在事务内写 audit。
  - 服务端生成 `rel.<kind>.<slug>` ID 并做全局唯一检查。
- **Acceptance Criteria Addressed**: AC-1
- **Test Requirements**:
  - `rule` TR-4.1: `POST` 建 5 站线路（5 stop + 1 section）→ `GET` 列表/详情成员按 seq 升序；`PATCH` 改名成功；`DELETE` 后消失；非法 member → 400 不写入。证据：`tests/integration/test_relations.py`（TestClient + 临时库）。
  - `rule` TR-4.2: 只读服务（无 `--enable-edit`/`--editable`）`POST /api/relations` → 404。证据：同上。
- **Completion Evidence（仅编码，待验证）**:
  - 只读 GET 放在 `server/routes.py`（复用其 `_db_session` 的 503 映射）：`GET /api/relations` → `{items, total}`；`GET /api/relations/{id}` → `{relation}`，缺失 404 `RELATION_NOT_FOUND`。
  - 新增 `server/relation_routes.py`：`register_relation_write_routes(app, *, store)` 注册 `POST/PATCH/DELETE`；`app.py` 在编辑分支调用（只读模式由既有 `disabled_write` 兜底 → 404）。
    - `POST`：未带 `id` 时按 `rel.<kind>.<slug>` 生成，冲突追加 `_2/_3`；带 `id` 则沿用并做唯一检查（`RELATION_ALREADY_EXISTS` → 409）。
    - `PATCH`：读取现有 relation → 合并载荷（id 不可改）→ 整体覆盖（**无 revision / 无 409**，见 Task 2 设计偏差）。
    - `DELETE`：物理删除（成员级联清）。
    - 载荷经 `Relation.model_validate`，失败转 `SCHEMA_INVALID`（400，含 `issues`）；`kinds` 传给 repo 做注册校验，section 成员存在性留给 build/validate（Task 3）。
  - `server/edit_routes.py` 的 `_http` 增加映射：`RELATION_NOT_FOUND` → 404，`RELATION_ALREADY_EXISTS` → 409，其余 relation 校验错误 → 400。
  - audit 由 `repo.create_relation/update_relation/delete_relation` 在同一事务写入（Task 2）。
  - **未做**：`tests/integration/test_relations.py`（TR-4.1/4.2）未写；未跑 ruff/mypy/pytest。

## Task 5: build 接入 relation（relations.json + manifest）
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - `build/pipeline.py` 的 `_collect` 增加 relation 收集；`_write_outputs` 写 `build/relations.json`（按 `id`、成员按 `seq` 稳定排序，无时间戳）。
  - `manifest.json` 的 `counts` 增加 `relation_total`；`schema_version` 升 2。
  - 两次构建 `relations.json` 字节一致。
- **Acceptance Criteria Addressed**: AC-3
- **Test Requirements**:
  - `rule` TR-5.1: 含 relation 的世界连续 build 两次，`build/relations.json` 哈希相同、`manifest.counts.relation_total` 正确。证据：`tests/integration/test_build_relations.py`。
- **Completion Evidence（仅编码，待验证）**:
  - `_write_outputs` 新增 `build/relations.json`：`{relations: [{id, kind, name, attrs, members:[{member_id, role, seq}]}]}`，relation 按 `id`、成员按 `(seq, member_id)` 排序，无时间戳。
  - `run()` 的 `manifest.counts` 新增 `relation_total`（`schema_version` 已在 Task 1 升到 2）。
  - `_input_paths` 改为 `annotations.json` 与 `annotations.db` **只要存在都计入**输入哈希（原为二选一），确保 relation（仅存 DB）变化会影响 `build_version`。
  - **未做**：`tests/integration/test_build_relations.py`（TR-5.1）未写；未跑 ruff/mypy/pytest。

## Task 6: 站点详情 relations 字段 + 只读线路列表端点
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: medium
- **Depends On**: Task 2, Task 5
- **Description**:
  - `server/routes.py` 的 `GET /api/annotations/{id}` 响应增加 `relations` 数组（该标注作为成员所属的线路，含 `id/name/role/seq`，按 seq 排序）。
  - 只读模式 `GET /api/relations` 返回线路列表（供左栏）；编辑模式同 Task 4。
  - `live_data.py` 实时出口同步 relations（编辑态下详情反映最新 relation）。
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `rule` TR-6.1: 某 annotation 是某 relation stop 成员（seq=2），`GET /api/annotations/{id}` 返回的 `relations` 含该条且 seq=2。证据：`tests/integration/test_server.py`。

## Task 7: QGIS 导出（export --qgis）
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: high
- **Depends On**: None（与 relation 独立；但需 Task 3 的 relation 读取以决定是否在 annotations.geojson 附带 relation，默认不附带）
- **Description**:
  - 实现 `qgis/roundtrip.py` 的 `export(config, out_dir)`：复制世界几何每层 `*.geojson` 到 `<out>/geometry/` 并经 format 规范化；生成 `<out>/annotations.geojson`（点 FeatureCollection，properties 含 `id/kind/parent_id/rank/min_zoom/max_zoom/icon/description/attrs`（JSON 字符串）/`names`（JSON 对象），坐标取 DB `lon/lat`）。
  - `cli.py` 的 `export` 命令实装 `--qgis`（默认 `--out build/qgis`）；`--static` 仍占位。
- **Acceptance Criteria Addressed**: AC-5（导出侧）
- **Test Requirements**:
  - `rule` TR-7.1: `export --qgis` 产出 `geometry/*.geojson` 与 `annotations.geojson`，后者 properties 含 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom` 且值正确。证据：集成测试。

## Task 8: QGIS 导入（geometry import + annotations import --geojson）
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: high
- **Depends On**: Task 7
- **Description**:
  - 实现 `geometry import --dir <dir>`：读目录下 `*.geojson`，按 kind → 文件名映射写回世界几何目录，校验（kind 注册 / 几何有效 / ID 合法）后原子替换，返回变更要素数。
  - 实现 / 复用 `annotations import --geojson <file>`：从 GeoJSON 导入标注到工作库，保留 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom`；`revision` 冲突处理同现有 `annotations import`（JSON 导出格式）。
  - 往返闭环：`export --qgis` → 不动 → `annotations import` 回临时库，字段不丢。
- **Acceptance Criteria Addressed**: AC-5（往返）
- **Test Requirements**:
  - `rule` TR-8.1: 导出 → 导入后，临时库中标注的 `attrs` / `names` / `rank` / `min_zoom` / `max_zoom` 与原值逐字段相等。证据：`tests/integration/test_qgis_roundtrip.py`（golden）。
  - `rule` TR-8.2: `geometry import` 写回后 `validate` 通过。证据：同上。

## Task 9: format 命令
- **Status**: `in_progress`（编码完成，测试未写未跑）
- **Priority**: medium
- **Depends On**: None
- **Description**:
  - 新增 `cli.py` `format` 实装（或放 `cli_format.py`）：遍历目标目录 `*.geojson`，用 `data/geometry.py` 的 `normalize` / `round_coord` 规范化（键稳定排序、6 位小数、去 `-0.0`、一个要素一行），原子写回；`--dir <dir>` 指定目标（默认 `world/geometry`）；`--check` 只比对不写，未规范化时退出码非 0。
  - QGIS 导入后文档提示运行 `format`。
- **Acceptance Criteria Addressed**: AC-6
- **Test Requirements**:
  - `rule` TR-9.1: 含重排 / 精度不一 / `-0.0` 的 GeoJSON 经 `format` 后与 golden 字节一致；`--check` 对规范化文件返回 0、对未规范化返回非 0。证据：`tests/unit/test_format.py`。

## Task 10: 端到端验收 + 门禁 + 文档
- **Status**: `in_progress`（文档已更新；端到端与门禁未执行）
- **Priority**: high
- **Depends On**: Task 1–9
- **Description**:
  - 在临时库（`var/editor-test/metro`）经 API 创建一条 5 站线路（5 stop + 1 section），build，验证：transit 几何渲染、站点详情返回所属线路与 seq、删除后 relations.json 与详情同步消失（AC-10 端到端）。
  - 跑全门禁：`ruff check .` / `ruff format --check .` / `mypy src` / `npm run check` / `uv run pytest tests -q`（DB 沙箱失败项由人类终端补跑，记录说明）。
  - 人类终端补跑：`db migrate`、`export --qgis` 往返、`format`、`annotations import --geojson` 真实写库。
  - 更新 `docs/STATUS.md`、`docs/DATA_SPEC.md`（若字段变更）、`TODO.md`（TASK-0010 标记完成）、`docs/ARCHITECTURE.md`（端点清单）；新增 ADR 入 `docs/DECISIONS.md`（relation 物理删除 + audit 进 dump 的决策）。
- **Acceptance Criteria Addressed**: AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-10.1: 5 站线路端到端创建 → 构建 → 详情显示所属线路 seq → 删除后消失。证据：临时库 + API 脚本 + （可选）浏览器截图。
  - `rubric` TR-10.2: 端到端完整性；scale 1–5；anchors 1=无法创建/不渲染，3=能创建构建但详情不显示线路，5=全链路正确；threshold >= 4；evidence 同上。
  - `rule` TR-10.3: ruff / mypy / biome / pytest 门禁通过，无新增产品回归。证据：命令输出。

## Task 6–10 编码证据（2026-12-03，未验证）

- **Task 6**：`server/routes.py` 的 `GET /api/annotations/{id}` 在同一 `_db_session` 内取 `repo.get_relations_for_member`，响应新增 `relations`（`id/kind/name/role/seq`，按 seq）；删除旧 `_load_annotation` 与未用的 `Annotation` 导入。只读 `GET /api/relations[/{id}]` 已可用（Task 4），编辑模式因详情走编辑库天然同步，`live_data.py` 无需改动。
- **Task 7**：`qgis/roundtrip.py` `export(config, out_dir)`：按 `document.layers` 每层 `dump_layer` 到 `<out>/geometry/<layer.id>.geojson`（规范化、稳定排序）；`annotations.geojson` 为点 FeatureCollection，properties 含 `id/kind/parent_id/geometry_id/label_mode/rank/min_zoom/max_zoom/icon/description/attrs(JSON 字符串)/names(JSON 字符串)`，坐标 `round_coord`。`cli.py export --qgis`（默认 `--out build/qgis`）实装；`--static` 仍占位。
- **Task 8**：`import_geometry(config, directory)`：按 `*.geojson` 的 stem 匹配 `layer.id`，`load_layer` 校验后 `dump_layer` 原子写回世界几何目录，返回要素总数；未知文件名 → `QGIS_LAYER_UNKNOWN`。`import_annotations(config, path, *, db_path=None)`：解析 FeatureCollection → `Annotation.model_validate`（attrs/names 兼容 JSON 字符串或对象）→ `repo.upsert_annotation`。`cli.py geometry import --dir`、`cli_db.py annotations import-geojson --geojson [--db]` 实装。
- **Task 9**：`data/geometry.py` 提取 `render_layer(path, features) -> str`，`dump_layer` 复用之（字节一致）；`cli.py format` 实装 `--dir`（默认 `world`）/`--check`（不写，未规范化退出码 1），非法要素经 `data_error_from` 报 `SCHEMA_INVALID`。
- **Task 10（文档部分）**：更新 `docs/STATUS.md`（分支/里程碑/下一步/证据）、`docs/ARCHITECTURE.md`（relation 端点与约定）、`TODO.md`（TASK-0010 状态注记）、`docs/DECISIONS.md`（ADR-025 relation 物理删除 + audit 进 dump）。
- **未做**：Task 6–9 的测试未写；全部门禁（ruff/mypy/pytest）与 5 站线路端到端、QGIS 往返 golden 未执行，需人类终端补跑。

---

## 中断进度（2026-12-03，token 不足暂停）

**分支**：`feat/task-0010-relation-qgis`（工作区保持现状，**未 commit**——按约定由人类决定提交）。

**已完成**：Task 1、Task 2（代码 + 测试 + ruff 均通过）；Task 3–10 编码与文档完成（测试未写未跑）。

**本轮改动文件清单**（供恢复时核对 `git status`）：
- 新增：`src/mapcreator/db/audit.py`、`src/mapcreator/db/relation_store.py`、`src/mapcreator/data/relation.py`、`src/mapcreator/server/relation_routes.py`、`tests/unit/test_relation_store.py`、`tests/unit/test_audit.py`
- 修改：`src/mapcreator/models.py`（`Relation/RelationMember`）、`src/mapcreator/db/store.py`（audit）、`src/mapcreator/db/repo.py`（导出）、`src/mapcreator/build/pipeline.py`（relation 加载/校验、relations.json、relation_total、输入哈希）、`src/mapcreator/cli.py`（validate 关系数、format、export --qgis、geometry import）、`src/mapcreator/cli_db.py`（annotations import-geojson）、`src/mapcreator/data/geometry.py`（render_layer）、`src/mapcreator/qgis/roundtrip.py`（导出/导入实装）、`src/mapcreator/server/routes.py`（GET relations、详情 relations）、`src/mapcreator/server/edit_routes.py`（错误码映射）、`src/mapcreator/server/app.py`（注册写路由）、`docs/STATUS.md`、`docs/ARCHITECTURE.md`、`docs/DECISIONS.md`、`TODO.md`
- Task 1 遗留：`db/schema.sql`、`db/core.py`、`db/migrations/0002_audit_log.sql`、`cli_db.py`、`build/pipeline.py`、`db/dump.py`、`tests/unit/test_db_migrate.py`

**恢复后第一步（按顺序）**：
1. `git status -sb` 确认仍在 `feat/task-0010-relation-qgis`，且上述文件改动都在。
2. 跑门禁：`uv run ruff check src` / `uv run ruff format --check src` / `uv run mypy src` / `uv run pytest tests -q`（DB 写库用例交人类终端）。修复本轮静态问题。
3. 补写 Task 3–9 的测试：`tests/integration/test_relations.py`（TR-4.1/4.2）、`test_build_relations.py`（TR-5.1）、`test_qgis_roundtrip.py`（TR-7.1/8.1/8.2）、`tests/unit/test_format.py`（TR-9.1）。
4. 执行 Task 10 端到端验收（5 站线路 → build → 详情 → 删除），更新 STATUS 证据后把各 Task 标 `completed`。
5. 注意：relation 无 `revision`，**不要**加 409 冲突逻辑（见 Task 2 设计偏差记录）。

**关键约束提醒**：
- 所有 DB 单元测试用内存库（`:memory:`），沙箱会拦截文件型 SQLite 的 `unlink` 热日志；真实写库/迁移验证交人类终端。
- 不要 `git commit`/`push`/安装依赖，除非人类明确要求。
- Edit 前必须重新 Read 目标文件（历史 Read 输出可能被压缩截断）。
