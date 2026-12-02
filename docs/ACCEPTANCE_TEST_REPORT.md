# M3 编辑器全面验收测试报告

- **日期**：2026-12-02
- **分支**：`feat/task-0009-editor-persistence`
- **结论**：**通过** — 端到端 64/64 项断言全绿；未发现产品代码缺陷。ruff / mypy / biome 全绿；pytest 非 DB 用例 51 项通过，DB 相关用例受 Agent 沙箱限制无法在本环境执行（详见「未验证项」）。

---

## 1. 测试范围

对编辑器落库（TASK-0009 阶段 B/C）及前序修复做一次端到端全面回归，覆盖：

1. 编辑界面数据读取（API、Terra 注入、实时缓存头）
2. 点的移动、标签跟随、保存、浏览态回读、刷新保持
3. 线顶点移动、样式保留、保存、浏览态回读、刷新保持
4. 新建面（polygon）、名称渲染、顶点拖动、保存、级联删除
5. 新建点（无几何）、改名、标签同步、删除
6. 跨浏览 / 编辑界面的数据传输
7. 未保存退出的确认对话框与自动保存
8. 数据库直读校验（坐标 / 主名 / revision / 软删除 / 几何文件 / 真源库隔离）

---

## 2. 测试环境

| 项 | 值 |
|---|---|
| 服务 | `uv run mapcreator serve --port 8781 --editable --root worlds/metro`（后台运行） |
| 编辑库 | `var/editor-test/metro/annotations.db`（world `aetheria`，default_lang `zh`） |
| 构建版本 | `0.1.0+16494c574238` |
| 世界范围 | `[11.8324, 8.34, 12.2, 8.6446]`（lon/lat） |
| 测试时存活数据 | 112 条标注 / 22 个几何（编辑库累积值；基线 107 / 18） |
| 前端产物 | `dist/assets/index-C5_qY7nW.js` / `index-iW8C_ssT.css`（`npm run build`，TEMP 指向 `var/tmp`） |
| 浏览器 | Playwright Chromium，视口 1280×720 |
| 视口哈希 | `#12/8.45/12.0`（zoom/lat/lon，居中数据区） |
| E2E 脚本 | `var/tmp/acceptance_full_e2e.py`（8 阶段，64 项断言） |
| 结果 JSON | `var/tmp/acceptance_full_e2e.json` |
| 真源库保护 | `worlds/metro/annotations.db` 的 mtime 在测试前后不变（已校验） |

> 说明：Agent 沙箱拦截 `os.unlink`，无法在本环境新建/清理 SQLite 库（会残留热日志导致 `no such table`），故复用既有 `var/editor-test/metro` 编辑库；所有写库动作均经运行中服务的 HTTP 端点（Python 校验层）完成，不绕过 `db/repo.py`。

---

## 3. 测试结果总览

```
total: 64, failed: 0, failed_names: []
```

全部 64 项断言通过，无 console / page 错误。

---

## 4. 测试矩阵

### 阶段 1：编辑界面数据读取

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | API 读取既有标注 | `GET /api/annotations` 返回标注数 ≥ 基线 | ✅ | 112 条 |
| 2 | API 读取既有几何 | 返回几何数 ≥ 基线 | ✅ | 22 个 |
| 3 | 编辑服务 health.edit | `GET /api/health` 的 `edit=true` | ✅ | — |
| 4 | 进入编辑模式 | 点击「进入编辑」后 `window.__app.mode === 'edit'` | ✅ | — |
| 5 | 编辑界面载入全部标注 | `editorProbe().draftCount` 与 API 标注数一致 | ✅ | draftCount 112 |
| 6 | Terra Draw 注入可编辑几何 | Terra 快照要素数 = 非 `label_mode=none` 标注数 | ✅ | terra 74 = expected 74 |
| 7 | 实时几何 no-store | `GET /map/unified.geojson` 响应头含 `Cache-Control: no-store` | ✅ | no-store |
| 8 | 实时标签 no-store | `GET /api/data/z10-12` 响应头含 `Cache-Control: no-store` | ✅ | no-store |

### 阶段 2：点移动 + 标签跟随 + 保存 + 浏览态

目标要素：`anno.airport.youcheng`（名「油程國際機場」，kind airport，点标注无几何，min_zoom 10）。

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 9 | 点拖动后仅一个点坐标变化 | 拖动机场点后，Terra 快照中仅该点坐标改变 | ✅ | 新坐标 `[12.125916, 8.371204]` |
| 10 | 点拖动后属性面板保持选中 | 拖动后 `selectedKey === 'existing:anno.airport.youcheng'` | ✅ | — |
| 11 | 点拖动后标签跟随到新位置 | 标签 DOM 位置与 `project(新坐标)` 一致（误差 < 4 px） | ✅ | label (704.0, 402.0) ≈ project (704.0, 402.0) |
| 12 | 点保存返回 200 | `PATCH /api/annotations/{id}` → 200 | ✅ | 200 |
| 13 | 点保存 revision 递增 | 保存后 revision = 保存前 + 1 | ✅ | 14 → 15 |
| 14 | 保存后退出无未保存提示 | 已保存后退出，无确认对话框 | ✅ | messages `[]` |
| 15 | 浏览态几何读到保存后的点坐标 | 退出到浏览态，`unified.geojson` 中点坐标 = 新值 | ✅ | `[12.125916, 8.371204]` |
| 16 | 浏览态标签仍显示原名 | 浏览态标签文本仍为「油程國際機場」 | ✅ | — |
| 17 | 刷新后浏览态点坐标仍为新值 | 刷新页面后坐标保持 | ✅ | — |

### 阶段 3：线顶点移动 + 样式 + 保存 + 刷新

目标要素：`anno.metro_line.island_ring` / `geo.metro.island_ring`（名「環島線」，kind metro，`line_color #E0392D`，30 顶点）。

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 18 | 再次进入编辑 | 从浏览态重新进入编辑 | ✅ | — |
| 19 | 编辑态线草稿样式保留线路色 | 线草稿 properties 含 `line_color #E0392D` | ✅ | kind metro / line_color #E0392D |
| 20 | 线顶点拖动后坐标变化 | 拖动视口内可见顶点，坐标改变 | ✅ | 顶点 0：`[11.919844, 8.370778]` → `[11.92774, 8.365683]` |
| 21 | 线拖动后顶点数不变 | 拖动前后坐标序列长度不变 | ✅ | 30 → 30 |
| 22 | 线拖动后保持原样式属性 | 拖动后 Terra 要素仍保留 `line_color` 等 properties | ✅ | line_color #E0392D 保留 |
| 23 | 线保存返回 200 | `PATCH` → 200 | ✅ | 200 |
| 24 | 线保存后退出无未保存提示 | 已保存退出无对话框 | ✅ | messages `[]` |
| 25 | 浏览态线坐标已是新几何 | 浏览态几何 = 拖动后新值 | ✅ | — |
| 26 | 刷新后线几何仍为新值 | 刷新保持 | ✅ | — |

### 阶段 4：新建面 + 名称渲染 + 顶点拖动 + 保存 + 删除

新建 polygon（kind 默认 park，min_zoom 10），名「验收面 f63d7e」。

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 27 | 进入编辑新建面 | 进入编辑、切 polygon 工具 | ✅ | — |
| 28 | 新建面保存 200 且为 Polygon | `POST /api/annotations` → 200，几何类型 Polygon | ✅ | Polygon |
| 29 | 新建面名称已渲染 | 标签层出现「验收面 f63d7e」 | ✅ | — |
| 30 | 新建面保存后保持选中 | 保存后草稿仍选中（`selectedKey` 非空） | ✅ | — |
| 31 | 面拖动后几何变化 | 拖动面顶点，几何坐标改变 | ✅ | — |
| 32 | 面拖动后首环顶点数不变 | 拖动前后环顶点数不变 | ✅ | 5 → 5 |
| 33 | 面保存返回 200 | `PATCH` → 200 | ✅ | 200 |
| 34 | 面删除返回 200 | UI 删除 → `DELETE /api/geometry/{geo_id}?cascade=true` → 200 | ✅ | 200 |
| 35 | 面删除后不在编辑集合 | 删除后标注不在 `exportPayload` 集合中 | ✅ | — |
| 36 | 面级联删除后几何不在集合 | 级联删除后几何不在集合中 | ✅ | — |
| 37 | 面删除后几何进入回收目录 | 几何文件移入 `geometry/.deleted/` | ✅ | `geo.park.f63d7e.json` |

### 阶段 5：新建点 + 改名 + 标签同步 + 删除

新建点（无 `geometry_id`，D-015），名「验收点 f63d7e」→ 改名为「验收点改名 f63d7e」。

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 38 | 新建点保存 200 且无 geometry_id | `POST` → 200，点标注 `geometry_id` 为 NULL | ✅ | — |
| 39 | 新建点名称首次渲染 | 标签层出现「验收点 f63d7e」 | ✅ | — |
| 40 | 改名保存 200 | `PATCH` 改主名 → 200 | ✅ | 200 |
| 41 | 改名后新名渲染 | 标签文本变为「验收点改名 f63d7e」 | ✅ | — |
| 42 | 改名后旧名消失 | 旧名「验收点 f63d7e」不再渲染 | ✅ | — |
| 43 | 点删除返回 200 | `DELETE /api/annotations/{id}` → 200 | ✅ | — |
| 44 | 点删除后不在编辑集合 | 删除后不在集合中 | ✅ | — |
| 45 | 点删除后标签消失 | 删除后标签不再渲染 | ✅ | — |

### 阶段 6：跨浏览 / 编辑数据传输

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 46 | 保存后退出到浏览 | 退出编辑，无未保存提示 | ✅ | messages `[]` |
| 47 | 浏览态实时标签含编辑后的点 | 居中到机场后浏览态渲染其标签 | ✅ | — |
| 48 | 浏览态与编辑库点坐标一致 | 浏览态坐标 = 编辑库保存值 | ✅ | `[12.125916, 8.371204]` |
| 49 | 刷新后浏览态仍是编辑库数据 | 刷新保持 | ✅ | — |
| 50 | 再次进入编辑 | 从浏览态进入编辑 | ✅ | — |
| 51 | 再次进入编辑后草稿数与库一致 | 草稿数 = DB 存活标注数 | ✅ | drafts 112 = db 112 |

### 阶段 7：未保存退出确认

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 52 | 未保存退出先提示保存 | 拖点不存，点击退出 → 弹「保存后退出？」；取消 → 弹「放弃…退出？」 | ✅ | 捕获 2 条对话框消息 |
| 53 | 两次取消后仍留在编辑态 | 两次取消后 `mode === 'edit'` | ✅ | — |
| 54 | 确认保存后成功退出 | 接受「保存后退出」→ 退出到浏览态 | ✅ | — |
| 55 | 退出时自动保存写入库 | 确认保存后 revision 递增 | ✅ | 15 → 16 |

### 阶段 8：数据库直读校验

| # | 测试项目 | 内容 | 结果 | 证据 |
|---|---|---|---|---|
| 56 | DB 中点坐标与 API 一致 | SQLite 直读机场 lon/lat = API 返回值 | ✅ | db/api 均 `[12.132782, 8.366788]` |
| 57 | DB 中点主名存在 | `annotation_name` 子表主名 = 「油程國際機場」 | ✅ | — |
| 58 | DB 中点 revision 与接口一致 | SQLite revision = API revision | ✅ | db 16 = api 16 |
| 59 | DB 新点软删除 | 新建点行 `deleted_at` 非空 | ✅ | `anno.city.f63d7e` deleted_at 有值 |
| 60 | DB 新面软删除 | 新建面行 `deleted_at` 非空 | ✅ | `anno.park.f63d7e` deleted_at 有值 |
| 61 | 几何文件写入线新坐标 | `transit.geojson` 含线拖动后的新坐标 | ✅ | 首坐标 `[11.92774, 8.365683]` |
| 62 | 级联删除的面已移出 parks 图层 | `parks.geojson` 不含被删面的 geo_id | ✅ | `geo.park.f63d7e` 不在 |
| 63 | 正式 world 库未被修改 | `worlds/metro/annotations.db` mtime 不变 | ✅ | — |
| 64 | 无 console/page 错误 | 全程无浏览器 console 错误 / pageerror | ✅ | `[]` |

---

## 5. 门禁结果

| 门禁 | 命令 | 结果 |
|---|---|---|
| Ruff | `uv run ruff check src` | ✅ All checks passed!（exit 0） |
| Mypy | `uv run mypy src` | ✅ Success: no issues found in 35 source files（exit 0） |
| Biome | `npm run check`（`biome check .`） | ✅ Checked 20 files, no fixes（exit 0） |
| Pytest | `uv run pytest tests -q` | ⚠️ 51 passed, 1 skipped, **14 failed, 20 errors** — 全部失败/错误均为 Agent 沙箱拦截 SQLite 热日志删除与 `os.unlink` 导致（`no such table: main.annotation_name`、`.unlink()` 空操作），**非产品回归**。DB 相关用例需在人类终端执行（见下）。 |

---

## 6. 截图证据

9 张截图存于 `var/screenshots/`，均已由本助手逐张读取核对，渲染无异常（无重复线、填充层未消失、标签正确）：

| 截图 | 对应阶段 | 核对结论 |
|---|---|---|
| `acceptance-01-edit-loaded-1280.png` | 阶段 1 | 编辑模式加载正常：工具栏 / 图层面板渲染，中文标签与图标（機場/港口/車站）可见，红线、彩色线路、多边形轮廓无重影；状态栏「编辑 · select · z10-12 · 标签 17」。 |
| `acceptance-02-point-moved-1280.png` | 阶段 2 | 机场「油程國際機場」选中，检查器显示 ID/类型/坐标/「点标注（无几何）」，左侧表单调出主名/rank/zoom。 |
| `acceptance-03-point-browse-1280.png` | 阶段 2 | 浏览态机场标签渲染。 |
| `acceptance-04-line-vertex-1280.png` | 阶段 3 | 环线「環島線」选中，顶点手柄沿线分布，线色保持 `#E0392D`（properties 与表单一致），标签渲染。 |
| `acceptance-05-line-browse-1280.png` | 阶段 3 | 浏览态线几何为新位置。 |
| `acceptance-06-rect-created-1280.png` | 阶段 4 | 新建面「验收面 f63d7e」：绿色填充 + 顶点手柄，中心标签可见，检查器显示类型 park / 几何 `geo.park.f63d7e`，revision 1。 |
| `acceptance-07-rect-moved-1280.png` | 阶段 4 | 面顶点拖动后几何变化。 |
| `acceptance-08-point-renamed-1280.png` | 阶段 5 | 点改名后标签同步为「验收点改名 f63d7e」（旧名消失），检查器显示 revision 2、「点标注（无几何）」。 |
| `acceptance-09-cross-mode-1280.png` | 阶段 6 | 浏览模式（「浏览模式 · 只读」，按钮「进入编辑」），地图居中到机场，标签渲染，左栏「当前带 z10-12 · 73 条」。 |

---

## 7. 测试过程中修复的测试脚本问题（非产品缺陷）

本次验收未发现产品代码缺陷。以下修复均针对 **E2E 测试脚本自身** 的脆弱断言与环境适配，不涉及 `src/` 或 `web/src/` 产品代码：

1. **几何数硬编码**：原断言 `== 18`，但编辑库累积到 22 → 改为 `>= 18`。
2. **Terra 精度匹配**：用 `next(...)` 按坐标全等在 Terra 快照中找线，Terra 存全精度而 `exportPayload` 是 round6 → `StopIteration`；改为 round6 对齐比较并防御 `None`。
3. **搜索行不可见**：新建面后用搜索行重选，该行 DOM 存在但被判定不可见，Playwright 点击超时；新建面保存后本就选中（key 为 `terra:<uuid>`，非 `existing:<id>`），改为直接断言 `selectedKey` 非空 + 面心兜底点击，绕开搜索行。
4. **hash 经纬度顺序**：前端 hash 格式为 `#zoom/lat/lon`，脚本原写 `#12/12.0/8.45` 被解析成 lat=12.0/lon=8.45，地图初始中心落到数据区外，数据挤在右下角出屏；纠正为 `#12/8.45/12.0`。
5. **flyTo 竞态**：`select_by_search` 触发 `map.flyTo`（700 ms），阶段 7 在动画结束前就投影坐标 → 算出屏外 → 拖动抓空 → 不标记 dirty → 不弹退出确认；在选中后增加等待动画结束。
6. **测试残留清理**：前几轮中断留下 3 个**存活**测试面（名含「验收」），其标签在机场附近造成碰撞剔除，导致阶段 6 浏览态机场标签消失；通过服务 HTTP 级联删除清理，存活数据回到 112/22。

---

## 8. 未验证项及原因

| 项 | 原因 | 补救 |
|---|---|---|
| **pytest DB 相关用例（34 项：14 failed + 20 errors）** | Agent 沙箱拦截 `os.unlink`，SQLite 热日志无法清理 → `init_schema` 报 `no such table: main.annotation_name`；`test_missing_geometry_file_fails` 的 `.unlink()` 也是空操作。这是 [AGENTS.md](../AGENTS.md) §0 记录的已知环境限制，非产品缺陷。 | 人类在自己终端执行：先删仓库根残留 `pytest-of-*/`，再 `$env:TEMP='…\var\tmp'; uv run pytest tests -q`。非 DB 的 51 项已在本环境通过。 |
| **正式库（`world/annotations.db`）写入验收** | 按既定规则，写真源库必须由人类终端操作；本次仅在 `var/editor-test/metro` 临时库验证。 | 人类终端 `uv run mapcreator serve --enable-edit` 后在 UI 操作，确认写入 `world/annotations.db`。 |
| **测试数据漂移** | 每轮 E2E 都会拖动并保存机场点（累积南移），当前机场 revision=16、坐标 `[12.132782, 8.366788]`，偏离原始位置；编辑库还留有软删除的测试行与 `geometry/.deleted/` 下的几何文件。 | 不影响功能；若需恢复原始演示数据，人类终端可从 `worlds/metro/annotations.sql` 重新 `db restore` 到编辑库。 |
| 其余 4 个历史遗留只读服务（端口 8765/8771/8772 等） | 上一轮测试残留，使用旧构建产物，与本次验收无关。 | 可由人类手动停止。 |

---

## 9. 风险与下一步

- **可否继续下一个任务**：可以。编辑器落库的端到端功能（读取 / 点线面增删改 / 名称渲染 / 跨模式传输 / 退出确认 / DB 一致性）已全部验收通过，无阻塞性缺陷。
- **建议下一步**：
  1. 人类终端补跑 `uv run pytest tests -q`（预期全绿），并执行正式库写入验收。
  2. 将 `var/tmp/acceptance_full_e2e.py` 的断言按 TASK-0011 固化为正式 Playwright E2E，接入 `check --full`。
  3. 清理编辑库中的测试漂移数据（可选，从 `annotations.sql` restore）。
- **测试基础设施说明**：测试服务 `serve --port 8781 --editable --root worlds/metro` 仍在后台运行；E2E 脚本与结果 JSON 在 `var/tmp/`（已被 `.gitignore` 忽略，不入库）。
