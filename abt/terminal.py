"""tmux sessions for the web terminal, and the pty bridge between a websocket and `tmux attach`.

Sessions live in the user's normal tmux server (the same sessions an SSH login sees). New sessions
are created through `systemd-run --user --scope` so that a tmux server started from here does not
live in the web service's cgroup (restarting the service must not kill the sessions).
"""
import asyncio
import fcntl
import os
import re
import signal
import struct
import subprocess
import termios
from pathlib import Path

from .config import CONFIG

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
CAPTURE_LINES = 5000
TMUX_FORMAT = '#{session_name}\t#{session_created}\t#{session_attached}\t#{session_windows}\t#{pane_current_command}'


class TmuxError(Exception):
    pass


def _tmux(*args, timeout=10):
    return subprocess.run(['tmux', *args], capture_output=True, text=True, timeout=timeout)


def list_sessions():
    r = _tmux('list-sessions', '-F', TMUX_FORMAT)
    if r.returncode != 0:
        if 'no server running' in r.stderr or 'error connecting' in r.stderr:
            return []
        raise TmuxError(r.stderr.strip())
    sessions = []
    for line in r.stdout.splitlines():
        parts = line.split('\t')
        if len(parts) != 5:
            continue
        name, created, attached, windows, command = parts
        sessions.append({'name': name, 'created': int(created or 0), 'attached': int(attached or 0),
                         'windows': int(windows or 0), 'command': command})
    return sessions


def exists(name):
    return bool(NAME_RE.match(name)) and _tmux('has-session', '-t', f'={name}').returncode == 0


def create(name, label=''):
    """A detached session running the user's normal login shell."""
    if not NAME_RE.match(name or ''):
        raise TmuxError('session 名稱只能用英數字、- 和 _（最多 64 字，開頭是英數字）')
    cwd = Path(CONFIG['dirs'].get(label or next(iter(CONFIG['dirs'])), ''))
    if not cwd.is_absolute() or not cwd.is_dir():
        raise TmuxError('不認得的起始目錄，或目錄已不存在')
    if exists(name):
        raise TmuxError(f'已經有名為 {name} 的 session')
    cmd = ['systemd-run', '--user', '--scope', '--quiet', '--collect', '--',
           'tmux', 'new-session', '-d', '-s', name, '-c', str(cwd), '-x', '160', '-y', '45']
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise TmuxError((r.stderr or r.stdout).strip() or 'tmux new-session 失敗')


def kill(name):
    if not exists(name):
        raise TmuxError('沒有這個 session')
    r = _tmux('kill-session', '-t', f'={name}')
    if r.returncode != 0:
        raise TmuxError(r.stderr.strip())


def capture(name):
    """Plain text of the session's active pane, scrollback included (wrapped lines joined)."""
    if not exists(name):
        raise TmuxError('沒有這個 session')
    r = _tmux('capture-pane', '-p', '-J', '-S', f'-{CAPTURE_LINES}', '-t', f'={name}:')
    if r.returncode != 0:
        raise TmuxError(r.stderr.strip())
    return r.stdout.rstrip('\n') + '\n'


def scroll(name, lines):
    """Scroll back (lines < 0) or forward (> 0); 0 returns to the live screen.

    The scrollback belongs to tmux, so this uses its copy-mode. Full-screen programs (vim, less)
    have no scrollback: they get arrow keys instead. Returns True while the pane is scrolled back.
    """
    target = f'={name}:'
    lines = max(-500, min(int(lines), 500))
    info = _tmux('display-message', '-p', '-t', target, '#{alternate_on} #{pane_in_mode}').stdout.split()
    if len(info) != 2:
        return False
    full_screen, in_mode = info[0] == '1', info[1] != '0'
    if lines == 0:
        if in_mode:
            _tmux('send-keys', '-t', target, '-X', 'cancel')
        return False
    if full_screen and not in_mode:
        _tmux('send-keys', '-t', target, '-N', str(min(abs(lines), 50)), 'Up' if lines < 0 else 'Down')
        return False
    if lines > 0 and not in_mode:
        return False
    if not in_mode:
        _tmux('copy-mode', '-e', '-t', target)   # -e: leaves copy-mode when scrolled back to the bottom
    _tmux('send-keys', '-t', target, '-X', '-N', str(abs(lines)), 'scroll-up' if lines < 0 else 'scroll-down')
    return _tmux('display-message', '-p', '-t', target, '#{pane_in_mode}').stdout.strip() not in ('', '0')


class PtyBridge:
    """`tmux attach -t =name` in a pty; output is delivered with backpressure through a queue."""

    def __init__(self, name, cols=120, rows=32):
        self.name = name
        env = {k: v for k, v in os.environ.items() if k not in ('TMUX', 'TMUX_PANE')}
        env.update(TERM='xterm-256color', COLORTERM='truecolor')
        env.setdefault('LANG', 'C.UTF-8')
        pid, fd = os.forkpty()
        if pid == 0:  # child
            try:
                os.execvpe('tmux', ['tmux', 'attach-session', '-t', f'={name}'], env)
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd
        os.set_blocking(fd, False)
        self.resize(cols, rows)
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=64)
        self.reading = False
        self.closed = False
        self._start_reading()

    def _start_reading(self):
        if not self.reading and not self.closed:
            self.loop.add_reader(self.fd, self._on_readable)
            self.reading = True

    def _stop_reading(self):
        if self.reading:
            self.loop.remove_reader(self.fd)
            self.reading = False

    def _on_readable(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b''
        if not data:
            self._stop_reading()
            self.queue.put_nowait(None)
            return
        self.queue.put_nowait(data)
        if self.queue.qsize() >= self.queue.maxsize - 1:
            self._stop_reading()  # the websocket is slow: let the pty buffer fill up instead

    async def read(self):
        data = await self.queue.get()
        if self.queue.qsize() < self.queue.maxsize // 2:
            self._start_reading()
        return data

    async def write(self, data: bytes):
        view = memoryview(data)
        while view and not self.closed:
            try:
                n = os.write(self.fd, view)
                view = view[n:]
            except BlockingIOError:
                await asyncio.sleep(0.01)
            except OSError:
                return

    def resize(self, cols, rows):
        cols = max(10, min(int(cols), 500))
        rows = max(5, min(int(rows), 200))
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))

    async def close(self):
        if self.closed:
            return
        self.closed = True
        self._stop_reading()
        try:
            os.kill(self.pid, signal.SIGHUP)  # detaches this tmux client; the session keeps running
        except ProcessLookupError:
            pass
        for _ in range(20):
            try:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    break
            except ChildProcessError:
                break
            await asyncio.sleep(0.05)
        else:
            try:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
        os.close(self.fd)
