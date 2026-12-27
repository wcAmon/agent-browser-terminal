import json
import subprocess
import sys

import pytest

from abt import browser_service
from conftest import ROOT


@pytest.mark.parametrize('command,expected', [('', (True, '')), ('true', (True, '')), ("sh -c 'echo not now; exit 1'", (False, 'not now'))])
def test_condition(command, expected):
    assert browser_service.agent_may_start(command) == expected


def test_a_broken_condition_refuses():
    assert browser_service.agent_may_start('/no/such/command')[0] is False


def test_the_cli_refuses_without_starting_anything(tmp_path):
    marker = tmp_path / 'docker-was-called'
    docker = tmp_path / 'docker'
    docker.write_text(f'#!/bin/sh\ntouch {marker}\n')
    docker.chmod(0o755)
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'name': 'abt-no-such-unit', 'origin': 'https://box.example.ts.net:9443', 'state': str(tmp_path),
                                  'docker': [str(docker)], 'agent_start_if': "sh -c 'echo wrong mode; exit 1'"}))
    r = subprocess.run([sys.executable, '-B', str(ROOT / 'bin/agent-browser'), 'open', 'https://example.com'],
                       env={'ABT_CONFIG': str(config), 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True)
    assert r.returncode == 1 and 'wrong mode' in r.stderr and 'https://box.example.ts.net:9443/browser/' in r.stderr
    assert not marker.exists()
