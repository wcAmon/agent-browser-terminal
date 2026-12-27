import { api, el, fmtTime, getConfig } from './common.js';

const $ = (id) => document.getElementById(id);
const terminalUrl = (name) => `/terminal/?session=${encodeURIComponent(name)}`;

function setStatus(text, bad = false) {
  $('status').textContent = text;
  $('status').className = bad ? 'error' : '';
}

async function endSession(name) {
  if (!confirm(`結束 session「${name}」？裡面的程式會被關閉。`)) return;
  try { await api(`/api/sessions/${encodeURIComponent(name)}`, { method: 'DELETE' }); } catch (err) { setStatus(err.message, true); return; }
  refresh();
}

async function refresh() {
  $('refresh').disabled = true;
  try {
    const [config, sessions] = await Promise.all([getConfig({ fresh: true }), api('/api/sessions')]);
    if (!$('dir').options.length) $('dir').append(...config.dirs.map((k) => el('option', { value: k, text: k })));
    $('count').textContent = sessions.length;
    $('empty').hidden = sessions.length > 0;
    $('sessions').replaceChildren(...sessions.map((s) => el('article', { class: 'session-row' },
      el('span', { class: 'session-icon', 'aria-hidden': 'true', text: '❯_' }),
      el('div', { class: 'session-info' }, el('h3', { text: s.name }),
        el('p', { text: `${s.command} · ${s.attached ? `${s.attached} 個連線中` : '背景執行中'} · ${fmtTime(s.created, true)} 建立` })),
      el('button', { class: 'end', type: 'button', text: '結束', 'aria-label': `結束 ${s.name}`, onclick: () => endSession(s.name) }),
      el('a', { class: 'connect', href: terminalUrl(s.name), target: '_blank', rel: 'noopener', text: '接回 ↗', 'aria-label': `接回 ${s.name}` }))));
    setStatus(`${new Date().toLocaleTimeString('zh-TW', { hour12: false })} 更新`);
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    $('refresh').disabled = false;
  }
}

$('refresh').addEventListener('click', refresh);
$('create-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const name = $('name').value.trim();
  $('form-error').replaceChildren();
  const tab = window.open('about:blank', '_blank');   // opened inside the click, or popup blockers stop it
  $('create').disabled = true;
  try {
    await api('/api/sessions', { method: 'POST', body: { name, dir: $('dir').value } });
    if (tab) tab.location.replace(new URL(terminalUrl(name), location.href).href);
    else $('form-error').append(el('a', { href: terminalUrl(name), target: '_blank', rel: 'noopener', text: '已建立，點這裡開啟 ↗' }));
    $('name').value = '';
    refresh();
  } catch (err) {
    if (tab) tab.close();
    $('form-error').textContent = err.message;
  } finally {
    $('create').disabled = false;
  }
});
window.addEventListener('focus', refresh);
refresh();
