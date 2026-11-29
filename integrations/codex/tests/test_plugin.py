"""Behavior tests for the standalone Codex plugin integration."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(ROOT))

from demo_semantic_zoom import capture, render  # noqa: E402
from tokenops_codex import code_context, rtk, store, usage  # noqa: E402
from tokenops_mcp import handle  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))
    monkeypatch.delenv("PLUGIN_DATA", raising=False)


def _session(session_id: str, arm: bool) -> dict:
    return {"session_id": session_id, "rtk_arm": arm, "model_usage": {}, "prompts": 0}


def test_usage_hooks_store_only_aggregates() -> None:
    usage.start_session({"session_id": "abc", "source": "startup"})
    usage.prompt({"session_id": "abc", "prompt": "secret prompt text"})
    usage.model_request(
        {
            "session_id": "abc",
            "model": "gpt-test",
            "status": "completed",
            "token_usage": {
                "input_tokens": 100,
                "cached_input_tokens": 80,
                "output_tokens": 20,
                "reasoning_output_tokens": 5,
                "latency_ms": 4,
                "nested": "private",
            },
        }
    )
    saved = store.session("abc")
    assert saved["prompts"] == 1
    assert saved["model_usage"] == {
        "gpt-test": {
            "input_tokens": 100,
            "cached_input_tokens": 80,
            "output_tokens": 20,
            "reasoning_output_tokens": 5,
        }
    }
    assert "latency_ms" not in saved["model_usage"]["gpt-test"]
    assert usage.report()["total_tokens"] == 120
    assert "secret prompt text" not in json.dumps(saved)


def test_report_compares_usage_per_prompt_and_test_proxy() -> None:
    for session_id, arm, tokens, passed, failed in [
        ("on", True, 100, 1, 0),
        ("off", False, 200, 1, 1),
    ]:
        state = _session(session_id, arm)
        state.update(
            last_seen=usage._now(),
            prompts=2,
            test_passes=passed,
            test_failures=failed,
            experiment_mode=True,
            model_usage={"model": {"input_tokens": tokens}},
        )
        store.save_session(session_id, state)
    result = usage.report(7)
    assert result["sessions"] == 2
    assert result["experiment"]["rtk_on"]["mean_tokens_per_prompt"] == 50
    assert result["experiment"]["rtk_off"]["mean_tokens_per_prompt"] == 100
    assert result["experiment"]["rtk_off"]["test_pass_rate"] == 0.5
    assert "not a task-success guarantee" in result["quality_note"]


def test_report_excludes_sessions_outside_experiment() -> None:
    state = _session("manual", False)
    state.update(
        last_seen=usage._now(),
        prompts=1,
        experiment_mode=False,
        model_usage={"model": {"input_tokens": 100}},
    )
    store.save_session("manual", state)
    assert usage.report()["experiment"]["rtk_off"]["sessions"] == 0


def test_test_outcomes_do_not_assume_unknown_output_is_a_pass() -> None:
    usage.tool_result(
        {
            "session_id": "tests",
            "tool_input": {"command": "pytest"},
            "tool_response": "opaque result",
        }
    )
    state = store.session("tests")
    assert state["test_runs"] == 1
    assert state["test_unknown"] == 1
    assert state.get("test_passes", 0) == 0

    usage.tool_result(
        {"session_id": "tests", "tool_input": {"command": "pytest"}, "tool_response": "3 passed"}
    )
    usage.tool_result(
        {"session_id": "tests", "tool_input": {"command": "pytest"}, "tool_response": "exit code 1"}
    )
    state = store.session("tests")
    assert state["test_passes"] == 1
    assert state["test_failures"] == 1


def test_resume_keeps_experiment_assignment(monkeypatch: pytest.MonkeyPatch) -> None:
    store.set_mode("experiment")
    monkeypatch.setattr("tokenops_codex.usage.random.random", lambda: 0.1)
    usage.start_session({"session_id": "abc"})
    assert store.session("abc")["rtk_arm"] is True
    monkeypatch.setattr("tokenops_codex.usage.random.random", lambda: 0.9)
    usage.start_session({"session_id": "abc", "source": "compact"})
    assert store.session("abc")["rtk_arm"] is True


def test_rtk_rewrite_is_confined_to_validated_read_only_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(rtk, "binary", lambda: ["fake-rtk"])

    class Result:
        returncode = 0
        stdout = "rtk git status"

    def fake_run(args, **kwargs):
        calls.append(args[-1])
        return Result()

    monkeypatch.setattr(rtk.subprocess, "run", fake_run)
    assert rtk.rewrite("cat README.md") is None
    assert rtk.rewrite("pytest") is None
    assert rtk.rewrite("git status && git diff") is None
    assert calls == []
    assert rtk.rewrite("git status") == "rtk git status"
    assert calls == ["git status"]
    Result.stdout = "rtk git status; whoami"
    assert rtk.rewrite("git status") is None


def test_pretooluse_uses_codex_updated_input_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    store.set_mode("on")
    store.save_session("s", _session("s", True))
    monkeypatch.setattr(rtk, "status", lambda: "available")
    monkeypatch.setattr(rtk, "rewrite", lambda command, failed=False: "rtk " + command)
    result = rtk.rewrite_payload(
        {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "git status"}}
    )
    assert result == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {"command": "rtk git status"},
        }
    }


def test_experiment_arm_stays_fixed_when_global_mode_changes() -> None:
    assert rtk.should_run("on", False, experiment_session=True) is False
    assert rtk.should_run("on", True, experiment_session=True) is True
    assert rtk.should_run("off", True, experiment_session=True) is False


def test_mcp_tools_expose_usage_and_mode_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    listed = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert {tool["name"] for tool in listed["result"]["tools"]} == {
        "code_context",
        "expand_context",
        "usage_report",
        "saver_mode",
        "saver_status",
    }
    code_tool = next(tool for tool in listed["result"]["tools"] if tool["name"] == "code_context")
    assert code_tool["inputSchema"]["properties"]["scope_mode"]["enum"] == ["auto", "all"]
    assert "falls back to unweighted repo-wide ranking in the same call" in code_tool["description"]
    expand_tool = next(
        tool for tool in listed["result"]["tools"] if tool["name"] == "expand_context"
    )
    assert "range_complete" in expand_tool["description"]
    monkeypatch.setattr(rtk, "status", lambda: "available")
    changed = handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "saver_mode", "arguments": {"mode": "experiment"}},
        }
    )
    assert "experiment" in changed["result"]["content"][0]["text"]
    assert store.config()["mode"] == "experiment"


def test_semantic_zoom_builds_ranked_map_and_expands_exact_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = "def validate_token(token):\n"
    source += "\n".join("    value = token" for _ in range(125))
    source += "\n    return value\n"
    (tmp_path / "auth.py").write_text(source, encoding="utf-8")
    typical = (
        "def authorize_token(token):\n" + "\n".join("    value = token" for _ in range(69)) + "\n"
    )
    (tmp_path / "typical.py").write_text(typical, encoding="utf-8")
    (tmp_path / "unrelated.py").write_text("def render_home():\n    return 1\n", encoding="utf-8")
    (tmp_path / "middleware.py").write_text(
        "from typing import Any\nMAX_RETRIES = 3\nclass AuthMiddleware:\n"
        "    # Preserve the wire field order consumed by old clients.\n"
        "    def reconcile_wire_frame(self, frame: Any):\n"
        "        # streaming token budget overflow is normalized here\n"
        "        return frame\n",
        encoding="utf-8",
    )
    (tmp_path / "auth.ts").write_text(
        "// Token rotation order is security-sensitive.\n"
        "export const validateSession = (token) => { return token; };\n",
        encoding="utf-8",
    )
    ignored = tmp_path / "node_modules"
    ignored.mkdir()
    (ignored / "auth.py").write_text("def validate_token(x): pass\n", encoding="utf-8")

    result = code_context.extract("auth token validation", ".", 300)
    assert result["engine"] == "tokenops-semantic-zoom"
    assert result["scan_limited"] is False
    assert result["symbols"][0]["name"] == "validate_token"
    assert result["symbols"][0]["path"] == "auth.py"
    assert result["approx_context_tokens"] <= 300
    ref = result["symbols"][0]["ref_id"]
    first = code_context.expand(ref, ".")
    assert first["source"].startswith("def validate_token(token):")
    assert first["start_line"] == 1 and first["end_line"] == 80
    second = code_context.expand(ref, ".", offset=80)
    assert second["start_line"] == 81 and second["end_line"] == 127
    assert second["complete"] is True
    typical_map = code_context.extract("authorize token", ".", 300)
    typical_ref = next(
        item["ref_id"] for item in typical_map["symbols"] if item["path"] == "typical.py"
    )
    typical_source = code_context.expand(typical_ref, ".")
    assert typical_source["complete"] is True
    assert typical_source["end_line"] == 70
    # Body vocabulary can surface a badly named target from a conceptual query.
    conceptual = code_context.extract("fix token budget overflow while streaming", ".", 300)
    middleware = next(
        item for item in conceptual["symbols"] if item["name"] == "reconcile_wire_frame"
    )
    expanded_middleware = code_context.expand(middleware["ref_id"], ".")
    assert expanded_middleware["source"].startswith("    def reconcile_wire_frame")
    anchors = expanded_middleware["anchors"]
    assert any(anchor["source"] == "from typing import Any" for anchor in anchors)
    assert any(anchor["source"] == "MAX_RETRIES = 3" for anchor in anchors)
    assert any(anchor["kind"] == "enclosing_class" for anchor in anchors)
    assert any(
        anchor["source"] == "    # Preserve the wire field order consumed by old clients."
        for anchor in anchors
    )
    js_map = code_context.extract("validate session token", ".", 300)
    js_ref = next(item["ref_id"] for item in js_map["symbols"] if item["path"] == "auth.ts")
    assert code_context.expand(js_ref, ".")["source"] == (
        "export const validateSession = (token) => { return token; };"
    )
    js_expansion = code_context.expand(js_ref, ".")
    assert js_expansion["range_quality"] == "brace_balanced"
    assert js_expansion["range_complete"] is True
    assert any(
        anchor["source"] == "// Token rotation order is security-sensitive."
        for anchor in js_expansion["anchors"]
    )

    (tmp_path / "defaults.ts").write_text(
        "export function normalize(options: { token: string } = { token: '}' }) {\n"
        "    const result = { value: options.token };\n"
        "    return result;\n"
        "}\n",
        encoding="utf-8",
    )
    defaults_map = code_context.extract("normalize token options", ".", 400)
    defaults_ref = next(
        item["ref_id"] for item in defaults_map["symbols"] if item["name"] == "normalize"
    )
    defaults_expansion = code_context.expand(defaults_ref, ".")
    assert defaults_expansion["end_line"] == 4
    assert "return result;" in defaults_expansion["source"]

    (tmp_path / "returns.ts").write_text(
        "export function makeContext(): { token: string } {\n"
        "    const result = { token: 'sample' };\n"
        "    return result;\n"
        "}\n",
        encoding="utf-8",
    )
    returns_map = code_context.extract("make context token", ".", 400)
    returns_ref = next(
        item["ref_id"] for item in returns_map["symbols"] if item["name"] == "makeContext"
    )
    returns_expansion = code_context.expand(returns_ref, ".")
    assert returns_expansion["end_line"] == 4
    assert "return result;" in returns_expansion["source"]

    (tmp_path / "SessionClient.java").write_text(
        "public class SessionClient {\n"
        "    /** Preserve rotation order for refresh-token safety. */\n"
        "    public String rotate(String token) {\n"
        "        if (token != null) { return \"}\"; }\n"
        "        return token;\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    java_map = code_context.extract("rotate refresh token safely", ".", 500)
    java_method = next(
        item
        for item in java_map["symbols"]
        if item["path"] == "SessionClient.java" and item["name"] == "rotate"
    )
    java_expansion = code_context.expand(java_method["ref_id"], ".")
    assert java_expansion["source"].startswith("    public String rotate")
    assert java_expansion["end_line"] == 6
    assert any(
        "Preserve rotation order" in anchor["source"]
        for anchor in java_expansion["anchors"]
    )

    (tmp_path / "raw.rs").write_text(
        'pub fn raw_payload() {\n    let data = r#"{ not a block }"#;\n}\n',
        encoding="utf-8",
    )
    raw_map = code_context.extract("raw payload data", ".", 400)
    raw = next(item for item in raw_map["symbols"] if item["name"] == "raw_payload")
    raw_expansion = code_context.expand(raw["ref_id"], ".")
    assert raw_expansion["range_quality"] == "line"
    assert raw_expansion["range_complete"] is False
    assert "Only the declaration line" in raw_expansion["range_warning"]
    with pytest.raises(ValueError, match="past the end"):
        code_context.expand(ref, ".", offset=1000)
    with pytest.raises(ValueError, match="line_count"):
        code_context.expand(ref, ".", line_count=81)
    with pytest.raises(ValueError, match="invalid source reference"):
        code_context.expand("../../outside.py", ".")

    (tmp_path / "auth.py").write_text(
        "def validate_token(token):\n    return False\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="content hash mismatch.*rerun code_context.*Do not guess"):
        code_context.expand(ref, ".")

    with pytest.raises(ValueError, match="between 100 and 5000"):
        code_context.extract("auth", ".", 99)
    with pytest.raises(ValueError, match="budget is too small"):
        code_context.extract("a" * 500, ".", 100)
    outside = tmp_path.parent
    with pytest.raises(ValueError, match="inside the current workspace"):
        code_context.extract("auth", str(outside), 600)


def test_semantic_zoom_marks_scan_caps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "one.py").write_text("def find_auth(): pass\n", encoding="utf-8")
    (tmp_path / "two.py").write_text("def find_auth_again(): pass\n", encoding="utf-8")
    monkeypatch.setattr(code_context, "MAX_FILES", 1)
    result = code_context.extract("find auth", ".", 300)
    assert result["scan_limited"] is True


def test_semantic_zoom_marks_unparseable_python_ranges_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "broken.py").write_text(
        "def broken(:\n    marker = {'brace': True}\n\ndef later():\n    return 1\n",
        encoding="utf-8",
    )

    result = code_context.extract("broken marker", ".", 300)
    broken = next(item for item in result["symbols"] if item["name"] == "broken")
    expanded = code_context.expand(broken["ref_id"], ".")
    assert expanded["range_quality"] == "line"
    assert expanded["range_complete"] is False
    assert "inspect surrounding source" in expanded["range_warning"]


def test_semantic_zoom_reuses_index_and_invalidates_it_on_stale_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source_path = tmp_path / "worker.py"
    source_path.write_text("def process_job():\n    return 'old'\n", encoding="utf-8")
    original_symbols = code_context._symbols
    parsed_files = 0

    def count_symbols(path: Path, source: str) -> list[dict]:
        nonlocal parsed_files
        parsed_files += 1
        return original_symbols(path, source)

    monkeypatch.setattr(code_context, "_symbols", count_symbols)
    first = code_context.extract("process job", ".", 300)
    code_context.extract("process job", ".", 300)
    assert parsed_files == 1

    source_path.write_text("def process_job():\n    return 'new'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="content hash mismatch"):
        code_context.expand(first["symbols"][0]["ref_id"], ".")
    updated = code_context.extract("process job", ".", 300)
    assert parsed_files == 2
    assert code_context.expand(updated["symbols"][0]["ref_id"], ".")["source"].endswith("'new'")


def test_semantic_zoom_prefers_implementation_unless_query_asks_for_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "usage.py").write_text(
        "def model_request(payload):\n"
        "    input_tokens = payload.get('input_tokens', 0)\n"
        "    output_tokens = payload.get('output_tokens', 0)\n"
        "    return input_tokens + output_tokens\n",
        encoding="utf-8",
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_usage.py").write_text(
        "def test_model_request_input_output_tokens_are_aggregated():\n"
        "    assert model_request({'input_tokens': 2, 'output_tokens': 3}) == 5\n",
        encoding="utf-8",
    )

    result = code_context.extract("aggregate input and output tokens from a model request", ".", 300)
    assert result["symbols"][0]["name"] == "model_request"
    assert result["symbols"][0]["path"] == "usage.py"
    assert result["symbols"]

    test_result = code_context.extract("test model request input and output tokens", ".", 300)
    assert test_result["symbols"][0]["name"].startswith("test_")


def test_scope_aware_map_has_all_scopes_escape_hatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for index in range(7):
        package = tmp_path / f"decoy{index}"
        package.mkdir()
        (package / "quota.py").write_text(
            "def reconcile_account_quota(): pass\n"
            "def apply_account_quota(): pass\n"
            "def reconcile_account_limits(): pass\n",
            encoding="utf-8",
        )
    target = tmp_path / "zz_target"
    target.mkdir()
    (target / "quota.py").write_text(
        "def reconcile_account_quota(): pass\n", encoding="utf-8"
    )

    automatic = code_context.extract("reconcile account quota", ".", 2000)
    assert len(automatic["scopes"]) >= 8
    target_auto = next(
        item for item in automatic["symbols"] if item["path"] == "zz_target/quota.py"
    )
    assert target_auto["scope_relation"] == "cross-package"
    assert automatic["cross_package_matches"] > 0
    assert automatic["scope_fallback"] is True
    assert "increase budget or use scope_mode='all'" in automatic["scope_hint"]
    assert automatic["scope_mode"] == "auto"

    complete = code_context.extract("reconcile account quota", ".", 2000, "all")
    assert "zz_target/quota.py" in {item["path"] for item in complete["symbols"]}
    assert any(item["path"] == "zz_target" and item["searched"] for item in complete["scopes"])
    mcp_result = handle(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "code_context",
                "arguments": {
                    "query": "reconcile account quota",
                    "repo_path": ".",
                    "budget": 1000,
                    "scope_mode": "all",
                },
            },
        }
    )
    assert not mcp_result["result"]["isError"]
    assert json.loads(mcp_result["result"]["content"][0]["text"])["scope_mode"] == "all"


def test_scope_aware_map_uses_package_manifests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    repository = tmp_path / "mono"
    for package_name in ("alpha", "beta"):
        package = repository / "packages" / package_name
        (package / "src").mkdir(parents=True)
        (package / "package.json").write_text("{}", encoding="utf-8")
        (package / "src" / "index.js").write_text(
            f"export function rotate_{package_name}_quota() {{ return 'quota'; }}\n",
            encoding="utf-8",
        )

    result = code_context.extract("rotate quota", "mono", 500, "all")
    scopes = {scope["path"] for scope in result["scopes"]}
    assert "packages/alpha" in scopes
    assert "packages/beta" in scopes


def test_semantic_zoom_rejects_symlinked_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    private = tmp_path.parent / "private-source"
    private.mkdir()
    source = "def read_secret():\n    return 'hidden'\n"
    (private / "auth.py").write_text(source, encoding="utf-8")
    link = tmp_path / "linked"
    try:
        link.symlink_to(private, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlinks are unavailable: {error}")
    result = code_context.extract("secret auth", ".", 300)
    assert not result["symbols"]
    ref = code_context._ref(
        "linked/auth.py", 1, 2, hashlib.sha256(source.encode("utf-8")).hexdigest()
    )
    with pytest.raises(ValueError, match="symbolic link"):
        code_context.expand(ref, ".")


def test_semantic_zoom_marks_budget_truncation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    declarations = "\n".join(f"def match_item_{index}(): pass" for index in range(10))
    (tmp_path / "items.py").write_text(declarations, encoding="utf-8")
    result = code_context.extract("match item", ".", 100)
    assert result["results_truncated"] is True
    assert result["approx_context_tokens"] <= 100


def test_invalid_mcp_mode_is_reported_as_tool_error() -> None:
    result = handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "saver_mode", "arguments": {"mode": "turbo"}},
        }
    )
    assert result["result"]["isError"] is True


def test_mcp_rejects_malformed_params_without_crashing() -> None:
    invalid_init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": []})
    assert invalid_init["error"]["code"] == -32602
    invalid_call = handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "usage_report", "arguments": []},
        }
    )
    assert invalid_call["result"]["isError"] is True
    assert handle([])["error"]["code"] == -32600


def test_mcp_semantic_zoom_flow_returns_stale_recovery_guidance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "auth.py").write_text(
        "def validate_token(token):\n    return token.valid\n", encoding="utf-8"
    )
    mapped = handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "code_context",
                "arguments": {"query": "validate token", "budget": 300},
            },
        }
    )
    result = json.loads(mapped["result"]["content"][0]["text"])
    reference = result["symbols"][0]["ref_id"]
    expanded = handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "expand_context", "arguments": {"ref_id": reference}},
        }
    )
    assert json.loads(expanded["result"]["content"][0]["text"])["source"].endswith(
        "return token.valid"
    )

    (tmp_path / "auth.py").write_text(
        "def validate_token(token):\n    return False\n", encoding="utf-8"
    )
    stale = handle(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "expand_context", "arguments": {"ref_id": reference}},
        }
    )
    message = stale["result"]["content"][0]["text"]
    assert stale["result"]["isError"] is True
    assert "content hash mismatch" in message
    assert "rerun code_context" in message
    assert "Do not guess line numbers" in message


def test_mcp_stdio_handshake_lists_semantic_zoom_tools() -> None:
    messages = (
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            ]
        )
        + "\n"
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "tokenops_mcp.py")],
        input=messages,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert responses[0]["result"]["serverInfo"]["version"] == "0.2.0"
    names = {item["name"] for item in responses[1]["result"]["tools"]}
    assert {"code_context", "expand_context"} <= names


def test_terminal_demo_captures_full_file_and_semantic_zoom(tmp_path: Path) -> None:
    target = tmp_path / "integrations/codex/scripts/tokenops_codex"
    target.mkdir(parents=True)
    source = "def model_request(payload):\n    return payload['token_usage']\n"
    (target / "usage.py").write_text(source, encoding="utf-8")
    previous = Path.cwd()
    report = capture(tmp_path)
    assert Path.cwd() == previous
    assert report["expanded_lines"] == 2
    assert report["complete"] is True
    assert report["full_file_chars"] == len(source)
    terminal = render(report)
    assert "BLIND FILE READ" in terminal
    assert "SEMANTIC ZOOM" in terminal
    assert "model_request" in terminal


def test_packaging_manifests_are_parseable() -> None:
    plugin = ROOT.parent
    for path in [
        plugin / ".codex-plugin" / "plugin.json",
        plugin / ".mcp.json",
        plugin / "hooks" / "hooks.json",
        plugin.parents[1] / ".agents" / "plugins" / "marketplace.json",
    ]:
        json.loads(path.read_text(encoding="utf-8"))


def test_hook_fails_open_and_debug_log_omits_exception_details(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["TOKENOPS_DATA"] = str(tmp_path)
    env["TOKENOPS_DEBUG"] = "1"
    result = subprocess.run(
        [sys.executable, str(ROOT / "tokenops_hook.py"), "UserPromptSubmit"],
        input="not-json-with-sensitive-text",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == ""
    log = (tmp_path / "hook-errors.log").read_text(encoding="utf-8")
    assert "JSONDecodeError" in log
    assert "sensitive-text" not in log
