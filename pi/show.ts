/**
 * The board: a small web page on http://localhost:<show_port> where pi shows the owner media, designs and notes, in the
 * shared browser. It runs inside pi, from session start to exit.
 *   - Pages are folders in <state>/show/<id>/: page.json (title, Markdown, file names) and files/ (copies of what is shown).
 *   - Several pi sessions share the folder. The first one has the port; when it exits, another one takes over.
 *   - The server only reads, listens on 127.0.0.1 and answers only to its own host name, so no web site in the shared
 *     browser can read the pages or tell pi anything through it.
 */
import { execFile } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { constants, createReadStream, type FSWatcher, mkdirSync, watch } from "node:fs";
import { cp, lstat, mkdir, readdir, readFile, realpath, rename, rm, stat, writeFile } from "node:fs/promises";
import http from "node:http";
import { homedir } from "node:os";
import { basename, dirname, extname, join, relative, resolve, sep } from "node:path";
import { promisify } from "node:util";
import { marked } from "marked";

const KEEP = 50; // older pages are deleted
const RETRY_MS = 2000;
const TYPES: Record<string, string> = {
	".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".avif": "image/avif", ".svg": "image/svg+xml",
	".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".flac": "audio/flac",
	".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8", ".json": "application/json", ".wasm": "application/wasm", ".pdf": "application/pdf",
	".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
};
const typeOf = (name: string) => TYPES[extname(name).toLowerCase()] ?? "text/plain; charset=utf-8";
const escape = (text: string) => text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export interface Page { id: string; title: string; text: string; files: string[]; time: number }

const STYLE = `
:root{color-scheme:light;--ink:#1f2a22;--soft:#64705f;--line:#dbe2d6;--leaf:#3d6b4a}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#fff;font:16px/1.7 system-ui,"Noto Sans TC","Noto Sans CJK TC",sans-serif}
a{color:var(--leaf)}img,video{max-width:100%}`;

const SHELL = `<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>pi 展示</title>
<style>${STYLE}
body{display:grid;grid-template-columns:210px 1fr;height:100dvh}
nav{overflow:auto;border-right:1px solid var(--line);background:#f5f8f2;padding:10px 8px}
nav button{display:block;width:100%;text-align:left;border:0;border-radius:8px;background:none;color:inherit;font:inherit;font-size:14px;line-height:1.4;padding:8px 10px;cursor:pointer}
nav button.on{background:#dcebcf}nav small{display:block;color:var(--soft)}
main{min-height:0}iframe{width:100%;height:100%;border:0}iframe:not([hidden]){display:block}#empty{padding:40px;color:var(--soft)}
@media(max-width:700px){body{grid-template-columns:1fr;grid-template-rows:auto 1fr}nav{display:flex;border-right:0;border-bottom:1px solid var(--line)}nav button{width:auto;flex:none;max-width:200px}}
</style><nav></nav><main><p id="empty">pi 還沒有展示內容。</p><iframe hidden title="內容"></iframe></main>
<script>
const nav=document.querySelector("nav"),frame=document.querySelector("iframe"),empty=document.querySelector("#empty");
let pages=[],shown="";
function open(page){const key=page.id+"?"+page.time;if(key!==shown){shown=key;frame.src="/p/"+page.id+"/?v="+page.time}draw()}
function draw(){
  nav.replaceChildren(...pages.map(page=>{const b=document.createElement("button"),s=document.createElement("small");
    b.textContent=page.title;s.textContent=new Date(page.time).toLocaleString("zh-TW",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
    b.append(s);b.className=shown.startsWith(page.id+"?")?"on":"";b.onclick=()=>open(page);return b}));
  frame.hidden=!pages.length;empty.hidden=!!pages.length}
// the newest page comes to the front when something changes
function follow(){
  const events=new EventSource("/events");
  events.onmessage=e=>{const next=JSON.parse(e.data),newer=next[0]&&next[0].time>(pages[0]?.time??0);pages=next;newer?open(pages[0]):draw()};
  // while no pi is running the proxy answers 502, after which EventSource gives up by itself
  events.onerror=()=>{if(events.readyState===2)setTimeout(follow,1500)}}
follow();
</script></html>`;

function render(page: Page): string {
	const files = page.files.map((name) => {
		const url = `files/${name.split("/").map(encodeURIComponent).join("/")}`;
		const type = typeOf(name);
		const caption = `<figcaption>${escape(name)} · <a href="${url}">單獨開啟</a></figcaption>`;
		if (type.startsWith("image/")) return `<figure><a href="${url}"><img src="${url}" alt="${escape(name)}"></a>${caption}</figure>`;
		if (type.startsWith("video/")) return `<figure><video src="${url}" controls preload="metadata"></video>${caption}</figure>`;
		if (type.startsWith("audio/")) return `<figure><audio src="${url}" controls></audio>${caption}</figure>`;
		return `<figure class="wide"><iframe src="${url}" title="${escape(name)}"></iframe>${caption}</figure>`;
	});
	return `<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escape(page.title)}</title>
<style>${STYLE}
body{padding:28px clamp(16px,4vw,48px) 60px}h1{font-size:26px;line-height:1.3;margin:0 0 16px}article{max-width:900px}
pre{background:#f5f8f2;border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;line-height:1.5}code{font-family:ui-monospace,monospace;font-size:.92em}
table{border-collapse:collapse;display:block;overflow:auto}td,th{border:1px solid var(--line);padding:6px 12px;text-align:left}blockquote{margin:0;padding-left:16px;border-left:3px solid var(--line);color:var(--soft)}
.files{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:20px;margin-top:20px}figure{margin:0}.wide{grid-column:1/-1}
figure img,figure video{display:block;max-height:80vh;border-radius:8px}figure audio{width:100%}figure iframe{width:100%;height:75vh;border:1px solid var(--line);border-radius:8px}
figcaption{font-size:13px;color:var(--soft);margin-top:6px;overflow-wrap:anywhere}
</style><h1>${escape(page.title)}</h1><article>${marked.parse(page.text, { async: false })}</article>${files.length ? `<div class="files">${files.join("")}</div>` : ""}</html>`;
}

/** An HTML file and the files beside or below it that it uses (src, href, url(), import), followed through HTML, CSS and JS. */
async function withAssets(html: string): Promise<string[]> {
	const root = dirname(html) + sep;
	const found = new Set([html]);
	for (const file of found) {
		if (!/\.(html?|css|m?js)$/i.test(file)) continue;
		const text = await readFile(file, "utf8");
		for (const m of text.matchAll(/(?:\b(?:src|href|poster)\s*=\s*|\burl\(\s*|\bfrom\s*|\bimport\s*\(?\s*)(["']?)([^"'\s)>]+)\1/gi)) {
			let path: string;
			try { path = resolve(dirname(file), decodeURIComponent(m[2].replace(/[?#].*/, ""))); } catch { continue; }
			if (!path.startsWith(root) || /(^|\/)\./.test(path.slice(root.length)) || found.size >= 300) continue;
			if ((await lstat(path).catch(() => undefined))?.isFile()) found.add(path);
		}
	}
	return [...found];
}

export class Board {
	readonly url: string;
	private server?: http.Server;
	private watcher?: FSWatcher;
	private timer?: NodeJS.Timeout;
	private viewers = new Set<http.ServerResponse>();
	private running = false;
	private dir: string;
	private port: number;
	private mark: string;

	constructor(dir: string, port: number) {
		this.dir = dir;
		this.port = port;
		this.url = `http://localhost:${port}/`;
		this.mark = createHash("sha256").update(dir).digest("hex").slice(0, 16); // tells our server from another program on the port
	}

	/** Listen, or keep trying while another pi session has the port. */
	start(): void {
		if (this.running) return;
		this.running = true;
		mkdirSync(this.dir, { recursive: true, mode: 0o700 });
		this.listen();
	}

	stop(): void {
		this.running = false;
		clearTimeout(this.timer);
		this.watcher?.close();
		this.server?.close();
		this.server?.closeAllConnections();
		this.watcher = this.server = undefined;
	}

	private listen(): void {
		const server = http.createServer((request, response) => {
			this.answer(request, response).catch(() => {
				if (!response.headersSent) response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
				response.end("找不到");
			});
		});
		server.on("error", () => {
			if (!this.running) return;
			this.timer = setTimeout(() => this.listen(), RETRY_MS);
			this.timer.unref();
		});
		server.listen(this.port, "127.0.0.1", () => {
			if (!this.running) return void server.close();
			this.server = server;
			let soon: NodeJS.Timeout | undefined;
			this.watcher = watch(this.dir, () => { // also sees what the other sessions add
				clearTimeout(soon);
				soon = setTimeout(() => this.announce(), 100);
			});
			this.watcher.on("error", () => {});
			this.watcher.unref();
		});
		server.unref(); // does not keep `pi --print` running
	}

	private async announce(): Promise<void> {
		const data = await this.summary();
		for (const viewer of this.viewers) viewer.write(data);
	}

	private async summary(): Promise<string> {
		return `data: ${JSON.stringify((await this.pages()).map(({ id, title, time }) => ({ id, title, time })))}\n\n`;
	}

	/** How many browser tabs have the board open, asked from whichever session has the port. */
	async watching(): Promise<number> {
		const deadline = Date.now() + 2 * RETRY_MS + 1000;
		for (;;) {
			try {
				const response = await fetch(new URL("status", this.url.replace("localhost", "127.0.0.1")), { signal: AbortSignal.timeout(2000) });
				const status = response.headers.get("x-board") === this.mark ? ((await response.json()) as { viewers: number }) : undefined;
				if (!status) throw new Error(`port ${this.port} is used by another program; choose another with install.py install --show-port`);
				return status.viewers;
			} catch (error) {
				if ((error instanceof Error && error.message.startsWith("port ")) || Date.now() > deadline) throw error;
				await new Promise((done) => setTimeout(done, 200));
			}
		}
	}

	private async read(id: string): Promise<Page> {
		if (!/^[a-z0-9-]+$/.test(id)) throw new Error("bad id");
		return { ...JSON.parse(await readFile(join(this.dir, id, "page.json"), "utf8")), id };
	}

	/** Newest first. */
	async pages(): Promise<Page[]> {
		const found = await Promise.all((await readdir(this.dir)).map((id) => this.read(id).catch(() => undefined)));
		return found.filter((page) => page !== undefined).sort((a, b) => b.time - a.time);
	}

	/** Add a page, or replace page `id`. `sources` are absolute paths of files, or of folders with an index.html. */
	async put(title: string, text: string, sources: string[], id?: string): Promise<Page> {
		if (id !== undefined) await this.read(id).catch(() => { throw new Error(`there is no page ${id}`); });
		const time = Date.now();
		const page: Page = { id: id ?? `${time.toString(36)}-${randomBytes(3).toString("hex")}`, title, text, files: [], time };
		await mkdir(this.dir, { recursive: true, mode: 0o700 });
		const draft = join(this.dir, `.draft-${randomBytes(6).toString("hex")}`);
		try {
			await mkdir(join(draft, "files"), { recursive: true });
			for (const source of sources) {
				const real = await realpath(source);
				const folder = (await stat(real)).isDirectory();
				const html = !folder && typeOf(source).startsWith("text/html");
				if (folder) await stat(join(real, "index.html")).catch(() => { throw new Error(`${source} is a folder without index.html; list its files instead`); });
				const plain = html ? basename(source, extname(source)) : basename(source);
				let name = plain;
				for (let n = 2; page.files.some((file) => file.split("/")[0] === name); n++) name = `${n}-${plain}`;
				if (html) { // in a folder of its own, with the same relative paths
					for (const file of await withAssets(real)) await cp(file, join(draft, "files", name, relative(dirname(real), file)), { mode: constants.COPYFILE_FICLONE });
					page.files.push(`${name}/${basename(real)}`);
					continue;
				}
				await cp(real, join(draft, "files", name), {
					recursive: true,
					mode: constants.COPYFILE_FICLONE,
					// in a folder: no hidden files (.git, .env), packages or links to elsewhere
					filter: async (path) => path === real || !(/^\.|^node_modules$/.test(basename(path)) || (await lstat(path)).isSymbolicLink()),
				});
				page.files.push(folder ? `${name}/index.html` : name);
			}
			await writeFile(join(draft, "page.json"), JSON.stringify(page));
			const target = join(this.dir, page.id);
			if (id !== undefined) await rename(target, `${draft}-old`);
			await rename(draft, target);
		} finally {
			await rm(draft, { recursive: true, force: true });
			await rm(`${draft}-old`, { recursive: true, force: true });
		}
		for (const old of (await this.pages()).slice(KEEP)) await rm(join(this.dir, old.id), { recursive: true, force: true });
		return page;
	}

	private async answer(request: http.IncomingMessage, response: http.ServerResponse): Promise<void> {
		const headers = { "X-Board": this.mark, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin" };
		const send = (code: number, type: string, body: string) => response.writeHead(code, { ...headers, "Content-Type": type }).end(request.method === "HEAD" ? "" : body);
		// a web site whose name was pointed at 127.0.0.1 arrives with its own name here
		if (![`localhost:${this.port}`, `127.0.0.1:${this.port}`].includes(request.headers.host ?? "")) return void send(403, "text/plain", "forbidden");
		if (request.method !== "GET" && request.method !== "HEAD") return void send(405, "text/plain", "read only");
		const path = decodeURIComponent(new URL(request.url ?? "/", this.url).pathname);
		if (path === "/") return void send(200, TYPES[".html"], SHELL);
		if (path === "/status") return void send(200, TYPES[".json"], JSON.stringify({ viewers: this.viewers.size }));
		if (path === "/events") {
			const first = await this.summary();
			response.writeHead(200, { ...headers, "Content-Type": "text/event-stream" });
			response.write(`retry: 1000\n${first}`);
			this.viewers.add(response);
			response.on("close", () => this.viewers.delete(response));
			return;
		}
		const [, id, rest] = /^\/p\/([^/]+)\/(.*)$/s.exec(path) ?? [];
		if (!id) throw new Error("not found");
		const page = await this.read(id);
		if (!rest) {
			// a design on its own fills the window
			if (!page.text.trim() && page.files.length === 1 && typeOf(page.files[0]).startsWith("text/html"))
				return void response.writeHead(302, { ...headers, Location: `files/${page.files[0].split("/").map(encodeURIComponent).join("/")}` }).end();
			return void send(200, TYPES[".html"], render(page));
		}
		const root = join(this.dir, id, "files") + sep;
		const file = resolve(this.dir, id, rest);
		if (!file.startsWith(root) || (await realpath(file)) !== join(await realpath(root), file.slice(root.length))) throw new Error("not found");
		const info = await stat(file);
		if (!info.isFile()) throw new Error("not found");
		// players seek with byte ranges
		const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range ?? "");
		let start = 0;
		let end = info.size - 1;
		if (range && (range[1] || range[2])) {
			if (range[1]) { start = Number(range[1]); end = range[2] ? Math.min(Number(range[2]), end) : end; }
			else start = Math.max(0, info.size - Number(range[2]));
			if (start > end) return void response.writeHead(416, { ...headers, "Content-Range": `bytes */${info.size}` }).end();
			response.writeHead(206, { ...headers, "Content-Type": typeOf(file), "Accept-Ranges": "bytes", "Content-Length": end - start + 1, "Content-Range": `bytes ${start}-${end}/${info.size}` });
		} else response.writeHead(200, { ...headers, "Content-Type": typeOf(file), "Accept-Ranges": "bytes", "Content-Length": info.size });
		if (request.method === "HEAD" || info.size === 0) return void response.end();
		const stream = createReadStream(file, { start, end });
		stream.on("error", () => response.destroy());
		response.on("close", () => stream.destroy());
		stream.pipe(response);
	}
}

/** One request to the shared browser's DevTools socket. */
function devtools(socketPath: string, method: string, path: string): Promise<string> {
	return new Promise((done, fail) => {
		const request = http.request({ socketPath, method, path, headers: { Host: "localhost" }, timeout: 5000 }, (response) => {
			let body = "";
			response.setEncoding("utf8").on("data", (text) => { body += text; }).on("end", () => (response.statusCode === 200 ? done(body) : fail(new Error(body))));
		});
		request.on("timeout", () => request.destroy(new Error("the shared browser does not answer"))).on("error", fail).end();
	});
}

/** Open the board in a tab of its own unless one is open; starts the browser like any other agent command. */
export async function openTab(board: Board, cdp: string, browserCommand: string): Promise<void> {
	if (await board.watching()) return;
	await promisify(execFile)(browserCommand, ["--version"], { timeout: 45_000 });
	const all = JSON.parse(await devtools(cdp, "GET", "/json/list")) as { id: string; type: string; url: string }[];
	const tabs = all.filter((tab) => tab.type === "page" && tab.url === board.url);
	for (let i = 0; tabs.length && i < 15; i++) { // a tab from an earlier session connects again within 2 seconds
		await new Promise((done) => setTimeout(done, 200));
		if (await board.watching()) return;
	}
	await devtools(cdp, "PUT", `/json/new?${encodeURIComponent(board.url)}`);
	for (const tab of tabs) await devtools(cdp, "GET", `/json/close/${tab.id}`).catch(() => {});
}

/** A path as the model writes it: relative, ~/…, or with a leading @. */
export const toPath = (cwd: string, text: string) => resolve(cwd, text.replace(/^@/, "").replace(/^~(?=\/|$)/, homedir()));
export const hasSound = (name: string) => /^(audio|video)\//.test(typeOf(name));
