// Shared helpers for the pages. All dynamic text is rendered with textContent.
let config = null;

// fresh: refetch, because the CSRF token changes whenever the server restarts.
export async function getConfig({ fresh = false } = {}) {
  if (!config || fresh) {
    const r = await fetch('/api/config', { cache: 'no-store' });
    if (!r.ok) throw new Error(`伺服器拒絕連線（HTTP ${r.status}）`);
    config = await r.json();
  }
  return config;
}

export async function api(path, { method = 'GET', body } = {}) {
  const headers = {};
  if (method !== 'GET') {
    headers['X-CSRF-Token'] = (await getConfig()).csrf;
    headers['Content-Type'] = 'application/json';
  }
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store' });
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  if (!r.ok) throw new Error((data && data.detail) || `HTTP ${r.status}`);
  return data;
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function fmtTime(ts, withDate = false) {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  const opts = { hour: '2-digit', minute: '2-digit', hour12: false };
  if (withDate) Object.assign(opts, { month: '2-digit', day: '2-digit' });
  return d.toLocaleString('zh-TW', opts);
}
