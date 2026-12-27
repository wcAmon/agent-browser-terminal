"""Web terminal (tmux) and the browser shared with an agent, for the owner of a tailnet machine.

Served on a unix socket and published only inside the tailnet by `tailscale serve` (install.py sets it up).
Every request must come from an allowed login on a personal device (auth.py). Requests that change anything
also need the per-process CSRF token and a same-origin Origin header; the websockets check both too.
Pages are static files with no inline script.
"""
import asyncio
import html
import json
import logging
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from . import auth, browser, files, terminal
from .config import CONFIG

log = logging.getLogger('abt')
HERE = Path(__file__).resolve().parent
ORIGIN = CONFIG['origin']
HOST = ORIGIN.split('://', 1)[1].split('.')[0].split(':')[0]   # shown in titles
CSRF = secrets.token_urlsafe(32)
DIRECTORY = auth.TailnetDirectory()
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       f"connect-src 'self' wss://{ORIGIN.split('://', 1)[1]}; font-src 'self'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    'Content-Security-Policy': CSP, 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
    'X-Frame-Options': 'DENY', 'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin', 'Cache-Control': 'no-store',
}
UNSAFE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}

app = FastAPI(title='agent-browser-terminal', docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware('http')
async def guard(request: Request, call_next):
    allowed, reason = await asyncio.to_thread(auth.check, DIRECTORY, request.headers)
    if not allowed:
        log.warning('denied %s %s: %s', request.method, request.url.path, reason)
        response = PlainTextResponse('403：只開放給允許的 Tailscale 帳號，而且要從該帳號的個人裝置連線。\n', status_code=403)
    elif request.method in UNSAFE_METHODS and (request.headers.get('origin') != ORIGIN
                                               or not secrets.compare_digest(request.headers.get('x-csrf-token', ''), CSRF)):
        response = PlainTextResponse('403：來源或 CSRF token 不正確，請重新整理頁面。\n', status_code=403)
    else:
        response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response


def page(name):
    return HTMLResponse((HERE / 'pages' / name).read_text(encoding='utf-8').replace('{{host}}', html.escape(HOST)))


@app.get('/')
def index():
    return page('index.html')


@app.get('/terminal/')
def terminal_page():
    return page('terminal.html')


@app.get('/browser/')
def browser_page():
    return page('browser.html')


@app.get('/files/')
def files_page():
    return page('files.html')


@app.get('/api/config')
def config():
    return {'csrf': CSRF, 'dirs': list(CONFIG['dirs'])}


# ---- terminal ---------------------------------------------------------------------------------

@app.get('/api/sessions')
def sessions():
    try:
        return terminal.list_sessions()
    except terminal.TmuxError as exc:
        raise HTTPException(500, str(exc))


@app.post('/api/sessions')
async def create_session(request: Request):
    body = await request.json()
    try:
        await asyncio.to_thread(terminal.create, str(body.get('name', '')), str(body.get('dir', '')))
    except terminal.TmuxError as exc:
        raise HTTPException(400, str(exc))
    return {'ok': True, 'name': body.get('name')}


@app.delete('/api/sessions/{name}')
def kill_session(name: str):
    try:
        terminal.kill(name)
    except terminal.TmuxError as exc:
        raise HTTPException(400, str(exc))
    return {'ok': True}


@app.get('/api/sessions/{name}/text')
def session_text(name: str):
    try:
        return PlainTextResponse(terminal.capture(name))
    except terminal.TmuxError as exc:
        raise HTTPException(404, str(exc))


async def ws_allowed(ws: WebSocket):
    allowed, reason = await asyncio.to_thread(auth.check, DIRECTORY, ws.headers)
    if (allowed and ws.headers.get('origin') == ORIGIN
            and secrets.compare_digest(ws.query_params.get('t', ''), CSRF)):
        return True
    log.warning('denied websocket %s: %s', ws.url.path, reason if not allowed else 'origin/token')
    await ws.close(code=4403)
    return False


@app.get('/api/files')
def list_files():
    found = [{**f, 'folder': key} for key, folder in files.FOLDERS.items() for f in files.listing(folder)]
    return sorted(found, key=lambda f: f['time'], reverse=True)


def file_folder(key):
    if key not in files.FOLDERS:
        raise HTTPException(404, '沒有這個資料夾')
    return files.FOLDERS[key]


@app.post('/api/uploads')
async def upload_image(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > files.MAX_UPLOAD:
            raise HTTPException(413, '圖片超過 30 MB')
    try:
        return {'path': str(await asyncio.to_thread(files.save_upload, bytes(data)))}
    except ValueError as exc:
        raise HTTPException(415, str(exc))


@app.get('/api/files/{folder}/{name}')
def get_file(folder: str, name: str):
    data = files.read(name, file_folder(folder))
    if data is None:
        raise HTTPException(404, '沒有這個檔案')
    kind = files.image_type(name)
    return Response(data, media_type=kind or 'application/octet-stream',
                    headers={} if kind else {'Content-Disposition': 'attachment'})


@app.delete('/api/files/{folder}/{name}')
def delete_file(folder: str, name: str):
    if not files.delete(name, file_folder(folder)):
        raise HTTPException(404, '沒有這個檔案')
    return {'ok': True}


@app.websocket('/ws/browser')
async def browser_ws(ws: WebSocket):
    if not await ws_allowed(ws):
        return
    await ws.accept()

    async def receive():
        while True:
            message = await ws.receive()
            if message['type'] == 'websocket.disconnect':
                return None
            try:
                data = json.loads(message.get('text') or '')
            except ValueError:
                continue
            if isinstance(data, dict):
                return data

    try:
        await browser.serve(receive, ws.send_json, ws.send_bytes)
        await ws.close(code=1012)
    except browser.Unavailable:
        await ws.close(code=4503)
    except browser.Idle:
        await ws.close(code=4408)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.websocket('/ws/terminal')
async def terminal_ws(ws: WebSocket):
    if not await ws_allowed(ws):
        return
    name = ws.query_params.get('session', '')
    if not await asyncio.to_thread(terminal.exists, name):
        await ws.close(code=4404)
        return
    await ws.accept()
    bridge = terminal.PtyBridge(name, int(ws.query_params.get('cols', 120) or 120),
                                int(ws.query_params.get('rows', 32) or 32))

    async def pump_output():
        while True:
            data = await bridge.read()
            if data is None:
                break
            await ws.send_bytes(data)
        await ws.close(code=1000)

    output = asyncio.create_task(pump_output())
    scrolled = False
    try:
        while True:
            message = await ws.receive()
            if message['type'] == 'websocket.disconnect':
                break
            raw = message.get('text')
            if raw is None:
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if msg.get('type') == 'input' and isinstance(msg.get('data'), str):
                if scrolled:   # typing goes to the program, not to tmux copy-mode
                    scrolled = await asyncio.to_thread(terminal.scroll, name, 0)
                await bridge.write(msg['data'].encode('utf-8', 'surrogatepass')[:1_000_000])
            elif msg.get('type') == 'scroll' and isinstance(msg.get('lines'), int):
                scrolled = await asyncio.to_thread(terminal.scroll, name, msg['lines'])
            elif msg.get('type') == 'resize':
                try:
                    bridge.resize(msg.get('cols', 120), msg.get('rows', 32))
                except (TypeError, ValueError, OSError):
                    pass
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        output.cancel()
        await bridge.close()


app.mount('/static', StaticFiles(directory=HERE / 'static'), name='static')
