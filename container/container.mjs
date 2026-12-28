// Runs inside the browser container (--network none): starts Chrome and two forwarders.
//   127.0.0.1:3128 → /net/proxy.sock   the filtering proxy on the host (abt/egress.py)
//   /cdp/cdp.sock  → 127.0.0.1:9222    DevTools, for the /browser/ page
// Exits after IDLE_SECONDS without a DevTools connection (neither a viewer nor the agent-browser daemon).
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';

const forward = (connect) => net.createServer({ allowHalfOpen: true }, (client) => {
  const upstream = connect();
  const close = () => { client.destroy(); upstream.destroy(); };
  client.on('error', close);
  upstream.on('error', close);
  client.pipe(upstream).pipe(client);
});
forward(() => net.createConnection({ path: '/net/proxy.sock', allowHalfOpen: true })).listen(3128, '127.0.0.1');
fs.rmSync('/cdp/cdp.sock', { force: true });
process.umask(0o077);
forward(() => net.createConnection({ port: 9222, host: '127.0.0.1', allowHalfOpen: true })).listen('/cdp/cdp.sock');

const profile = '/profile';
for (const f of ['SingletonLock', 'SingletonCookie', 'SingletonSocket']) fs.rmSync(`${profile}/${f}`, { force: true });
const firstRun = !fs.existsSync(`${profile}/Default`);
const lang = process.env.BROWSER_LANG || 'zh-TW';
const chrome = spawn('/opt/google/chrome/chrome', [
  '--headless=new', `--user-data-dir=${profile}`, '--remote-debugging-port=9222', '--window-size=1280,860',
  '--proxy-server=http://127.0.0.1:3128', '--proxy-bypass-list=<-loopback>',   // loopback goes to the proxy too, which refuses it
  '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking',
  '--password-store=basic', `--lang=${lang}`, `--accept-lang=${[...new Set([lang, lang.split('-')[0], 'en-US', 'en'])].join(',')}`,
  '--restore-last-session', '--log-level=3', '--hide-crash-restore-bubble',   // keeps session cookies (logins) across restarts
  ...(firstRun ? process.argv.slice(2, 3) : []),   // headless accepts a single URL; the rest open below
], { stdio: ['ignore', 'ignore', 'inherit'] });
let stopping = false;   // on purpose → exit 0, so that systemd does not restart it
const kill = () => chrome.kill('SIGTERM');
// Chromium writes cookies to disk every 30 seconds, and SIGTERM loses the newest ones (a login just made).
// Closing it through DevTools saves them: one WebSocket text frame (with a zero mask).
async function stop() {
  if (stopping) return;
  stopping = true;
  setTimeout(kill, 8000);
  try {
    const { webSocketDebuggerUrl } = await (await fetch('http://127.0.0.1:9222/json/version', { signal: AbortSignal.timeout(3000) })).json();
    const request = http.request(webSocketDebuggerUrl.replace(/^ws:/, 'http:'), { headers: {
      Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': 13, 'Sec-WebSocket-Key': randomBytes(16).toString('base64') } });
    request.on('error', kill);
    request.on('upgrade', (response, socket) => {
      const message = Buffer.from('{"id":1,"method":"Browser.close"}');
      socket.on('error', () => {});
      socket.write(Buffer.concat([Buffer.from([0x81, 0x80 | message.length, 0, 0, 0, 0]), message]));
    });
    request.end();
  } catch { kill(); }
}
chrome.on('exit', (code) => process.exit(stopping ? 0 : code ?? 1));
for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, stop);

const inUse = () => fs.readFileSync('/proc/net/tcp', 'utf8').split('\n').some((line) => {
  const [, local, , state] = line.trim().split(/\s+/);
  return state === '01' && local === '0100007F:2406';   // ESTABLISHED on 127.0.0.1:9222
});
const idleMs = Number(process.env.IDLE_SECONDS || 300) * 1000;
let lastUse = Date.now();
setInterval(() => {
  if (inUse()) lastUse = Date.now();
  else if (!stopping && Date.now() - lastUse > idleMs) { console.error(`idle for ${idleMs / 1000} s, stopping`); stop(); }
}, Math.min(5000, idleMs / 4));
if (firstRun) {
  for (const url of process.argv.slice(3)) {
    for (let i = 0; i < 40; i++) {
      try { await fetch(`http://127.0.0.1:9222/json/new?${encodeURIComponent(url)}`, { method: 'PUT' }); break; } catch { await new Promise((ok) => setTimeout(ok, 250)); }
    }
  }
}
