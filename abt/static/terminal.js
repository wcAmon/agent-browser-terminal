import { Terminal } from './vendor/xterm/xterm.mjs';
import { FitAddon } from './vendor/xterm/addon-fit.mjs';
import { Unicode11Addon } from './vendor/xterm/addon-unicode11.mjs';
import { WebLinksAddon } from './vendor/xterm/addon-web-links.mjs';
import { getConfig } from './common.js';

const $ = (id) => document.getElementById(id);
const session = new URLSearchParams(location.search).get('session') || '';
const stateEl = document.getElementById('state');
document.getElementById('title').textContent = session;
document.title = document.title.replace('Terminal', session);

const term = new Terminal({
  cursorBlink: true, fontSize: Number(localStorage.getItem('term-font')) || 14, scrollback: 5000, allowProposedApi: true,
  fontFamily: 'ui-monospace, "SFMono-Regular", Menlo, "Noto Sans Mono CJK TC", monospace',
  theme: { background: '#2b2b2b', foreground: '#e6e6e6', cursor: '#badd9d', selectionBackground: '#2f4a37' },
});
const fit = new FitAddon();
term.loadAddon(fit);
term.loadAddon(new Unicode11Addon());   // emoji and CJK take the same width here as in tmux
term.unicode.activeVersion = '11';
term.loadAddon(new WebLinksAddon());
term.open(document.getElementById('term'));
fit.fit();

function setState(text, cls) {
  stateEl.textContent = text;
  stateEl.className = cls || '';
}

let ws = null;
let retry = 0;
let retryTimer = 0;

async function connect() {
  let csrf;
  try { ({ csrf } = await getConfig({ fresh: true })); } catch (err) { retryLater(err.message); return; }
  const params = new URLSearchParams({ session, t: csrf, cols: term.cols, rows: term.rows });
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/terminal?${params}`);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => {
    retry = 0;
    setState('已連線', 'good');
    ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
    term.focus();
  };
  ws.onmessage = (ev) => term.write(new Uint8Array(ev.data));
  ws.onclose = (ev) => {
    if (ev.code === 4404) { setState('session 不存在（可能已結束）', 'bad'); return; }
    if (ev.code === 4403) { setState('權限不足', 'bad'); return; }
    if (ev.code === 1000) { setState('session 已結束', 'warn'); return; }
    retryLater('連線中斷');
  };
}

function retryLater(why) {
  retry += 1;
  const wait = Math.min(10, retry * 2);
  setState(`${why}，${wait} 秒後重連`, 'warn');
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => { retryTimer = 0; connect(); }, wait * 1000);
}

// Phones drop the socket in the background: reconnect at once when the page is looked at again.
document.addEventListener('visibilitychange', () => {
  if (document.hidden || !retryTimer) return;
  clearTimeout(retryTimer);
  retryTimer = 0;
  retry = 0;
  connect();
});

function send(message) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message));
}

// ---- keyboard and tool bar ----
let ctrl = false;
function setCtrl(on) {
  ctrl = on;
  $('ctrl').setAttribute('aria-pressed', String(on));
}
term.onData((data) => {
  if (ctrl) {
    setCtrl(false);
    if (/^[a-z@[\\\]^_ ]$/i.test(data)) data = String.fromCharCode(data.toUpperCase().charCodeAt(0) & 0x1f);
  }
  send({ type: 'input', data });
});
term.onResize(({ cols, rows }) => send({ type: 'resize', cols, rows }));

const arrow = (c) => () => `\x1b${term.modes.applicationCursorKeysMode ? 'O' : '['}${c}`;
const KEYS = { esc: () => '\x1b', tab: () => '\t', 'ctrl-c': () => '\x03', enter: () => '\r', up: arrow('A'), down: arrow('B'), right: arrow('C'), left: arrow('D') };
const page = () => Math.max(1, Math.floor(term.rows / 2));
const actions = [
  ...[...document.querySelectorAll('[data-key]')].map((b) => [b, () => send({ type: 'input', data: KEYS[b.dataset.key]() })]),
  ...[...document.querySelectorAll('[data-scroll]')].map((b) => [b, () => send({ type: 'scroll', lines: Number(b.dataset.scroll) * page() })]),
  [$('ctrl'), () => setCtrl(!ctrl)],
  [$('enter'), () => send({ type: 'input', data: KEYS.enter() })],
];
for (const [button, act] of actions) {
  button.addEventListener('pointerdown', (ev) => ev.preventDefault());   // keep focus (and the phone keyboard) on the terminal
  button.addEventListener('click', act);
}

// The scrollback lives in tmux, so the wheel and touch drags scroll tmux.
let pending = 0;
function scrollBy(lines) {
  if (!pending) setTimeout(() => { const n = Math.trunc(pending); pending = 0; if (n) send({ type: 'scroll', lines: n }); }, 40);
  pending += lines;
}
term.attachCustomWheelEventHandler((ev) => {
  if (ev.deltaY) scrollBy(ev.deltaMode === 1 ? ev.deltaY : Math.sign(ev.deltaY) * Math.max(1, Math.abs(ev.deltaY) / 20));
  ev.preventDefault();
  return false;
});
let touchY = null;
$('term').addEventListener('touchstart', (ev) => { touchY = ev.touches[0].clientY; }, { passive: true });
$('term').addEventListener('touchmove', (ev) => {
  const step = (touchY - ev.touches[0].clientY) / (term.options.fontSize * 1.2);
  if (Math.abs(step) >= 1) { scrollBy(Math.trunc(step)); touchY = ev.touches[0].clientY; }
  ev.preventDefault();
}, { passive: false });

function setFont(size) {
  term.options.fontSize = Math.max(8, Math.min(28, size));
  localStorage.setItem('term-font', term.options.fontSize);
  $('font-size').textContent = term.options.fontSize;
  fit.fit();
}
$('font-size').textContent = term.options.fontSize;
$('font-down').addEventListener('click', () => setFont(term.options.fontSize - 1));
$('font-up').addEventListener('click', () => setFont(term.options.fontSize + 1));

function showTools(on) {
  $('tools').hidden = !on;
  $('tools-toggle').setAttribute('aria-expanded', String(on));
  $('tools-toggle').textContent = on ? '工具 ▴' : '工具 ▾';
}
showTools(localStorage.getItem('term-toolbar') !== '0');
$('tools-toggle').addEventListener('click', () => {
  showTools($('tools').hidden);
  localStorage.setItem('term-toolbar', $('tools').hidden ? '0' : '1');
});

// ---- copy ----
let noteTimer = 0;
function note(text, cls = 'good') {   // a short message in the status line
  clearTimeout(noteTimer);
  const before = noteTimer ? note.before : [stateEl.textContent, stateEl.className];
  note.before = before;
  setState(text, cls);
  noteTimer = setTimeout(() => { noteTimer = 0; if (stateEl.textContent === text) setState(...before); }, 2500);
}
function visibleText() {
  const buffer = term.buffer.active, lines = [];
  for (let y = 0; y < term.rows; y++) lines.push(buffer.getLine(buffer.viewportY + y)?.translateToString(true) || '');
  return lines.join('\n').trimEnd();
}
$('copy').addEventListener('pointerdown', (ev) => ev.preventDefault());
$('copy').addEventListener('click', async () => {
  const selected = term.getSelection();
  try { await navigator.clipboard.writeText(selected || visibleText()); note(selected ? '已複製選取文字' : '已複製目前畫面'); } catch { note('瀏覽器不允許複製，請改用「文字」', 'warn'); }
});
$('text').addEventListener('click', async () => {
  const r = await fetch(`/api/sessions/${encodeURIComponent(session)}/text`, { cache: 'no-store' });
  const box = $('terminal-text');
  box.value = r.ok ? await r.text() : `讀取失敗（HTTP ${r.status}）`;
  $('copy-all').textContent = '全部複製';
  $('text-dialog').showModal();
  box.scrollTop = box.scrollHeight;
});
$('copy-all').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('terminal-text').value); $('copy-all').textContent = '已複製'; } catch { $('terminal-text').select(); }
});
$('text-close').addEventListener('click', () => { $('text-dialog').close(); term.focus(); });

// ---- message box: type here, then paste it into the terminal, with or without Enter ----
const message = $('message');
if (matchMedia('(max-width: 600px)').matches) message.placeholder = '輸入文字';
const connected = () => ws && ws.readyState === WebSocket.OPEN;
function grow() {
  message.style.height = 'auto';
  message.style.height = `${Math.min(message.scrollHeight + 2, 160)}px`;
}
function paste() {
  if (!connected()) { note('尚未連線，文字還留著', 'warn'); return false; }
  if (message.value) term.paste(message.value);   // bracketed paste when the program supports it
  message.value = '';
  grow();
  return true;
}
// Enter goes separately, a moment later: programs treat an Enter that arrives with a paste as part of it.
function submit() { if (paste()) setTimeout(() => send({ type: 'input', data: '\r' }), 120); }
message.addEventListener('input', grow);
message.addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); submit(); }
});
$('composer').addEventListener('submit', (ev) => { ev.preventDefault(); submit(); });
$('insert').addEventListener('click', () => { if (paste()) term.focus(); });
for (const b of $('composer').querySelectorAll('button')) b.addEventListener('pointerdown', (ev) => ev.preventDefault());

// ---- images: saved on the server; the path goes into the message box for the agent to open ----
async function upload(files) {
  const images = [...files].filter((f) => f.type.startsWith('image/'));
  if (!images.length) return;
  $('image').disabled = true;
  try {
    for (const [i, file] of images.entries()) {
      setState(`上傳圖片 ${i + 1}/${images.length}…`);
      const { csrf } = await getConfig({ fresh: true });
      const r = await fetch('/api/uploads', { method: 'POST', headers: { 'X-CSRF-Token': csrf, 'Content-Type': 'application/octet-stream' }, body: file });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `上傳失敗（HTTP ${r.status}）`);
      message.setRangeText(`${message.selectionStart && !/\s$/.test(message.value.slice(0, message.selectionStart)) ? ' ' : ''}${data.path} `, message.selectionStart, message.selectionEnd, 'end');
      grow();
    }
    setState(connected() ? '已連線' : '連線中斷', connected() ? 'good' : 'warn');
    message.focus();
  } catch (err) {
    setState(err.message, 'bad');
  } finally {
    $('image').disabled = false;
  }
}
$('image').addEventListener('click', () => $('image-file').click());
$('image-file').addEventListener('change', () => { upload($('image-file').files); $('image-file').value = ''; });
document.addEventListener('paste', (ev) => {
  const files = [...(ev.clipboardData?.files || [])];
  if (files.some((f) => f.type.startsWith('image/'))) { ev.preventDefault(); ev.stopPropagation(); upload(files); }
}, true);
document.addEventListener('dragover', (ev) => { if (ev.dataTransfer?.types.includes('Files')) ev.preventDefault(); });
document.addEventListener('drop', (ev) => { if (ev.dataTransfer?.files.length) { ev.preventDefault(); upload(ev.dataTransfer.files); } });

// Keep the page above the phone's on-screen keyboard.
if (window.visualViewport) {
  const fitViewport = () => { document.body.style.height = `${visualViewport.height}px`; };
  visualViewport.addEventListener('resize', fitViewport);
  fitViewport();
}
new ResizeObserver(() => fit.fit()).observe($('term'));
connect();
