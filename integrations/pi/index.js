// TokenOps for Pi: /tokenops-doctor and /tokenops-prices. The logic is in Python (scripts/); this
// file runs it and shows the report as a session entry, which Pi never sends to the model.
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CLI = path.join(path.dirname(fileURLToPath(import.meta.url)), "scripts", "tokenops_cli.py");
const ENTRY = "tokenops-report";
const NO_PYTHON = "TokenOps needs Python 3.9 or newer: https://www.python.org/downloads/";
const PYTHONS = process.platform === "win32"
  ? [["py", "-3"], ["python"], ["python3"]]
  : [["python3"], ["python"]];

function run([cmd, ...pre], args) {
  return new Promise((resolve) => {
    let out = "";
    const child = spawn(cmd, [...pre, CLI, ...args], {
      windowsHide: true,
      timeout: 120000,
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, PYTHONIOENCODING: "utf-8", NO_COLOR: "1" },
    });
    child.stdout.on("data", (d) => { out += d; });
    child.stderr.on("data", (d) => { out += d; });
    child.on("error", () => resolve(null));
    // 9009 and 49 are Windows' answers when "python" is only the Microsoft Store alias.
    child.on("close", (code) => resolve(code === 9009 || code === 49 ? null : out));
  });
}

async function report(args) {
  for (const python of PYTHONS) {
    const out = await run(python, args);
    if (out !== null) return out.replace(/\r\n/g, "\n").trimEnd() || "TokenOps: no output.";
  }
  return NO_PYTHON;
}

const words = (s) => (s || "").match(/"[^"]*"|\S+/g)?.map((a) => a.replace(/^"|"$/g, "")) ?? [];

export default function tokenops(pi) {
  pi.registerEntryRenderer(ENTRY, (entry) => ({
    render: (width) => String(entry.data?.text ?? "").split("\n").map((line) => line.slice(0, width)),
    invalidate() {},
  }));

  const command = (name, description, extra = []) =>
    pi.registerCommand(`tokenops-${name}`, {
      description,
      handler: async (args, ctx) => {
        const text = await report([name, ...words(args), ...extra]);
        if (ctx.hasUI) pi.appendEntry(ENTRY, { text });
        else console.log(text);
      },
    });

  command(
    "doctor",
    "Why am I hitting my limit? Where your Pi tokens go and what to change. Optional: days (default 7).",
    ["--color", "never"],
  );
  command("prices", "How old TokenOps' prices are, and refresh them (status | refresh | auto on | auto off).");
}
