"""Who may use this: the configured Tailscale logins, on their own personal devices.

The server listens only on a unix socket in a 0700 directory, reachable through `tailscale serve`, which
replaces client-sent Tailscale-User-* and X-Forwarded-For headers with the real identity and source address.

An account is often logged in on servers too, so the login alone is not enough for a page that gives a shell.
The source device must belong to that login, be untagged, and run a personal-client OS (macOS, iOS, Windows,
Android), or be listed in `allow_device` by MagicDNS name or tailnet IP. With `only_device` set, it must also
be on that list, so a new device on the account gets in only after it is added. Devices report their own OS, so this
does not replace tailnet ACLs.
"""
import json
import logging
import subprocess
import threading
import time
from dataclasses import dataclass

from .config import CONFIG

log = logging.getLogger('abt.auth')
CLIENT_OS = {'macOS', 'iOS', 'windows', 'android'}


@dataclass(frozen=True)
class Peer:
    names: frozenset   # MagicDNS name, its first label, and the tailnet IPs
    os: str
    login: str
    tagged: bool


class TailnetDirectory:
    """Cached view of `tailscale status --json`: the devices by tailnet IP."""

    def __init__(self, ttl=60.0, status_cmd=('tailscale', 'status', '--json')):
        self.ttl = ttl
        self.status_cmd = list(status_cmd)
        self._lock = threading.Lock()
        self._loaded = None
        self.peers = {}

    def load(self, status):
        users = status.get('User') or {}
        peers = {}
        for p in [status.get('Self') or {}, *(status.get('Peer') or {}).values()]:
            dns = (p.get('DNSName') or '').rstrip('.').lower()
            ips = p.get('TailscaleIPs') or []
            login = (users.get(str(p.get('UserID'))) or {}).get('LoginName') or ''
            peer = Peer(frozenset(filter(None, [dns, dns.split('.')[0], *ips])), p.get('OS') or '', login, bool(p.get('Tags')))
            peers.update(dict.fromkeys(ips, peer))
        self.peers = peers
        self._loaded = time.monotonic()

    def refresh(self, older_than):
        with self._lock:
            if self._loaded is not None and time.monotonic() - self._loaded < older_than:
                return
            try:
                out = subprocess.run(self.status_cmd, capture_output=True, text=True, timeout=10).stdout
                self.load(json.loads(out))
            except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as exc:
                log.warning('tailscale status failed: %r', exc)

    def lookup(self, ip):
        self.refresh(self.ttl)
        if ip not in self.peers:   # a device that joined since the last refresh
            self.refresh(2)
        return self.peers.get(ip)


def listed(peer, devices):
    return bool(peer.names & {d.rstrip('.').lower() for d in devices})


def check(directory, headers, config=CONFIG):
    """Return (allowed, reason). `headers` is a case-insensitive mapping of the request headers."""
    login = headers.get('tailscale-user-login') or ''
    if not login or login not in config['allow']:
        return False, 'login is missing (tagged device?) or not allowed'
    forwarded = (headers.get('x-forwarded-for') or '').split(',')
    if len(forwarded) != 1 or not forwarded[0].strip():
        return False, 'missing or unexpected X-Forwarded-For'
    ip = forwarded[0].strip()
    peer = directory.lookup(ip)
    if peer is None:
        return False, f'unknown source device {ip}'
    if peer.tagged or peer.login != login:
        return False, f'device {ip} is tagged or belongs to somebody else'
    if config.get('only_device') and not listed(peer, config['only_device']):
        return False, f'device {ip} is not in --only-device'
    if peer.os in CLIENT_OS or listed(peer, config['allow_device']):
        return True, f'{ip} ({peer.os})'
    return False, f'device {ip} ({peer.os}) is not a personal device; allow it with --allow-device'
