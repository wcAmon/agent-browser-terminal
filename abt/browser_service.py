"""Start the shared browser when somebody needs it. It stops by itself when idle (container/container.mjs)."""
import http.client
import socket
import subprocess
import time

from .config import BROWSER_DIR, BROWSER_UNIT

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
