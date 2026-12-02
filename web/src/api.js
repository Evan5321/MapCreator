// @ts-check
/**
 * 请求封装：统一 base URL、错误归一化、超时。
 * 约定：只传/接 ID；详情按 ID 回查（D-021）。
 */

const BASE = '';

/**
 * @param {string} path
 * @param {RequestInit} [init]
 */
export async function request(path, init) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  // GeoJSON 分片返回 application/geo+json，同样按 JSON 解析。
  const isJson = (response.headers.get('content-type') || '').includes('json');
  const body = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = body?.detail ?? body;
    const error = new Error(detail?.message ?? `HTTP ${response.status}`);
    // @ts-ignore -- 附加结构化信息
    error.code = detail?.code ?? 'HTTP_ERROR';
    // @ts-ignore
    error.status = response.status;
    // @ts-ignore
    error.detail = detail;
    throw error;
  }
  return body;
}

/** @param {string} id */
export const getAnnotation = (id) => request(`/api/annotations/${encodeURIComponent(id)}`);

export const getHealth = () => request('/api/health');
export const getAnnotations = () => request('/api/annotations');

/**
 * @param {Record<string, unknown>} payload
 * @param {boolean} create
 */
export function saveAnnotation(payload, create) {
  const id = String(payload.id);
  return request(create ? '/api/annotations' : `/api/annotations/${encodeURIComponent(id)}`, {
    method: create ? 'POST' : 'PATCH',
    body: JSON.stringify(payload),
  });
}

/** @param {string} id @param {number} revision */
export function deleteAnnotation(id, revision) {
  return request(`/api/annotations/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    body: JSON.stringify({ revision }),
  });
}

/** @param {string} id */
export function deleteGeometry(id) {
  return request(`/api/geometry/${encodeURIComponent(id)}?cascade=true`, { method: 'DELETE' });
}

/** @param {string} query */
export const search = (query) => request(`/api/search?q=${encodeURIComponent(query)}`);

/** 世界元数据、bounds、kind 注册表、缩放带。 */
export const getWorld = () => request('/api/world');

/** 某一缩放带的渲染分片（labels.<band>.geojson）。 */
export const getBand = (band) => request(`/api/data/${encodeURIComponent(band)}`);

/** 构建生成的 MapLibre 样式（/map/style.json）。 */
export const getStyle = () => request('/map/style.json');
