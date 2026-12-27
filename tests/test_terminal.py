import subprocess
import time

import pytest

from abt import terminal


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv('TMUX_TMPDIR', str(tmp_path))   # a private tmux server, not the user's
    monkeypatch.delenv('TMUX', raising=False)
    subprocess.run(['tmux', '-f', '/dev/null', 'new-session', '-d', '-s', 'demo', '-x', '80', '-y', '10',
                    'seq 1 200; exec cat'], check=True)
    for _ in range(50):
        if '200' in terminal.capture('demo'):
            break
        time.sleep(0.05)
    yield 'demo'
    subprocess.run(['tmux', 'kill-server'], capture_output=True)


def in_mode():
    return terminal._tmux('display-message', '-p', '-t', '=demo:', '#{pane_in_mode}').stdout.strip() == '1'


def test_capture_includes_scrollback(session):
    lines = terminal.capture(session).split()
    assert lines[0] == '1' and '200' in lines


def test_capture_unknown_session(session):
    with pytest.raises(terminal.TmuxError):
        terminal.capture('nope')


def test_scroll_back_and_return_to_live(session):
    assert terminal.scroll(session, 5) is False      # already at the bottom
    assert terminal.scroll(session, -20) is True and in_mode()
    assert terminal.scroll(session, 0) is False and not in_mode()
    terminal.scroll(session, -3)
    assert terminal.scroll(session, 100) is False    # reaching the bottom leaves copy-mode
