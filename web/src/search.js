// @ts-check
/**
 * 顶栏搜索：输入 → `/api/search` → 结果下拉；选中后回调（由 main.js 负责 flyTo 与高亮）。
 * 只做 UI 与请求调度，不碰地图与选中状态。
 */

import { search as requestSearch } from './api.js';

const DEBOUNCE_MS = 250;

/**
 * @typedef {{
 *   id: string,
 *   kind: string,
 *   rank: number,
 *   lon: number,
 *   lat: number,
 *   min_zoom: number | null,
 *   max_zoom: number | null,
 *   name: string,
 *   lang: string | null,
 *   color: string | null,
 * }} SearchItem
 */

/**
 * @param {{ onPick: (item: SearchItem) => void }} options
 */
export function createSearch({ onPick }) {
  const inputEl = document.getElementById('search-input');
  const panelEl = document.getElementById('search-results');
  if (!(inputEl instanceof HTMLInputElement) || !(panelEl instanceof HTMLElement)) {
    throw new Error('缺少搜索框 #search-input / #search-results');
  }
  const input = inputEl;
  const panel = panelEl;

  /** @type {SearchItem[]} */
  let items = [];
  let active = -1;
  let timer = 0;
  let requestId = 0;
  let isOpen = false;

  input.addEventListener('input', () => {
    window.clearTimeout(timer);
    const text = input.value.trim();
    if (!text) {
      reset();
      return;
    }
    timer = window.setTimeout(() => {
      void run(text);
    }, DEBOUNCE_MS);
  });

  input.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!isOpen || items.length === 0) return;
      event.preventDefault();
      active =
        event.key === 'ArrowDown'
          ? (active + 1) % items.length
          : (active - 1 + items.length) % items.length;
      render();
      return;
    }
    if (event.key === 'Enter') {
      const item = items[active >= 0 ? active : 0];
      if (!item) return;
      event.preventDefault();
      pick(item);
      return;
    }
    if (event.key === 'Escape') {
      // Chromium 对 type="search" 会在 Escape 时清空 value；
      // 这里同步清空结果，避免留下与输入框不一致的旧列表。
      event.preventDefault();
      reset();
      input.blur();
    }
  });

  input.addEventListener('focus', () => {
    if (items.length > 0) openPanel();
  });

  document.addEventListener('click', (event) => {
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (target === input || panel.contains(target)) return;
    close();
  });

  /** @param {string} text */
  async function run(text) {
    const token = ++requestId;
    try {
      const body = await requestSearch(text);
      if (token !== requestId) return;
      items = Array.isArray(body?.items) ? body.items : [];
      active = items.length > 0 ? 0 : -1;
      render(items.length === 0 ? `无匹配标注：${text}` : '');
      openPanel();
    } catch (error) {
      if (token !== requestId) return;
      items = [];
      active = -1;
      render(`搜索失败：${error instanceof Error ? error.message : String(error)}`);
      openPanel();
    }
  }

  /** @param {string} [emptyText] */
  function render(emptyText = '') {
    if (items.length === 0) {
      const hint = document.createElement('p');
      hint.className = 'search-empty';
      hint.textContent = emptyText || '无匹配标注';
      panel.replaceChildren(hint);
      return;
    }
    const nodes = items.map((item, index) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'search-row';
      row.dataset.id = item.id;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(index === active));
      row.classList.toggle('is-active', index === active);

      const dot = document.createElement('span');
      dot.className = 'swatch';
      if (item.color) dot.style.background = item.color;

      const title = document.createElement('span');
      title.className = 'search-title';
      title.textContent = item.name;

      const meta = document.createElement('span');
      meta.className = 'search-meta';
      meta.textContent = item.kind;

      row.append(dot, title, meta);
      row.addEventListener('click', () => pick(item));
      return row;
    });
    panel.replaceChildren(...nodes);
  }

  /** @param {SearchItem} item */
  function pick(item) {
    close();
    onPick(item);
  }

  function openPanel() {
    isOpen = true;
    panel.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function close() {
    isOpen = false;
    panel.hidden = true;
    input.setAttribute('aria-expanded', 'false');
  }

  function reset() {
    window.clearTimeout(timer);
    requestId += 1;
    items = [];
    active = -1;
    panel.replaceChildren();
    close();
  }

  /** E2E 探针：当前查询、结果与高亮项。 */
  function probe() {
    return {
      query: input.value,
      open: isOpen,
      count: items.length,
      ids: items.map((item) => item.id),
      active: active >= 0 ? (items[active]?.id ?? null) : null,
    };
  }

  return { probe, reset, close };
}
