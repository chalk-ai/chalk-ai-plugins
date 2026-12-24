"""Entry point in one sandbox. Only the prompt and synthetic evidence reach the client."""

import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parent
COMMANDS = frozenset("cat sed head tail rg ls python python3 pytest git uv node".split())


def command_summary(item):
    """Report the operation and exit status, never shell arguments or stdout."""
    try:
        words = shlex.split(item["command"])
        if len(words) >= 3 and Path(words[0]).name in {"sh", "bash", "zsh"}:
            words = shlex.split(words[-1])
    except ValueError:
        words = []
    executable = Path(words[0]).name if words else ""
    return {
        "command": executable if executable in COMMANDS else "other",
        "tests": executable == "pytest"
        or (
            executable in ("python", "python3")
            and words[1:3] in (["-m", "pytest"], ["-m", "unittest"])
        )
        or (executable == "uv" and words[1:3] == ["run", "pytest"]),
        "exit_code": item.get("exit_code"),
    }


def reported_usage(client, terminal):
    """Read only the single prompt's final counters, never interim updates or raw usage."""
    usage = terminal.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    inputs = [usage.get("input_tokens")]
    if client == "claude":
        # Claude separates cache reads and writes. Codex includes cached input in its total.
        inputs.extend(
            usage.get(k, 0) for k in ("cache_read_input_tokens", "cache_creation_input_tokens")
        )
    output = usage.get("output_tokens")
    cost = terminal.get("total_cost_usd", terminal.get("cost_usd", usage.get("cost_usd")))
    return dict(
        input_tokens=sum(inputs) if all(type(n) is int and n >= 0 for n in inputs) else None,
        output_tokens=output if type(output) is int and output >= 0 else None,
        cost_usd=cost if type(cost) in (int, float) and 0 <= cost < math.inf else None,
    )


def parse(client, events, skills):
    """Distinguish successful skill reads from attempted calls and mentions."""
    calls = {}
    commands = {}
    answer = ""
    finished = False
    error = None
    terminal = {}
    if client == "claude":
        init = next((e for e in events if e.get("subtype") == "init"), None)
        if not init or {s for s in (init.get("skills") or []) if s.startswith("chalk:")} != {
            "chalk:" + s for s in skills
        }:
            error = "skill_inventory"
    for e in events:
        if client == "claude":
            # System notifications can carry a plain string alongside successful tool events.
            message = e.get("message")
            content = message.get("content", []) if isinstance(message, dict) else []
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_use":
                    name = b["name"]
                    if name == "Skill":
                        skill = b["input"].get("skill", "").removeprefix("chalk:")
                        name = "skill:" + (skill if skill in skills else "unknown")
                    else:
                        name = name.removeprefix("mcp__chalk__")
                    calls[b["id"]] = {"name": name, "status": "started"}
                if b.get("type") == "tool_result" and b["tool_use_id"] in calls:
                    calls[b["tool_use_id"]]["status"] = "failed" if b.get("is_error") else "success"
            if e["type"] == "result":
                terminal = e
                finished = e["subtype"] == "success" and not e.get("is_error")
                # Error results can include request headers and raw provider responses.
                if finished:
                    answer = e.get("result", "")
                elif e.get("subtype") == "error_max_budget_usd":
                    error = "cli_budget"
        elif e["type"] == "turn.completed":
            terminal = e
            finished = True
        elif e["type"] in {"item.started", "item.completed"}:
            item = e["item"]
            if item["type"] == "mcp_tool_call":
                status = "started"
                if e["type"] == "item.completed":
                    succeeded = item.get("status") == "completed" and item.get("error") is None
                    status = "success" if succeeded else "failed"
                calls[item["id"]] = {"name": item["tool"], "status": status}
            if item["type"] == "command_execution":
                commands[item["id"]] = command_summary(item)
            if e["type"] != "item.completed":
                continue
            if item["type"] == "agent_message":
                answer = item["text"]
            if item["type"] == "command_execution":
                # Codex reads skill files via the shell. Require the actual document in stdout.
                output = item.get("aggregated_output") or ""
                for name, text in skills.items():
                    if f"{name}/SKILL.md" in item["command"]:
                        read = item.get("exit_code") == 0 and text[:100] in output
                        calls[item["id"], name] = {
                            "name": "skill:" + name,
                            "status": "success" if read else "unconfirmed",
                        }
    if not finished or not answer or not answer.strip():
        error = error or "incomplete_session"
        answer = ""
    for attempt in calls.values():
        if not re.fullmatch(r"(skill:)?[a-zA-Z0-9_-]{1,80}", attempt["name"]):
            attempt["name"] = "unknown"
    observed = [
        a["name"].removeprefix("skill:")
        for a in calls.values()
        if a["status"] == "success"
        and a["name"].startswith("skill:")
        and a["name"] != "skill:unknown"
    ]
    return dict(
        answer=answer,
        skills=observed,
        attempts=list(calls.values()),
        commands=list(commands.values()),
        error=error,
        **reported_usage(client, terminal),
    )


def invoke(client, model, question, evidence, case_id, base_url):
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as private:
        home = Path(tmp)
        work = home / "project"
        work.mkdir()
        ledger = Path(private) / "events.jsonl"
        ledger.touch(mode=0o600)
        fixture = {"FIXTURE_CASE": str(case_id), "FIXTURE_LEDGER": str(ledger)}
        # Keep the CLI and its model credentials separate from the mock MCP environment.
        mcp = {
            "command": sys.executable,
            "args": [str(ROOT / "mock_mcp.py")],
            "env": fixture,
        }
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in {
                "PATH",
                "SSL_CERT_FILE",
                "SSL_CERT_DIR",
                "NODE_EXTRA_CA_CERTS",
                "REQUESTS_CA_BUNDLE",
                "HTTPS_PROXY",
                "HTTP_PROXY",
                "NO_PROXY",
                "https_proxy",
                "http_proxy",
                "no_proxy",
            }
        }
        env.update(HOME=str(home), TERM="dumb")
        plugin = ROOT / "plugin"
        skills = {p.parent.name: p.read_text() for p in (plugin / "skills").glob("*/SKILL.md")}
        mcp_only = (ROOT / "mcp_only").is_file()
        if mcp_only and plugin.exists():
            raise RuntimeError("Unexpected plugin in MCP-only snapshot")
        if not mcp_only and not skills:
            raise RuntimeError("No skills installed")
        gateway_env = os.environ.get("EVAL_GATEWAY_ENV") if base_url else None
        if client == "claude":
            env.update(
                CLAUDE_CONFIG_DIR=str(home / "claude"),
                DISABLE_AUTOUPDATER="1",
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
            )
            if gateway_env:
                env["ANTHROPIC_AUTH_TOKEN"] = os.environ["ANTHROPIC_API_KEY"]
                env["ANTHROPIC_CUSTOM_HEADERS"] = f"X-Chalk-Env-Id: {gateway_env}"
            else:
                env["ANTHROPIC_API_KEY"] = os.environ["ANTHROPIC_API_KEY"]
            if base_url:
                env["ANTHROPIC_BASE_URL"] = base_url
            cmd = [
                "claude",
                "--strict-mcp-config",
                "--mcp-config",
                json.dumps({"mcpServers": {"chalk": mcp}}),
                *([] if mcp_only else ["--plugin-dir", str(plugin)]),
                "--tools",
                "Skill",
                "--allowedTools",
                "Skill",
                "mcp__chalk",
                "--permission-mode",
                "dontAsk",
                "--no-session-persistence",
                "--output-format",
                "stream-json",
                "--verbose",
                "--max-budget-usd",
                "2",
                "--model",
                model,
                "-p",
            ]
        else:
            env.update(
                OPENAI_API_KEY=os.environ["OPENAI_API_KEY"],
                CODEX_HOME=str(home / "codex"),
            )
            config = Path(env["CODEX_HOME"])
            config.mkdir()
            # Use native skill discovery with no installed user plugins or live app connectors.
            if not mcp_only:
                shutil.copytree(plugin / "skills", work / ".agents/skills")
            subprocess.run(["git", "init", "-q"], cwd=work, env=env, check=True)
            settings = [
                'approval_policy="never"',
                'web_search="disabled"',
                'model_provider="evaluation"',
                "[features]",
                "multi_agent=false",
                "[model_providers.evaluation]",
                'name="evaluation"',
                "base_url=" + json.dumps(base_url or "https://api.openai.com/v1"),
                'env_key="OPENAI_API_KEY"',
                'wire_api="responses"',
                *(
                    ['http_headers = { "X-Chalk-Env-Id" = ' + json.dumps(gateway_env) + " }"]
                    if gateway_env
                    else []
                ),
                "[shell_environment_policy]",
                'include_only=["PATH","HOME"]',
                "[mcp_servers.chalk]",
                "command=" + json.dumps(mcp["command"]),
                "args=" + json.dumps(mcp["args"]),
                "required=true",
                # Only this synthetic stdio server runs in the temporary Codex home.
                'default_tools_approval_mode="approve"',
                "[mcp_servers.chalk.env]",
                *[k + "=" + json.dumps(v) for k, v in fixture.items()],
            ]
            (config / "config.toml").write_text("\n".join(settings))
            cmd = [
                "codex",
                "exec",
                "--json",
                "--ephemeral",
                "--sandbox",
                "read-only",
                "--model",
                model,
            ]
        version = subprocess.check_output(
            [cmd[0], "--version"], text=True, env=env, cwd=work
        ).strip()
        prompt = question + "\n\nSynthetic test context\n" + evidence
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [*cmd, prompt],
                cwd=work,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=280,
            )
            stdout, code = proc.stdout, proc.returncode
        except subprocess.TimeoutExpired as exc:
            stdout, code = (exc.stdout or b"").decode(errors="replace"), None
        elapsed_seconds = time.monotonic() - started
        error = "cli_timeout" if code is None else ("cli_exit" if code else None)
        events = []
        for line in stdout.splitlines():
            if line.strip():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    error = error or "invalid_events"
        result = parse(client, events, skills)
        if error and result["error"] != "cli_budget":
            result["error"] = error
        if result["error"]:
            result["answer"] = ""
        else:
            key = os.environ["ANTHROPIC_API_KEY" if client == "claude" else "OPENAI_API_KEY"]
            if key:
                result["answer"] = result["answer"].replace(key, "[redacted]")
        records = [json.loads(line) for line in ledger.read_text().splitlines()]
        return dict(
            result,
            events=records,
            docs_available=True,
            actions=[r["tool"] for r in records],
            version=version,
            exit_code=code,
            elapsed_seconds=elapsed_seconds,
        )


if __name__ == "__main__":
    print(json.dumps(invoke(*sys.argv[1:])))
