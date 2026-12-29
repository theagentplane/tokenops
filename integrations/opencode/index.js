// TokenOps for opencode: /tokenops-doctor, /tokenops-saver and /tokenops-prices, and saver mode
// (resume guard, smart RTK). All the logic is in Python (scripts/); this file only forwards
// opencode's plugin hooks to it and turns the answers into opencode's own moves. Every hook fails
// open: no Python, an error or a timeout leaves opencode exactly as it would be without TokenOps.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CLI = path.join(HERE, "scripts", "tokenops_cli.py");
const HOOK = path.join(HERE, "scripts", "tokenops_hook.py");
const COMMANDS = {
  "tokenops-doctor": "Why am I hitting my limit? Where your opencode tokens go and what to change. Optional: days (default 7).",
  "tokenops-saver": "Saver mode: hold the first message after the cache expires, compact shell output (on | off | status | set <saver> on|off|ab | cap <$> [session|day|week] | cap +<$> | trim | mcp [restore <name>|all]).",
  "tokenops-saver-eval": "What each saver saved or cost you, and which to turn off.",
  "tokenops-send-diagnostics": "Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard).",
  "tokenops-prices": "How old TokenOps' prices are, and refresh them (status | refresh | auto on | auto off).",
};

const DEBUG = process.env.TOKENOPS_DEBUG ? path.join(os.homedir(), ".tokenops", "opencode-plugin.log") : "";
function debug(...args) {
  if (!DEBUG) return;
  const line = args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(" ");
  try { fs.appendFileSync(DEBUG, `${new Date().toISOString()} ${line}\n`); } catch {}
}

let python; // [command, ...args] of a working Python 3, found once
function findPython() {
  if (python !== undefined) return python;
  const candidates = process.platform === "win32"
    ? [["py", "-3"], ["python"], ["python3"]]
    : [["python3"], ["python"]];
  python = null;
  for (const [cmd, ...pre] of candidates) {
    const r = spawnSync(cmd, [...pre, "-c", "import sys; print(sys.version_info >= (3, 9))"], {
      encoding: "utf8", windowsHide: true, timeout: 10000,
    });
    if (!r.error && r.status === 0 && r.stdout.trim() === "True") { python = [cmd, ...pre]; break; }
  }
  return python;
}

function runPython(script, args, input, timeoutMs, env = {}) {
  const py = findPython();
  if (!py) return Promise.resolve({ code: 9009, out: "" });
  return new Promise((resolve) => {
    let out = "";
    let done = false;
    const finish = (code) => { if (!done) { done = true; resolve({ code, out }); } };
    const child = spawn(py[0], [...py.slice(1), script, ...args], {
      windowsHide: true, env: { ...process.env, PYTHONIOENCODING: "utf-8", NO_COLOR: "1", ...env },
    });
    const timer = setTimeout(() => { child.kill(); finish(124); }, timeoutMs);
    child.stdout.on("data", (d) => { out += d; });
    child.stderr.on("data", (d) => { out += d; });
    child.on("error", () => { clearTimeout(timer); finish(9009); });
    child.on("close", (code) => { clearTimeout(timer); finish(code ?? 0); });
    child.stdin.on("error", () => {});
    child.stdin.end(input || "");
  });
}

async function hook(event, payload, timeoutMs = 10000) {
  try {
    const { out } = await runPython(HOOK, [event], JSON.stringify(payload), timeoutMs);
    return out.trim() ? JSON.parse(out) : null;
  } catch {
    return null;
  }
}

// Saver mode's switch, read before any hook starts Python, so with it off TokenOps costs nothing.
function config() {
  const dir = process.env.TOKENOPS_DATA || path.join(os.homedir(), ".tokenops", "opencode");
  try { return JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8")) || {}; }
  catch { return {}; }
}
const saverOn = () => config().saver === true;
// A spend cap is set, so every tool call is checked, not only the shell's.
const capped = () => { const c = config(); return c.saver === true && !!(c.caps || c.cap); };

// A diagnostics window the user started has ended, and they were not told yet (send-diagnostics).
function diagnosticsReady() {
  const dir = process.env.TOKENOPS_DATA || path.join(os.homedir(), ".tokenops", "opencode");
  try {
    const w = JSON.parse(fs.readFileSync(path.join(dir, "diagnostics.json"), "utf8"));
    return !w.told && Date.now() / 1000 >= w.end;
  } catch {
    return false;
  }
}

function splitArgs(s) {
  return (s || "").match(/"[^"]*"|\S+/g)?.map((a) => a.replace(/^"|"$/g, "")) ?? [];
}

export const TokenOps = async ({ client, directory }) => {
  // Sessions whose current prompt TokenOps answered itself, so it must not reach the model:
  // session id -> whether the abort was sent yet.
  const stop = new Map();

  async function abort(sessionID) {
    stop.set(sessionID, true);
    const r = await client.session.abort({ path: { id: sessionID } }).catch((e) => ({ error: String(e) }));
    debug("abort", sessionID, r?.data ?? r?.error ?? null);
  }

  async function show(sessionID, text) {
    await client.session.prompt({
      path: { id: sessionID },
      body: { noReply: true, parts: [{ type: "text", text }] },
    });
  }

  return {
    config: async (cfg) => {
      cfg.command = cfg.command || {};
      for (const [name, description] of Object.entries(COMMANDS)) {
        cfg.command[name] ??= { description, template: `TokenOps command: ${name} $ARGUMENTS` };
      }
    },

    "command.execute.before": async (input, output) => {
      if (!(input.command in COMMANDS)) return;
      const sub = input.command.replace(/^tokenops-/, "");
      const args = [sub, ...splitArgs(input.arguments), ...(sub === "doctor" ? ["--format", "markdown"] : [])];
      const { code, out } = await runPython(CLI, args, "", 120000, {
        TOKENOPS_SESSION: input.sessionID, TOKENOPS_PROJECT: directory,
      });
      const body = code === 9009
        ? "TokenOps needs Python 3.9 or newer: https://www.python.org/downloads/"
        : out.replace(/\r\n/g, "\n").trimEnd() || "TokenOps: no output.";
      output.parts.length = 0;
      try {
        await show(input.sessionID, `TokenOps ${sub}\n\n${body}`);
        stop.set(input.sessionID, false);
        debug("shown", input.command, input.sessionID);
      } catch (e) {
        debug("show failed", String(e));
        // Could not show it on its own: let the model repeat it instead (one cheap call).
        output.parts.push({ type: "text", text: `Show this TokenOps report to the user exactly as written. It is Markdown: do not put it in a code block, and add nothing after it.\n\n${body}` });
      }
    },

    "chat.message": async (input, output) => {
      const text = (output.parts || []).filter((p) => p.type === "text").map((p) => p.text).join("\n");
      if (stop.has(input.sessionID)) {
        debug("chat.message in a stopped session", input.sessionID, text.length);
        return; // the command's own (emptied) prompt: stopped just before the model call below
      }
      if (text.startsWith("TokenOps") || !saverOn()) return;
      const answer = await hook("Prompt", { session_id: input.sessionID, prompt: text, cwd: directory });
      if (answer?.block) {
        output.parts.length = 0;
        output.parts.push({ type: "text", text: answer.block });
        stop.set(input.sessionID, false);
      }
    },

    // Runs just before the request to the model: the loop has started, so an abort stops it here.
    "experimental.chat.messages.transform": async (input, output) => {
      const sid = input?.sessionID || output?.messages?.at?.(-1)?.info?.sessionID;
      debug("transform", Object.keys(input || {}), Object.keys(output || {}), sid, sid && stop.get(sid));
      if (sid && stop.has(sid)) await abort(sid);
    },

    "tool.execute.before": async (input, output) => {
      if (input.tool === "bash" ? !saverOn() : !capped()) return;
      const answer = await hook("BeforeTool", {
        session_id: input.sessionID, tool_name: input.tool, tool_input: output.args, cwd: directory,
      });
      if (answer?.refuse) throw new Error(answer.refuse); // opencode gives the model the message
      if (answer?.tool_input && output.args) Object.assign(output.args, answer.tool_input);
    },

    "tool.execute.after": async (input, output) => {
      if (!saverOn() || typeof output.output !== "string") return;
      const answer = await hook("AfterTool", {
        session_id: input.sessionID, tool_name: input.tool, tool_input: input.args,
        tool_output: output.output,
      });
      if (typeof answer?.output === "string") output.output = answer.output;
      if (answer?.context) output.output += `\n\n${answer.context}`;
      if (answer?.stop) {
        output.output += `\n\n${answer.stop}`;
        stop.set(input.sessionID, false);
        setTimeout(() => abort(input.sessionID), 0);
      }
    },

    // Backup for the transform hook: abort a model call that started anyway. Done once idle.
    event: async ({ event }) => {
      const sid = event.properties?.sessionID || event.properties?.info?.sessionID;
      if (sid && stop.has(sid)) {
        debug("event", event.type, sid, stop.get(sid));
        if (event.type === "session.idle") { if (stop.get(sid)) stop.delete(sid); }
        else if (event.type === "message.updated" && event.properties?.info?.role === "assistant") await abort(sid);
      }
      if (event.type === "session.created" && (saverOn() || diagnosticsReady())) {
        const answer = await hook("SessionStart", { session_id: event.properties?.info?.id || event.properties?.sessionID, cwd: directory });
        if (answer?.message) await client.tui?.showToast({ body: { message: answer.message, variant: "info" } }).catch(() => {});
      }
    },
  };
};
