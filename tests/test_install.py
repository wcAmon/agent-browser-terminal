import argparse
import json

import pytest

import install

HOST = 'box.example.ts.net'
TARGET = 'unix:/x/web.sock'
KEY, HANDLER = install.route(HOST, 9443, TARGET)
OURS = {'TCP': {'9443': {'HTTPS': True}}, 'Web': {KEY: HANDLER}}


def status(**changes):
    return {'BackendState': 'Running', 'CurrentTailnet': {'MagicDNSEnabled': True}, 'CertDomains': [HOST],
            'Self': {'DNSName': HOST + '.', 'UserID': 7}, 'User': {'7': {'LoginName': 'me@example.com'}}, **changes}


def test_identity():
    assert install.identity(status()) == (HOST, 'me@example.com')
    assert install.identity(status(Self={'DNSName': HOST + '.', 'UserID': 7, 'Tags': ['tag:x']})) == (HOST, None)


@pytest.mark.parametrize('changes,hint', [({'BackendState': 'NeedsLogin'}, 'tailscale up'), ({'CurrentTailnet': {'MagicDNSEnabled': False}}, 'MagicDNS'),
                                          ({'CertDomains': None}, 'HTTPS')])
def test_identity_says_what_is_missing(changes, hint):
    with pytest.raises(install.InstallError, match=hint):
        install.identity(status(**changes))


def test_route_state():
    assert install.route_state({}, HOST, 9443, TARGET) == 'free'
    assert install.route_state(OURS, HOST, 9443, TARGET) == 'ours'
    for config in ({**OURS, 'AllowFunnel': {KEY: True}}, {'TCP': {'9443': {'TCPForward': 'x'}}}, {**OURS, 'Web': {KEY: {'Handlers': {}}}}):
        with pytest.raises(install.InstallError):
            install.route_state(config, HOST, 9443, TARGET)


def test_expected_routes_keep_the_others():
    before = {'TCP': {'443': {'HTTPS': True}}, 'Web': {HOST + ':443': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:1'}}}}}
    after = install.expected_routes(before, HOST, 9443, TARGET)
    assert after['Web'][HOST + ':443'] == before['Web'][HOST + ':443'] and after['TCP']['9443'] == {'HTTPS': True}
    assert '9443' not in before['TCP']


def options(saved=None, owner='me@example.com', **given):
    args = argparse.Namespace(**{key: given.get(key) for key in install.DEFAULTS})
    return install.choose_options(args, saved, owner)


def test_options(tmp_path):
    assert options()['allow'] == ['me@example.com'] and options()['https_port'] == 9443
    saved = options(https_port=9000, allow=['a@b.c'], dir=[str(tmp_path)])
    assert options(saved=json.loads(json.dumps(saved))) == saved                     # an update keeps the choices
    assert options(saved=saved, https_port=9001)['https_port'] == 9001
    assert options()['pi_confirm'] == 'on'
    quiet = options(saved=options(pi_confirm='off'))
    assert install.server_config('x', quiet, HOST, ['docker'], 'image')['pi_confirm'] == 'off'
    assert options()['show_port'] == 9453 and options(saved=options(show_port=0))['show_port'] == 0
    with pytest.raises(install.InstallError):
        options(show_port=80)
    with pytest.raises(install.InstallError):
        options(owner=None)
    with pytest.raises(install.InstallError):
        options(dir=[str(tmp_path / 'missing')])
    with pytest.raises(install.InstallError):
        options(allow_private=['no-port'])


@pytest.mark.parametrize('version,ok', [('v24.22.2', False), ('v24.22.3', True), ('v24.24.0', True), ('v25.9.0', False), ('v26.13.0', False), ('v26.13.1', True), ('v27.0.0', True)])
def test_node_version(version, ok):
    assert install.node_supported(version) is ok


def test_unit_words_are_quoted():
    assert install.quote('/a b/%h$x"') == '"/a b/%%h$$x\\""'
