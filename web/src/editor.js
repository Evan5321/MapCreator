// @ts-check
/**
 * 编辑器（阶段 A）：Terra Draw 装配、工具切换、内存草稿、撤销/重做与导出。
 *
 * 关键映射（D-015）：
 *   点工具  -> 只创建标注（anno.*，带 lon/lat，不生成几何）
 *   线/面   -> 创建几何（geo.*），并挂一个 label_mode=line 的标注
 *
 * 编辑服务开启时加载既有数据并经 FastAPI 落库；只读服务仍支持内存草稿与导出。
 */

import {
  TerraDraw,
  TerraDrawLineStringMode,
  TerraDrawPointMode,
  TerraDrawPolygonMode,
  TerraDrawRectangleMode,
  TerraDrawRenderMode,
  TerraDrawSelectMode,
} from 'terra-draw';
import { TerraDrawMapLibreGLAdapter } from 'terra-draw-maplibre-gl-adapter';
import { deleteAnnotation, deleteGeometry, getAnnotations, saveAnnotation } from './api.js';
import { createHistory } from './history.js';
import { createInspector } from './inspector.js';
import { section } from './panels.js';
import { createPresetPanel } from './presets.js';
import { bindShortcuts } from './shortcuts.js';

const ACCENT = '#4da3ff';

const TOOLS = [
  { tool: 'select', label: '选择', key: 'V' },
  { tool: 'point', label: '点', key: 'P' },
  { tool: 'linestring', label: '线', key: 'L' },
  { tool: 'polygon', label: '面', key: 'G' },
  { tool: 'rectangle', label: '矩形', key: 'R' },
];

/** 各几何类型的默认 kind 偏好，取 world.kinds 里第一个存在的。 */
const KIND_PREFERENCES = {
  Point: ['city', 'town', 'village', 'poi', 'station'],
  LineString: ['road', 'street', 'river', 'transit', 'rail'],
  Polygon: ['landuse_area', 'park', 'lake', 'region', 'island', 'reserve'],
};

/** 工具默认 kind：多边形优先画区域，矩形优先画单体建筑。 */
const MODE_KIND_PREFERENCES = {
  polygon: KIND_PREFERENCES.Polygon,
  rectangle: ['building', 'landuse_area', 'park', 'lake'],
};

/** 绘制模式与其产出要素的几何类型（用于过滤辅助点）。 */
const EXPECTED_GEOMETRY = {
  point: 'Point',
  linestring: 'LineString',
  polygon: 'Polygon',
  rectangle: 'Polygon',
};

const SELECT_FLAGS = {
  point: { feature: { draggable: true } },
  linestring: {
    feature: {
      draggable: true,
      coordinates: { draggable: true, deletable: true, midpoints: true, snappable: true },
    },
  },
  polygon: {
    feature: {
      draggable: true,
      coordinates: { draggable: true, deletable: true, midpoints: true, snappable: true },
    },
  },
  rectangle: {
    feature: {
      draggable: true,
      coordinates: { draggable: true, deletable: false, midpoints: false, snappable: true },
    },
  },
};

/**
 * @typedef {{
 *   key: string,
 *   terraId: string | number | null,
 *   annotationId: string | null,
 *   geometryId: string | null,
 *   kind: string,
 *   names: { lang: string, name: string, role?: string, is_primary: boolean }[],
 *   rank: number,
 *   min_zoom: number | null,
 *   max_zoom: number | null,
 *   description: string,
 *   attrs: Record<string, unknown>,
 *   labelMode: 'point' | 'line' | 'none',
 *   origin: 'draft' | 'existing',
 *   revision: number,
 *   parentId: string | null,
 *   icon: string | null,
 *   persisted: boolean,
 *   dirty?: boolean,
 *   geometryProperties: Record<string, unknown> | null,
 *   lon: number,
 *   lat: number,
 * }} Draft
 */

/**
 * @param {{
 *   map: import('maplibre-gl').Map,
 *   world: {
 *     world: { default_lang: string, languages: string[] },
 *     kinds: Record<string, { rank?: number, color?: string, label_mode?: 'point' | 'line' | 'none' }>,
 *   },
 *   persistent?: boolean,
 *   onStatus?: (text: string) => void,
 *   onSelection?: (draft: Draft | null) => void,
 *   onProbe?: (state: { enabled: boolean, tool: string, draftCount: number }) => void,
 *   onDrafts?: (drafts: Draft[] | null) => void,
 * }} options
 */
export function createEditor({
  map,
  world,
  persistent = false,
  onStatus,
  onSelection,
  onProbe,
  onDrafts,
}) {
  const adapter = new TerraDrawMapLibreGLAdapter({ map });
  let enabled = false;

  /** 退出编辑后隐藏 Terra Draw 覆盖层；编辑态保持可见以保证命中测试正常。 */
  function featureOpacity() {
    return enabled ? 1 : 0;
  }

  /** @param {any} feature */
  function kindColor(feature) {
    const props = feature?.properties ?? {};
    if (typeof props.line_color === 'string' && props.line_color) return props.line_color;
    const kind = props.kind;
    return (kind && world.kinds[kind]?.color) || ACCENT;
  }

  /** @param {any} feature */
  function pointWidth(feature) {
    const rank = feature?.properties?.rank ?? 3;
    return { 1: 12, 2: 10, 3: 8, 4: 6, 5: 5 }[rank] ?? 7;
  }

  /** @param {any} feature */
  function lineWidth(feature) {
    const kind = feature?.properties?.kind;
    if (kind === 'river' || kind === 'canal') return 2;
    if (kind === 'road' || kind === 'street' || kind === 'trail') return 2.6;
    return 2.4;
  }

  const draw = new TerraDraw({
    adapter,
    modes: [
      new TerraDrawSelectMode({
        pointerDistance: 8,
        flags: SELECT_FLAGS,
        allowManualDeselection: true,
        keyEvents: {
          deselect: 'Escape',
          delete: persistent ? null : 'Delete',
          rotate: null,
          scale: null,
        },
        styles: {
          selectedPointColor: (/** @type {any} */ feature) =>
            feature?.properties?.selected ? '#ffffff' : kindColor(feature),
          selectedPointWidth: (/** @type {any} */ feature) =>
            feature?.properties?.selected ? 7 : pointWidth(feature),
          selectedPointOpacity: featureOpacity,
          selectedPointOutlineColor: '#0b1020',
          selectedPointOutlineWidth: 2,
          selectionPointColor: ACCENT,
          selectionPointWidth: 6,
          selectionPointOutlineColor: '#0b1020',
          selectionPointOutlineWidth: 1,
          midPointColor: '#9ccaff',
          midPointWidth: 5,
          midPointOutlineColor: '#0b1020',
          midPointOutlineWidth: 1,
          selectedLineStringColor: (/** @type {any} */ feature) =>
            feature?.properties?.selected ? '#9ccaff' : kindColor(feature),
          selectedLineStringWidth: (/** @type {any} */ feature) =>
            feature?.properties?.selected ? 3 : lineWidth(feature),
          selectedLineStringOpacity: featureOpacity,
          selectedPolygonColor: kindColor,
          selectedPolygonFillOpacity: 0.22,
          selectedPolygonOutlineColor: (/** @type {any} */ feature) =>
            feature?.properties?.selected ? '#9ccaff' : kindColor(feature),
          selectedPolygonOutlineWidth: 2,
          selectedPolygonOutlineOpacity: featureOpacity,
        },
      }),
      new TerraDrawPointMode({
        pointerDistance: 8,
        styles: {
          pointColor: kindColor,
          pointWidth: pointWidth,
          pointOpacity: featureOpacity,
          pointOutlineColor: '#0b1020',
          pointOutlineWidth: 1.5,
        },
      }),
      new TerraDrawLineStringMode({
        pointerDistance: 8,
        styles: {
          lineStringColor: kindColor,
          lineStringWidth: lineWidth,
          lineStringOpacity: featureOpacity,
        },
      }),
      new TerraDrawPolygonMode({
        pointerDistance: 8,
        styles: {
          fillColor: kindColor,
          fillOpacity: (/** @type {any} */ feature) => 0.2 * featureOpacity(feature),
          outlineColor: kindColor,
          outlineOpacity: featureOpacity,
          outlineWidth: 2,
        },
      }),
      new TerraDrawRectangleMode({
        pointerDistance: 8,
        styles: {
          fillColor: kindColor,
          fillOpacity: (/** @type {any} */ feature) => 0.2 * featureOpacity(feature),
          outlineColor: kindColor,
          outlineOpacity: featureOpacity,
          outlineWidth: 2,
        },
      }),
      new TerraDrawRenderMode({
        modeName: 'render',
        styles: {
          pointColor: kindColor,
          pointWidth: pointWidth,
          pointOpacity: featureOpacity,
          pointOutlineColor: '#0b1020',
          pointOutlineWidth: 1.5,
          lineStringColor: kindColor,
          lineStringWidth: lineWidth,
          lineStringOpacity: featureOpacity,
          polygonFillColor: kindColor,
          polygonFillOpacity: (/** @type {any} */ feature) => 0.18 * featureOpacity(feature),
          polygonOutlineColor: kindColor,
          polygonOutlineOpacity: featureOpacity,
          polygonOutlineWidth: 1.5,
        },
      }),
    ],
  });

  const history = createHistory({ limit: 100 });

  // 测试钩子：E2E 断言 Terra Draw 事件与要素。
  // @ts-ignore -- 仅测试使用
  window.__terra = draw;

  /** @type {Map<string, Draft>} */
  let drafts = new Map();
  /** @type {string | null} */
  let selectedKey = null;
  let tool = 'select';
  let started = false;
  /** @type {any | null} 底图 geometry source 的原始集合，退出编辑时还原。 */
  let worldOriginal = null;
  /** @type {string[]} */
  let basePending = [];
  let baseFrame = 0;
  /** 本会话内删除的草稿要素 id，重建底图数据时一并移除。 */
  const baseDropped = new Set();
  let basePreviousIds = new Set();
  /** @type {Map<string, string>} Terra 要素样式属性签名，避免拖动时重复更新。 */
  const styleSignatures = new Map();
  /** @type {Map<string, string>} Terra 要素几何签名，只有几何真正变化才标记未保存。 */
  const geometrySignatures = new Map();
  let suppress = false;
  let stylingUpdate = false;
  let commitTimer = 0;
  let fallbackCounter = 0;
  /** @type {(() => void) | null} */
  let unbindShortcuts = null;
  const toolButtons = new Map();

  // ---------- 左栏分节 ----------

  const toolbarPanel = section({
    title: '工具',
    subtitle: persistent ? '保存即写入当前编辑库' : '草稿仅存内存',
  });
  toolbarPanel.root.id = 'editor-toolbar';
  const toolGrid = document.createElement('div');
  toolGrid.className = 'tool-grid';
  toolGrid.id = 'tool-grid';

  for (const item of TOOLS) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'tool-button';
    button.dataset.tool = item.tool;
    button.id = `tool-${item.tool}`;
    button.innerHTML = `<span>${item.label}</span><kbd>${item.key}</kbd>`;
    button.addEventListener('click', () => setTool(item.tool));
    toolButtons.set(item.tool, button);
    toolGrid.appendChild(button);
  }

  const deleteButton = document.createElement('button');
  deleteButton.type = 'button';
  deleteButton.className = 'tool-button danger';
  deleteButton.id = 'tool-delete';
  deleteButton.innerHTML = '<span>删除</span><kbd>Del</kbd>';
  deleteButton.addEventListener('click', () => deleteSelected());
  toolGrid.appendChild(deleteButton);

  const historyRow = document.createElement('div');
  historyRow.className = 'tool-history';
  const undoButton = document.createElement('button');
  undoButton.type = 'button';
  undoButton.className = 'ghost-button';
  undoButton.id = 'btn-undo';
  undoButton.textContent = '撤销';
  undoButton.addEventListener('click', () => undo());
  const redoButton = document.createElement('button');
  redoButton.type = 'button';
  redoButton.className = 'ghost-button';
  redoButton.id = 'btn-redo';
  redoButton.textContent = '重做';
  redoButton.addEventListener('click', () => redo());
  historyRow.append(undoButton, redoButton);

  const hint = document.createElement('p');
  hint.className = 'editor-hint';
  hint.textContent = '双击结束线/面；Esc 取消；顶点可拖动、双击线段加顶点。';

  toolbarPanel.body.append(toolGrid, historyRow, hint);

  const propsPanel = section({ title: '属性', subtitle: '选中或绘制后编辑' });
  propsPanel.root.id = 'editor-props';

  const inspector = createInspector({
    world,
    onSave: (draft) => saveDraft(draft),
    onCancel: (draft, meta) => {
      const stored = drafts.get(draft.key);
      if (!stored) return;
      if (meta.isNew) {
        removeDraft(stored);
        commitNow();
      } else {
        inspector.open(stored);
      }
    },
    onDelete: (draft) => deleteDraft(draft),
  });
  propsPanel.body.appendChild(inspector.element);

  const presetPanel = createPresetPanel({
    worldId: world.world?.id ?? 'default',
    kinds: world.kinds,
    getSelected: () => {
      const draft = selectedKey ? drafts.get(selectedKey) : null;
      if (!draft) return null;
      return { draft: inspector.snapshot() ?? draft, geometryType: geometryTypeOf(draft) };
    },
    onPick: (preset) => applyPreset(preset),
    onStatus,
  });

  // ---------- Terra Draw 事件 ----------

  draw.on('finish', (id) => {
    if (!enabled || suppress) return;
    // 只处理当前绘制模式真正完成的要素；画线/面时的辅助点不属于草稿。
    const mode = draw.getMode();
    if (EXPECTED_GEOMETRY[mode] === undefined) return;
    if (findByTerraId(id)) return;
    const feature = draw.getSnapshotFeature(id);
    if (!feature || feature.geometry.type !== EXPECTED_GEOMETRY[mode]) return;
    const draft = createDraft(id, feature, mode);
    drafts.set(draft.key, draft);
    // 延后切模式，避免在 Terra Draw 的模式回调里重入。
    setTimeout(() => {
      if (!findByTerraId(id)) return;
      setTool('select');
      if (draw.hasFeature(id)) draw.selectFeature(id);
      openDraft(draft);
      commitNow();
    }, 0);
  });

  draw.on('change', (ids, type) => {
    if (!enabled || suppress || stylingUpdate) return;
    if (type === 'create') {
      // 画线/面会产生辅助 Point 要素，只有点工具创建的 Point 才是标注草稿。
      if (draw.getMode() === 'point') {
        for (const id of ids) {
          const feature = draw.getSnapshotFeature(id);
          if (!feature || feature.geometry.type !== 'Point') continue;
          if (findByTerraId(id)) continue;
          const draft = createDraft(id, feature, 'point');
          drafts.set(draft.key, draft);
          setTimeout(() => {
            if (!findByTerraId(id)) return;
            setTool('select');
            if (draw.hasFeature(id)) draw.selectFeature(id);
            openDraft(draft);
            commitNow();
          }, 0);
        }
      }
    } else if (type === 'delete') {
      removeDraftsFor(ids);
    }
    if (type !== 'styling') {
      // 拖拽点/顶点时先同步锚点，让标签层即时跟随，再进入防抖历史提交。
      for (const id of ids) {
        const draft = findByTerraId(id);
        if (draft) {
          const signature = geometrySignature(draw.getSnapshotFeature(id));
          if (geometrySignatures.get(String(id)) !== signature) {
            geometrySignatures.set(String(id), signature);
            draft.dirty = true;
          }
          syncAnchor(draft);
        }
      }
      notifyDrafts();
      scheduleCommit();
    }
  });

  draw.on('select', (id) => {
    if (!enabled || suppress) return;
    const draft = findByTerraId(id);
    if (!draft) return;
    selectedKey = draft.key;
    inspector.open(draft);
    onSelection?.(clone(draft));
    updateHistoryButtons();
  });

  draw.on('deselect', (id) => {
    if (!enabled || suppress) return;
    const draft = findByTerraId(id);
    if (draft && selectedKey === draft.key) {
      selectedKey = null;
      inspector.close();
      onSelection?.(null);
    }
  });

  // ---------- 对外接口 ----------

  async function enable() {
    if (enabled) return;
    enabled = true;
    const body = document.getElementById('leftbar-body');
    if (body) {
      body.prepend(propsPanel.root);
      body.prepend(presetPanel.element);
      body.prepend(toolbarPanel.root);
    }
    if (!started) {
      draw.start();
      started = true;
    }
    await loadWorldData();
    if (persistent) await loadExisting();
    history.reset(snapshot());
    setTool('select');
    unbindShortcuts = bindShortcuts({
      KeyV: () => setTool('select'),
      KeyP: () => setTool('point'),
      KeyL: () => setTool('linestring'),
      KeyG: () => setTool('polygon'),
      KeyR: () => setTool('rectangle'),
      Delete: () => deleteSelected(),
      Backspace: () => deleteSelected(),
      'Ctrl+KeyZ': () => undo(),
      'Ctrl+Shift+KeyZ': () => redo(),
    });
    onStatus?.(persistent ? `编辑模式 · 已载入 ${drafts.size} 条` : '编辑模式 · 草稿仅存内存');
    notifyDrafts();
    notifyProbe();
  }

  /** @returns {Promise<boolean>} 是否成功退出（false = 用户取消或保存失败） */
  async function disable() {
    if (!enabled) return true;
    if (persistent) {
      const dirty = [...drafts.values()].filter((draft) => draft.dirty);
      if (dirty.length > 0) {
        const saveFirst = window.confirm(`有 ${dirty.length} 条未保存改动，保存后退出？`);
        if (saveFirst) {
          try {
            for (const draft of dirty) await saveDraft(draft);
          } catch (error) {
            const message = error instanceof Error ? error.message : String(error);
            onStatus?.(`保存失败，仍在编辑模式：${message}`);
            return false;
          }
        } else if (!window.confirm('放弃未保存改动并退出？')) {
          return false;
        }
      }
    }
    enabled = false;
    unbindShortcuts?.();
    unbindShortcuts = null;
    if (started) draw.setMode('render');
    restoreWorld();
    inspector.close();
    selectedKey = null;
    toolbarPanel.root.remove();
    presetPanel.element.remove();
    propsPanel.root.remove();
    onDrafts?.(null);
    onSelection?.(null);
    onStatus?.('浏览模式 · 只读');
    notifyProbe();
    return true;
  }

  /** @param {string} next */
  function setTool(next) {
    if (!enabled) return;
    if (!TOOLS.some((item) => item.tool === next)) return;
    tool = next;
    draw.setMode(next);
    for (const [name, button] of toolButtons) {
      button.classList.toggle('is-active', name === next);
      button.setAttribute('aria-pressed', String(name === next));
    }
    onStatus?.(`工具：${labelOf(next)} · ${persistent ? '要素' : '草稿'} ${drafts.size} 条`);
    notifyProbe();
  }

  /**
   * 处理 Escape：先取消草稿/关闭属性，其次回到选择工具。
   * @returns {boolean} 是否消费了按键
   */
  function handleEscape() {
    if (!enabled) return false;
    if (inspector.isOpen()) {
      const draft = selectedKey ? drafts.get(selectedKey) : null;
      if (draft) {
        const isNew = !draft.annotationId;
        if (isNew) {
          removeDraft(draft);
          commitNow();
        } else {
          inspector.open(draft);
        }
      } else {
        inspector.close();
      }
      return true;
    }
    if (tool !== 'select') {
      setTool('select');
      return true;
    }
    return false;
  }

  /** @param {string} id */
  function selectAnnotation(id) {
    const draft = pickLocal(id);
    if (!draft) return null;
    openDraft(draft);
    if (draft.terraId !== null && draw.hasFeature(draft.terraId)) {
      if (draw.getMode() !== 'select') setTool('select');
      draw.selectFeature(draft.terraId);
    }
    return clone(draft);
  }

  /**
   * 把服务端详情接入为可编辑草稿副本。
   * @param {any} detail
   * @returns {Draft}
   */
  function addExisting(detail) {
    const existing = pickLocal(detail.id);
    if (existing) {
      openDraft(existing);
      return clone(existing);
    }
    const draft = existingDraft(detail, null);
    drafts.set(draft.key, draft);
    openDraft(draft);
    notifyDrafts();
    notifyProbe();
    return clone(draft);
  }

  /** 从编辑存储读取全部既有标注，并把可编辑几何注入 Terra Draw。 */
  async function loadExisting() {
    const payload = await getAnnotations();
    const geometries = new Map(
      (payload.geometry?.features ?? []).map((/** @type {any} */ feature) => [feature.id, feature]),
    );
    const nextDrafts = new Map();
    const features = [];
    for (const annotation of payload.annotations ?? []) {
      const source = annotation.geometry_id ? geometries.get(annotation.geometry_id) : null;
      const geometry = annotation.geometry_id
        ? source?.geometry
        : annotation.label_mode === 'none'
          ? null
          : { type: 'Point', coordinates: [annotation.lon, annotation.lat] };
      const mode = terraMode(geometry?.type);
      const terraId = mode ? draw.getFeatureId() : null;
      if (terraId !== null) {
        features.push({
          type: 'Feature',
          id: terraId,
          geometry: clone(geometry),
          properties: { mode },
        });
      }
      const draft = existingDraft(annotation, terraId);
      draft.geometryProperties = source ? clone(source.properties) : null;
      nextDrafts.set(draft.key, draft);
    }
    suppress = true;
    try {
      draw.clear();
      if (features.length > 0) draw.addFeatures(features);
      drafts = nextDrafts;
      geometrySignatures.clear();
      for (const draft of drafts.values()) {
        if (draft.terraId === null) continue;
        geometrySignatures.set(
          String(draft.terraId),
          geometrySignature(draw.getSnapshotFeature(draft.terraId)),
        );
      }
    } finally {
      suppress = false;
    }
    selectedKey = null;
    inspector.close();
    onSelection?.(null);
    notifyDrafts();
    notifyProbe();
  }

  /**
   * @param {any} detail
   * @param {string | number | null} terraId
   * @returns {Draft}
   */
  function existingDraft(detail, terraId) {
    return {
      key: `existing:${detail.id}`,
      terraId,
      annotationId: detail.id,
      geometryId: detail.geometry_id ?? null,
      kind: detail.kind,
      names: (detail.names ?? []).map((/** @type {any} */ item) => ({
        lang: item.lang,
        name: item.name,
        role: item.role ?? 'name',
        is_primary: Boolean(item.is_primary),
      })),
      rank: detail.rank ?? 3,
      min_zoom: detail.min_zoom ?? null,
      max_zoom: detail.max_zoom ?? null,
      description: detail.description ?? '',
      attrs: detail.attrs ?? {},
      labelMode: detail.label_mode ?? 'point',
      origin: 'existing',
      revision: detail.revision ?? 1,
      parentId: detail.parent_id ?? null,
      icon: detail.icon ?? null,
      persisted: true,
      dirty: false,
      geometryProperties: null,
      lon: detail.lon,
      lat: detail.lat,
    };
  }

  /**
   * 导出内存草稿。
   * @returns {{
   *   annotations: { annotations: Record<string, unknown>[] },
   *   geometry: { type: string, features: Record<string, unknown>[] },
   *   warnings: string[],
   *   counts: { annotations: number, geometries: number },
   * }}
   */
  function exportPayload() {
    /** @type {Record<string, unknown>[]} */
    const annotations = [];
    /** @type {Record<string, unknown>[]} */
    const features = [];
    /** @type {string[]} */
    const warnings = [];

    for (const draft of drafts.values()) {
      applyLabelMode(draft);
      const problem = exportProblem(draft);
      if (problem) {
        warnings.push(`${draft.annotationId ?? draft.key}：${problem}`);
        continue;
      }
      syncAnchor(draft);
      finalizeIds(draft);

      annotations.push(annotationPayload(draft));

      if (draft.terraId !== null && draft.labelMode !== 'point') {
        const feature = draw.getSnapshotFeature(draft.terraId);
        if (feature && draft.geometryId) {
          features.push({
            type: 'Feature',
            id: draft.geometryId,
            geometry: roundGeometry(feature.geometry),
            properties: clone(draft.geometryProperties ?? { kind: draft.kind }),
          });
        }
      }
    }

    return {
      annotations: { annotations },
      geometry: { type: 'FeatureCollection', features },
      warnings,
      counts: { annotations: annotations.length, geometries: features.length },
    };
  }

  /** 导出并触发下载（两个文件）。 */
  function exportDownload() {
    const payload = exportPayload();
    download('annotations.json', payload.annotations);
    setTimeout(() => download('geometry.geojson', payload.geometry), 400);
    const skipped =
      payload.warnings.length > 0 ? `，跳过 ${payload.warnings.length} 条未完成草稿` : '';
    onStatus?.(
      `已导出 ${payload.counts.annotations} 条标注 / ${payload.counts.geometries} 个几何${skipped}`,
    );
    return payload;
  }

  function undo() {
    if (!enabled) return;
    const snap = history.undo();
    if (!snap) {
      onStatus?.('没有可撤销的操作');
      return;
    }
    restore(snap);
    onStatus?.('已撤销');
  }

  function redo() {
    if (!enabled) return;
    const snap = history.redo();
    if (!snap) {
      onStatus?.('没有可重做的操作');
      return;
    }
    restore(snap);
    onStatus?.('已重做');
  }

  /** 清空选中与属性表单，但不删除草稿。 */
  function clearSelection() {
    selectedKey = null;
    inspector.close();
    if (started && enabled) draw.setMode(tool);
    onSelection?.(null);
    updateHistoryButtons();
  }

  // ---------- 内部实现 ----------

  /** @param {Draft} draft */
  async function saveDraft(draft) {
    const stored = drafts.get(draft.key);
    if (!stored) return;
    if (!persistent) {
      Object.assign(stored, draft);
      applyLabelMode(stored);
      finalizeIds(stored);
      inspector.open(stored);
      selectedKey = stored.key;
      onSelection?.(clone(stored));
      commitNow();
      onStatus?.(`已保存草稿 ${stored.annotationId ?? '（未命名）'}`);
      notifyProbe();
      return;
    }
    const next = /** @type {Draft} */ (clone(draft));
    syncAnchor(next);
    applyLabelMode(next);
    const problem = exportProblem(next);
    if (problem) throw new Error(problem);
    finalizeIds(next);
    const payload = annotationPayload(next);
    if (next.terraId !== null && next.labelMode !== 'point') {
      const feature = draw.getSnapshotFeature(next.terraId);
      if (feature && next.geometryId) {
        payload.geometry = {
          type: 'Feature',
          id: next.geometryId,
          geometry: roundGeometry(feature.geometry),
          properties: clone(next.geometryProperties ?? { kind: next.kind }),
        };
      }
    }
    try {
      const response = await saveAnnotation(payload, !stored.persisted);
      const saved = response.annotation;
      Object.assign(stored, next, {
        annotationId: saved.id,
        geometryId: saved.geometry_id ?? null,
        revision: saved.revision,
        origin: 'existing',
        persisted: true,
        lon: saved.lon,
        lat: saved.lat,
      });
      if (response.geometry) stored.geometryProperties = clone(response.geometry.properties);
      stored.dirty = false;
      if (stored.terraId !== null) {
        geometrySignatures.set(
          String(stored.terraId),
          geometrySignature(draw.getSnapshotFeature(stored.terraId)),
        );
      }
      drafts.set(stored.key, stored);
      inspector.open(stored);
      selectedKey = stored.key;
      onSelection?.(clone(stored));
      commitNow();
      onStatus?.(`已写入 ${stored.annotationId} · revision ${stored.revision}`);
      notifyProbe();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      onStatus?.(`保存失败：${message}`);
      throw error;
    }
  }

  /** @param {Draft} draft */
  function annotationPayload(draft) {
    /** @type {Record<string, unknown>} */
    const item = {
      id: draft.annotationId,
      kind: draft.kind,
      lon: round6(draft.lon),
      lat: round6(draft.lat),
      rank: draft.rank,
      label_mode: draft.labelMode,
      revision: draft.revision,
      parent_id: draft.parentId,
      icon: draft.icon,
      min_zoom: draft.min_zoom,
      max_zoom: draft.max_zoom,
      description: draft.description || null,
      attrs: draft.attrs ?? {},
      names: draft.names
        .filter((name) => name.name)
        .map((name) => ({
          lang: name.lang,
          name: name.name,
          role: name.role ?? 'name',
          is_primary: Boolean(name.is_primary),
        })),
    };
    if (draft.labelMode !== 'point' && draft.geometryId) item.geometry_id = draft.geometryId;
    return item;
  }

  /**
   * @param {string | number} terraId
   * @param {any} feature
   * @returns {Draft}
   */
  function createDraft(terraId, feature, mode) {
    const geometryType = String(feature.geometry?.type ?? 'Point');
    const anchor = anchorOf(feature.geometry);
    const preset = presetPanel.activePreset();
    const applied =
      preset && preset.geometryType === geometryType && preset.kind in world.kinds ? preset : null;
    const kind = applied?.kind ?? pickKind(mode, geometryType);
    geometrySignatures.set(String(terraId), geometrySignature(feature));
    return {
      key: `terra:${terraId}`,
      terraId,
      annotationId: null,
      geometryId: null,
      kind,
      names: [{ lang: world.world.default_lang, name: '', role: 'name', is_primary: true }],
      rank: applied?.rank ?? 3,
      min_zoom: applied?.min_zoom ?? null,
      max_zoom: applied?.max_zoom ?? null,
      description: applied?.description ?? '',
      attrs: clone(applied?.attrs ?? {}),
      labelMode: labelModeFor(kind, geometryType),
      origin: 'draft',
      revision: 1,
      parentId: null,
      icon: applied?.icon ?? null,
      persisted: false,
      dirty: true,
      geometryProperties: null,
      lon: anchor[0],
      lat: anchor[1],
    };
  }

  /** @param {any} preset */
  function applyPreset(preset) {
    const draft = selectedKey ? drafts.get(selectedKey) : null;
    if (!draft) {
      onStatus?.(`已选中预设「${preset.name}」，下次绘制同类要素时生效`);
      return;
    }
    if (geometryTypeOf(draft) !== preset.geometryType) {
      onStatus?.(`预设「${preset.name}」与当前要素的几何类型不匹配`);
      return;
    }
    if (!(preset.kind in world.kinds)) {
      onStatus?.(`预设「${preset.name}」的 kind 已不可用：${preset.kind}`);
      return;
    }
    draft.kind = preset.kind;
    draft.rank = preset.rank;
    draft.min_zoom = preset.min_zoom;
    draft.max_zoom = preset.max_zoom;
    draft.description = preset.description;
    draft.attrs = clone(preset.attrs ?? {});
    draft.icon = preset.icon;
    applyLabelMode(draft);
    draft.dirty = true;
    inspector.open(draft);
    onSelection?.(clone(draft));
    commitNow();
    onStatus?.(`已应用预设「${preset.name}」`);
  }

  /** @param {string | number} terraId */
  function findByTerraId(terraId) {
    for (const draft of drafts.values()) {
      if (draft.terraId !== null && String(draft.terraId) === String(terraId)) return draft;
    }
    return null;
  }

  /** @param {string} annotationId */
  function pickLocal(annotationId) {
    for (const draft of drafts.values()) {
      if (draft.annotationId === annotationId || draft.key === annotationId) return draft;
    }
    return null;
  }

  /** @param {Draft} draft */
  function openDraft(draft) {
    selectedKey = draft.key;
    inspector.open(draft);
    onSelection?.(clone(draft));
    updateHistoryButtons();
  }

  function deleteSelected() {
    if (!enabled) return;
    const draft = selectedKey ? drafts.get(selectedKey) : null;
    if (!draft) {
      onStatus?.('没有选中的草稿可删除');
      return;
    }
    void deleteDraft(draft).catch(() => {});
  }

  /** @param {Draft} draft */
  async function deleteDraft(draft) {
    const stored = drafts.get(draft.key) ?? draft;
    const label = primaryName(stored) || stored.annotationId || '未命名草稿';
    if (!window.confirm(`删除「${label}」？`)) return;
    if (persistent && stored.persisted && stored.annotationId) {
      try {
        if (stored.geometryId) {
          await deleteGeometry(stored.geometryId);
        } else {
          await deleteAnnotation(stored.annotationId, stored.revision);
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        onStatus?.(`删除失败：${message}`);
        throw error;
      }
      if (stored.geometryId) {
        for (const [key, other] of [...drafts]) {
          if (key !== stored.key && other.geometryId === stored.geometryId) {
            removeDraft(other);
          }
        }
      }
    }
    removeDraft(stored);
    commitNow();
    onStatus?.(`已删除 ${stored.annotationId ?? label}`);
  }

  /** @param {Draft} draft */
  function removeDraft(draft) {
    if (draft.terraId !== null && draw.hasFeature(draft.terraId)) {
      suppress = true;
      try {
        draw.removeFeatures([draft.terraId]);
      } finally {
        suppress = false;
      }
    }
    drafts.delete(draft.key);
    if (selectedKey === draft.key) {
      selectedKey = null;
      inspector.close();
      onSelection?.(null);
    }
    notifyProbe();
  }

  /** @param {(string | number)[]} ids */
  function removeDraftsFor(ids) {
    for (const [key, draft] of [...drafts]) {
      if (draft.terraId === null) continue;
      if (!ids.some((id) => String(id) === String(draft.terraId))) continue;
      drafts.delete(key);
      const terraKey = String(draft.terraId);
      geometrySignatures.delete(terraKey);
      styleSignatures.delete(terraKey);
      if (selectedKey === key) {
        selectedKey = null;
        inspector.close();
        onSelection?.(null);
      }
    }
    notifyProbe();
  }

  function snapshot() {
    return {
      drafts: [...drafts.values()].map((draft) => clone(draft)),
      features: draw.getSnapshot().map((feature) => clone(feature)),
    };
  }

  /** @param {any} snap */
  function restore(snap) {
    suppress = true;
    try {
      drafts = new Map(
        (snap.drafts ?? []).map((/** @type {Draft} */ draft) => [draft.key, clone(draft)]),
      );
      draw.clear();
      if (Array.isArray(snap.features) && snap.features.length > 0) {
        draw.addFeatures(snap.features.map((/** @type {any} */ feature) => clone(feature)));
      }
      geometrySignatures.clear();
      for (const draft of drafts.values()) {
        if (draft.terraId === null) continue;
        geometrySignatures.set(
          String(draft.terraId),
          geometrySignature(draw.getSnapshotFeature(draft.terraId)),
        );
      }
    } finally {
      suppress = false;
    }
    selectedKey = null;
    inspector.close();
    onSelection?.(null);
    updateHistoryButtons();
    notifyDrafts();
    notifyProbe();
  }

  function scheduleCommit() {
    if (suppress) return;
    if (commitTimer) window.clearTimeout(commitTimer);
    commitTimer = window.setTimeout(() => {
      commitTimer = 0;
      commitNow();
    }, 250);
  }

  function commitNow() {
    if (commitTimer) {
      window.clearTimeout(commitTimer);
      commitTimer = 0;
    }
    if (!started) return;
    for (const draft of drafts.values()) syncAnchor(draft);
    history.push(snapshot());
    notifyDrafts();
    updateHistoryButtons();
  }

  function updateHistoryButtons() {
    undoButton.disabled = !history.canUndo();
    redoButton.disabled = !history.canRedo();
    undoButton.title = history.canUndo() ? `撤销（${history.depth()} 步）` : '没有可撤销的操作';
  }

  /** 读取底图几何集合，进入编辑后从 source 中移除已有草稿要素。 */
  async function loadWorldData() {
    const source = /** @type {any} */ (map.getSource('geometry'));
    const data = source?.serialize?.()?.data;
    if (data && typeof data === 'object') {
      worldOriginal = clone(data);
    } else if (typeof data === 'string') {
      const response = await fetch(data);
      if (!response.ok) throw new Error(`无法读取底图几何：HTTP ${response.status}`);
      worldOriginal = await response.json();
    } else {
      throw new Error('无法读取底图几何（geometry source 缺少 data）');
    }
    baseDropped.clear();
    basePreviousIds = new Set();
  }

  function restoreWorld() {
    const source = /** @type {any} */ (map.getSource('geometry'));
    if (persistent) {
      // 浏览态直接读服务端实时数据（可编辑服务由编辑库生成），避免显示旧构建。
      source?.setData(`/map/unified.geojson?v=${Date.now()}`);
      worldOriginal = null;
      basePending = [];
      baseDropped.clear();
      basePreviousIds = new Set();
      return;
    }
    if (!worldOriginal) return;
    if (baseFrame) {
      cancelAnimationFrame(baseFrame);
      baseFrame = 0;
    }
    source?.setData(worldOriginal);
    worldOriginal = null;
    basePending = [];
    baseDropped.clear();
    basePreviousIds = new Set();
  }

  /** 从底图数据中移除已有草稿要素，避免旧线/旧点残留（不改图层 filter）。 */
  function syncBase() {
    if (!worldOriginal) return;
    const ids = [];
    for (const draft of drafts.values()) {
      if (draft.terraId === null) continue;
      const id = draft.geometryId ?? draft.annotationId;
      if (id) ids.push(String(id));
    }
    basePending = ids;
    if (baseFrame) return;
    baseFrame = requestAnimationFrame(() => {
      baseFrame = 0;
      flushWorld();
    });
  }

  function flushWorld() {
    if (!worldOriginal) return;
    const current = new Set(basePending);
    for (const id of basePreviousIds) {
      if (!current.has(id)) baseDropped.add(id);
    }
    for (const id of current) baseDropped.delete(id);
    basePreviousIds = current;

    /** @type {any} */
    const collection = clone(worldOriginal);
    collection.features = collection.features.filter(
      (/** @type {any} */ feature) =>
        !current.has(String(feature.id)) && !baseDropped.has(String(feature.id)),
    );
    const source = /** @type {any} */ (map.getSource('geometry'));
    source?.setData(collection);
  }

  /** 把 kind/rank/line_color 同步给 Terra 要素，让草稿按原样式渲染。 */
  function syncTerraStyles() {
    const live = new Set();
    stylingUpdate = true;
    try {
      for (const draft of drafts.values()) {
        if (draft.terraId === null) continue;
        const id = String(draft.terraId);
        live.add(id);
        const source = draft.geometryProperties ?? {};
        const props = {
          kind: source.kind ?? draft.kind,
          rank: draft.rank ?? 3,
          ...(source.layer ? { layer: source.layer } : {}),
          ...(source.line_color ? { line_color: source.line_color } : {}),
        };
        const signature = JSON.stringify([props.kind, props.rank, props.line_color, props.layer]);
        if (styleSignatures.get(id) === signature) continue;
        styleSignatures.set(id, signature);
        if (draw.hasFeature(draft.terraId)) draw.updateFeatureProperties(draft.terraId, props);
      }
    } finally {
      stylingUpdate = false;
    }
    for (const id of [...styleSignatures.keys()]) {
      if (!live.has(id)) styleSignatures.delete(id);
    }
  }

  function notifyDrafts() {
    syncBase();
    syncTerraStyles();
    onDrafts?.(drafts.size ? [...drafts.values()].map((draft) => clone(draft)) : []);
  }

  function notifyProbe() {
    onProbe?.({ enabled, tool, draftCount: drafts.size });
    updateHistoryButtons();
  }

  /** @param {string} mode @param {string} geometryType */
  function pickKind(mode, geometryType) {
    const preferred = MODE_KIND_PREFERENCES[mode] ?? KIND_PREFERENCES[geometryType] ?? [];
    for (const kind of preferred) {
      if (kind in world.kinds) return kind;
    }
    const sorted = Object.keys(world.kinds).sort(
      (a, b) => (world.kinds[a]?.rank ?? 99) - (world.kinds[b]?.rank ?? 99) || a.localeCompare(b),
    );
    return sorted[0] ?? 'city';
  }

  /**
   * 线/面草稿的 label_mode：kind 声明 none 时无名，否则沿用 line。
   * @param {string} kind
   * @param {string} geometryType
   * @returns {'point' | 'line' | 'none'}
   */
  function labelModeFor(kind, geometryType) {
    if (geometryType === 'Point') return 'point';
    return world.kinds[kind]?.label_mode === 'none' ? 'none' : 'line';
  }

  /** @param {Draft} draft */
  function applyLabelMode(draft) {
    draft.labelMode = labelModeFor(draft.kind, geometryTypeOf(draft));
  }

  /** @param {Draft} draft @returns {string} */
  function geometryTypeOf(draft) {
    if (draft.terraId !== null) {
      const feature = draw.getSnapshotFeature(draft.terraId);
      if (feature?.geometry?.type) return String(feature.geometry.type);
    }
    return draft.labelMode === 'point' ? 'Point' : 'Polygon';
  }

  /** 几何签名：坐标系化的 GeoJSON，用于判断拖动是否真正改变了几何。 */
  function geometrySignature(feature) {
    return JSON.stringify(feature?.geometry ?? null);
  }

  /** @param {Draft} draft */
  function syncAnchor(draft) {
    if (draft.terraId === null) return;
    const feature = draw.getSnapshotFeature(draft.terraId);
    if (!feature) return;
    const anchor = anchorOf(feature.geometry);
    draft.lon = round6(anchor[0]);
    draft.lat = round6(anchor[1]);
  }

  /** @param {Draft} draft */
  function finalizeIds(draft) {
    if (!draft.annotationId) {
      draft.annotationId = nextId('anno', draft.kind, slugOf(primaryName(draft)));
    }
    if (draft.labelMode !== 'point' && !draft.geometryId) {
      draft.geometryId = nextId('geo', draft.kind, slugOf(primaryName(draft)));
    }
    return draft;
  }

  /**
   * @param {'anno' | 'geo'} prefix
   * @param {string} kind
   * @param {string} slug
   */
  function nextId(prefix, kind, slug) {
    const used = new Set();
    for (const draft of drafts.values()) {
      if (prefix === 'anno' && draft.annotationId) used.add(draft.annotationId);
      if (prefix === 'geo' && draft.geometryId) used.add(draft.geometryId);
    }
    const safeKind = kind.replace(/[^a-z_]/g, '_') || 'poi';
    const base = slug || `fig_${++fallbackCounter}`;
    let candidate = `${prefix}.${safeKind}.${base}`;
    let suffix = 2;
    while (used.has(candidate)) {
      candidate = `${prefix}.${safeKind}.${base}_${suffix++}`;
    }
    return candidate;
  }

  /** @param {Draft} draft @returns {string | null} */
  function exportProblem(draft) {
    if (!draft.kind) return '缺少 kind';
    const named = draft.names.filter((name) => name.name);
    if (draft.labelMode !== 'none' && named.length === 0) return '缺少名称';
    if (named.length > 0 && named.filter((name) => name.is_primary).length !== 1) {
      return '必须恰好一个主名';
    }
    if (named.some((name) => !name.lang)) return '存在缺少语种的名称';
    if (!Number.isInteger(draft.rank) || draft.rank < 1 || draft.rank > 5) return 'rank 非法';
    if (draft.min_zoom !== null && draft.max_zoom !== null && draft.min_zoom > draft.max_zoom) {
      return 'zoom 区间非法';
    }
    return null;
  }

  function destroy() {
    unbindShortcuts?.();
    unbindShortcuts = null;
    restoreWorld();
    toolbarPanel.root.remove();
    presetPanel.element.remove();
    propsPanel.root.remove();
    if (started) {
      draw.stop();
      started = false;
    }
    enabled = false;
  }

  return {
    enable,
    disable,
    isEnabled: () => enabled,
    setTool,
    getTool: () => tool,
    handleEscape,
    clearSelection,
    selectAnnotation,
    addExisting,
    exportPayload,
    exportDownload,
    undo,
    redo,
    canUndo: () => history.canUndo(),
    canRedo: () => history.canRedo(),
    destroy,
    probe: () => ({
      enabled,
      tool,
      mode: started ? draw.getMode() : 'stopped',
      draftCount: drafts.size,
      canUndo: history.canUndo(),
      canRedo: history.canRedo(),
      selectedKey,
    }),
  };

  /** @param {string} toolName */
  function labelOf(toolName) {
    return TOOLS.find((item) => item.tool === toolName)?.label ?? toolName;
  }
}

/** Terra Draw 可直接编辑的几何类型；Multi* 仍可读属性，但不注入绘制引擎。 */
function terraMode(type) {
  if (type === 'Point') return 'point';
  if (type === 'LineString') return 'linestring';
  if (type === 'Polygon') return 'polygon';
  return null;
}

/**
 * 取几何锚点：点取自身；线取首点；面取外环包围盒中心。
 * @param {any} geometry
 * @returns {[number, number]}
 */
function anchorOf(geometry) {
  if (!geometry) return [0, 0];
  if (geometry.type === 'Point') return /** @type {[number, number]} */ (geometry.coordinates);
  if (geometry.type === 'LineString') return geometry.coordinates[0];
  if (geometry.type === 'MultiLineString') return geometry.coordinates[0][0];
  if (geometry.type === 'Polygon') return ringCenter(geometry.coordinates[0]);
  if (geometry.type === 'MultiPolygon') return ringCenter(geometry.coordinates[0][0]);
  return [0, 0];
}

/**
 * @param {number[][]} ring
 * @returns {[number, number]}
 */
function ringCenter(ring) {
  let minLon = Number.POSITIVE_INFINITY;
  let minLat = Number.POSITIVE_INFINITY;
  let maxLon = Number.NEGATIVE_INFINITY;
  let maxLat = Number.NEGATIVE_INFINITY;
  for (const [lon, lat] of ring) {
    minLon = Math.min(minLon, lon);
    minLat = Math.min(minLat, lat);
    maxLon = Math.max(maxLon, lon);
    maxLat = Math.max(maxLat, lat);
  }
  return [round6((minLon + maxLon) / 2), round6((minLat + maxLat) / 2)];
}

/**
 * @param {number} value
 * @returns {number}
 */
function round6(value) {
  const rounded = Math.round(value * 1e6) / 1e6;
  return Object.is(rounded, -0) ? 0 : rounded;
}

/**
 * @param {any} geometry
 * @returns {any}
 */
function roundGeometry(geometry) {
  if (!geometry) return geometry;
  if (geometry.type === 'Point') {
    return {
      type: 'Point',
      coordinates: [round6(geometry.coordinates[0]), round6(geometry.coordinates[1])],
    };
  }
  if (geometry.type === 'LineString') {
    return { type: 'LineString', coordinates: geometry.coordinates.map(roundPosition) };
  }
  if (geometry.type === 'Polygon') {
    return {
      type: 'Polygon',
      coordinates: geometry.coordinates.map((ring) => ring.map(roundPosition)),
    };
  }
  return geometry;
}

/** @param {number[]} pair */
function roundPosition(pair) {
  return [round6(pair[0]), round6(pair[1])];
}

/** @param {Draft} draft */
function primaryName(draft) {
  return draft.names.find((name) => name.is_primary && name.name)?.name ?? '';
}

/**
 * 主名转 slug：小写、非字母数字转下划线；中文等无法转换时返回空串。
 * @param {string} name
 */
function slugOf(name) {
  return name
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 32);
}

/**
 * @param {string} filename
 * @param {unknown} data
 */
function download(filename, data) {
  const blob = new Blob([`${JSON.stringify(data, null, 2)}\n`], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * @template T
 * @param {T} value
 * @returns {T}
 */
function clone(value) {
  return JSON.parse(JSON.stringify(value));
}
