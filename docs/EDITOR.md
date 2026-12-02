# 编辑器（EDITOR）

> 目标 ≤ 150 行。字段规则见 [`DATA_SPEC.md`](DATA_SPEC.md)，端点见 [`ARCHITECTURE.md`](ARCHITECTURE.md) §6。
> 一句话：**Web 编辑器管日常标注与线面几何，QGIS 管批量与拓扑，自研桌面编辑器不做。**

## 1. 策略

| 方案 | 用途 | 决策 |
|---|---|---|
| Web 编辑器（Terra Draw） | 日常点/线/面 + 标注编辑 | MVP 必做 |
| 浏览与编辑共用外壳 | 一套 UI，两种模式 | 浏览模式只渲染地图与只读面板，不挂载工具组件 |
| QGIS | 批量绘制、拓扑检查、海岸线/边界精修 | 可选，不装也能完成 MVP |
| 自研桌面编辑器 | 产品化 | 暂不做；需要时先 ADR |

界面约束：

- **只做桌面端**（基准 1280×720）；不做移动端与触屏手势。
- 视觉为**现代电子地图**（扁平矢量、弱纹理、清晰层级），不使用手绘/羊皮纸风格。
- 左栏顺序：浏览态 图层 → 标注列表 → 世界信息；**编辑态 工具 → 属性 → 图层 → 标注列表 → 世界信息**（属性编辑在左栏，不用右侧面板）。
- 浏览模式不出现工具栏、绘制手柄、保存按钮；切换到编辑模式才挂载。
- **分阶段**：阶段 A 只做编辑界面（内存草稿 + 导出）；阶段 B/C 已接入写端点，进入编辑时先载入既有数据，保存即落库。

阶段划分（与 `TODO.md` 的 TASK-0009 对应）：

| 阶段 | 内容 | 存储 |
|---|---|---|
| A（已完成） | 工具、绘制、选择/拖拽/顶点、撤销/重做、左栏属性编辑 | 浏览器内存 + 导出 `annotations.json` / `geometry.geojson` |
| B（已完成） | 写端点、`serve --editable`、临时库播种 | `var/editor-test/annotations.db` + `var/editor-test/geometry/` |
| C（已完成，待人类终端验收） | 正式库写入、冲突处理 | `world/annotations.db` |

## 2. 工具与数据的映射

这是最容易搞错的一处，先记住（D-015）：

| 工具 | 写入什么 | 说明 |
|---|---|---|
| 点 | **只写标注**（`anno.*`，含 `lon/lat`） | 不产生 GeoJSON 要素；`geometry_id` 为 NULL |
| 线 | 写几何（`geo.*`，`rivers/roads/transit.geojson`） | 可选再挂一个 `label_mode=line` 的标注 |
| 多边形 / 矩形 | 写几何（`geo.*`） | 可选挂一个 `label_mode=point` 的标注（锚点在面内） |
| 顶点编辑 | 改几何 | 归属文件由 `kind` 决定，不允许跨文件搬要素 |

## 3. Web 编辑器功能

- 工具：选择、点、线、多边形、矩形、自由绘制；顶点拖拽、增删顶点。
- 交互：拖动 > 4px 才算拖拽；点选框最小 14px；距已有顶点/线 ≤ 8px 吸附；`Esc` 取消、双击结束线/面。
- 绘制引擎：Terra Draw + **官方 MapLibre 适配器** `terra-draw-maplibre-gl-adapter@1.5.0`（已安装并接入；原拟包名在 npm 不存在），不自研适配层。
- 撤销/重做：会话内快照栈（上限 100）；用 Terra Draw 自带能力时**先核对锁定版本 API**，不凭记忆写。
- 属性表单**一次做全**：`kind`、主名/多语言名、`rank`、`min_zoom/max_zoom`（留空=继承）、`description`、`attrs`。
- `attrs` 字段按 kind 的 `attrs_schema` 生成（数字/布尔/枚举/数组）；schema 未声明的键放在「其他属性（JSON）」兜底。服务端写入前按同一 schema 校验，失败返回 400 `ATTRS_INVALID`。
- **属性表单在左栏**：作为左栏“属性”分节，放在工具栏下方；选中标注或生成草稿即切换为编辑表单，保存/取消/删除按钮同区；右侧 `#sidebar` 在编辑态只保留只读详情。
- 名称编辑：至少一个主名（`is_primary`）；可加任意语种与别名；不能删到零个。
- 保存（只读服务）：没有写端点时仍只更新内存草稿，可导出 `annotations.json` + `geometry.geojson`。
- 保存（编辑服务，`/api/health` 的 `edit=true`）：一次提交一条标注（可选带几何）→ 服务端校验 → 返回新 `revision`；失败原因在属性表单就地显示。
- 软删除 + 恢复；删除需二次确认。
- 锚点拖动：线/面标注的 `lon/lat` 可拖动优化位置，不影响几何。
- **标签跟随**：拖动点或线/面锚点时，地图上的 DOM 文字标签实时跟随草稿坐标；改名后标签文字同步；删除草稿暂时隐藏；新建标注保存后立即按 kind 默认 zoom 渲染名称；退出编辑恢复构建产物原标签（重建后以库为准）。
- **编辑态几何**：进入编辑时从底图 `geometry` source 的数据中移除已有草稿要素（不改图层 filter，避免陆地/水体填充层失效），Terra Draw 要素按 `kind/rank/line_color` 逐要素着色；退出编辑把原始集合写回 source。移动线不会留下旧线、草稿保持原线路颜色，点选命中不受影响（[editor.js](../web/src/editor.js)）。
- **退出编辑**：若存在未保存改动，先确认「保存后退出」；取消后再确认「放弃未保存改动并退出」，再取消则留在编辑态；保存失败时留在编辑态并显示原因。未保存判定只看 Terra 几何签名，选中或样式刷新不会误报。
- **浏览态实时数据**：可编辑服务下，退出编辑后 `geometry` source 指向带 cache-bust 的 `/map/unified.geojson`，标签分片改为 `/api/data/{band}`，刷新页面仍为新数据；只读服务仍读 `build/` 静态产物。

## 4. 保存协议

只读服务：**不落库**。编辑器只维护内存草稿，提供“导出 JSON”；导出文件格式与下面链路一致，可直接 `mapcreator annotations import`。

编辑服务（已实现）写库，临时模式不碰 `world/`：

- 启动：`uv run mapcreator serve --editable`（默认世界）；`--root` 必须与构建时一致：

```text
uv run mapcreator build --root worlds/metro
uv run mapcreator serve --editable --root worlds/metro
uv run mapcreator serve --enable-edit --root worlds/metro
```

- 未加 `--editable`/`--enable-edit` 时不挂写端点；`serve --root` 的读取/搜索/编辑都指向同一世界。
- 临时库**跨重启保留**，但构建版本（`manifest.build_version`）变化时按当前构建重建，避免混入旧世界数据；首次启动从 `build/annotations.export.json` 补齐标注，从 `build/unified.geojson` 播种几何。
- 临时库按世界隔离：默认 `var/editor-test/annotations.db`，`--root worlds/metro` 时为 `var/editor-test/metro/annotations.db`。
- 线/面几何写临时库同目录的 `geometry/*.geojson`，与临时库同生命周期；不写源世界几何。
- 服务端拒绝 `var/` 之外或等于源世界 `annotations.db` 的目标（`EDITOR_DB_OUTSIDE_VAR`）；`var/` 不提交（见 `.gitignore`）。
- **构建/库一致性**：`serve` 启动时（只读或编辑）若构建与库的标注 ID **完全无交集**，判定为两个世界并拒绝启动（`BUILD_DB_MISMATCH`），错误信息给出匹配的 `--root`；只是构建过期（仍有交集）时放行。
- 进入编辑模式先 `GET /api/annotations` 取全量标注 + 几何；单条详情仍走 `GET /api/annotations/{id}`。
- 可编辑服务额外提供 `GET /map/unified.geojson` 与 `GET /api/data/{band}` 实时数据（`no-store`）；编辑保存后浏览态即使刷新也读编辑库，不再被 `build/` 旧产物覆盖。

```text
PATCH /api/annotations/anno.city.silverrun
{ "revision": 7, "rank": 2, "names": [{"lang":"zh","name":"银流城","is_primary":true},
                                      {"lang":"en","name":"Silverrun","is_primary":false}],
  "attrs": {"population": 12000} }
```

- 必须带 `revision`；服务端旧版本 → 409 `REVISION_CONFLICT`，不覆盖。
- 成功返回新 `revision` 与 `updated_at`；前端用返回值刷新本地状态，不自行 +1。
- 校验错误体：`{code, message, path, feature_id, details, remediation}`，UI 逐项就地显示。
- 几何写入（`POST /api/geometry`）同理：先校验 Shapely，再检查是否被标注引用。

## 5. 删除与引用

- 删除几何时若仍有标注引用 → **409**，返回引用列表（ID + 名称）。
- 只有显式 `?cascade=true` 才连同标注一起软删；级联删除要在 UI 里说明影响范围。
- 软删除不物理删行：`deleted_at` 置值，`restore=true` 恢复；FTS/RTree 行保留，查询过滤。

## 6. 并发

- 单用户场景，但仍必须检测冲突（同一 tab 双击、两个 tab、CLI 同时写）。
- 所有写接口走 SQLite 单写事务（WAL）；应用层不做重试覆盖，冲突就报错。
- `revision` 是唯一并发令牌；不允许"最后写入者赢"。

## 7. 安全

- 编辑端点仅 `--enable-edit`（正式库）或 `--editable`（临时库）时注册；未开启时写请求返回 404（不暴露能力）。
- 校验 `Origin`/`Host`；可选启动 token。
- 浏览器**绝不**直接写文件或 SQL；所有写入经 FastAPI。
- 前端校验只用于交互提示，**不是**安全或一致性防线。

## 8. QGIS 往返

1. `mapcreator export --qgis` → `build/qgis/geometry/*.geojson` + `build/qgis/annotations.geojson`（点 + 全部字段；`attrs` 为业务属性 JSON，`names` 为多语言名称 JSON）。
2. QGIS 打开，CRS 设 `EPSG:4326`；按比例尺配置标注预览。
3. 编辑后存回同路径。
4. `mapcreator geometry import --dir build/qgis/geometry` / `mapcreator annotations import --geojson build/qgis/annotations.geojson`。
5. 服务端校验 + `revision` 更新 + 重建。

注意：

- QGIS 是 GPL 软件，仅作**独立外部工具**，不链接、不随分发物捆绑。
- QGIS 会重排 GeoJSON 文本；导入后必须 `mapcreator format`，否则 diff 噪音淹没真实改动。
- 强拓扑（共享边、连通性）用 QGIS Topology Checker；构建期只做基础有效性。
- 往返必须保字段：导出→导入不得丢失 `attrs`、`names`、`rank`、`min/max_zoom`（用 golden 测试守）。

## 9. 验收

阶段 A（纯前端 UI，已完成）：

- [x] 浏览/编辑共用一套外壳；浏览模式无工具栏/绘制手柄/保存按钮；桌面 1280×720 无溢出。
- [x] 创建/编辑/删除点、线、面；拖拽锚点、顶点编辑、吸附生效。
- [x] 属性编辑在**左栏**（kind、主名/多语言名、rank、min/max zoom、description、attrs）；非法输入被拒绝并就地显示；右侧详情保持只读。
- [x] 撤销/重做覆盖绘制、拖拽与属性修改。
- [x] 导出 `annotations.json` + `geometry.geojson`，可被 `mapcreator annotations import` 接受。
- [x] 刷新页面后草稿清空且界面回到空态（不产生报错）。

阶段 B/C（落库，已完成）：

- [x] 进入编辑模式载入既有标注与几何；保存到 `var/editor-test/annotations.db`，刷新/重启后仍在；`world/annotations.db` 修改时间不变。
- [x] 创建/编辑/删除 点、线、面三类各至少一条 E2E；删除为软删除。
- [x] 点标注不建几何（D-015）；线/面几何写入对应图层文件。
- [x] 非法几何、重复 ID、越界坐标、缺失主名被拒绝。
- [x] `revision` 冲突返回 409 并在属性表单就地显示。
- [x] 删除被引用几何 → 409；`?cascade=true` 级联软删，恢复标注时还原几何。
- [x] `serve --root` 与 `build --root` 对齐；构建与正式库无交集时启动失败并提示匹配的 `--root`；临时库随构建版本重建。
- [ ] 正式库 `world/annotations.db` 写入（需人类终端执行，Agent 未验收）。
