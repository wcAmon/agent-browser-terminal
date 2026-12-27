"""Start the shared browser when somebody needs it. It stops by itself when idle (container/container.mjs)."""
import http.client
import shlex
import socket
import subprocess
import time

from .config import BROWSER_DIR, BROWSER_UNIT, CONFIG

CDP_SOCK = BROWSER_DIR / 'cdp' / 'cdp.sock'


def ready():
    """True if Chromium answers on its DevTools socket."""
    conn = http.client.HTTPConnection('localhost', timeout=2)
    conn.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        conn.sock.settimeout(2)
        conn.sock.connect(str(CDP_SOCK))
        conn.request('GET', '/json/version')
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def agent_may_start(command=None):
    """Run the `agent_start_if` command: (True, '') if it succeeds or none is set, else (False, what it printed)."""
    command = shlex.split(CONFIG['agent_start_if'] if command is None else command)
    if not command:
        return True, ''
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    return r.returncode == 0, (r.stdout or r.stderr).strip()[:500]


def ensure(timeout=30):
    """Return once the browser answers, starting it first if needed; RuntimeError if it does not come up."""
    if ready():
        return
    r = subprocess.run(['systemctl', '--user', 'start', BROWSER_UNIT], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f'{BROWSER_UNIT} did not start')
    deadline = time.monotonic() + timeout
    while not ready():
        if time.monotonic() > deadline:
            raise RuntimeError(f'the browser did not answer within {timeout} s (journalctl --user -u {BROWSER_UNIT})')
        time.sleep(0.2)
