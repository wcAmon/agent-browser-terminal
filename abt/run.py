"""The shared browser's container: `python -m abt.run` in the foreground, as <name>-browser.service.

Started on demand (browser_service.py); container.mjs stops it after `idle_seconds` without a DevTools
connection, because an open page can keep Chromium's software renderer busy around the clock.
Logins live in <state>/browser/profile and survive restarts. The container has no network (only egress.py's
filtering proxy), no capabilities and a read-only root; Chromium keeps its own sandbox, which needs user
namespaces and therefore container/seccomp.json (Playwright's profile).
"""
import os
from pathlib import Path

from .config import BROWSER_DIR, CONFIG, CONTAINER

SECCOMP = Path(__file__).resolve().parents[1] / 'container/seccomp.json'


def timezone():
    target = os.path.realpath('/etc/localtime')
    return target.split('/zoneinfo/', 1)[1] if '/zoneinfo/' in target else 'UTC'


def command():
    files = BROWSER_DIR / 'files'
    env = {
        'HOME': '/tmp', 'TZ': timezone(), 'LANG': 'C.UTF-8', 'BROWSER_LANG': CONFIG['lang'],
        'IDLE_SECONDS': CONFIG['idle_seconds'],
        # agent-browser: its daemon hangs up after 10 idle minutes; page dialogs wait for an answer instead of
        # being dismissed; `read <url>` goes through the filtering proxy like everything else.
        'AGENT_BROWSER_IDLE_TIMEOUT_MS': 600000, 'AGENT_BROWSER_NO_AUTO_DIALOG': 1,
        'AGENT_BROWSER_SCREENSHOT_DIR': files, 'AGENT_BROWSER_DOWNLOAD_PATH': files,
        'HTTP_PROXY': 'http://127.0.0.1:3128', 'HTTPS_PROXY': 'http://127.0.0.1:3128', 'NO_PROXY': '127.0.0.1,localhost',
    }
    mounts = {BROWSER_DIR / 'profile': '/profile', BROWSER_DIR / 'cdp': '/cdp', BROWSER_DIR / 'net': '/net', files: files}
    return [*CONFIG['docker'], 'run', '--rm', '--init', '--name', CONTAINER,
            '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--security-opt', f'seccomp={SECCOMP}',
            '--read-only', '--tmpfs', '/tmp:size=512m', '--shm-size', '1g',
            '--memory', '4g', '--memory-swap', '4g', '--pids-limit', '1024', '--cpus', str(min(4, os.cpu_count() or 1)),
            *(arg for k, v in env.items() for arg in ('-e', f'{k}={v}')),
            *(arg for k, v in mounts.items() for arg in ('-v', f'{k}:{v}')), '-w', str(files),
            CONFIG['image'], 'node', '/opt/browser/container.mjs', *CONFIG['start_urls']]


def main():
    for sub in ('profile', 'cdp', 'net', 'files'):
        (BROWSER_DIR / sub).mkdir(parents=True, exist_ok=True)
        os.chmod(BROWSER_DIR / sub, 0o700)
    cmd = command()
    os.execvp(cmd[0], cmd)


if __name__ == '__main__':
    main()
