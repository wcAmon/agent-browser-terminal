/**
 * Whether pi asks the owner before it submits, deletes or uploads in the shared browser: `pi_confirm` in config.json.
 * Set by `install.py install --pi-confirm on|off` and by /browser-confirm in pi. Read again for every action, so a
 * change counts at once in every open pi session.
 */
import { existsSync, readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

/** Anything but a readable "off" means: ask. */
export function asks(config: string): boolean {
	try {
		return JSON.parse(readFileSync(config, "utf8")).pi_confirm !== "off";
	} catch {
		return true;
	}
}

export function setAsks(config: string, on: boolean): void {
	// install.json holds the choices that the next install.py run keeps
	for (const file of [join(dirname(config), "install.json"), config]) {
		if (!existsSync(file)) continue;
		const draft = `${file}.${process.pid}`;
		writeFileSync(draft, `${JSON.stringify({ ...JSON.parse(readFileSync(file, "utf8")), pi_confirm: on ? "on" : "off" }, null, 2)}\n`, { mode: statSync(file).mode });
		renameSync(draft, file);
	}
}
