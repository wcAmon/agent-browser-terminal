import { api, el, fmtTime } from './common.js';

const $ = (id) => document.getElementById(id);
const url = (f) => `/api/files/${f.folder}/${encodeURIComponent(f.name)}`;
let shown = '';

function view(f) {
  $('viewer-name').textContent = f.name;
  $('viewer-image').src = url(f);
  $('viewer-image').alt = f.name;
  $('viewer').showModal();
}
async function remove(f) {
  if (!confirm(`刪除「${f.name}」？`)) return;
  try { await api(url(f), { method: 'DELETE' }); } catch (err) { $('status').textContent = err.message; return; }
  refresh();
}
const size = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);

async function refresh() {
  let files;
  try { files = await api('/api/files'); } catch (err) { $('status').textContent = err.message; return; }
  $('status').textContent = files.length ? `${files.length} 個檔案` : '還沒有截圖。對 agent 說「截圖給我看」，就會出現在這裡。';
  const now = JSON.stringify(files);
  if (now === shown) return;
  shown = now;
  $('files').replaceChildren(...files.map((f) => el('article', { class: 'file' },
    f.image ? el('button', { class: 'thumb', type: 'button', 'aria-label': `放大 ${f.name}`, onclick: () => view(f) },
      el('img', { src: `${url(f)}?t=${f.time}`, alt: '', loading: 'lazy' })) : null,
    el('div', { class: 'info' }, el('span', { class: 'name', text: f.name }), el('span', { text: `${f.folder === 'upload' ? '你上傳的 · ' : ''}${fmtTime(f.time, true)} · ${size(f.size)}` }),
      el('a', { href: url(f), download: f.name, text: '下載' }),
      el('button', { class: 'end', type: 'button', text: '刪除', 'aria-label': `刪除 ${f.name}`, onclick: () => remove(f) })))));
}
$('viewer-close').addEventListener('click', () => $('viewer').close());
$('viewer').addEventListener('click', (ev) => { if (ev.target === $('viewer')) $('viewer').close(); });
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 4000);
