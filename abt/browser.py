"""Live view of the shared browser for the owner's page /browser/.

One DevTools connection per viewer, over the browser's unix socket. Frames come from
Page.startScreencast; mouse, keyboard and text go back through the Input domain. Nothing typed
here is logged or stored. The agent uses the same browser through agent-browser, so both see the same tabs.
Opening the page starts the browser; without a viewer or the agent it stops by itself (container/container.mjs),
so viewers that nobody uses are disconnected.
"""
import asyncio
import base64
import json
import logging
import os
import stat
import subprocess
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import unix_connect
from websockets.exceptions import ConnectionClosed

from .browser_service import CDP_SOCK, ensure

log = logging.getLogger('abt')
IDLE_VIEWER = 30 * 60   # seconds without any input from the viewer

# Native <select> popups are not part of the page image: find the <select> under the pointer and let
# the viewer show its options. Follows same-origin iframes.
FIND_SELECT = """(() => { let x = %f, y = %f, d = document;
  for (;;) { const e = d.elementFromPoint(x, y); if (!e) return null;
    if (e.tagName === 'IFRAME' || e.tagName === 'FRAME') { let c = null; try { c = e.contentDocument; } catch {} if (!c) return null;
      const r = e.getBoundingClientRect(); x -= r.left + e.clientLeft; y -= r.top + e.clientTop; d = c; continue; }
    const s = e.closest('select'); return s && !s.multiple && s.size <= 1 && !s.disabled ? s : null; } })()"""
READ_SELECT = """function () { return { value: this.selectedIndex, options: [...this.options].slice(0, 2000)
  .map((o) => ({ text: o.text.slice(0, 200), disabled: o.disabled })) }; }"""
SET_SELECT = """function (i) { this.focus(); this.selectedIndex = i;
  this.dispatchEvent(new Event('input', { bubbles: true })); this.dispatchEvent(new Event('change', { bubbles: true })); }"""
MOUSE = {'down': 'mousePressed', 'up': 'mouseReleased', 'move': 'mouseMoved'}
BUTTONS = {'none', 'left', 'middle', 'right'}


class Unavailable(Exception):
    pass


class Idle(Exception):
    pass


def normalize_url(text):
    """What was typed in the address bar → an http(s) URL, or None."""
    text = (text or '').strip()
    if not text or any(c.isspace() for c in text):
        return None
    if '://' not in text:
        text = 'https://' + text
    try:
        parts = urlsplit(text)
        parts.port   # raises on a bad port, e.g. javascript:alert(1)
    except ValueError:
        return None
    return text if parts.scheme in ('http', 'https') and parts.hostname else None


async def connect():
    try:
        await asyncio.to_thread(ensure)
        if not stat.S_ISSOCK(os.lstat(CDP_SOCK).st_mode):
            raise Unavailable('cdp.sock 不是 socket')
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=str(CDP_SOCK)), timeout=5) as c:
            info = (await c.get('http://localhost/json/version')).json()
        path = urlsplit(info['webSocketDebuggerUrl']).path
        return await unix_connect(str(CDP_SOCK), uri=f'ws://localhost{path}', max_size=64_000_000, compression=None)
    except (OSError, httpx.HTTPError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise Unavailable(str(exc))


class Viewer:
    def __init__(self, cdp, send_json, send_bytes):
        self.cdp, self.send_json, self.send_bytes = cdp, send_json, send_bytes
        self.seq, self.waiting, self.events = 0, {}, asyncio.Queue()
        self.targets, self.target, self.session, self.select = {}, None, None, None

    # ---- protocol ----
    async def post(self, method, params=None, session=None):
        """Send without waiting: input must not wait, because a click that opens a dialog never returns."""
        self.seq += 1
        msg = {'id': self.seq, 'method': method, 'params': params or {}}
        if session:
            msg['sessionId'] = session
        await self.cdp.send(json.dumps(msg))
        return self.seq

    async def call(self, method, params=None, session=None, timeout=10):
        future = asyncio.get_running_loop().create_future()
        self.waiting[self.seq + 1] = future
        number = await self.post(method, params, session)
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            self.waiting.pop(number, None)

    async def read_loop(self):
        async for raw in self.cdp:
            msg = json.loads(raw)
            if 'id' in msg:
                future = self.waiting.get(msg['id'])
                if future and not future.done():
                    if 'error' in msg:
                        future.set_exception(RuntimeError(msg['error'].get('message', 'CDP error')))
                    else:
                        future.set_result(msg.get('result', {}))
            else:
                self.events.put_nowait(msg)

    async def event_loop(self):
        while True:
            msg = await self.events.get()
            try:
                await self.on_event(msg['method'], msg.get('params', {}), msg.get('sessionId'))
            except (RuntimeError, asyncio.TimeoutError) as exc:
                log.debug('browser viewer: %s', exc)

    async def on_event(self, method, p, session):
        if method in ('Target.targetCreated', 'Target.targetInfoChanged'):
            info = p['targetInfo']
            if info['type'] == 'page':
                new = info['targetId'] not in self.targets
                self.targets[info['targetId']] = {'title': info.get('title', ''), 'url': info.get('url', '')}
                if self.target is None or (new and info.get('openerId') == self.target):
                    await self.show(info['targetId'])   # first tab, or a popup opened by the tab in view
                await self.send_tabs()
        elif method == 'Target.targetDestroyed':
            if self.targets.pop(p['targetId'], None) is not None:
                if p['targetId'] == self.target:
                    self.target = self.session = None
                    if self.targets:
                        await self.show(next(reversed(self.targets)))
                await self.send_tabs()
        elif session and session == self.session:
            if method == 'Page.screencastFrame':
                await self.send_bytes(base64.b64decode(p['data']))
                await self.post('Page.screencastFrameAck', {'sessionId': p['sessionId']}, session)
            elif method == 'Page.javascriptDialogOpening':
                await self.send_json({'type': 'dialog', 'kind': p.get('type'), 'message': p.get('message', '')[:4000],
                                      'default': p.get('defaultPrompt', '')})
            elif method == 'Page.javascriptDialogClosed':
                await self.send_json({'type': 'dialog-closed'})

    # ---- tabs ----
    async def start(self):
        await self.call('Target.setDiscoverTargets', {'discover': True, 'filter': [{'type': 'page'}]})

    async def send_tabs(self):
        await self.send_json({'type': 'tabs', 'active': self.target,
                              'tabs': [{'id': k, **v} for k, v in self.targets.items()]})

    async def title_loop(self):
        """Chromium reports navigations but not title changes, so compare once a second."""
        while True:
            await asyncio.sleep(1)
            infos = (await self.call('Target.getTargets', {'filter': [{'type': 'page'}]}))['targetInfos']
            changed = False
            for info in infos:
                now = {'title': info.get('title', ''), 'url': info.get('url', '')}
                if info['targetId'] in self.targets and self.targets[info['targetId']] != now:
                    self.targets[info['targetId']], changed = now, True
            if changed:
                await self.send_tabs()

    async def show(self, target):
        if target not in self.targets:
            return
        old, self.target, self.session, self.select = self.session, target, None, None
        if old:
            await self.post('Target.detachFromTarget', {'sessionId': old})
        await self.call('Target.activateTarget', {'targetId': target})
        self.session = (await self.call('Target.attachToTarget', {'targetId': target, 'flatten': True}))['sessionId']
        await self.post('Page.enable', session=self.session)
        await self.post('Page.startScreencast', {'format': 'jpeg', 'quality': 75, 'maxWidth': 1600, 'maxHeight': 1600},
                        self.session)
        await self.send_tabs()

    # ---- viewer input ----
    async def on_message(self, m):
        kind, s = m.get('type'), self.session
        if kind == 'tab':
            await self.show(str(m.get('id')))
        elif kind == 'new-tab':
            made = await self.call('Target.createTarget', {'url': 'about:blank'})
            self.targets.setdefault(made['targetId'], {'title': '', 'url': 'about:blank'})
            await self.show(made['targetId'])
        elif kind == 'close-tab':
            if m.get('id') in self.targets:
                if len(self.targets) == 1:   # Chromium exits with its last tab
                    await self.call('Target.createTarget', {'url': 'about:blank'})
                await self.post('Target.closeTarget', {'targetId': m['id']})
        elif not s:
            return
        elif kind == 'mouse':
            action, x, y = MOUSE[m['action']], float(m['x']), float(m['y'])
            button = m.get('button') if m.get('button') in BUTTONS else 'none'
            if m['action'] == 'down' and button == 'left' and await self.open_select(x, y):
                return
            await self.post('Input.dispatchMouseEvent', {
                'type': action, 'x': x, 'y': y, 'button': button, 'buttons': int(m.get('buttons', 0)),
                'clickCount': max(0, min(int(m.get('clicks', 0)), 3)), 'modifiers': int(m.get('modifiers', 0))}, s)
        elif kind == 'wheel':
            await self.post('Input.dispatchMouseEvent', {'type': 'mouseWheel', 'x': float(m['x']), 'y': float(m['y']),
                                                         'deltaX': float(m['dx']), 'deltaY': float(m['dy'])}, s)
        elif kind == 'key':
            text = str(m.get('text', ''))[:8]
            down = 'keyDown' if text else 'rawKeyDown'
            params = {'type': down if m['action'] == 'down' else 'keyUp', 'key': str(m['key'])[:32],
                      'code': str(m.get('code', ''))[:32], 'windowsVirtualKeyCode': int(m.get('keyCode', 0)),
                      'modifiers': int(m.get('modifiers', 0))}
            if text and m['action'] == 'down':
                params['text'] = text
            if params['modifiers'] == 2 and params['key'].lower() == 'a' and m['action'] == 'down':
                params['commands'] = ['selectAll']
            await self.post('Input.dispatchKeyEvent', params, s)
        elif kind == 'text':
            await self.post('Input.insertText', {'text': str(m['text'])[:100_000]}, s)
        elif kind == 'select':
            chosen, self.select = self.select, None
            if chosen and isinstance(m.get('index'), int):
                await self.post('Runtime.callFunctionOn', {'objectId': chosen, 'functionDeclaration': SET_SELECT,
                                                           'arguments': [{'value': m['index']}], 'userGesture': True}, s)
        elif kind == 'dialog':
            await self.post('Page.handleJavaScriptDialog', {'accept': bool(m.get('accept')),
                                                            'promptText': str(m.get('text', ''))[:4000]}, s)
        elif kind == 'go':
            url = normalize_url(str(m.get('url', '')))
            if url:
                await self.post('Page.navigate', {'url': url}, s)
            else:
                await self.send_json({'type': 'notice', 'text': '網址格式不正確'})
        elif kind == 'reload':
            await self.post('Page.reload', {}, s)
        elif kind == 'history':
            h = await self.call('Page.getNavigationHistory', session=s)
            i = h['currentIndex'] + (1 if m.get('step') == 1 else -1)
            if 0 <= i < len(h['entries']):
                await self.post('Page.navigateToHistoryEntry', {'entryId': h['entries'][i]['id']}, s)

    async def open_select(self, x, y):
        try:
            found = await self.call('Runtime.evaluate', {'expression': FIND_SELECT % (x, y)}, self.session, timeout=2)
            handle = found.get('result', {}).get('objectId')
            if not handle:
                return False
            data = await self.call('Runtime.callFunctionOn', {'objectId': handle, 'functionDeclaration': READ_SELECT,
                                                              'returnByValue': True}, self.session, timeout=2)
        except (RuntimeError, asyncio.TimeoutError):
            return False
        self.select = handle
        await self.send_json({'type': 'select', 'x': x, 'y': y, **data['result']['value']})
        return True


async def serve(receive, send_json, send_bytes):
    """Bridge one viewer until it or the browser goes away. `receive` yields messages, or None at the end.

    Raises Idle after IDLE_VIEWER seconds without a message."""
    async with await connect() as cdp:
        viewer = Viewer(cdp, send_json, send_bytes)

        async def from_viewer():
            await viewer.start()
            tasks.append(asyncio.create_task(viewer.title_loop()))
            while True:
                try:
                    message = await asyncio.wait_for(receive(), IDLE_VIEWER)
                except asyncio.TimeoutError:
                    raise Idle
                if message is None:
                    return
                try:
                    await viewer.on_message(message)
                except (KeyError, TypeError, ValueError, RuntimeError, asyncio.TimeoutError) as exc:
                    log.debug('browser viewer input: %s', type(exc).__name__)

        tasks = [asyncio.create_task(t) for t in (viewer.read_loop(), viewer.event_loop(), from_viewer())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if isinstance(t.exception(), Idle):
                    raise t.exception()
                if t.exception() and not isinstance(t.exception(), ConnectionClosed):
                    log.warning('browser viewer ended: %s', type(t.exception()).__name__)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
