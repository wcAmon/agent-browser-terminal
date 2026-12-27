import asyncio

import pytest

from abt import browser, egress


@pytest.mark.parametrize('ip', ['127.0.0.1', '10.0.0.1', '192.168.1.50', '172.17.0.1', '100.100.100.100', '169.254.169.254',
                                '0.0.0.0', '224.0.0.1', '255.255.255.255', '::1', '2606:4700::1'])
def test_private_addresses_are_not_public(ip):
    assert not egress.is_public(ip)


def test_public_address():
    assert egress.is_public('1.1.1.1')


@pytest.mark.parametrize('host', ['127.0.0.1', 'localhost', '2130706433', '0x7f.1', '100.90.0.1', '192.168.1.50'])
def test_resolve_refuses_internal_hosts(host):
    with pytest.raises(egress.Refused):
        asyncio.run(egress.resolve(host, 80))


def test_only_the_listed_address_and_port_is_an_exception(monkeypatch):
    class Loop:
        async def getaddrinfo(self, *a, **k):
            return [(None, None, None, None, ('100.90.0.1', 0))]
    monkeypatch.setattr(asyncio, 'get_running_loop', lambda: Loop())
    monkeypatch.setattr(egress, 'ALLOW', {('nas.example.ts.net', 8443)})

    def drive(host, port):
        try:
            egress.resolve(host, port).send(None)
        except StopIteration as done:
            return done.value
    assert drive('NAS.example.ts.net.', 8443) == '100.90.0.1'
    for host, port in (('nas.example.ts.net', 443), ('other.example.ts.net', 8443)):
        with pytest.raises(egress.Refused):
            drive(host, port)


@pytest.mark.parametrize('text', ['a b:80', 'user@host:80', '[::1]:80', 'host:99999', ''])
def test_bad_proxy_targets(text):
    with pytest.raises(egress.Refused):
        egress.split_hostport(text, 443)


@pytest.mark.parametrize('typed,url', [
    ('example.com', 'https://example.com'), ('http://a.b/c?d', 'http://a.b/c?d'), ('javascript:alert(1)', None),
    ('file:///etc/passwd', None), ('chrome://settings', None), ('two words', None), ('', None)])
def test_normalize_url(typed, url):
    assert browser.normalize_url(typed) == url
