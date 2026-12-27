import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from abt import app as web


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(web.auth, 'check', lambda directory, headers: (headers.get('x-test') == 'owner', 'test'))
    return TestClient(web.app, base_url=web.ORIGIN, headers={'x-test': 'owner'})


@pytest.mark.parametrize('path', ['/', '/terminal/', '/browser/', '/files/', '/static/browser.js', '/static/vendor/xterm/xterm.mjs', '/api/config'])
def test_pages(client, path):
    r = client.get(path)
    assert r.status_code == 200 and '{{host}}' not in r.text
    assert "default-src 'self'" in r.headers['content-security-policy']
    assert client.get(path, headers={'x-test': 'other'}).status_code == 403


def test_changes_need_origin_and_token(client):
    csrf = client.get('/api/config').json()['csrf']
    good = {'origin': web.ORIGIN, 'x-csrf-token': csrf}
    assert client.delete('/api/files/browser/none.png', headers=good).status_code == 404
    for headers in ({}, {'origin': web.ORIGIN}, {'x-csrf-token': csrf}, {**good, 'origin': 'https://evil.example'}, {**good, 'x-csrf-token': 'x'}):
        assert client.delete('/api/files/browser/none.png', headers=headers).status_code == 403


@pytest.mark.parametrize('path', ['/ws/terminal?session=x', '/ws/browser?'])
def test_websockets_need_origin_and_token(client, path):
    for query, origin in (('&t=wrong', web.ORIGIN), (f'&t={web.CSRF}', 'https://evil.example')):
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect(path + query, headers={'origin': origin}) as ws:
                ws.receive_text()
        assert closed.value.code == 4403
