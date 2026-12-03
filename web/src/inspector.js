// @ts-check
/**
 * 左栏「属性」分节：草稿标注的表单。
 * 只收集与校验输入，不直接改编辑器状态；保存/取消/删除通过回调交给 editor.js。
 */

const LANG_PATTERN = /^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$/;

/**
 * `schemas/kinds/*.schema.json` 中本项目实际使用的约束子集。
 * @typedef {{
 *   type?: 'integer' | 'number' | 'boolean' | 'string' | 'array',
 *   enum?: (string | number)[],
 *   minimum?: number,
 *   maximum?: number,
 *   pattern?: string,
 *   items?: AttrRule,
 *   uniqueItems?: boolean,
 * }} AttrRule
 */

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
 *   geometryProperties: Record<string, unknown> | null,
 *   lon: number,
 *   lat: number,
 * }} Draft
 */

/**
 * @param {{
 *   world: {
 *     world: { default_lang: string, languages: string[] },
 *     kinds: Record<string, {
 *       rank?: number,
 *       label_mode?: 'point' | 'line' | 'none',
 *       attrs_schema?: {
 *         properties?: Record<string, AttrRule>,
 *         additionalProperties?: boolean,
 *       } | null,
 *     }>,
 *   },
 *   onSave: (draft: Draft) => void | Promise<void>,
 *   onCancel: (draft: Draft, meta: { isNew: boolean }) => void,
 *   onDelete: (draft: Draft) => void | Promise<void>,
 * }} options
 */
export function createInspector({ world, onSave, onCancel, onDelete }) {
  const element = document.createElement('div');
  element.className = 'inspector';
  element.id = 'inspector';

  const empty = document.createElement('p');
  empty.className = 'empty-state';
  empty.textContent = '未选中标注或草稿';

  const form = document.createElement('form');
  form.className = 'inspector-form';
  form.noValidate = true;
  form.hidden = true;

  const kindSelect = document.createElement('select');
  kindSelect.className = 'form-control';
  const kinds = Object.entries(world.kinds)
    .sort(([nameA, a], [nameB, b]) => (a.rank ?? 99) - (b.rank ?? 99) || nameA.localeCompare(nameB))
    .map(([name]) => name);
  for (const kind of kinds) {
    const option = document.createElement('option');
    option.value = kind;
    option.textContent = kind;
    kindSelect.appendChild(option);
  }
  const kindField = field('kind', kindSelect, 'kind');

  const namesField = document.createElement('div');
  namesField.className = 'form-field';
  const namesHead = document.createElement('div');
  namesHead.className = 'form-label-line';
  const namesLabel = document.createElement('span');
  namesLabel.className = 'form-label';
  namesLabel.textContent = '名称';
  const addNameButton = document.createElement('button');
  addNameButton.type = 'button';
  addNameButton.className = 'mini-button';
  addNameButton.textContent = '添加语种';
  namesHead.append(namesLabel, addNameButton);
  const nameRows = document.createElement('div');
  nameRows.className = 'name-rows';
  const namesError = errorNode('names');
  namesField.append(namesHead, nameRows, namesError);
  addNameButton.addEventListener('click', () => addNameRow({}));

  const rankSelect = document.createElement('select');
  rankSelect.className = 'form-control';
  for (const value of ['1', '2', '3', '4', '5']) {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = value;
    rankSelect.appendChild(option);
  }
  const rankField = field('rank', rankSelect, 'rank');

  const zoomRow = document.createElement('div');
  zoomRow.className = 'zoom-row';
  const minZoom = numberInput('min_zoom', '最小 zoom（留空继承）');
  const maxZoom = numberInput('max_zoom', '最大 zoom（留空继承）');
  zoomRow.append(minZoom, maxZoom);
  const zoomField = field('zoom 范围', zoomRow, 'zoom');
  zoomField.wrap.querySelector('.form-label')?.classList.add('is-block');

  const description = document.createElement('textarea');
  description.className = 'form-control';
  description.rows = 3;
  description.placeholder = '可选描述';
  const descriptionField = field('描述', description, 'description');

  const attrsFields = document.createElement('div');
  attrsFields.className = 'attrs-fields';

  const attrsExtra = document.createElement('textarea');
  attrsExtra.className = 'form-control code';
  attrsExtra.rows = 3;
  attrsExtra.placeholder = '{"extra_key": "value"}';

  const attrsHint = document.createElement('p');
  attrsHint.className = 'attrs-hint';
  attrsHint.hidden = true;

  const attrsField = document.createElement('div');
  attrsField.className = 'form-field';
  const attrsLabel = document.createElement('span');
  attrsLabel.className = 'form-label';
  attrsLabel.textContent = '业务属性';
  attrsField.append(attrsLabel, attrsFields, attrsHint, attrsExtra, errorNode('attrs'));

  const actions = document.createElement('div');
  actions.className = 'form-actions';
  const saveButton = document.createElement('button');
  saveButton.type = 'submit';
  saveButton.className = 'primary-button';
  saveButton.textContent = '保存';
  const cancelButton = document.createElement('button');
  cancelButton.type = 'button';
  cancelButton.className = 'ghost-button';
  cancelButton.textContent = '取消';
  const deleteButton = document.createElement('button');
  deleteButton.type = 'button';
  deleteButton.className = 'ghost-button danger';
  deleteButton.textContent = '删除';
  actions.append(saveButton, cancelButton, deleteButton);
  const saveError = errorNode('save');

  form.append(
    kindField.wrap,
    namesField,
    rankField.wrap,
    zoomField.wrap,
    descriptionField.wrap,
    attrsField,
    actions,
    saveError,
  );
  element.append(empty, form);

  /** @type {{ draft: Draft, isNew: boolean } | null} */
  let state = null;
  /** 当前 attrs 字段按哪个 kind 的 schema 渲染（切换 kind 时用它解析旧值）。 */
  let renderedKind = '';

  kindSelect.addEventListener('change', () => {
    const collected = collectAttrs();
    renderAttrsFields(kindSelect.value, collected.error ? {} : collected.attrs);
  });

  cancelButton.addEventListener('click', () => {
    if (!state) return;
    onCancel(clone(state.draft), { isNew: state.isNew });
  });
  deleteButton.addEventListener('click', () => {
    if (!state) return;
    const draft = clone(state.draft);
    clearErrors();
    setDisabled(true);
    Promise.resolve(onDelete(draft))
      .catch((error) => setError('save', errorMessage(error)))
      .finally(() => setDisabled(false));
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    void save();
  });

  async function save() {
    if (!state) return;
    clearErrors();

    const next = /** @type {Draft} */ (clone(state.draft));
    const minRaw = minZoom.value.trim();
    const maxRaw = maxZoom.value.trim();
    next.kind = kindSelect.value;
    next.names = readNames();
    next.rank = Number(rankSelect.value);
    next.min_zoom = minRaw ? Number(minRaw) : null;
    next.max_zoom = maxRaw ? Number(maxRaw) : null;
    next.description = description.value.trim();
    const collected = collectAttrs();
    next.attrs = collected.attrs;

    let failed = false;
    if (!next.kind) {
      setError('kind', '请选择 kind');
      failed = true;
    }
    const named = next.names.filter((item) => item.name);
    const kindMode = world.kinds[next.kind]?.label_mode;
    const namelessAllowed = kindMode === 'none' && state.draft.labelMode !== 'point';
    if (named.length === 0 && !namelessAllowed) {
      setError('names', '至少填写一个名称');
      failed = true;
    }
    const primaries = named.filter((item) => item.is_primary);
    if (named.length > 0 && primaries.length !== 1) {
      setError('names', '必须恰好一个主名');
      failed = true;
    }
    const badLang = named.find((item) => !LANG_PATTERN.test(item.lang));
    if (badLang) {
      setError('names', `语种代码不合法：${badLang.lang || '(空)'}`);
      failed = true;
    }
    if (!Number.isInteger(next.rank) || next.rank < 1 || next.rank > 5) {
      setError('rank', 'rank 必须是 1–5 的整数');
      failed = true;
    }
    if (
      (next.min_zoom !== null && !Number.isFinite(next.min_zoom)) ||
      (next.max_zoom !== null && !Number.isFinite(next.max_zoom))
    ) {
      setError('zoom', 'zoom 必须是数字或留空');
      failed = true;
    } else if (next.min_zoom !== null && next.max_zoom !== null && next.min_zoom > next.max_zoom) {
      setError('zoom', 'min_zoom 不能大于 max_zoom');
      failed = true;
    }
    if (collected.error) {
      setError('attrs', collected.error);
      failed = true;
    } else {
      const problem = validateAttrs(next.attrs, schemaOf(next.kind));
      if (problem) {
        setError('attrs', problem);
        failed = true;
      }
    }
    if (failed) return;

    next.names = named.map((item) => ({ ...item, name: item.name.trim() }));
    setDisabled(true);
    try {
      await onSave(next);
    } catch (error) {
      setError('save', errorMessage(error));
    } finally {
      setDisabled(false);
    }
  }

  /**
   * 读取当前表单值，不校验、不保存；供“保存预设”使用。
   * @returns {Draft | null}
   */
  function snapshot() {
    if (!state) return null;
    const next = /** @type {Draft} */ (clone(state.draft));
    const minRaw = minZoom.value.trim();
    const maxRaw = maxZoom.value.trim();
    next.kind = kindSelect.value;
    next.names = readNames();
    next.rank = Number(rankSelect.value);
    next.min_zoom = minRaw && Number.isFinite(Number(minRaw)) ? Number(minRaw) : null;
    next.max_zoom = maxRaw && Number.isFinite(Number(maxRaw)) ? Number(maxRaw) : null;
    next.description = description.value.trim();
    const collected = collectAttrs();
    next.attrs = collected.error ? (next.attrs ?? {}) : collected.attrs;
    return next;
  }

  /** @returns {{ lang: string, name: string, role: string, is_primary: boolean }[]} */
  function readNames() {
    /** @type {{ lang: string, name: string, role: string, is_primary: boolean }[]} */
    const items = [];
    for (const row of nameRows.querySelectorAll('.name-row-edit')) {
      if (!(row instanceof HTMLElement)) continue;
      const lang = /** @type {HTMLInputElement} */ (row.querySelector('.name-lang')).value.trim();
      const name = /** @type {HTMLInputElement} */ (row.querySelector('.name-name')).value.trim();
      const isPrimary = /** @type {HTMLInputElement} */ (row.querySelector('input[type="radio"]'))
        .checked;
      if (!lang && !name) continue;
      items.push({ lang, name, role: 'name', is_primary: isPrimary });
    }
    return items;
  }

  /** @param {string} kind @returns {{ properties?: Record<string, AttrRule>, additionalProperties?: boolean } | null} */
  function schemaOf(kind) {
    return world.kinds[kind]?.attrs_schema ?? null;
  }

  /**
   * 按 kind 的 attrs_schema 生成字段；未声明的键放进「其他属性」JSON 兜底。
   * @param {string} kind
   * @param {Record<string, unknown>} values
   */
  function renderAttrsFields(kind, values) {
    renderedKind = kind;
    const schema = schemaOf(kind);
    const properties = schema?.properties ?? {};
    attrsFields.replaceChildren();
    for (const [key, rule] of Object.entries(properties)) {
      const row = document.createElement('label');
      row.className = 'form-row';
      const label = document.createElement('span');
      label.className = 'form-label';
      label.textContent = key;
      row.append(label, buildAttrControl(key, rule, values[key]));
      attrsFields.appendChild(row);
    }
    const extras = Object.fromEntries(
      Object.entries(values).filter(([key]) => !(key in properties)),
    );
    const hasExtras = Object.keys(extras).length > 0;
    attrsExtra.value = hasExtras ? JSON.stringify(extras, null, 2) : '';
    const allowExtra = schema === null || schema.additionalProperties !== false;
    attrsExtra.hidden = !allowExtra && !hasExtras;
    attrsHint.hidden = Object.keys(properties).length > 0 || !attrsExtra.hidden;
  }

  /**
   * @param {string} key
   * @param {AttrRule} rule
   * @param {unknown} value
   * @returns {HTMLInputElement | HTMLSelectElement}
   */
  function buildAttrControl(key, rule, value) {
    if (Array.isArray(rule.enum)) {
      const select = document.createElement('select');
      select.className = 'form-control';
      select.dataset.attrKey = key;
      select.dataset.attrType = 'enum';
      select.appendChild(new Option('（未设置）', ''));
      for (const item of rule.enum) select.appendChild(new Option(String(item), String(item)));
      select.value = value === undefined || value === null ? '' : String(value);
      return select;
    }
    if (rule.type === 'boolean') {
      const select = document.createElement('select');
      select.className = 'form-control';
      select.dataset.attrKey = key;
      select.dataset.attrType = 'boolean';
      select.append(
        new Option('（未设置）', ''),
        new Option('true', 'true'),
        new Option('false', 'false'),
      );
      select.value = value === true ? 'true' : value === false ? 'false' : '';
      return select;
    }
    const input = document.createElement('input');
    input.className = 'form-control';
    input.dataset.attrKey = key;
    if (rule.type === 'integer' || rule.type === 'number') {
      input.type = 'number';
      input.step = rule.type === 'integer' ? '1' : 'any';
      if (typeof rule.minimum === 'number') input.min = String(rule.minimum);
      if (typeof rule.maximum === 'number') input.max = String(rule.maximum);
      input.dataset.attrType = rule.type;
    } else if (rule.type === 'array') {
      input.type = 'text';
      input.placeholder = '逗号分隔';
      input.dataset.attrType = 'array';
      input.value = Array.isArray(value) ? value.join(', ') : '';
      return input;
    } else {
      input.type = 'text';
      input.dataset.attrType = 'string';
      if (typeof rule.pattern === 'string') input.placeholder = rule.pattern;
    }
    input.value = value === undefined || value === null ? '' : String(value);
    return input;
  }

  /** @returns {{ attrs: Record<string, unknown>, error: string | null }} */
  function collectAttrs() {
    /** @type {Record<string, unknown>} */
    const attrs = {};
    const properties = schemaOf(renderedKind)?.properties ?? {};
    for (const control of attrsFields.querySelectorAll('[data-attr-key]')) {
      if (!(control instanceof HTMLInputElement || control instanceof HTMLSelectElement)) continue;
      const key = control.dataset.attrKey;
      const type = control.dataset.attrType;
      if (!key) continue;
      const raw = control.value.trim();
      if (raw === '') continue;
      if (type === 'boolean') {
        attrs[key] = raw === 'true';
      } else if (type === 'integer' || type === 'number') {
        attrs[key] = Number(raw);
      } else if (type === 'array') {
        attrs[key] = raw
          .split(',')
          .map((part) => part.trim())
          .filter(Boolean);
      } else if (type === 'enum') {
        const options = properties[key]?.enum ?? [];
        attrs[key] = options.find((item) => String(item) === raw) ?? raw;
      } else {
        attrs[key] = raw;
      }
    }
    const extraRaw = attrsExtra.hidden ? '' : attrsExtra.value.trim();
    if (extraRaw) {
      try {
        const parsed = JSON.parse(extraRaw);
        if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
          return { attrs, error: '其他属性必须是 JSON 对象' };
        }
        Object.assign(attrs, parsed);
      } catch {
        return { attrs, error: '其他属性不是合法 JSON' };
      }
    }
    return { attrs, error: null };
  }

  /**
   * @param {Record<string, unknown>} attrs
   * @param {{ properties?: Record<string, AttrRule>, additionalProperties?: boolean } | null} schema
   * @returns {string | null}
   */
  function validateAttrs(attrs, schema) {
    if (!schema) return null;
    const properties = schema.properties ?? {};
    if (schema.additionalProperties === false) {
      const extra = Object.keys(attrs).filter((key) => !(key in properties));
      if (extra.length > 0) return `该 kind 不允许属性：${extra.join('、')}`;
    }
    for (const [key, rule] of Object.entries(properties)) {
      if (!(key in attrs)) continue;
      const problem = validateAttrValue(attrs[key], rule, key);
      if (problem) return problem;
    }
    return null;
  }

  /**
   * @param {unknown} value
   * @param {AttrRule} rule
   * @param {string} where
   * @returns {string | null}
   */
  function validateAttrValue(value, rule, where) {
    if (rule.type === 'integer' && !Number.isInteger(value)) return `${where} 必须是整数`;
    if (rule.type === 'number' && (typeof value !== 'number' || !Number.isFinite(value))) {
      return `${where} 必须是数字`;
    }
    if (rule.type === 'boolean' && typeof value !== 'boolean') return `${where} 必须是布尔值`;
    if (rule.type === 'string') {
      if (typeof value !== 'string') return `${where} 必须是字符串`;
      if (typeof rule.pattern === 'string') {
        try {
          if (!new RegExp(rule.pattern).test(value)) return `${where} 不匹配 ${rule.pattern}`;
        } catch {
          return `${where} 的 schema 正则非法`;
        }
      }
    }
    if (rule.type === 'array') {
      if (!Array.isArray(value)) return `${where} 必须是数组`;
      if (rule.items?.type === 'string' && value.some((item) => typeof item !== 'string')) {
        return `${where} 的元素必须是字符串`;
      }
      if (
        rule.uniqueItems &&
        new Set(value.map((item) => JSON.stringify(item))).size !== value.length
      ) {
        return `${where} 的元素必须唯一`;
      }
    }
    if (Array.isArray(rule.enum) && !rule.enum.includes(/** @type {string | number} */ (value))) {
      return `${where} 必须是 ${rule.enum.join(' / ')} 之一`;
    }
    if (typeof value === 'number') {
      if (typeof rule.minimum === 'number' && value < rule.minimum) {
        return `${where} 不能小于 ${rule.minimum}`;
      }
      if (typeof rule.maximum === 'number' && value > rule.maximum) {
        return `${where} 不能大于 ${rule.maximum}`;
      }
    }
    return null;
  }

  /**
   * @param {{ lang?: string, name?: string, role?: string, is_primary?: boolean }} entry
   */
  function addNameRow(entry) {
    const row = document.createElement('div');
    row.className = 'name-row-edit';

    const lang = document.createElement('input');
    lang.className = 'name-lang form-control';
    lang.placeholder = 'zh';
    lang.value = entry.lang ?? world.world.default_lang;
    lang.setAttribute('aria-label', '语种');

    const name = document.createElement('input');
    name.className = 'name-name form-control';
    name.placeholder = '名称';
    name.value = entry.name ?? '';
    name.setAttribute('aria-label', '名称');

    const primaryLabel = document.createElement('label');
    primaryLabel.className = 'primary-toggle';
    const primary = document.createElement('input');
    primary.type = 'radio';
    primary.name = 'anno-primary';
    primary.checked = Boolean(entry.is_primary);
    primaryLabel.append(primary, document.createTextNode('主名'));

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'mini-button';
    remove.textContent = '×';
    remove.title = '删除该名称';
    remove.addEventListener('click', () => {
      row.remove();
      if (nameRows.children.length === 0) addNameRow({ is_primary: true });
    });

    row.append(lang, name, primaryLabel, remove);
    nameRows.appendChild(row);
  }

  /** @param {Draft} draft */
  function open(draft) {
    state = { draft: clone(draft), isNew: !draft.annotationId };
    kindSelect.value = draft.kind;
    nameRows.replaceChildren();
    const names =
      draft.names.length > 0
        ? draft.names
        : [{ lang: world.world.default_lang, name: '', is_primary: true }];
    for (const item of names) addNameRow(item);
    rankSelect.value = String(draft.rank);
    minZoom.value = draft.min_zoom === null ? '' : String(draft.min_zoom);
    maxZoom.value = draft.max_zoom === null ? '' : String(draft.max_zoom);
    description.value = draft.description ?? '';
    renderAttrsFields(draft.kind, draft.attrs ?? {});
    clearErrors();
    form.hidden = false;
    empty.hidden = true;
  }

  function close() {
    state = null;
    form.hidden = true;
    empty.hidden = false;
  }

  /** @param {boolean} disabled */
  function setDisabled(disabled) {
    for (const control of form.querySelectorAll('input, select, textarea, button')) {
      if (control instanceof HTMLButtonElement || control instanceof HTMLInputElement) {
        control.disabled = disabled;
      } else if (control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement) {
        control.disabled = disabled;
      }
    }
  }

  /** @param {string} key */
  function errorNode(key) {
    const node = document.createElement('p');
    node.className = 'form-error';
    node.dataset.error = key;
    node.hidden = true;
    return node;
  }

  /** @param {string} key @param {string} message */
  function setError(key, message) {
    const node = form.querySelector(`[data-error="${key}"]`);
    if (!(node instanceof HTMLElement)) return;
    node.textContent = message;
    node.hidden = false;
  }

  function clearErrors() {
    for (const node of form.querySelectorAll('.form-error')) {
      if (node instanceof HTMLElement) {
        node.textContent = '';
        node.hidden = true;
      }
    }
  }

  return {
    element,
    open,
    close,
    snapshot,
    setDisabled,
    isOpen: () => state !== null,
  };

  /**
   * @param {string} label
   * @param {HTMLElement} control
   * @param {string} key
   */
  function field(label, control, key) {
    const wrap = document.createElement('div');
    wrap.className = 'form-field';
    const row = document.createElement('label');
    row.className = 'form-row';
    const text = document.createElement('span');
    text.className = 'form-label';
    text.textContent = label;
    row.append(text, control);
    wrap.append(row, errorNode(key));
    return { wrap };
  }
}

/**
 * @param {string} name
 * @param {string} placeholder
 */
function numberInput(name, placeholder) {
  const input = document.createElement('input');
  input.className = 'form-control';
  input.type = 'number';
  input.step = 'any';
  input.name = name;
  input.placeholder = placeholder;
  return input;
}

/**
 * @param {unknown} error
 */
function errorMessage(error) {
  if (error instanceof Error) {
    const detail = /** @type {{ detail?: { message?: string } }} */ (error).detail;
    return detail?.message ?? error.message;
  }
  return String(error);
}

/**
 * @template T
 * @param {T} value
 * @returns {T}
 */
function clone(value) {
  return JSON.parse(JSON.stringify(value));
}
