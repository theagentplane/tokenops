// Run TokenOps' Python scripts from Qwen Code, which always has Node: find Python 3 and pass
// stdin, stdout and the exit code through. Hooks fail open: no Python means no output, exit 0.
const { spawnSync } = require("node:child_process");
const path = require("node:path");

const [kind, ...args] = process.argv.slice(2);
// Saver hooks run on every tool call; with saver mode off they do nothing, so skip starting Python.
// UserPromptSubmit always runs: it answers the /tokenops:* commands.
if (kind === "hook" && args[0] !== "UserPromptSubmit") {
  const fs = require("node:fs");
  const os = require("node:os");
  const data = process.env.TOKENOPS_DATA || path.join(os.homedir(), ".tokenops", "qwen-code");
  let on = false;
  try {
    on = JSON.parse(fs.readFileSync(path.join(data, "config.json"), "utf8")).saver === true;
  } catch {}
  if (!on) process.exit(0);
}
const script = path.join(__dirname, "..", "scripts", kind === "hook" ? "tokenops_hook.py" : "tokenops_cli.py");
const candidates = process.platform === "win32" ? [["python"], ["py", "-3"], ["python3"]] : [["python3"], ["python"]];
for (const [cmd, ...pre] of candidates) {
  const r = spawnSync(cmd, [...pre, script, ...args], { stdio: "inherit", windowsHide: true });
  if (!r.error && r.status !== 9009) process.exit(kind === "hook" ? 0 : r.status ?? 0);
}
if (kind !== "hook") console.log("TokenOps needs Python 3.9 or newer on PATH.");
process.exit(0);
