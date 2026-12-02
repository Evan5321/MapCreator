// @ts-check
/**
 * DOM 标签层：仓库内没有 glyph/字体资产，因此不依赖 MapLibre symbol 图层，
 * 直接投影到屏幕并做贪心碰撞剔除（按 rank 优先）。
 */

/**
 * @typedef {{
 *   annotationId?: string | null,
 *   names?: Array<{ name?: string, is_primary?: boolean }>,
 *   kind?: string,
 *   rank?: number,
 *   labelMode?: string,
 *   min_zoom?: number | null,
 *   max_zoom?: number | null,
 *   lon: number,
 *   lat: number,
 * }} DraftLabel
 */

/**
 * @typedef {{
 *   id?: string | number,
 *   geometry: { coordinates: [number, number] },
 *   properties: {
 *     name?: string,
 *     kind?: string,
 *     rank?: number,
 *     min_zoom?: number,
 *     max_zoom?: number,
 *     draftOnly?: boolean,
 *   },
 * }} LabelFeature
 */

/**
 * @param {import('maplibre-gl').Map} map
 * @param {{
 *   typography: Record<string, number[]>,
 *   kinds: Record<string, { color?: string, icon?: string | null, min_zoom?: number, max_zoom?: number }>,
 * }} world
 * @param {(band: string) => Promise<{ features: LabelFeature[] }>} loadBand
 * @param {{ onSelect?: (id: string) => void, getSelectedId?: () => string | null }} [options]
 */
export function createLabelLayer(map, world, loadBand, options = {}) {
  // 选中环放在标签层下面：地图画布之上、文字之下。
  const ring = document.createElement('div');
  ring.className = 'selection-ring';
  ring.hidden = true;
  map.getContainer().appendChild(ring);

  const host = document.createElement('div');
  host.className = 'label-layer';
  map.getContainer().appendChild(host);

  /** @type {LabelFeature[]} */
  let features = [];
  /** @type {Map<string, LabelFeature | null>} 编辑器覆盖：null 表示暂时隐藏。 */
  const overrides = new Map();
  /** @type {Set<string>} 上一次由草稿覆盖的标注 ID，用于删除后隐藏残留标签。 */
  let appliedIds = new Set();
  /** @type {Set<string>} 被图层开关隐藏的 kind（DOM 标签跟随 WebGL 点层）。 */
  const hiddenKinds = new Set();
  /** @type {string | null} */
  let band = null;
  let scheduled = false;
  let visible = 0;

  /** @param {number} rank @param {number} zoom */
  const sizeFor = (rank, zoom) => {
    const pair = world.typography[String(rank)] ?? world.typography['3'] ?? [13, 15];
    return zoom >= 13 ? pair[1] : pair[0];
  };

  function place() {
    scheduled = false;
    const zoom = map.getZoom();
    const width = map.getContainer().clientWidth;
    const height = map.getContainer().clientHeight;
    /** @type {{ x: number, y: number, w: number, h: number }[]} */
    const taken = [];
    const kept = [];
    /** @type {LabelFeature[]} */
    const effective = [];
    for (const feature of features) {
      const key = feature.id === undefined || feature.id === null ? null : String(feature.id);
      if (key !== null && overrides.has(key)) {
        const override = overrides.get(key);
        if (override) effective.push(override);
        continue;
      }
      effective.push(feature);
    }
    // 新建草稿不在构建标签集合里，补进来（否则保存后名字永远不显示）。
    const known = new Set(features.map((feature) => String(feature.id)));
    for (const [id, override] of overrides) {
      if (override && !known.has(id)) effective.push(override);
    }

    for (const feature of effective) {
      const text = feature.properties.name || '';
      if (!text) continue;
      if (feature.properties.kind && hiddenKinds.has(feature.properties.kind)) continue;
      if (feature.properties.draftOnly) {
        const minZoom = feature.properties.min_zoom;
        const maxZoom = feature.properties.max_zoom;
        if (typeof minZoom === 'number' && zoom < minZoom) continue;
        if (typeof maxZoom === 'number' && zoom > maxZoom) continue;
      }
      const size = sizeFor(feature.properties.rank ?? 3, zoom);
      const point = map.project(feature.geometry.coordinates);
      const icon = feature.properties.kind
        ? (world.kinds[feature.properties.kind]?.icon ?? null)
        : null;
      const w = text.length * size * 0.95 + 8 + (icon ? size + 4 : 0);
      const h = size + 6;
      const rect = { x: point.x - w / 2, y: point.y - h / 2, w, h };
      if (rect.x < 4 || rect.y < 4 || rect.x + w > width - 4 || rect.y + h > height - 4) continue;
      if (taken.some((other) => overlaps(rect, other))) continue;
      taken.push(rect);
      kept.push({
        text,
        rect,
        size,
        icon,
        kind: feature.properties.kind,
        id: feature.id === undefined ? null : String(feature.id),
      });
    }

    const selectedId = options.getSelectedId?.() ?? null;
    const selected = selectedId
      ? effective.find(
          (feature) =>
            String(feature.id) === selectedId &&
            !(feature.properties.kind && hiddenKinds.has(feature.properties.kind)),
        )
      : undefined;
    if (selected) {
      const point = map.project(selected.geometry.coordinates);
      ring.style.left = `${point.x}px`;
      ring.style.top = `${point.y}px`;
      ring.hidden = false;
    } else {
      ring.hidden = true;
    }

    host.replaceChildren(
      ...kept.map(({ text, rect, size, kind, id, icon }) => {
        const element = document.createElement('span');
        element.className = 'label';
        element.style.left = `${rect.x + rect.w / 2}px`;
        element.style.top = `${rect.y + rect.h / 2}px`;
        element.style.fontSize = `${size}px`;
        if (kind && world.kinds[kind]?.color) element.style.color = world.kinds[kind].color;
        if (icon) {
          const badge = document.createElement('span');
          badge.className = 'label-icon';
          badge.style.setProperty('--icon-url', `url("/icons/${icon}.svg")`);
          badge.style.setProperty('--kind-color', world.kinds[kind ?? '']?.color ?? '#8fa6bf');
          element.appendChild(badge);
        }
        const labelText = document.createElement('span');
        labelText.className = 'label-text';
        labelText.textContent = text;
        element.appendChild(labelText);
        if (id && id === selectedId) element.classList.add('is-selected');
        if (id && options.onSelect) {
          element.classList.add('is-clickable');
          element.addEventListener('click', (event) => {
            event.stopPropagation();
            options.onSelect?.(id);
          });
        }
        return element;
      }),
    );
    visible = kept.length;
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    // 后台标签页里 rAF 可能被暂停，用定时器兜底，保证标签仍会渲染。
    if (document.hidden) setTimeout(place, 0);
    else requestAnimationFrame(place);
  }

  /** @param {string | null} next */
  async function setBand(next) {
    if (!next || next === band) return;
    const requested = next;
    band = requested;
    try {
      const collection = await loadBand(requested);
      if (band !== requested) return;
      features = [...collection.features].sort(
        (a, b) =>
          (a.properties.rank ?? 3) - (b.properties.rank ?? 3) ||
          String(a.properties.name ?? '').localeCompare(String(b.properties.name ?? '')),
      );
    } catch (error) {
      features = [];
      console.warn(`标签分片加载失败：${requested}`, error);
    }
    // 立即可见：不依赖下一帧（后台标签页会暂停 rAF）。
    place();
  }

  map.on('move', schedule);
  map.on('moveend', schedule);
  map.on('resize', schedule);
  // 首帧渲染完成后再排一次：容器尺寸/相机在 load 时可能尚未稳定。
  map.on('idle', place);

  return {
    setBand,
    /** @returns {number} 当前实际显示的标签数 */
    visible: () => visible,
    /** 当前带的标注摘要（左栏列表用）。 */
    list: () =>
      features.map((feature) => ({
        id: feature.id === undefined ? '' : String(feature.id),
        name: feature.properties.name ?? '',
        kind: feature.properties.kind ?? '',
        rank: feature.properties.rank,
        min_zoom: feature.properties.min_zoom,
        max_zoom: feature.properties.max_zoom,
      })),
    /** @param {string} kind @param {boolean} visible */
    setKindVisible: (kind, visible) => {
      if (visible) hiddenKinds.delete(kind);
      else hiddenKinds.add(kind);
      place();
    },
    /** 测试钩子：立即重排一次 */
    refresh: place,
    /**
     * 用编辑器草稿覆盖标签坐标与文字；删除的草稿会隐藏原标签。
     * @param {DraftLabel[]} drafts
     */
    applyDrafts: (drafts) => {
      /** @type {Map<string, LabelFeature | null>} */
      const next = new Map();
      for (const draft of drafts ?? []) {
        const id = draft?.annotationId ? String(draft.annotationId) : null;
        if (!id) continue;
        const names = Array.isArray(draft.names) ? draft.names : [];
        const primary = names.find((item) => item.is_primary) ?? names[0];
        const name = primary?.name ?? '';
        if (!name || draft.labelMode === 'none') {
          next.set(id, null);
          continue;
        }
        const defaults = world.kinds[draft.kind ?? ''];
        next.set(id, {
          id,
          geometry: { coordinates: [draft.lon, draft.lat] },
          properties: {
            name,
            kind: draft.kind,
            rank: draft.rank ?? 3,
            min_zoom: draft.min_zoom ?? defaults?.min_zoom ?? null,
            max_zoom: draft.max_zoom ?? defaults?.max_zoom ?? null,
            draftOnly: true,
          },
        });
      }
      // 上一轮覆盖过、这一轮已删除的标注要隐藏，避免标签残留在旧位置。
      for (const id of appliedIds) {
        if (!next.has(id)) next.set(id, null);
      }
      overrides.clear();
      appliedIds = new Set();
      for (const [id, value] of next) {
        overrides.set(id, value);
        if (value) appliedIds.add(id);
      }
      schedule();
    },
    /** 退出编辑模式时恢复构建产物里的原始标签。 */
    clearDrafts: () => {
      overrides.clear();
      appliedIds.clear();
      place();
    },
  };
}

/**
 * @param {{x:number,y:number,w:number,h:number}} a
 * @param {{x:number,y:number,w:number,h:number}} b
 */
function overlaps(a, b) {
  return !(a.x + a.w < b.x || b.x + b.w < a.x || a.y + a.h < b.y || b.y + b.h < a.y);
}
