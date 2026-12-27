import { el, getConfig } from './common.js';

const $ = (id) => document.getElementById(id);
const screen = $('screen'), keys = $('keys'), stage = $('stage'), ctx = screen.getContext('2d');
let ws = null, retry = 0, editingUrl = false;

const send = (message) => { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message)); };
function setState(text, cls = '') { $('state').textContent = text; $('state').className = cls; }

// The browser stops when nobody uses it, so do not hold on to it from a page nobody looks at.
let paused = false, hideTimer = 0, retryTimer = 0;
function pause(why) { paused = true; clearTimeout(retryTimer); if (ws) ws.close(); ws = null; setState(why, 'warn'); }
function resume() { if (paused) { paused = false; retry = 0; connect(); } }
document.addEventListener('visibilitychange', () => {
  clearTimeout(hideTimer);
  if (document.hidden) hideTimer = setTimeout(() => pause('已暫停'), 60_000); else resume();
});
addEventListener('pointerdown', resume, true);

async function connect() {
  let csrf;
  setState('連線中…（瀏覽器沒開時會先啟動，約 3 秒）');
  try { ({ csrf } = await getConfig({ fresh: true })); } catch (err) { if (!paused) again(err.message); return; }
  if (paused) return;
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/browser?t=${encodeURIComponent(csrf)}`);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { retry = 0; };
  ws.onmessage = (ev) => { if (typeof ev.data === 'string') handle(JSON.parse(ev.data)); else draw(ev.data); };
  const mine = ws;
  ws.onclose = (ev) => {
    if (mine !== ws) return;   // closed by pause()
    if (ev.code === 4408) pause('太久沒有操作，已暫停；點一下畫面繼續');
    else if (ev.code === 4403) setState('權限不足', 'bad');
    else again(ev.code === 4503 ? '瀏覽器無法啟動' : '連線中斷');
  };
}
function again(why) {
  retry += 1;
  const wait = Math.min(10, retry * 2);
  setState(`${why}，${wait} 秒後重連`, 'warn');
  retryTimer = setTimeout(connect, wait * 1000);
}

// ---- picture ----
let newest = 0;
async function draw(data) {
  const mine = ++newest;
  const image = await createImageBitmap(new Blob([data], { type: 'image/jpeg' }));
  if (mine === newest) {
    if (screen.width !== image.width || screen.height !== image.height) { screen.width = image.width; screen.height = image.height; layout(); }
    ctx.drawImage(image, 0, 0);
  }
  image.close();
}
function layout() {   // fit the window; never enlarge, and stay readable on phones (then the stage scrolls)
  const scale = Math.min(1, stage.clientWidth / screen.width, stage.clientHeight / screen.height);
  screen.style.width = `${Math.round(screen.width * Math.max(scale, 0.5))}px`;
}
new ResizeObserver(layout).observe(stage);

// ---- messages from the browser ----
function handle(m) {
  if (m.type === 'tabs') {
    setState('已連線', 'good');
    const active = m.tabs.find((t) => t.id === m.active);
    $('tabs').replaceChildren(...m.tabs.map((t) => el('div', { class: `tab${t.id === m.active ? ' on' : ''}` },
      el('button', { class: 'name', type: 'button', role: 'tab', 'aria-selected': String(t.id === m.active), title: t.url, text: t.title || t.url || '新分頁', onclick: () => send({ type: 'tab', id: t.id }) }),
      el('button', { class: 'close', type: 'button', 'aria-label': `關閉 ${t.title || t.url}`, text: '×', onclick: () => send({ type: 'close-tab', id: t.id }) }))),
      el('button', { id: 'new-tab', type: 'button', 'aria-label': '新分頁', text: '+', onclick: () => send({ type: 'new-tab' }) }));
    if (active && !editingUrl) $('url').value = active.url === 'about:blank' ? '' : active.url;
  } else if (m.type === 'select') showOptions(m);
  else if (m.type === 'dialog') {
    $('dialog-text').textContent = m.message;
    $('dialog-input').hidden = m.kind !== 'prompt';
    $('dialog-input').value = m.default || '';
    $('dialog-cancel').hidden = m.kind === 'alert';
    if (!$('page-dialog').open) $('page-dialog').showModal();
  } else if (m.type === 'dialog-closed') $('page-dialog').close();
  else if (m.type === 'notice') setState(m.text, 'warn');
}
const answer = (accept) => { send({ type: 'dialog', accept, text: $('dialog-input').value }); $('page-dialog').close(); keys.focus(); };
$('dialog-ok').addEventListener('click', () => answer(true));
$('dialog-cancel').addEventListener('click', () => answer(false));
$('page-dialog').addEventListener('cancel', (ev) => { ev.preventDefault(); answer(false); });

function showOptions(m) {
  const list = $('options'), scale = screen.clientWidth / screen.width;
  list.replaceChildren(...m.options.map((o, i) => el('li', { role: 'option', 'aria-selected': String(i === m.value), 'aria-disabled': o.disabled ? 'true' : null,
    text: o.text || '\u00a0', onclick: () => { list.hidden = true; send({ type: 'select', index: i }); keys.focus({ preventScroll: true }); } })));
  list.hidden = false;
  list.style.left = `${Math.max(0, Math.min(m.x * scale, screen.clientWidth - list.offsetWidth))}px`;
  list.style.top = `${Math.max(0, Math.min(m.y * scale + 10, screen.clientHeight - list.offsetHeight))}px`;
  list.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' });
}

// ---- mouse and touch ----
const BUTTON = ['left', 'middle', 'right'];
const modifiers = (ev) => (ev.altKey ? 1 : 0) | (ev.ctrlKey || ev.metaKey ? 2 : 0) | (ev.shiftKey ? 8 : 0);
function at(ev) {
  const r = screen.getBoundingClientRect();
  return { x: (ev.clientX - r.left) * screen.width / r.width, y: (ev.clientY - r.top) * screen.height / r.height };
}
function mouse(action, ev, clicks = 0) {
  send({ type: 'mouse', action, ...at(ev), button: action === 'move' ? 'none' : BUTTON[ev.button] || 'none', buttons: ev.buttons, clicks, modifiers: modifiers(ev) });
}
let clicks = 0, lastDown = { t: 0, x: 0, y: 0 }, lastMove = 0;
function focusKeys(ev) {
  const r = screen.getBoundingClientRect();
  keys.style.left = `${ev.clientX - r.left}px`;
  keys.style.top = `${ev.clientY - r.top}px`;
  keys.focus({ preventScroll: true });
}
screen.addEventListener('pointerdown', (ev) => {
  $('options').hidden = true;
  if (ev.pointerType !== 'mouse') return;   // touch: handled by click, so that dragging can scroll
  ev.preventDefault();
  screen.setPointerCapture(ev.pointerId);
  const near = ev.timeStamp - lastDown.t < 400 && Math.hypot(ev.clientX - lastDown.x, ev.clientY - lastDown.y) < 5;
  clicks = near ? clicks + 1 : 1;
  lastDown = { t: ev.timeStamp, x: ev.clientX, y: ev.clientY };
  mouse('down', ev, clicks);
  focusKeys(ev);
});
screen.addEventListener('pointerup', (ev) => { if (ev.pointerType === 'mouse') mouse('up', ev, clicks); });
screen.addEventListener('pointermove', (ev) => {
  if (ev.pointerType !== 'mouse' || ev.timeStamp - lastMove < 30) return;
  lastMove = ev.timeStamp;
  mouse('move', ev);
});
screen.addEventListener('click', (ev) => { if (ev.pointerType !== 'mouse') { mouse('down', ev, 1); mouse('up', ev, 1); } });
screen.addEventListener('contextmenu', (ev) => ev.preventDefault());
screen.addEventListener('wheel', (ev) => {
  ev.preventDefault();
  const unit = ev.deltaMode === 1 ? 20 : 1;
  send({ type: 'wheel', ...at(ev), dx: ev.deltaX * unit, dy: ev.deltaY * unit });
}, { passive: false });
$('keyboard').addEventListener('click', () => keys.focus({ preventScroll: true }));

// ---- keyboard: plain keys go as key events; IME, phone keyboards and paste go as text ----
const held = new Set();
keys.addEventListener('keydown', (ev) => {
  if (ev.isComposing || ev.keyCode === 229) return;
  const command = ev.ctrlKey || ev.metaKey;
  if (command && ev.key.toLowerCase() === 'v') return;   // becomes a paste event below
  if (['Control', 'Meta', 'Alt', 'Shift', 'CapsLock'].includes(ev.key)) return;
  ev.preventDefault();
  const altGr = ev.getModifierState('AltGraph');
  const text = ev.key === 'Enter' ? '\r' : ev.key.length === 1 && (altGr || !command) ? ev.key : '';
  held.add(ev.code);
  send({ type: 'key', action: 'down', key: ev.key, code: ev.code, keyCode: ev.keyCode, text, modifiers: altGr ? 0 : modifiers(ev) });
});
keys.addEventListener('keyup', (ev) => {
  if (held.delete(ev.code)) send({ type: 'key', action: 'up', key: ev.key, code: ev.code, keyCode: ev.keyCode, modifiers: modifiers(ev) });
});
const flush = () => { if (keys.value) send({ type: 'text', text: keys.value }); keys.value = ''; };
keys.addEventListener('compositionend', flush);
keys.addEventListener('input', (ev) => {
  if (ev.isComposing) return;
  if (ev.inputType === 'deleteContentBackward') for (const action of ['down', 'up']) send({ type: 'key', action, key: 'Backspace', code: 'Backspace', keyCode: 8 });
  flush();
});
keys.addEventListener('paste', (ev) => { ev.preventDefault(); const text = ev.clipboardData.getData('text/plain'); if (text) send({ type: 'text', text }); });

// ---- address bar ----
$('url').addEventListener('focus', () => { editingUrl = true; $('url').select(); });
$('url').addEventListener('blur', () => { editingUrl = false; });
$('address').addEventListener('submit', (ev) => { ev.preventDefault(); send({ type: 'go', url: $('url').value }); keys.focus({ preventScroll: true }); });
$('back').addEventListener('click', () => send({ type: 'history', step: -1 }));
$('forward').addEventListener('click', () => send({ type: 'history', step: 1 }));
$('reload').addEventListener('click', () => send({ type: 'reload' }));
connect();
