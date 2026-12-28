// node --test tests/confirm.test.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { asks, setAsks } from "../pi/confirm.ts";

test("the switch is kept for the next install and asks when in doubt", (t) => {
	const dir = mkdtempSync(join(tmpdir(), "confirm-"));
	t.after(() => rmSync(dir, { recursive: true }));
	const config = join(dir, "config.json");
	assert.equal(asks(config), true); // no file
	writeFileSync(config, '{"name":"x"}');
	writeFileSync(join(dir, "install.json"), '{"https_port":9443,"pi_confirm":"on"}');
	assert.equal(asks(config), true); // not set
	setAsks(config, false);
	assert.equal(asks(config), false);
	assert.deepEqual(JSON.parse(readFileSync(join(dir, "install.json"), "utf8")), { https_port: 9443, pi_confirm: "off" });
	setAsks(config, true);
	assert.equal(asks(config), true);
	assert.equal(JSON.parse(readFileSync(config, "utf8")).name, "x");
	assert.deepEqual(readdirSync(dir).sort(), ["config.json", "install.json"]);
	writeFileSync(config, "{");
	assert.equal(asks(config), true); // damaged
});
