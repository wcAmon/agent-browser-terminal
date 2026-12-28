// node --test tests/show.test.mjs   (needs `npm ci` in pi/)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { Board } from "../pi/show.ts";

const PORT = 20000 + (process.pid % 20000);
const temp = mkdtempSync(join(tmpdir(), "board-"));
const src = join(temp, "src");
mkdirSync(join(src, "design/.git"), { recursive: true });
writeFileSync(join(src, "a b.png"), "0123456789");
writeFileSync(join(src, "design/index.html"), "<h1>設計</h1>");
writeFileSync(join(src, "design/.git/config"), "x");
symlinkSync("/etc/hostname", join(src, "design/link.txt"));
const first = new Board(join(temp, "show"), PORT);
const second = new Board(join(temp, "show"), PORT);
first.start();
after(() => { first.stop(); second.stop(); rmSync(temp, { recursive: true }); });

function get(path, headers = {}, method = "GET") {
	return new Promise((done, fail) => {
		http.request({ host: "127.0.0.1", port: PORT, path, method, headers: { Host: `localhost:${PORT}`, ...headers }, agent: false }, (r) => {
			let body = "";
			r.setEncoding("utf8").on("data", (t) => { body += t; }).on("end", () => done({ status: r.statusCode, headers: r.headers, body }));
		}).on("error", fail).end();
	});
}

test("a page with text and a file", async () => {
	assert.equal(await first.watching(), 0);
	const page = await first.put("比較 <1>", "**粗體**\n\n| a | b |\n|---|---|\n| 1 | 2 |", [join(src, "a b.png"), join(src, "a b.png")]);
	assert.deepEqual(page.files, ["a b.png", "2-a b.png"]);
	const { body } = await get(`/p/${page.id}/`);
	assert.match(body, /<strong>粗體<\/strong>/);
	assert.match(body, /<table>/);
	assert.ok(!body.includes("比較 <1>"));
	assert.match(body, /src="files\/a%20b\.png"/);
	const part = await get(`/p/${page.id}/files/a%20b.png`, { Range: "bytes=2-4" });
	assert.deepEqual([part.status, part.body, part.headers["content-range"]], [206, "234", "bytes 2-4/10"]);
	assert.equal((await get(`/p/${page.id}/files/a%20b.png`, { Range: "bytes=-3" })).body, "789");
	assert.equal((await get(`/p/${page.id}/files/a%20b.png`, { Range: "bytes=10-" })).status, 416);
});

test("a design folder on its own fills the window, without hidden files or links", async () => {
	const page = await first.put("設計", "", [join(src, "design")]);
	assert.equal((await get(`/p/${page.id}/`)).headers.location, "files/design/index.html");
	assert.match((await get(`/p/${page.id}/files/design/index.html`)).body, /設計/);
	assert.deepEqual(readdirSync(join(temp, "show", page.id, "files/design")), ["index.html"]);
	const again = await first.put("設計 2", "說明", [], page.id);
	assert.equal(again.id, page.id);
	assert.deepEqual((await first.pages()).map((p) => p.title), ["設計 2", "比較 <1>"]);
	await assert.rejects(first.put("x", "", [], "missing"), /no page/);
	await assert.rejects(first.put("x", "", [src]), /index\.html/);
	assert.ok(readdirSync(join(temp, "show")).every((name) => !name.startsWith(".")));
});

test("an html file brings the files it uses, from its own folder only", async () => {
	mkdirSync(join(src, "site/img"), { recursive: true });
	writeFileSync(join(src, "site/home.html"), `<link href='s.css?v=1' rel=stylesheet><img src="img/x%20y.png"><a href="https://a.b/">x</a><img src="../a b.png"><img src=".env"><script type=module>import "./m.js"</script>`);
	writeFileSync(join(src, "site/s.css"), "body{background:url(img/bg.png)}");
	for (const name of ["img/x y.png", "img/bg.png", ".env", "m.js", "unused.txt"]) writeFileSync(join(src, "site", name), "x");
	const page = await first.put("首頁", "", [join(src, "site/home.html")]);
	assert.deepEqual(page.files, ["home/home.html"]);
	assert.deepEqual(readdirSync(join(temp, "show", page.id, "files/home"), { recursive: true }).sort(), ["home.html", "img", "img/bg.png", "img/x y.png", "m.js", "s.css"]);
	rmSync(join(temp, "show", page.id), { recursive: true });
});

test("nothing outside the page's files, no other host names, no writing", async () => {
	const { id } = (await first.pages())[1];
	for (const path of [`/p/${id}/page.json`, `/p/${id}/files/..%2fpage.json`, `/p/${id}/files/..%2f..%2f..%2f..%2fsrc%2fdesign%2findex.html`, "/p/..%2f/x", "/%", "/p/none/"])
		assert.equal((await get(path)).status, 404, path);
	assert.equal((await get("/", { Host: "evil.example" })).status, 403);
	assert.equal((await get("/", {}, "POST")).status, 405);
});

test("open tabs follow what any session adds, and another session takes over", async () => {
	second.start();
	const events = http.get({ host: "127.0.0.1", port: PORT, path: "/events", headers: { Host: `localhost:${PORT}` }, agent: false });
	let seen = "";
	events.on("response", (r) => r.setEncoding("utf8").on("data", (t) => { seen += t; }).on("error", () => {})).on("error", () => {});
	while (!seen) await new Promise((done) => setTimeout(done, 20));
	assert.equal(await second.watching(), 1);
	await second.put("第二個 session", "x", []);
	for (let i = 0; i < 100 && !seen.includes("第二個 session"); i++) await new Promise((done) => setTimeout(done, 20));
	assert.match(seen, /第二個 session/);
	first.stop();
	assert.equal(await second.watching(), 0);
	assert.equal((await get("/")).status, 200);
});
