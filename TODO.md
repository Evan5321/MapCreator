# TODO List

> 这是**唯一**的任务清单。`docs/STATUS.md` 只记录"做到哪了"，本文件记录"要做什么"。
> 每个任务都必须满足 [`AGENTS.md`](AGENTS.md) 第 6 节 DoD 才能标记完成。
> 状态：`[ ]` 未开始 · `[~]` 进行中 · `[x]` 完成 · `[!]` 阻塞

## 里程碑

| 里程碑 | 交付物 | 验收标准 | 状态 |
|---|---|---|---|
| **M0 骨架与契约** | 仓库结构、CLI 骨架、config、schema、mini-world、`doctor`/`check`、Web 构建 | `doctor` 全绿；`check` 通过；`serve` 显示可缩放样例 | `[~]` |
| **M1 浏览与分级标注** | 构建合并视图、MapLibre 页面、缩放带、点/线标注、碰撞、点选详情、URL 状态 | z0→z17 正常；标注按规则出现/消失；无控制台错误 | `[x]` |
| **M2 搜索与 SQL** | FTS5/RTree、搜索 API/UI、只读 SQL、导入导出、dump/restore | 中/英/别名可搜（含 2 字词）；dump 往返一致 | `[x]` |
| **M3 编辑器** | Terra Draw 点/线/面、属性表单、保存校验、撤销/重做、软删除 | 三类几何可增删改；非法输入被拒；刷新可见 | `[x]` |
| **M4 交通与运维** | relation、地铁/公交线路与有序站点、QGIS 往返、批量导入、审计日志 | 5 站线路可渲染；往返不丢字段 | `[ ]` |
| **M5 性能与分发** | 分片优化、简化、可选 PMTiles、性能基准、打包说明 | 性能预算达标；文档完整 | `[ ]` |

---

## M0 骨架与契约

### `[~]` TASK-0001 仓库骨架

- **Goal**：让仓库可运行、可检查、可提交。
- **Scope**：`pyproject.toml`、`uv.lock`、`package.json`、`package-lock.json`、`biome.json`、`ruff`/`mypy` 配置、`vite` 骨架、`.gitignore`、`.gitattributes`、`git init`。
- **Out of scope**：任何业务功能、任何 `mapcreator` 子命令。
- **Acceptance**：
  - [x] 目录树、`pyproject.toml`、`package.json`、`biome.json`、`.gitignore`、`.gitattributes`、`.editorconfig`、`git init` 完成。
  - [x] 骨架一致性静态校验通过（27 kind、6 band、JSON/Python 语法、kind→schema/palette 引用）。
  - [x] `uv sync` 可复现；`uv.lock` 已提交（46 包，2026-11-18 安装）。
  - [x] `npm ci` 可复现；`package-lock.json` 已提交（55 包，2026-11-18 安装）。
  - [x] `ruff check` / `ruff format --check` / `mypy src` 通过。
  - [x] `npm run build` 产出 `web/dist/index.html`。
  - [x] `.gitignore` 排除 `build/`、`dist/`、`web/dist/`、`*.db`、`artifacts/`、`logs/`、`node_modules/`、`.venv/`。
  - [ ] `docs/ENVIRONMENT.md` 的许可证与版本已逐项核对并改为确定值。
- **阻塞**：仅剩许可证核对（人工）；依赖已安装，重装用 `scripts/install-deps.ps1`。
- **Evidence**：`doctor --json` 全绿；`ruff`/`mypy`/`pytest`/`npm run build` 输出见 `docs/STATUS.md`「最近证据」。
- **Deps**：无

### `[x]` TASK-0002 CLI 与 `doctor`

- **Goal**：一个入口、统一 JSON、稳定退出码。
- **Scope**：`src/mapcreator/cli.py`、`errors.py`、`config.py` 骨架；`doctor` 子命令。
- **Acceptance**：
  - [x] `uv run mapcreator --help` 列出全部子命令。
  - [x] `doctor --json` 输出 Python/uv/Node/npm 版本、SQLite FTS5/RTree/trigram、Playwright、可选工具（QGIS/Docker/tippecanoe）。
  - [x] 缺失项给出 `remediation`；退出码按 9.5（0/1/2/3/4）。
  - [x] 同一输出结构有单测（fixture 模拟缺失项）。
- **Evidence**：`doctor --json` 输出（必需项全绿、退出码 0）；`tests/unit/test_doctor.py` 5 条用例。
- **Deps**：TASK-0001

### `[x]` TASK-0003 配置与 schema

- **Scope**：`config/world.toml`、`kinds.toml`（27 个 kind）、`zoom_bands.toml`（6 带）、`palette.toml`；`schemas/*.json`；`world/world.json`；`tests/fixtures/mini-world/`。
- **Acceptance**：
  - [x] 4 个 TOML 可被 Pydantic 加载，非法值报错含字段路径。
  - [x] JSON Schema 由模型导出（`schemas/*.schema.json`），与 `DATA_SPEC` 一致。
  - [x] mini-world 满足 `DATA_SPEC`（1 大陆、1 海、2 河、1 山脉、2 城、5 POI、1 地铁线）。
  - [x] `mapcreator describe --json` 输出计数与 bounds。
- **Evidence**：schema 文件、`describe --json`。
- **Deps**：TASK-0002

### `[x]` TASK-0004 数据库层

- **Scope**：`src/mapcreator/db/schema.sql`、`migrations/`、`repo.py`；`annotation_name`；FTS/RTree 触发器；dump/restore/verify。
- **Acceptance**：
  - [x] `db restore` → `db verify-dump` → `db dump` 往返一致（逻辑表字节级）。
  - [x] 名称 `is_primary` 唯一约束生效；缺主名被拒。
  - [x] `search_text` 与名称表不一致时 `verify-dump` 失败。
  - [x] 触发器维护 FTS/RTree；软删除后查询过滤正确。
  - [x] 搜索：2 字走 LIKE、3 字走 MATCH，均有单测。
  - [x] 上述往返在**真实路径** `world/annotations.db` 上通过（人类终端，2026-11-19）。
- **环境备注**：曾出现 `db init` 退出码 4（`no such table: main.annotation_name`、DB 0 字节 + 512 B 残留 journal）。定位为 **Agent 运行环境拦截文件删除**（`os.unlink` 返回成功但文件仍在）→ SQLite 热日志残留、重开回滚；磁盘与 SQLite 本身正常。**写库命令请在人类终端执行**；无需 TRUNCATE/迁盘/白名单。
- **Evidence**：`annotations import` → `count: 8`；`db dump` → `world/annotations.sql`（5489 B、`schema_version: 1`）；`db restore` → ok；`db verify-dump` → `checked: logical-tables`；`annotations.db` 114688 B；pytest `38 passed, 1 skipped`。
- **Deps**：TASK-0003

### `[x]` TASK-0005 构建合并

- **Scope**：`build/pipeline.py`、`bands.py`、`manifest.py`；原子发布。
- **Acceptance**：
  - [x] `validate` 只校验不产物；`build` 产物落在 `.tmp-build/` 后原子替换（失败保留上次产物）。
  - [x] 合并视图 `build/unified.geojson` 与 `build/annotations.export.json` 生成。
  - [x] `manifest.json` 含输入哈希、计数、`build_version`、推导 bounds，**无时间戳**。
  - [x] 同输入连跑两次产物字节一致（除字体/图标）。
- **Evidence**：`tests/unit/test_build.py`、`tests/integration/test_build_mini_world.py`；`pytest` 38 passed / 1 skipped；`validate --root tests/fixtures/mini-world --json` → 6 几何 / 8 标注，6 个带标签数 0/2/3/5/8/5。
- **Deps**：TASK-0004

### `[x]` TASK-0006 样式与前端地图

- **Scope**：`build/style.py`、`web/src/{main,map,api,ui}.js`、`styles/base.maplibre.json`。
- **Acceptance**：
  - [x] `serve` 打开显示可缩放地图，`#z/lat/lon` 生效（含同页 hash 变化同步）。
  - [x] 6 个带按边界加载/卸载标签分片（`/api/data/{band}`）；带内按 `kinds.toml` 的 kind 区间生成 `minzoom/maxzoom`（D-018）。几何统一源 + 每带裁剪/卸载策略留 TASK-0012。
  - [x] 点标注按 rank 与 zoom 显示；标签按 rank 排序并做屏幕空间贪心碰撞（ADR-021）。
  - [x] 样式通过 style-spec 校验；截图已查看。
- **Evidence**：`z6.50` 截图（标签 2：烬堡/银流城）；`z13.00` 截图（band z13-15、标签显示）；style-spec `style-spec OK`；详见 `docs/STATUS.md`。
- **Deps**：TASK-0005

## M1 浏览与分级标注

### `[x]` TASK-0007 详情与 URL 状态

- **Scope**：点选 → `/api/annotations/{id}` → 详情面板；`#sel=`；多语言显示 `#lang=`。
- **Acceptance**：
  - [x] 点选（圆点或 DOM 标签）→ 侧栏详情 + 选中圆环；点空白处关闭。
  - [x] `#z/lat/lon?sel=<id>&lang=<lang>` 可复制还原；选中后 hash 保留 `sel`。
  - [x] 详情叠加全部语种名称，`#lang=` 决定标题语种（zh→溪畔小学 / en→Brook School）。
  - [x] 详情含有效 zoom（NULL 回填 kind 默认，不回写库）、坐标、rank、几何、revision、attrs。
  - [ ] E2E 断言 `selectedId`（`window.__app` 已暴露，属 TASK-0011 Playwright）。
- **Evidence**：`/api/annotations/anno.school.brook` → 200（`min_zoom 12 / max_zoom 17`、双语名称）；缺失 ID → 404 `ANNOTATION_NOT_FOUND`；无 DB → 503 `DB_MISSING`；截图 `brook_school_selected.jpg`（侧栏 Brook School + 双语 + 圆环 + 状态栏 `选中 anno.school.brook`）。
- **Deps**：TASK-0006

## M2 搜索与 SQL

### `[x]` TASK-0008 搜索

- **Scope**：`/api/search`、搜索 UI、flyTo+高亮、`/api/query`（`--enable-sql`）、CLI `query`。
- **Acceptance**：
  - [x] 中/英/别名/2 字词可搜（2 字走 LIKE、≥3 字走 FTS trigram，D-017）。
  - [x] 搜索 p95 ≤ 100 ms（实测 HTTP p95 50.69 ms、p50 39.74 ms，200 次，107 条标注；另有 3000 条库的 pytest 断言）。
  - [x] 只读 SQL 拒绝非 SELECT/WITH、多语句与 `ATTACH`/`PRAGMA` 等；只读 URI + `query_only` 双保险。
  - [x] 非法 SQL 返回 `SQL_FORBIDDEN` / `SQL_MULTI_STATEMENT` / `SQL_INVALID`，未开启时 404。
  - [x] 前端：顶栏搜索框、结果下拉、键盘 ↑↓/Enter/Esc、点击结果 flyTo + 选中高亮；1280×720 无溢出。
  - [x] `serve --db` 可指定标注库（演示世界验证用；默认仍为 `world/annotations.db`）。
- **Evidence**：`tests/unit/test_readonly_sql.py` 16 项、`tests/unit/test_search_perf.py` 2 项、`tests/integration/test_server.py` 新增 5 项；Playwright `var/tmp/search_e2e.py` 17 项全通过、console/page 错误 `[]`；截图 `var/screenshots/search-1280.png`。
- **Deps**：TASK-0007
- **已知限制**：默认 `world/annotations.json` 仍有 `anno.metro_line.blue → geo.metro.blue` 缺失几何，`build` 会拒绝；演示世界用 `worlds/metro`。

## M3 浏览/编辑界面

### `[x]` TASK-0013 UI 外壳（浏览）

- **Goal**：把现有地图页升级为现代电子地图风格的三栏外壳，浏览模式只读。
- **Scope**：`web/src/shell.js`、`panels.js`、`layers.js`、`shortcuts.js`；顶栏、左栏（图层 → 标注列表 → 世界信息，可收起）、右侧详情重排、状态栏；`index.html`/`style.css` 重排；桌面端（≥1280×720）。
- **Out of scope**：编辑工具栏/绘制/属性卡（TASK-0009）；搜索框（TASK-0008）。
- **Acceptance**：
  - [x] 浏览模式只渲染地图与只读面板，**不出现**工具栏/绘制控件。
  - [x] 左栏顺序为图层、标注列表、世界信息；按钮可收起（`Ctrl+\` 由 `shortcuts.js` 绑定，输入控件内不拦截，未单独复测）；图层开关生效（点标注 kind 同时隐藏 WebGL 点层与 DOM 标签）。
  - [x] 详情面板保留 TASK-0007 行为（多语种、`#sel=`/`#lang=`、点选与关闭）；带 `#sel=` 刷新后自动恢复。
  - [x] 1280×720 下无溢出/遮挡；`npm run check`、`npm run build` 通过；附截图。
- **Evidence**（2026-11-19）：`npm run check` → 18 files 0 问题；`npm run build` → `dist/assets/index-Dqz9IUYj.js`；Playwright 1280×720 断言 `sections=['图层','标注列表','世界信息']`、左栏底部 664 < 720、点选后 `selectedId=anno.city.emberhold` 且详情标题「烬堡」、关闭「全部点标注」后 `labels 0 / labelNodes 0`。截图见 `STATUS.md` 最近证据。
- **Deps**：TASK-0007
- **方案**：[`docs/CIV_ATLAS_UI_PORT.md`](docs/CIV_ATLAS_UI_PORT.md)

### `[x]` TASK-0009 编辑器（阶段 A 编辑界面；阶段 B/C 落库）

> 分支约定：阶段 A 在 `feat/civ-atlas-ui` 只做 UI；阶段 B/C 在 `feat/task-0009-editor-persistence` 接入写端点。

**阶段 A（本分支，纯前端，2026-11-23 已完成）**：

- **Scope**：`editor.js`（Terra Draw + 官方适配器 `terra-draw-maplibre-gl-adapter`）、`history.js`、`inspector.js`；工具条（选择/点/线/面/矩形/删除）、选择/拖拽/删除、顶点编辑、撤销/重做、**左栏属性编辑**、导出 `annotations.json` + `geometry.geojson`。
- **Acceptance**：
  - [x] 浏览模式仍无编辑控件；切到编辑态才挂工具条与绘制手柄。
  - [x] 点/线/面各画一条；拖拽锚点、顶点编辑、同绘制模式要素间吸附生效。
  - [x] 属性编辑在左栏（kind、主名/多语言名、rank、min/max zoom、description、attrs），非法输入就地报错；右侧详情保持只读。
  - [x] 撤销/重做覆盖绘制、拖拽与属性修改。
  - [x] 导出 JSON 通过 `mapcreator annotations import` 共用的 `load_export` 校验。
  - [x] 1280×720 截图无页面溢出；`npm run check`、`npm run build` 通过。
- **Evidence**：主 E2E 34 项、补充 E2E 29 项全部通过，无 console/page 错误；截图与导出校验详见 `docs/STATUS.md`。真实 SQLite 写库导入未执行（Agent 写库限制）。
- **Deps**：TASK-0013
- **视觉验证数据**：`worlds/metro`（地铁演示世界，已入库）可用 `uv run mapcreator build --root worlds/metro` 重建产物后观察绘制/标签；不属验收数据。

**阶段 B：临时库（2026-11-30 已完成）**：

- **Scope**：新增 `server/editing.py`（编辑存储：播种、全量读取、标注/几何写入、软删/恢复）与 `server/edit_routes.py`（`GET/POST/PATCH/DELETE /api/annotations`、`POST/DELETE /api/geometry`）；`serve --editable --editor-db var/editor-test/annotations.db`，默认路径 `var/editor-test/`；`world/annotations.db` 与 `world/geometry/` 拒绝作为目标。
- **Acceptance**：
  - [x] 首次启动从 `build/annotations.export.json` 播种标注、从 `build/unified.geojson` 播种几何；跨重启保留。
  - [x] 进入编辑模式一次性 `GET /api/annotations` 载入全部标注与几何并注入 Terra Draw。
  - [x] 保存即写临时库与 `var/editor-test/geometry/*.geojson`；刷新后仍在；`world/annotations.db` 修改时间不变。
  - [x] 临时库路径不在 `var/` 或等于正式库时启动失败（`EDITOR_DB_OUTSIDE_VAR`）。

**阶段 C：正式库（2026-11-30 已完成，待人类终端写库验收）**：

- **Scope**：`serve --enable-edit` 复用同一写路径指向 `world/annotations.db`；前端按 `/api/health` 的 `edit` 决定保存/导出模式。
- **Acceptance**：
  - [x] `revision` 冲突返回 409 `REVISION_CONFLICT`，前端在属性表单就地显示且不覆盖。
  - [x] 软删除/恢复（`DELETE /api/annotations/{id}?restore=true`）；删除两次确认，不物理删行。
  - [x] 删除被引用几何返回 409 + 引用列表；`?cascade=true` 软删引用标注，恢复标注时一并还原几何。
  - [x] 线/面几何按 kind 定位唯一图层，`dump_layer` 稳定排序 + 坐标 6 位小数 + 原子替换。
  - [x] 点标注不建几何（D-015）；`label_mode=none` 允许无名称占位记录。
  - [x] attrs 按 kind 的 `attrs_schema` 校验（`ATTRS_INVALID`），`/api/world` 暴露 schema；左栏属性表单按 schema 生成数字/布尔/枚举/数组字段，额外键保留 JSON 兜底。
- **Evidence**：`tests/integration/test_editing.py` 7 项、`tests/unit/test_db.py` 无名称占位 1 项；Playwright 落库验收 41 项（`var/tmp/editor_persistence_e2e.py`，含线 PATCH、级联删除、缺主名与非法 attrs 拒绝）；详见 `docs/STATUS.md`。
- **未验证**：Agent 未在人类终端写真实 `world/annotations.db`，正式库写入由人类按 `docs/EDITOR.md` §4 验收。

- **Deps（B/C）**：TASK-0008
- **方案**：[`docs/CIV_ATLAS_UI_PORT.md`](docs/CIV_ATLAS_UI_PORT.md)、[`docs/EDITOR.md`](docs/EDITOR.md)

### `[x]` TASK-0015 点位图标与语义配色（仿电子地图）

- **Goal**：让地图上的点/线/面不再是单色圆点，而是像真实电子地图那样——山体深绿、水体浅蓝、建筑群浅蓝灰、道路浅黄、各类 POI 用带底色的圆形图标（商场、政务、学校、医院、公园、车站等）。
- **Scope**：
  - `config/palette.toml`：新增面状/线状语义色与 POI 图标底色（参考图语义：山体/森林深绿、公园浅绿、水体浅蓝、居住/建筑群浅蓝灰、主干道浅黄、次干道白；POI 底色 商业紫 / 政务红 / 教育蓝 / 医疗红 / 公园绿 / 交通灰蓝），按深色底图提升明度与对比。
  - `config/kinds.toml`：补全所有 point kind 的 `icon`（当前 `continent`/`ocean`/`sea`/`island`/`mountain_range`/`forest`/`country`/`region`/`village`/`district` 缺图标）；新增 `government` kind（政务机构，商场继续复用 `market`）。
  - 数据契约：`docs/DATA_SPEC.md` §8 与 `schemas/kinds/` 同步新增 `government`；`kinds.toml` 的 `attrs_schema` 指向 `_empty.schema.json`。
  - 图标资源：`assets/icons/*.svg`（Maki CC0，引入时补 `width`/`height`），Vite 以 `public/` 方式拷贝到 `dist/icons`。
  - 渲染：复用现有 DOM 标签层（[labels.js](../web/src/labels.js)）在名称前渲染图标并跟随碰撞剔除；WebGL 点层保留为可关闭的底点，不新增 sprite 构建与运行时依赖。
  - 左栏图例与搜索结果色点、详情面板色块同步读取同一 palette，不硬编码。
- **Out of scope**：不换整体明/暗主题（保持深色底，给图标加描边/halo 适配）；不改编辑器绘制交互；不引入字体图标（继续遵守 ADR-021 无 glyph）；不新增 MapLibre symbol/sprite 图层。
- **Acceptance**：
  - [x] 所有 point kind 都有可渲染的图标（21 个去重图标覆盖 25 个 point kind）；配置层新增 `KIND_ICON_MISSING`，point 类缺 icon 直接报错。
  - [x] 面状/线状图层颜色全部来自 `palette.toml`；山体、陆地、水体、道路在样式与 pytest 中按新配色断言。演示数据没有 road / park 几何，道路与公园仅做配置与样式校验，未做视觉验证。
  - [x] 商场（market，紫 `#a678f0`）、政府机构（government，红 `#e0525a`）已写入 palette 与 `/api/world`；演示世界无这两类标注，改用 station 图标验证了「彩色圆底 + 白色符号」渲染机制。
  - [x] 图例、列表、搜索结果、详情面板颜色与地图同源（均由 `/api/world` 的 kind 颜色驱动）。
  - [x] `npm run check`（20 files）、`npm run build`（22 modules）、`python -m pytest`（73 passed, 1 skipped）通过。
  - [x] 截图 1280×720 与 2× 局部放大图已人工核对；Maki 8.2.0（CC0-1.0）已登记 `docs/DEPENDENCIES.md` 与 `assets/ATTRIBUTION.md`。
- **Evidence**（2026-11-30）：`assets/icons/*.svg` 21 个（目录哈希 `403bf33c…534919`）；Playwright `var/tmp/icons_e2e.py` 9 项全通过，无 console/page 错误；截图 `var/screenshots/icons-terrain-1280.png`（全城配色）、`icons-zoom.png`（2× 图标细节）。
- **Deps**：TASK-0006（样式生成）、TASK-0013（图例/列表）、TASK-0008（搜索结果色点）
- **已确认（2026-11-30）**：
  1. 图标集：**Maki（CC0）**，版本 8.2.0。
  2. kind：**新增 `government`**；商场复用 `market`。
  3. 配色：**保留语义、按深色底图调亮**（不照搬浅色值，不切浅色主题）。

## M4 交通与运维

### `[ ]` TASK-0010 relation 与 QGIS 往返

- **Scope**：`relation`/`relation_member` CRUD、线路渲染、`export --qgis` / `import`、`format`、审计日志。
- **Acceptance**：5 站线路可创建并渲染；往返不丢 `attrs`/`names`/`rank`/zoom（golden 守）。
- **Deps**：TASK-0009
- **状态**：Task 1–9 编码完成（2026-12-03，分支 `feat/task-0010-relation-qgis`）；**门禁与端到端验收待人类终端执行**（pytest/ruff/mypy/浏览器）。

## M5 性能与分发

### `[ ]` TASK-0011 测试与证据收口

- **Scope**：golden 全量、Playwright E2E、`check --full`、`artifacts/perf.json`。
- **Acceptance**：`check --full` 一条命令覆盖格式/类型/单测/校验/构建/E2E；性能基线入库。
- **Deps**：TASK-0009

### `[ ]` TASK-0012 性能优化

- **Scope**：实测后调 `simplify_tolerance`、每带裁剪策略、source 卸载策略。
- **Acceptance**：`docs/TESTING.md` §5 全部预算达标，或有 ADR 说明例外。
- **Deps**：TASK-0011

---

## 待决策（未确认前不得实现）

| 项 | 说明 | 阻塞 | 处置 |
|---|---|---|---|
| `[ ]` 静态导出 | 是否含搜索、目标包体 | M5 之后 | 需要人类确认（§18.2 #1） |
| `[ ]` 真实世界内容 | 地名、密度、首批地区 | M1 之后 | 需要人类提供数据或生成规则 |
| `[x]` 图标集选型 | 视觉规格、许可证 | — | 已确认 **Maki（CC0）**，由 TASK-0015 落地 |
| `[x]` 新增 kind（government） | 参考图有政府机构，现有 27 kind 未覆盖 | — | 已确认新增 `government`；商场复用 `market`；由 TASK-0015 同步 `DATA_SPEC`/schema |
| `[x]` 撤销历史持久化 | 是否跨会话保留 | — | 已确认（2026-12-01）：**只做会话内**（快照栈上限 100），不落库 |
| `[ ]` 多世界 | 是否支持切换 `world/` | 不阻塞 | 先假定单世界；`worlds/metro` 只是演示数据集，未开启多世界 |

## 与 v0.2 契约的编号映射

`DEVELOPMENT_PREP.md` §12.2 列了 10 个任务（0001–0010），这里拆分为 0011–0015：把“详情与 URL 状态”从原 TASK-0006 中独立、把“性能优化”从原 M5 中独立，并新增 civ-atlas 浏览外壳（TASK-0013）与点位图标/语义配色（TASK-0015）。**TASK-0014 预留给编辑落库阶段 B 的临时测试库**（见 `.gitignore` 注释），暂不单列任务。对应关系：

| 原编号 | 本文件 |
|---|---|
| 0001 仓库骨架 | TASK-0001 |
| 0002 CLI 与 doctor | TASK-0002 |
| 0003 配置与 schema | TASK-0003 |
| 0004 数据库层 | TASK-0004 |
| 0005 构建合并 | TASK-0005 |
| 0006 样式与前端地图 | TASK-0006 + TASK-0007 |
| 0007 搜索 | TASK-0008 |
| 0008 编辑器 | TASK-0009 |
| 0009 测试与证据 | TASK-0011 |
| 0010 QGIS 往返 + 文档收尾 | TASK-0010 |
| （新增）性能优化 | TASK-0012 |
| （新增）civ-atlas 浏览外壳 | TASK-0013 |
| （预留）编辑临时测试库 | TASK-0014（暂不单列） |
| （新增）点位图标与语义配色 | TASK-0015 |

## 维护规则

- 完成任务时：勾选本文件 → 更新 `docs/STATUS.md` → 必要时在 `docs/DECISIONS.md` 追加 ADR。
- 新任务必须写清 Goal/Scope/Out of scope/Acceptance/Evidence/Deps。
- 一个任务一个垂直切片；不把"重构"塞进功能任务。
- 发现任务描述与 `DATA_SPEC` 冲突时，先改文档再写代码（spec-first）。
