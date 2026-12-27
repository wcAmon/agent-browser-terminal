// node --test tests/browser-policy.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { collectNames, judge } from "../pi/policy.ts";

const names = new Map();
collectNames('- heading "請假" [level=1, ref=e1]\n  - button "送出" [ref=e2]\n- link "下一頁" [ref=e3]\n- textbox "事由" [required, ref=e4]: 舊內容\n- button [ref=e5]\n- button "查詢" [disabled, ref=e6]', names);
const run = (args, extra = {}) => { const input = { args, ...extra }; return { ...judge(input, names, "/files"), input }; };

test("names come from snapshots", () => {
	assert.equal(names.get("e1"), 'heading "請假"');
	assert.equal(names.get("e4"), 'textbox "事由"');
	assert.equal(names.size, 6);
	const fromJson = new Map(); // the form in which pi-agent-browser-native returns a snapshot
	collectNames(JSON.stringify({ origin: "http://a.b/", snapshot: '- heading "請假" [level=1, ref=e1]\n  - button "送出" [ref=e2]' }, null, 2), fromJson);
	assert.deepEqual([...fromJson], [["e1", 'heading "請假"'], ["e2", 'button "送出"']]);
});

for (const args of [["open", "https://a.b/c?d=javascript:1"], ["open", "example.com"], ["open", "a.b:8080/x"], ["snapshot", "-i"], ["snapshot", "-i", "-c", "-d", "3"], ["click", "@e3"], ["click", "e3"],
	["click", "@e6"], ["fill", "@e4", "--- 草稿"], ["type", "@e4", "刪除"], ["select", "@e4", "確定"], ["get", "text", "@e2"], ["tab"], ["tab", "new", "https://a.b"], ["tab", "t2"],
	["press", "Tab"], ["dialog", "status"], ["dialog", "dismiss"], ["wait", "--text", "送出"], ["wait", "--state", "hidden", "@e2"], ["scroll", "down", "300"], ["mouse", "move", "-1", "2"],
	["find", "role", "link", "click", "--name", "下一頁"], ["find", "label", "事由", "fill", "x"], ["click", "--help"], ["close"], ["read"]])
	test(`allow ${args.join(" ")}`, () => assert.deepEqual(run(args).kind, "allow", run(args).why ?? run(args).what));

for (const args of [["click", "@e2"], ["click", "ref=e2"], ["dblclick", "@e2"], ["click", "@e5"], ["click", "@e99"], ["click", "#btn"], ["click", "text=下一頁"], ["press", "Enter"], ["press", "Control+Enter"],
	["press", "Space"], ["fill", "@e4", "a\n"], ["keyboard", "type", "a\n"], ["dialog", "accept"], ["upload", "@e4", "/files/a.pdf"], ["mouse", "down"], ["download", "@e2", "x.pdf"],
	["find", "role", "button", "click", "--name", "送出"], ["find", "role", "button", "click"], ["find", "text", "送", "click"], ["find", "text", "送出"], ["find", "first", "button", "click"], ["find", "nth", "2", "button", "click"]])
	test(`ask ${args.join(" ")}`, () => assert.equal(run(args).kind, "ask"));

for (const args of [["eval", "1"], ["cookies"], ["storage", "local"], ["state", "save", "x"], ["network", "requests"], ["auth", "login", "x"], ["connect", "9222"], ["get", "cdp-url"], ["set", "offline"],
	["--session", "x", "open", "https://a.b"], ["open", "https://a.b", "--cdp", "1"], ["open", "https://a.b", "--profile", "x"], ["--headed", "open", "a.b"], ["open", "file:///etc/passwd"], ["open", "javascript:alert(1)"],
	["tab", "new", "chrome://settings"], ["open", "x", "--state", "s.json"], ["wait", "--fn", "x()"], ["close", "--all"], ["keyboard", "down", "a"], ["constructor"], ["-i", "snapshot"], ["clipboard", "read"], [], ["batch", "click @e2"]])
	test(`refuse ${args.join(" ")}`, () => assert.equal(run(args).kind, "refuse"));

test("other browsers are refused", () => {
	assert.equal(run(["open", "https://a.b"], { sessionMode: "fresh" }).kind, "refuse");
	assert.equal(run(["open", "https://a.b"], { profile: "work" }).kind, "refuse");
});

test("batch is judged command by command", () => {
	const batch = (commands) => run(["batch", "--bail"], { stdin: JSON.stringify(commands) });
	assert.equal(batch([["open", "https://a.b"], ["snapshot", "-i"]]).kind, "allow");
	assert.equal(batch([["click", "@e3"], ["click", "@e2"], ["press", "Enter"]]).what.split("\n").length, 2);
	assert.equal(batch([["click", "@e3"], ["eval", "1"]]).kind, "refuse");
	assert.equal(batch([["batch"]]).kind, "refuse");
	assert.equal(batch(["click @e2"]).kind, "refuse");
	assert.equal(run(["batch"], { stdin: "nonsense" }).kind, "refuse");
	assert.deepEqual(JSON.parse(batch([["screenshot", "../x.png"]]).input.stdin), [["screenshot", "/files/x.png"]]);
});

test("files are written to the shared folder", () => {
	assert.deepEqual(run(["screenshot", "/home/me/a.png", "--full"]).input.args, ["screenshot", "/files/a.png", "--full"]);
	assert.deepEqual(run(["screenshot", "@e3", "a.png"]).input.args, ["screenshot", "@e3", "/files/a.png"]);
	assert.deepEqual(run(["screenshot"]).input.args, ["screenshot"]);
	assert.deepEqual(run(["pdf", "a.pdf"]).input.args, ["pdf", "/files/a.pdf"]);
});
