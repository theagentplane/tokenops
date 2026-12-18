"""A scripted model on localhost, so a real coding agent can be driven without a provider.

It speaks the OpenAI chat, OpenAI responses, Anthropic messages and Gemini APIs. When the newest
user prompt contains ``LIVETEST`` it asks for the commands in ``plan`` one by one through the agent's
own shell tool, then answers ``done``; anything else gets ``ok``. ``seen`` holds, per request, the
prompts and the tool results the model was sent: what the hooks really changed.

Run alone: ``python tests/agent_live/fake_model.py PORT LOG COMMAND...``.
"""

from __future__ import annotations

import json
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARK = "LIVETEST"
SHELLS = ("Bash", "bash", "powershell", "run_shell_command", "shell_command", "exec_command")
SHELLS += ("shell", "unified_exec", "local_shell")


def _text(x) -> str:
    """Every piece of text in a content value, whatever the API calls it."""
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return "\n".join(filter(None, map(_text, x)))
    if isinstance(x, dict):
        return "\n".join(
            filter(
                None, (_text(x.get(k)) for k in ("text", "content", "output", "error", "response"))
            )
        )
    return ""


def turns(body: dict) -> list[tuple[str, str]]:
    """The conversation as ("user" | "tool", text), from any of the APIs."""
    out: list[tuple[str, str]] = []
    rows = body.get("messages") or body.get("input") or body.get("contents") or []
    for m in [{"role": "user", "content": rows}] if isinstance(rows, str) else rows:
        content = m.get("content", m.get("parts"))
        if m.get("role") == "tool" or str(m.get("type", "")).endswith("call_output"):
            out.append(("tool", _text(content if content is not None else m.get("output"))))
            continue
        if m.get("role") != "user":
            continue
        blocks = content if isinstance(content, list) else [{"text": content}]
        for b in blocks:
            if b.get("type") == "tool_result" or "functionResponse" in b:
                out.append(("tool", _text(b.get("functionResponse") or b)))
            else:
                out.append(("user", _text(b)))
    return out


def _tools(body: dict) -> dict[str, dict]:
    """Tool name to JSON schema."""
    found: dict[str, dict] = {}
    for t in body.get("tools") or []:
        for d in t.get("functionDeclarations") or [t.get("function") or t]:
            schema = d.get("parameters") or d.get("parametersJsonSchema") or d.get("input_schema")
            found[d.get("name") or ""] = schema or {}
    return found


def _arguments(schema: dict, command: str) -> dict:
    """``command`` plus a value for every other required parameter."""
    props = schema.get("properties") or {}
    args: dict = {"cmd" if "cmd" in props else "command": command}
    for name in schema.get("required") or []:
        kind = str((props.get(name) or {}).get("type", "string")).lower()
        blank = {"boolean": False, "number": 60000, "integer": 60000}.get(kind, "live test")
        args.setdefault(name, blank)
    return args


class FakeModel(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        """Agents drop idle connections when they exit; that is not an error."""

    def __init__(self, plan: list[str], port: int = 0, log: str = "") -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.plan, self.log, self.seen = plan, log, []  # type: ignore[var-annotated]
        self.lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def decide(self, path: str, body: dict) -> tuple[str, dict] | None:
        """The shell call to make next, or None to answer with text."""
        rows = turns(body)
        marks = [i for i, (kind, text) in enumerate(rows) if kind == "user" and MARK in text]
        done = [t for kind, t in rows[marks[-1] :] if kind == "tool"] if marks else []
        tools = _tools(body)
        row = {"path": path, "marked": bool(marks), "results": done, "tools": sorted(tools)}
        row["prompts"] = [t for kind, t in rows if kind == "user" and MARK in t]
        row["reports"] = [t for kind, t in rows if kind == "user" and "TokenOps output" in t]
        row["skill"] = "Run the TokenOps CLI" in json.dumps(body)
        with self.lock:
            self.seen.append(row)
            if self.log:
                with open(self.log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
        name = next((s for s in SHELLS if s in tools), None)
        if not marks or len(done) >= len(self.plan):
            return None
        if self.plan[len(done)].startswith("skill:"):
            return "skill", {"skill": self.plan[len(done)][6:]}
        if any(m.get("type") == "additional_tools" for m in body.get("input") or []):
            # Codex's newer models call the shell from JavaScript, inside one "exec" tool.
            command = json.dumps({"cmd": self.plan[len(done)]})
            wait = '// @exec: {"yield_time_ms": 120000}'  # the sandbox's first start is slow
            return "exec", {"js": f"{wait}\ntext(await tools.exec_command({command}));"}
        if not name:
            return None
        return name, _arguments(tools[name], self.plan[len(done)])


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: FakeModel

    def log_message(self, *a) -> None:
        pass

    def _json(self, data: dict) -> None:
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _sse(self, events: list[dict], names: bool = False, done: bool = False) -> None:
        out = ""
        for e in events:
            out += (f"event: {e['type']}\n" if names else "") + f"data: {json.dumps(e)}\n\n"
        raw = (out + ("data: [DONE]\n\n" if done else "")).encode()
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        self._json({"object": "list", "data": [{"id": "fake", "object": "model"}], "models": []})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        path = self.path.split("?")[0]
        if path.endswith("count_tokens") or path.endswith("countTokens"):
            self._json({"input_tokens": 1000, "totalTokens": 1000})
            return
        call = self.server.decide(path, body)
        text = "done" if self.server.seen[-1]["marked"] else "ok"
        cid = "call_" + uuid.uuid4().hex[:16]
        if path.endswith("/chat/completions"):
            self._chat(body, call, text, cid)
        elif path.endswith("/responses"):
            self._responses(call, text, cid)
        elif path.endswith("/messages"):
            self._messages(body, call, text, cid)
        elif "enerateContent" in path:
            self._gemini(path, call, text)
        else:
            self._json({})

    def _chat(self, body: dict, call, text: str, cid: str) -> None:
        msg: dict = {"role": "assistant", "content": None if call else text}
        if call:
            fn = {"name": call[0], "arguments": json.dumps(call[1])}
            msg["tool_calls"] = [{"index": 0, "id": cid, "type": "function", "function": fn}]
        usage = {"prompt_tokens": 12000, "completion_tokens": 20, "total_tokens": 12020}
        usage["prompt_tokens_details"] = {"cached_tokens": 9000}  # type: ignore[assignment]
        base = {"id": "c" + cid, "created": 1, "model": body.get("model") or "fake"}
        end = "tool_calls" if call else "stop"
        if not body.get("stream"):
            choice = {"index": 0, "message": msg, "finish_reason": end}
            self._json({**base, "object": "chat.completion", "choices": [choice], "usage": usage})
            return
        base["object"] = "chat.completion.chunk"
        first = {**base, "choices": [{"index": 0, "delta": msg, "finish_reason": None}]}
        last = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": end}]}
        self._sse([first, last, {**base, "choices": [], "usage": usage}], done=True)

    def _responses(self, call, text: str, cid: str) -> None:
        if call and "js" in call[1]:
            item = {"type": "custom_tool_call", "id": "x" + cid, "call_id": cid, "name": "exec"}
            item.update(input=call[1]["js"], status="completed")
        elif call:
            item = {"type": "function_call", "id": "f" + cid, "call_id": cid, "name": call[0]}
            item.update(arguments=json.dumps(call[1]), status="completed")
        else:
            part = {"type": "output_text", "text": text, "annotations": []}
            item = {"type": "message", "id": "m" + cid, "role": "assistant", "content": [part]}
        usage = {"input_tokens": 12000, "output_tokens": 20, "total_tokens": 12020}
        usage["input_tokens_details"] = {"cached_tokens": 9000}  # type: ignore[assignment]
        usage["output_tokens_details"] = {"reasoning_tokens": 0}  # type: ignore[assignment]
        resp = {"id": "r" + cid, "object": "response", "status": "completed", "output": [item]}
        events = [
            {"type": "response.created", "response": {"id": "r" + cid, "output": []}},
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {**resp, "usage": usage}},
        ]
        self._sse(events, names=True)

    def _messages(self, body: dict, call, text: str, cid: str) -> None:
        block: dict = {"type": "text", "text": ""}
        delta: dict = {"type": "text_delta", "text": text}
        if call:
            block = {"type": "tool_use", "id": "toolu_" + cid, "name": call[0], "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(call[1])}
        usage = {"input_tokens": 1000, "output_tokens": 20}
        usage.update(cache_read_input_tokens=9000, cache_creation_input_tokens=2000)
        end = "tool_use" if call else "end_turn"
        msg = {"id": "msg_" + cid, "type": "message", "role": "assistant", "content": []}
        msg.update(model=body.get("model"), stop_reason=None, stop_sequence=None, usage=usage)
        if not body.get("stream"):
            done = {**block, **({"input": call[1]} if call else {"text": text})}
            self._json({**msg, "content": [done], "stop_reason": end})
            return
        events = [
            {"type": "message_start", "message": msg},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": end}, "usage": usage},
            {"type": "message_stop"},
        ]
        self._sse(events, names=True)

    def _gemini(self, path: str, call, text: str) -> None:
        part = {"functionCall": {"name": call[0], "args": call[1]}} if call else {"text": text}
        usage = {"promptTokenCount": 12000, "candidatesTokenCount": 20, "totalTokenCount": 12020}
        usage["cachedContentTokenCount"] = 9000
        row = {"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}
        data = {"candidates": [row], "usageMetadata": usage, "modelVersion": "gemini-3.8-flash"}
        if "stream" in path:
            self._sse([data])
        else:
            self._json(data)


if __name__ == "__main__":
    server = FakeModel(sys.argv[3:], int(sys.argv[1]), sys.argv[2])
    print(server.url, flush=True)
    server.serve_forever()
