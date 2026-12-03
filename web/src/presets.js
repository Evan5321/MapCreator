// @ts-check
/**
 * 编辑预设：把当前要素的 kind / rank / zoom / 属性保存到浏览器，
 * 供下一次绘制同类要素时复用。预设不写入世界数据或数据库。
 */

import { emptyState, section } from './panels.js';

const STORAGE_PREFIX = 'mapcreator:presets:v1';
const GEOMETRY_LABEL = { Point: '点', LineString: '线', Polygon: '面' };

/**
 * @typedef {'Point' | 'LineString' | 'Polygon'} PresetGeometry
 * @typedef {{
 *   id: string,
 *   name: string,
 *   geometryType: PresetGeometry,
 *   kind: string,
 *   rank: number,
 *   min_zoom: number | null,
 *   max_zoom: number | null,
 *   description: string,
 *   attrs: Record<string, unknown>,
 *   icon: string | null,
 * }} Preset
 */

/**
 * @param {{
 *   worldId: string,
 *   kinds: Record<string, unknown>,
 *   getSelected: () => { draft: any, geometryType: string } | null,
 *   onPick: (preset: Preset) => void,
 *   onStatus?: (text: string) => void,
 * }} options
 */
export function createPresetPanel({ worldId, kinds, getSelected, onPick, onStatus }) {
  const storageKey = `${STORAGE_PREFIX}:${worldId}`;
  const activeKey = `${storageKey}:active`;

  /** @type {Preset[]} */
  let presets = loadPresets();
  /** @type {string | null} */
  let activeId = readActive();

  const panel = section({ title: '预设', subtitle: '保存常用 kind / zoom' });
  panel.root.id = 'editor-presets';

  const toolbar = document.createElement('div');
  toolbar.className = 'preset-toolbar';

  const nameInput = document.createElement('input');
  nameInput.type = 'text';
  nameInput.className = 'form-control';
  nameInput.placeholder = '预设名称（可选）';
  nameInput.setAttribute('aria-label', '预设名称');

  const saveButton = document.createElement('button');
  saveButton.type = 'button';
  saveButton.className = 'ghost-button';
  saveButton.id = 'btn-save-preset';
  saveButton.textContent = '保存当前';

  toolbar.append(nameInput, saveButton);

  const list = document.createElement('div');
  list.className = 'preset-list';

  const hint = document.createElement('p');
  hint.className = 'editor-hint';
  hint.textContent = '点击预设应用到当前要素，或作为下一个同类要素的默认值。';

  panel.body.append(toolbar, list, hint);

  saveButton.addEventListener('click', saveCurrent);
  render();

  /** 当前生效的预设；kind 已被移除时返回 null。 */
  function activePreset() {
    if (!activeId) return null;
    const preset = presets.find((item) => item.id === activeId);
    if (!preset || !(preset.kind in kinds)) return null;
    return preset;
  }

  function saveCurrent() {
    const selected = getSelected();
    if (!selected) {
      onStatus?.('先在图上选中一个要素，再保存预设');
      return;
    }
    const geometry = normalizeGeometry(selected.geometryType);
    if (!geometry) {
      onStatus?.('当前要素的几何类型不支持预设');
      return;
    }
    const draft = selected.draft;
    const preset = {
      id: newId(),
      name: nameInput.value.trim() || defaultName(draft.kind, geometry),
      geometryType: geometry,
      kind: draft.kind,
      rank: draft.rank,
      min_zoom: draft.min_zoom,
      max_zoom: draft.max_zoom,
      description: draft.description ?? '',
      attrs: clone(draft.attrs ?? {}),
      icon: draft.icon ?? null,
    };
    presets = [...presets, preset].sort((a, b) => a.name.localeCompare(b.name));
    activeId = preset.id;
    nameInput.value = '';
    persist();
    writeActive();
    render();
    onStatus?.(`已保存预设「${preset.name}」`);
  }

  function render() {
    panel.setSubtitle(`${presets.length} 个 · 点击应用`);
    list.replaceChildren();
    if (presets.length === 0) {
      list.appendChild(emptyState('暂无预设，选中要素后点“保存当前”'));
      return;
    }
    for (const preset of presets) {
      const row = document.createElement('div');
      row.className = 'preset-row';

      const apply = document.createElement('button');
      apply.type = 'button';
      apply.className = 'list-row preset-apply';
      apply.dataset.id = preset.id;
      apply.classList.toggle('is-active', preset.id === activeId);

      const title = document.createElement('span');
      title.className = 'list-title';
      title.textContent = preset.name;
      const meta = document.createElement('span');
      meta.className = 'list-meta';
      meta.textContent = metaText(preset);
      apply.append(title, meta);
      apply.addEventListener('click', () => pick(preset));

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'mini-button preset-delete';
      remove.textContent = '删';
      remove.title = `删除预设 ${preset.name}`;
      remove.addEventListener('click', () => removePreset(preset));

      row.append(apply, remove);
      list.appendChild(row);
    }
  }

  /** @param {Preset} preset */
  function pick(preset) {
    activeId = preset.id;
    writeActive();
    render();
    onPick(preset);
  }

  /** @param {Preset} preset */
  function removePreset(preset) {
    if (!window.confirm(`删除预设「${preset.name}」？`)) return;
    presets = presets.filter((item) => item.id !== preset.id);
    if (activeId === preset.id) {
      activeId = null;
      writeActive();
    }
    persist();
    render();
    onStatus?.(`已删除预设「${preset.name}」`);
  }

  function persist() {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(presets));
    } catch {
      onStatus?.('预设保存失败：浏览器存储不可用');
    }
  }

  function writeActive() {
    try {
      if (activeId) window.localStorage.setItem(activeKey, activeId);
      else window.localStorage.removeItem(activeKey);
    } catch {
      // 存储不可用时仍保留当前会话内的选中状态。
    }
  }

  /** @returns {Preset[]} */
  function loadPresets() {
    try {
      const raw = window.localStorage.getItem(storageKey);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.filter(isPreset).map((item) => ({ ...item, attrs: item.attrs ?? {} }));
    } catch {
      return [];
    }
  }

  /** @returns {string | null} */
  function readActive() {
    try {
      return window.localStorage.getItem(activeKey);
    } catch {
      return null;
    }
  }

  /** @param {string} kind @param {PresetGeometry} geometryType */
  function defaultName(kind, geometryType) {
    const base = `${GEOMETRY_LABEL[geometryType]} · ${kind}`;
    let name = base;
    let index = 2;
    while (presets.some((item) => item.name === name)) name = `${base} ${index++}`;
    return name;
  }

  return {
    element: panel.root,
    activePreset,
    refresh: render,
  };
}

/** @param {any} value @returns {value is Preset} */
function isPreset(value) {
  return Boolean(
    value &&
      typeof value === 'object' &&
      typeof value.id === 'string' &&
      typeof value.name === 'string' &&
      (value.geometryType === 'Point' ||
        value.geometryType === 'LineString' ||
        value.geometryType === 'Polygon') &&
      typeof value.kind === 'string' &&
      Number.isInteger(value.rank) &&
      (value.min_zoom === null || typeof value.min_zoom === 'number') &&
      (value.max_zoom === null || typeof value.max_zoom === 'number') &&
      typeof value.description === 'string' &&
      (value.icon === null || typeof value.icon === 'string') &&
      value.attrs !== null &&
      typeof value.attrs === 'object',
  );
}

/** @param {Preset} preset */
function metaText(preset) {
  const min = preset.min_zoom === null ? '默认' : String(preset.min_zoom);
  const max = preset.max_zoom === null ? '默认' : String(preset.max_zoom);
  const zoom = min === '默认' && max === '默认' ? '' : ` · z${min}–${max}`;
  return `${preset.kind} · ${GEOMETRY_LABEL[preset.geometryType]}${zoom}`;
}

/** @param {string} type @returns {PresetGeometry | null} */
function normalizeGeometry(type) {
  return type === 'Point' || type === 'LineString' || type === 'Polygon' ? type : null;
}

function newId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `preset_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

/**
 * @template T
 * @param {T} value
 * @returns {T}
 */
function clone(value) {
  return JSON.parse(JSON.stringify(value));
}
