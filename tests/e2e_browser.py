"""End-to-end check of the browser container with a fake web site and a temporary profile; needs Docker, no network.

    python3 tests/e2e_browser.py [image]        (default: build container/ first; add DOCKER="sudo -n docker" if needed)
"""
import http.server
import json
import os
import shlex
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKER = shlex.split(os.environ.get('DOCKER', 'docker'))
IDLE, DAEMON_IDLE = 8, 10
seen = []
signing_in = True   # the site hands out its session cookie only before the restart


class Site(http.server.BaseHTTPRequestHandler):
    """Plays the filtering proxy: answers every request itself."""
    def do_GET(self):
        seen.append((self.path, self.headers.get('Cookie')))
        body = '<!doctype html><title>測試</title><form action="/sent"><input aria-label="姓名" name="n"><button>送出</button></form>'.encode()
        self.send_response(200)
        for name, value in (('Content-Type', 'text/html; charset=utf-8'), ('Content-Length', len(body)), ('Cache-Control', 'no-store')):
            self.send_header(name, str(value))
        if signing_in:
            self.send_header('Set-Cookie', 'login=yes')
        self.end_headers()
        self.wfile.write(body)

    def address_string(self):
        return 'browser'

    def log_message(self, *args):
        pass


def check(what, ok):
    print('ok  ' if ok else 'FAIL', what, flush=True)
    if not ok:
        sys.exit(1)


def main(state):
    global signing_in
    image = sys.argv[1] if len(sys.argv) > 1 else 'agent-browser-terminal:test'
    if len(sys.argv) < 2:
        subprocess.run([*DOCKER, 'build', '-q', '-t', image, ROOT / 'container'], check=True)
    config = state / 'config.json'
    config.write_text(json.dumps({'name': f'abt-test-{os.getpid()}', 'state': str(state), 'docker': DOCKER, 'image': image, 'idle_seconds': IDLE,
                                  'start_urls': ['http://site.test/start']}))
    env = {**os.environ, 'ABT_CONFIG': str(config), 'PYTHONPATH': str(ROOT), 'PYTHONDONTWRITEBYTECODE': '1'}
    os.environ['ABT_CONFIG'] = str(config)
    sys.path.insert(0, str(ROOT))
    from abt.browser_service import ready
    (state / 'browser/net').mkdir(parents=True)
    server = socketserver.ThreadingUnixStreamServer(str(state / 'browser/net/proxy.sock'), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def start():
        process = subprocess.Popen([sys.executable, '-m', 'abt.run'], env=env, cwd=ROOT)
        for _ in range(100):
            if ready():
                return process
            time.sleep(.2)
        process.terminate()
        check('the browser starts', False)

    def ab(*args):
        r = subprocess.run([*DOCKER, 'exec', '-i', '-e', f'AGENT_BROWSER_IDLE_TIMEOUT_MS={DAEMON_IDLE * 1000}', json.loads(config.read_text())['name'] + '-browser',
                            'agent-browser', '--session', 'e2e', '--auto-connect', '--pin-tab', *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        return r.stdout + r.stderr

    process = start()
    try:
        ab('open', 'http://site.test/form')
        check('names in snapshots', 'button "送出"' in ab('snapshot', '-i'))
        ab('find', 'label', '姓名', 'fill', '王小明')
        out = ab('find', 'role', 'button', 'click', '--name', '送出') + ab('wait', '--url', '**/sent*')
        check(f'the form is sent: {out!r} {seen}' if len(seen) < 3 else 'the form is sent', any(path.startswith('http://site.test/sent?n=') for path, _ in seen))
        ab('screenshot', str(state / 'browser/files/shot.png'))
        check('screenshots reach the shared folder', (state / 'browser/files/shot.png').read_bytes().startswith(b'\x89PNG'))
        check('the start page is still open', 'http://site.test/start' in ab('tab', 'list'))
        began = time.monotonic()
        code = process.wait(timeout=60)   # nobody closes the session: the daemon hangs up first, then the browser stops
        check(f'stops when idle (after {time.monotonic() - began:.0f} s, exit {code})', code == 0 and time.monotonic() - began >= IDLE)
        signing_in = False
        seen.clear()
        process = start()
        ab('open', 'http://site.test/again')
        again = [cookie for path, cookie in seen if path == 'http://site.test/again']
        check('session cookies survive the restart', again == ['login=yes'])
    finally:
        process.terminate()
        process.wait(timeout=30)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='abt-') as directory:
        main(Path(directory))
    print('all good')
