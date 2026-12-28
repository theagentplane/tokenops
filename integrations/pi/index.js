// TokenOps for Pi: /tokenops-doctor, /tokenops-saver, /tokenops-prices and others, and saver mode. The
// logic is in Python (scripts/); this file forwards Pi's events to it and applies the answers. Reports are
// session entries, which Pi never sends to the model. Every event fails open: no Python, an error or
// a timeout leaves Pi exactly as it would be without TokenOps.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPTS = path.join(path.dirname(fileURLToPath(import.meta.url)), "scripts");
const ENTRY = "tokenops-report";
const NO_PYTHON = "TokenOps needs Python 3.9 or newer: https://www.python.org/downloads/";
const PYTHONS = process.platform === "win32"
  ? [["py", "-3"], ["python"], ["python3"]]
  : [["python3"], ["python"]];
let working; // the first of PYTHONS that ran

function start([cmd, ...pre], script, args, input, timeout, env) {
  return new Promise((resolve) => {
    let out = "";
    let err = "";
    const child = spawn(cmd, [...pre, path.join(SCRIPTS, script), ...args], {
      windowsHide: true,
      timeout,
      env: { ...process.env, PYTHONIOENCODING: "utf-8", NO_COLOR: "1", ...env },
    });
    child.stdout.setEncoding("utf8").on("data", (d) => { out += d; });
    child.stderr.setEncoding("utf8").on("data", (d) => { err += d; });
    child.on("error", () => resolve(null));
    // 9009 and 49 are Windows' answers when "python" is only the Microsoft Store alias.
    child.on("close", (code) => resolve(code === 9009 || code === 49 ? null : { out, err }));
    child.stdin.on("error", () => {});
    child.stdin.end(input);
  });
}

async function run(script, args, input = "", timeout = 120000, env = {}) {
  for (const python of working ? [working] : PYTHONS) {
    const r = await start(python, script, args, input, timeout, env);
    if (r) {
      working = python;
      return r;
    }
  }
  return null;
}

async function report(args, ctx) {
  const env = { TOKENOPS_SESSION: ctx.sessionManager.getSessionId(), TOKENOPS_PROJECT: ctx.cwd ?? process.cwd() };
  const r = await run("tokenops_cli.py", args, "", 120000, env);
  if (!r) return NO_PYTHON;
  return (r.out + r.err).replace(/\r\n/g, "\n").trimEnd() || "TokenOps: no output.";
}

// Saver mode's switch, read before any event starts Python, so with it off TokenOps costs nothing.
function config() {
  const dir = process.env.TOKENOPS_DATA || path.join(os.homedir(), ".tokenops", "pi");
  try {
    return JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8")) || {};
  } catch {
    return {};
  }
}
const saverOn = () => config().saver === true;
// A spend cap is set, so every tool call is checked, not only the shell's.
const capped = () => Boolean(config().caps || config().cap);

// A diagnostics window the user started has ended, and they were not told yet (send-diagnostics).
function diagnosticsReady() {
  const dir = process.env.TOKENOPS_DATA || path.join(os.homedir(), ".tokenops", "pi");
  try {
    const w = JSON.parse(fs.readFileSync(path.join(dir, "diagnostics.json"), "utf8"));
    return !w.told && Date.now() / 1000 >= w.end;
  } catch {
    return false;
  }
}

async function ask(event, ctx, payload = {}, always = false) {
  if (!saverOn() && !always) return null;
  try {
    const body = {
      session_id: ctx.sessionManager.getSessionId(),
      session_file: ctx.sessionManager.getSessionFile() ?? "",
      cwd: ctx.cwd ?? process.cwd(),
      ...payload,
    };
    const r = await run("tokenops_hook.py", [event], JSON.stringify(body), 10000);
    return r?.out.trim() ? JSON.parse(r.out) : null;
  } catch {
    return null;
  }
}

const words = (s) => (s || "").match(/"[^"]*"|\S+/g)?.map((a) => a.replace(/^"|"$/g, "")) ?? [];

export default function tokenops(pi) {
  pi.registerEntryRenderer(ENTRY, (entry) => ({
    render: (width) => String(entry.data?.text ?? "").split("\n").map((line) => line.slice(0, width)),
    invalidate() {},
  }));

  const show = (text, ctx) => {
    if (ctx.hasUI) pi.appendEntry(ENTRY, { text });
    else console.log(text);
  };

  const command = (name, description, extra = []) =>
    pi.registerCommand(`tokenops-${name}`, {
      description,
      handler: async (args, ctx) => show(await report([name, ...words(args), ...extra], ctx), ctx),
    });

  command(
    "doctor",
    "Why am I hitting my limit? Where your Pi tokens go and what to change. Optional: days (default 7).",
    ["--format", "text"],
  );
  command("saver", "Saver mode: make your limit last longer (on | off | status | set <saver> on|off|ab | cap <$> [session|day|week] | cap +<$> | trim <tokens>).");
  command("saver-eval", "What each saver saved or cost you, and which to turn off.");
  command("send-diagnostics", "Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard).");
  command("prices", "How old TokenOps' prices are, and refresh them (status | refresh | auto on | auto off).");

  pi.on("session_start", async (_event, ctx) => {
    const answer = await ask("SessionStart", ctx, {}, diagnosticsReady());
    if (answer?.message) show(answer.message, ctx);
  });

  pi.on("input", async (event, ctx) => {
    // Only a new prompt: steering a running turn, or text another extension sends, is never held.
    if (event.streamingBehavior || event.source === "extension") return undefined;
    const answer = await ask("Prompt", ctx, { prompt: event.text });
    if (!answer?.block) return undefined;
    show(answer.block, ctx);
    return { action: "handled" };
  });

  pi.on("tool_call", async (event, ctx) => {
    // A call made by another tool (codemode) keeps its command: its script reads the raw output.
    const shell = !event.parentToolCallId && ["bash", "powershell"].includes(event.toolName);
    if (!shell && !capped()) return undefined;
    const answer = await ask("BeforeTool", ctx, { tool_name: event.toolName, tool_input: event.input });
    if (answer?.refuse) return { block: true, reason: answer.refuse };
    if (shell && answer?.command) event.input.command = answer.command;
    return undefined;
  });

  pi.on("tool_result", async (event, ctx) => {
    if (event.parentToolCallId || !event.content.every((c) => c.type === "text")) return undefined;
    const answer = await ask("AfterTool", ctx, {
      tool_name: event.toolName,
      tool_input: event.input,
      tool_output: event.content.map((c) => c.text).join("\n"),
    });
    if (!answer) return undefined;
    if (answer.stop) ctx.abort();
    const content = answer.output !== undefined ? [{ type: "text", text: answer.output }] : [...event.content];
    for (const text of [answer.context, answer.stop]) if (text) content.push({ type: "text", text });
    // Replacing content alone would drop structured content; keep it unless the text was trimmed.
    return answer.output === undefined && event.structuredContent !== undefined
      ? { content, structuredContent: event.structuredContent }
      : { content };
  });
}
