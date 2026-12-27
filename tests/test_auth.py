import pytest

from abt import auth

STATUS = {
    'Self': {'UserID': 1, 'DNSName': 'box.example.ts.net.', 'OS': 'linux', 'TailscaleIPs': ['100.0.0.9']},
    'User': {'1': {'LoginName': 'owner@example.com'}, '2': {'LoginName': 'friend@example.com'}},
    'Peer': {
        'a': {'DNSName': 'laptop.example.ts.net.', 'OS': 'macOS', 'UserID': 1, 'TailscaleIPs': ['100.0.0.1', 'fd7a::1']},
        'b': {'DNSName': 'Server.example.ts.net.', 'OS': 'linux', 'UserID': 1, 'TailscaleIPs': ['100.0.0.2']},
        'c': {'DNSName': 'phone.example.ts.net.', 'OS': 'iOS', 'UserID': 2, 'TailscaleIPs': ['100.0.0.3']},
        'd': {'DNSName': 'tagged.example.ts.net.', 'OS': 'windows', 'UserID': 1, 'Tags': ['tag:ci'], 'TailscaleIPs': ['100.0.0.4']},
    },
}


def check(login, ip, devices=(), allow=('owner@example.com',), only=()):
    directory = auth.TailnetDirectory(ttl=3600, status_cmd=['false'])
    directory.load(STATUS)
    return auth.check(directory, {'tailscale-user-login': login, 'x-forwarded-for': ip}, {'allow': list(allow), 'allow_device': list(devices), 'only_device': list(only)})[0]


@pytest.mark.parametrize('ip', ['100.0.0.1', 'fd7a::1'])
def test_owner_on_a_personal_device(ip):
    assert check('owner@example.com', ip)


@pytest.mark.parametrize('name', ['server', 'server.example.ts.net', 'server.example.ts.net.', '100.0.0.2'])
def test_a_server_must_be_listed(name):
    assert not check('owner@example.com', '100.0.0.2')
    assert check('owner@example.com', '100.0.0.2', devices=[name])


def test_a_listed_device_still_needs_its_own_login():
    assert not check('friend@example.com', '100.0.0.2', devices=['server'], allow=['owner@example.com', 'friend@example.com'])


@pytest.mark.parametrize('only,ip,ok', [(['laptop'], '100.0.0.1', True), (['100.0.0.1'], 'fd7a::1', True), (['phone'], '100.0.0.1', False),
                                        (['server'], '100.0.0.2', False), (['tagged'], '100.0.0.4', False)])
def test_only_listed_devices(only, ip, ok):
    assert check('owner@example.com', ip, only=only) is ok      # it narrows the other rules, never widens them


def test_other_logins():
    assert not check('friend@example.com', '100.0.0.3')
    assert check('friend@example.com', '100.0.0.3', allow=['friend@example.com'])


@pytest.mark.parametrize('login,ip', [('owner@example.com', '100.0.0.3'), ('owner@example.com', '100.0.0.4'), ('owner@example.com', '100.9.9.9'),
                                      ('', '100.0.0.1'), ('owner@example.com', ''), ('owner@example.com', '100.0.0.1, 100.0.0.2')])
def test_refused(login, ip):
    assert not check(login, ip)


def test_nobody_is_allowed_without_configuration():
    assert not check('owner@example.com', '100.0.0.1', allow=[])
