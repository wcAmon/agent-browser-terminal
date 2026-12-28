"""The shared browser's only way out: a filtering HTTP proxy on a unix socket.

The browser container runs with --network none and mounts only this socket. Allowed:
  - any host that resolves to a public IPv4 address;
  - the exceptions in `allow_private` (install.py --allow-private host:port);
  - localhost:`show_port`, where pi shows media and designs (pi/show.ts).
Everything else is refused: this machine's own services, the LAN, the tailnet, cloud metadata.
The address that was checked is the one connected to, so DNS rebinding does not help. Stdlib only.
"""
import asyncio
import ipaddress
import os
import re
import socket
import sys
from urllib.parse import urlsplit

from .config import BROWSER_DIR, CONFIG

ALLOW = {(host.lower(), int(port)) for host, _, port in (item.rpartition(':') for item in CONFIG['allow_private'])}
if CONFIG['show_port']:
    ALLOW.add(('localhost', CONFIG['show_port']))
MAX_HEAD = 65536


class Refused(Exception):
    pass


def is_public(ip):
    addr = ipaddress.ip_address(ip)
    return addr.version == 4 and addr.is_global and not addr.is_multicast


async def resolve(host, port):
    """The IPv4 address to connect to, or Refused."""
    host = host.rstrip('.').lower()
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise Refused(f'{host}: cannot resolve ({exc})')
    ips = [i[4][0] for i in infos]
    if (host, port) in ALLOW:
        return ips[0]
    if not ips or not all(is_public(ip) for ip in ips):
        raise Refused(f'{host}:{port} is not a public address')
    return ips[0]


def split_hostport(text, default):
    m = re.fullmatch(r'([^\s:/@\[\]]+)(?::(\d{1,5}))?', text)
    if not m or not 0 < int(m[2] or default) < 65536:
        raise Refused(f'bad address {text[:100]!r}')
    return m[1], int(m[2] or default)


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except (ConnectionError, OSError):
        pass


async def handle(reader, writer):
    upstream = None
    try:
        try:
            head = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 30)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            return
        lines = head.decode('latin-1').split('\r\n')
        try:
            method, target, version = lines[0].split(' ')
        except ValueError:
            return
        try:
            if method == 'CONNECT':
                host, port = split_hostport(target, 443)
                first = None
            else:
                url = urlsplit(target)
                if url.scheme != 'http':
                    raise Refused('only http:// and CONNECT')
                host, port = split_hostport(url.netloc, 80)
                path = (url.path or '/') + (f'?{url.query}' if url.query else '')
                headers = [h for h in lines[1:-2] if h.split(':', 1)[0].strip().lower() not in
                           ('proxy-connection', 'proxy-authorization', 'connection', 'keep-alive')]
                upgrade = any(h.lower().startswith('upgrade:') for h in headers)
                headers.append('Connection: Upgrade' if upgrade else 'Connection: close')
                first = '\r\n'.join([f'{method} {path} {version}', *headers, '', '']).encode('latin-1')
            ip = await resolve(host, port)
            up_reader, upstream = await asyncio.wait_for(asyncio.open_connection(ip, port), 20)
        except (Refused, OSError, asyncio.TimeoutError, ValueError) as exc:
            refused = isinstance(exc, (Refused, ValueError))
            if refused:
                print(f'refused: {exc}', file=sys.stderr, flush=True)
            body = (b'shared browser: this address is blocked\n' if refused else b'shared browser: cannot connect\n')
            writer.write(b'HTTP/1.1 %s\r\nContent-Type: text/plain\r\nContent-Length: %d\r\nConnection: close\r\n\r\n'
                         % (b'403 Forbidden' if refused else b'502 Bad Gateway', len(body)) + body)
            await writer.drain()
            return
        if first is None:
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
        else:
            upstream.write(first)
        await asyncio.gather(pipe(reader, upstream), pipe(up_reader, writer))
    except (ConnectionError, OSError):
        pass
    finally:
        for w in (upstream, writer):
            if w is not None:
                w.close()


async def main():
    net = BROWSER_DIR / 'net'
    net.mkdir(parents=True, exist_ok=True)
    os.chmod(BROWSER_DIR, 0o700)
    sock = net / 'proxy.sock'
    sock.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, path=str(sock), limit=MAX_HEAD)
    os.chmod(sock, 0o600)
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
