"""Settings written by install.py, read once at start. Everything else derives from them.

The installed copy lives in ~/.local/share/<name>/ with its config.json next to this package; ABT_CONFIG
points somewhere else for tests.
"""
import json
import os
from pathlib import Path

PATH = Path(os.environ.get('ABT_CONFIG') or Path(__file__).resolve().parents[1] / 'config.json')
DEFAULTS = {
    'name': 'agent-browser-terminal',   # also the prefix of the systemd units and the container name
    'origin': 'https://localhost',      # https://<machine>.<tailnet>.ts.net:<port>
    'allow': [],                        # Tailscale logins
    'allow_device': [],                 # devices besides the logins' own macOS/iOS/Windows/Android ones
    'only_device': [],                  # if set, just these devices may connect (names or tailnet IPs), on top of the rules above
    'dirs': {'~': str(Path.home())},    # label → start directory for new tmux sessions; the first is the default
    'start_urls': [],                   # opened when the browser profile is new
    'allow_private': [],                # "host:port" the browser may open although it is not a public address
    'show_port': 9453,                  # pi's page for media and designs (pi/show.ts) on localhost; 0 = off
    'idle_seconds': 300,
    'agent_start_if': '',               # command that must succeed before the agent may start the browser
    'lang': 'zh-TW',
    'docker': ['docker'],
    'image': 'agent-browser-terminal',
    'state': str(Path.home() / '.local/state/agent-browser-terminal'),
}


def load(path=PATH):
    try:
        saved = json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


CONFIG = load()
STATE = Path(CONFIG['state'])
RUN_DIR = STATE / 'run'            # web.sock, the upstream of tailscale serve
BROWSER_DIR = STATE / 'browser'    # profile (logins!), cdp.sock, proxy.sock, files (screenshots)
UPLOADS_DIR = STATE / 'uploads'    # images sent from the terminal page; not mounted in the container
CONTAINER = f"{CONFIG['name']}-browser"
BROWSER_UNIT = f"{CONFIG['name']}-browser.service"
