/**
 * What pi may do with `agent_browser` in the browser that is logged in as the owner:
 *   allow   reading, navigating, filling in drafts
 *   ask     anything that may submit, change or delete data: buttons and links with such names, elements whose
 *           name is unknown, Enter, accepting a page dialog, uploading (done without asking while confirm.ts says so)
 *   refuse  scripts, cookies, storage, credentials, network tampering, other browsers, unknown commands and flags
 *
 * Names come from the snapshots pi has seen. This catches mistakes; it is not a security boundary (names can be
 * misleading, and pi has a shell).
 */
import { basename } from "node:path";

export const RISKY = new RegExp(
	"送出|提交|送審|送件|確認|確定|刪除|移除|作廢|撤回|撤銷|儲存|存檔|暫存|新增|更新|修改|變更|核准|核可|退回|駁回|同意|簽核|簽署|申請|報名|選課|退選|取消|" +
		"發佈|發布|發送|傳送|寄出|上傳|付款|繳費|登出|" +
		"\\b(submit|send|save|delete|remove|confirm|approve|reject|agree|accept|sign|post|publish|upload|pay|apply|withdraw|update|create|add|register|enroll|cancel|log ?out|ok|yes)\\b",
	"i",
);

/** Free to use; the value lists the allowed subcommands, if the command has any that are not. */
const FREE: Record<string, readonly string[] | true> = {
	open: true, goto: true, navigate: true, read: true, back: true, forward: true, reload: true, snapshot: true, screenshot: true, pdf: true,
	scroll: true, scrollintoview: true, wait: true, hover: true, focus: true, select: true, check: true, uncheck: true, drag: true,
	is: true, highlight: true, console: true, errors: true, close: true,
	get: ["text", "html", "value", "attr", "title", "url", "count", "box", "styles"],
	tab: true, // tab, tab list, tab new [url], tab close, tab t1
	frame: true,
	mouse: ["move", "wheel"],
	dialog: ["status", "dismiss"],
};
const CLICKS = new Set(["click", "dblclick", "tap", "download"]);
const VALUE_FLAGS = new Set([
	"-d", "--depth", "-s", "--selector", "--timeout", "--load", "--url", "--text", "--state", "--filter", "--name", "--max-output", "--by",
	"--screenshot-format", "--screenshot-quality", "--threshold", "--button", "--label",
]);
const BOOL_FLAGS = new Set([
	"-i", "--interactive", "-u", "--urls", "-c", "--compact", "--delta", "--full", "-f", "--annotate", "--if-changed", "--exact", "--new-tab", "--clear",
	"--observe", "--content-boundaries", "--bail", "--omit-command", "--json", "--help", "-h",
]);

export type Verdict = { kind: "allow" } | { kind: "ask"; what: string } | { kind: "refuse"; why: string };
const allow: Verdict = { kind: "allow" };
const ask = (what: string): Verdict => ({ kind: "ask", what });
const refuse = (why: string): Verdict => ({ kind: "refuse", why });
const quote = (text: string) => `「${text.length > 80 ? `${text.slice(0, 80)}…` : text}」`;

/** Remember element names from snapshot text: `- button "送出" [level=1, ref=e5]`, plain or inside a JSON string. */
export function collectNames(text: string, names: Map<string, string>): void {
	const plain = text.replace(/\\n/g, "\n").replace(/\\"/g, '"').replace(/"snapshot": "/g, "\n");
	for (const m of plain.matchAll(/^\s*- (.*?)\s*\[(?:[^\]]*[\s,])?ref=(\w+)[^\]]*\]/gm)) names.set(m[2], m[1].trim());
}

function split(args: readonly string[]): { words: string[]; flags: Map<string, string>; bad?: string } {
	const words: string[] = [];
	const flags = new Map<string, string>();
	for (let i = 0; i < args.length; i++) {
		const arg = args[i];
		if (!/^--?[a-z]/i.test(arg)) words.push(arg);
		else if (VALUE_FLAGS.has(arg)) flags.set(arg, args[++i] ?? "");
		else if (BOOL_FLAGS.has(arg)) flags.set(arg, "");
		// `fill @e1 --foo`: text to type may start with a dash
		else if ((words[0] === "fill" || words[0] === "type") && words.length >= 2) words.push(arg);
		else return { words, flags, bad: arg };
	}
	return { words, flags };
}

function judgeClick(action: string, target: string, names: ReadonlyMap<string, string>): Verdict {
	const verb = action === "download" ? "下載" : "點擊";
	const name = names.get(target.replace(/^@|^ref=/, ""));
	if (name === undefined) return ask(`${verb}：${quote(target)}（不在最近的 snapshot 裡，不知道是什麼）`);
	if (/^button\b/.test(name) && !/"[^"]+"/.test(name)) return ask(`${verb}：沒有名稱的按鈕（${target}）`);
	return RISKY.test(name) ? ask(`${verb}：${name}`) : allow;
}

function judgeType(target: string, text: string, names: ReadonlyMap<string, string>): Verdict {
	const where = names.get(target.replace(/^@/, "")) ?? target;
	return /[\r\n]/.test(text) ? ask(`輸入${quote(text)}（含換行，可能會送出）：${where}`) : allow;
}

function judgeFind(words: readonly string[], flags: ReadonlyMap<string, string>, names: ReadonlyMap<string, string>): Verdict {
	const nth = words[1] === "nth";
	const value = words[nth ? 3 : 2] ?? "";
	const action = words[nth ? 4 : 3] ?? "click";
	if (action === "fill" || action === "type") return judgeType(value, words.slice(nth ? 5 : 4).join(" "), names);
	if (action !== "click") return ["hover", "focus", "check", "uncheck", "text"].includes(action) ? allow : refuse(`find … ${action} 不開放`);
	const name = words[1] === "role" ? flags.get("--name") : ["text", "label", "alt", "title", "placeholder"].includes(words[1]) ? value : undefined;
	if (!name) return ask(`點擊：${words.slice(1).join(" ")}（不知道是什麼）`);
	// a partial name may match a longer one: "送" finds "送出"
	const matches = [name, ...[...names.values()].filter((n) => n.toLowerCase().includes(name.toLowerCase()))];
	const risky = matches.find((n) => RISKY.test(n));
	return risky ? ask(`點擊：${risky}`) : allow;
}

export function judgeCommand(args: readonly string[], names: ReadonlyMap<string, string>): Verdict {
	const { words, flags, bad } = split(args);
	if (bad) return refuse(`不開放的選項 ${bad}`);
	if (flags.has("--help") || flags.has("-h")) return allow;
	const [command, second = "", ...rest] = words;
	if (!command) return refuse("缺少指令");
	if (args[0] !== command) return refuse("指令要放在選項前面");
	if (flags.has("--state") && command !== "wait") return refuse("不開放的選項 --state");
	if (CLICKS.has(command)) return judgeClick(command, second, names);
	if (command === "fill" || command === "type") return judgeType(second, rest.join(" "), names);
	if (command === "find") return judgeFind(words, flags, names);
	if (command === "press" || command === "key") {
		return /enter|return|space|^ $|[\r\n]/i.test(second) ? ask(`按下 ${second.trim() || "空白鍵"}（可能會送出表單）`) : allow;
	}
	if (command === "keyboard") return ["type", "inserttext"].includes(second) ? judgeType("目前的欄位", rest.join(" "), names) : refuse(`keyboard ${second} 不開放`);
	if (command === "mouse" && (second === "down" || second === "up")) return ask("在畫面座標上按滑鼠（不知道會點到什麼）");
	if (command === "dialog" && second === "accept") return ask("在網頁的對話框按「確定」");
	if (command === "upload") return ask(`上傳檔案：${rest.join("、")}`);
	const free = Object.hasOwn(FREE, command) ? FREE[command] : undefined;
	if (free === undefined) return refuse(`${command} 不開放`);
	if (free !== true && !free.includes(second)) return refuse(`${command} ${second} 不開放`);
	for (const word of words.slice(1)) {
		if (/^(?!https?:)[a-z][a-z+.-]*:(?!\d)/i.test(word) && ["open", "goto", "navigate", "read", "tab"].includes(command)) return refuse(`只能開 http(s) 網址：${word}`);
	}
	return allow;
}

export interface BrowserInput {
	args: string[];
	stdin?: string;
	sessionMode?: string;
	profile?: string;
}

/** Screenshots, PDFs and downloads can only be written to the shared folder; keep the file name, fix the folder. */
function fixPaths(args: string[], files: string): void {
	const at = args[0] === "screenshot" ? args.findIndex((a, i) => i > 0 && /\.(png|jpe?g|webp)$/i.test(a)) : args[0] === "pdf" ? 1 : args[0] === "download" ? 2 : -1;
	if (at > 0 && args[at] && !args[at].startsWith("-")) args[at] = `${files}/${basename(args[at])}`;
}

/** Judge one tool call. Output paths in `input` are corrected in place. */
export function judge(input: BrowserInput, names: ReadonlyMap<string, string>, files: string): Verdict {
	if (input.sessionMode === "fresh" || input.profile) return refuse("只有一個共用瀏覽器；不要用 sessionMode 或 profile");
	const args = Array.isArray(input.args) ? input.args.map(String) : [];
	if (args[0] === "batch") {
		const { words, bad } = split(args);
		if (bad) return refuse(`不開放的選項 ${bad}`);
		let commands: unknown;
		try { commands = JSON.parse(input.stdin ?? ""); } catch { commands = undefined; }
		if (words.length > 1 || !Array.isArray(commands) || !commands.every((c) => Array.isArray(c) && c.every((a) => typeof a === "string")))
			return refuse('batch 的指令要放在 stdin，格式是 [["open","https://…"],["snapshot","-i"]]');
		const asks: string[] = [];
		for (const command of commands as string[][]) {
			if (command[0] === "batch") return refuse("batch 裡面不能再放 batch");
			fixPaths(command, files);
			const verdict = judgeCommand(command, names);
			if (verdict.kind === "refuse") return verdict;
			if (verdict.kind === "ask") asks.push(verdict.what);
		}
		input.stdin = JSON.stringify(commands);
		return asks.length ? ask(asks.join("\n")) : allow;
	}
	const verdict = judgeCommand(args, names);
	if (verdict.kind !== "refuse") { fixPaths(args, files); input.args = args; }
	return verdict;
}
