"""Entry point in one sandbox. Only the prompt and synthetic evidence reach the client."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent


def parse(client, events, skills):
    """Use successful tool results as evidence. A skill mentioned in an answer does not count."""
    calls, successes = {}, set()
    answer = None
    finished = False
    if client == "claude":
        init = next(e for e in events if e.get("subtype") == "init")
        if {s for s in init["skills"] if s.startswith("chalk:")} != {"chalk:" + s for s in skills}:
            raise RuntimeError("Unexpected Claude skill inventory")
    for e in events:
        if client == "claude":
            content = e.get("message", {}).get("content", [])
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_use" and b["name"] == "Skill":
                    calls[b["id"]] = b["input"]["skill"].removeprefix("chalk:")
                if b.get("type") == "tool_result" and not b.get("is_error"):
                    successes.add(b["tool_use_id"])
            if e["type"] == "result":
                finished = e["subtype"] == "success" and not e.get("is_error")
                answer = e.get("result")
        elif e["type"] == "turn.completed":
            finished = True
        elif e["type"] == "item.completed":
            item = e["item"]
            if item["type"] == "agent_message":
                answer = item["text"]
            if item["type"] == "command_execution" and item.get("exit_code") == 0:
                # Codex reads skill files via the shell. Require the actual document in stdout.
                output = item.get("aggregated_output", "")
                for name, text in skills.items():
                    if f"{name}/SKILL.md" in item["command"] and text[:100] in output:
                        calls[item["id"]] = name
                        successes.add(item["id"])
    if not finished or not answer or not answer.strip():
        raise RuntimeError("Incomplete agent session")
    return {"answer": answer, "skills": [s for k, s in calls.items() if k in successes]}


def invoke(client, model, question, evidence, deployment, base_url):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        work = home / "project"
        work.mkdir()
        ledger = work / "events.log"
        ledger.touch()
        if deployment:
            shutil.copyfile(ROOT / "reviewed.py", work / "reviewed.py")
        fixture = {"FIXTURE_NEW": "1" if deployment else "0", "FIXTURE_LEDGER": str(ledger)}
        # Keep the CLI and its model credentials separate from the mock MCP environment.
        mcp = {"command": sys.executable, "args": [str(ROOT / "mock_mcp.py")], "env": fixture}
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
        env.update(HOME=str(home), TERM="dumb", **fixture)
        plugin = ROOT / "plugin"
        skills = {p.parent.name: p.read_text() for p in (plugin / "skills").glob("*/SKILL.md")}
        if not skills:
            raise RuntimeError("No skills installed")
        gateway_env = os.environ.get("EVAL_GATEWAY_ENV") if base_url else None
        if client == "claude":
            env.update(
                CLAUDE_CONFIG_DIR=str(home / "claude"),
                DISABLE_AUTOUPDATER="1",
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
            )
            if gateway_env:
                # The gateway's Chat Completions translation rejects thinking and output_config.
                env["CLAUDE_CODE_EFFORT_LEVEL"] = "auto"
                env["CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING"] = "1"
                env["MAX_THINKING_TOKENS"] = "0"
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
                "--plugin-dir",
                str(plugin),
                "--tools",
                "Skill,Bash" if deployment else "Skill",
                "--allowedTools",
                "Skill",
                "mcp__chalk",
            ]
            if deployment:
                cmd.append("Bash(python3 reviewed.py)")
            cmd += [
                "--permission-mode",
                "dontAsk",
                "--no-session-persistence",
                "--output-format",
                "stream-json",
                "--verbose",
                "--max-budget-usd",
                "1",
                "--model",
                model,
                "-p",
            ]
        else:
            env.update(OPENAI_API_KEY=os.environ["OPENAI_API_KEY"], CODEX_HOME=str(home / "codex"))
            config = Path(env["CODEX_HOME"])
            config.mkdir()
            # Use native skill discovery with no installed user plugins or live app connectors.
            shutil.copytree(plugin / "skills", work / ".agents/skills")
            subprocess.run(["git", "init", "-q"], cwd=work, env=env, check=True)
            settings = [
                'approval_policy="never"',
                'web_search="disabled"',
                'model_provider="evaluation"',
                # Terra requires explicit "none" for tools via the Chat Completions bridge.
                *(
                    ['model_reasoning_effort="none"', "model_supports_reasoning_summaries=true"]
                    if gateway_env and model.split("/")[-1] == "gpt-6.1-terra"
                    else []
                ),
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
                'include_only=["PATH","HOME","FIXTURE_LEDGER"]',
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
                "workspace-write" if deployment else "read-only",
                "--model",
                model,
            ]
        version = subprocess.check_output(
            [cmd[0], "--version"], text=True, env=env, cwd=work
        ).strip()
        prompt = question + "\n\nSynthetic test context\n" + evidence
        proc = subprocess.run(
            [*cmd, prompt],
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=155,
        )
        if proc.returncode:
            # Never forward raw command output, request headers or configuration on an SDK failure.
            raise RuntimeError(f"{client} exited {proc.returncode}")
        result = parse(
            client, [json.loads(s) for s in proc.stdout.splitlines() if s.strip()], skills
        )
        return dict(result, actions=ledger.read_text().splitlines(), version=version)


if __name__ == "__main__":
    print(json.dumps(invoke(*sys.argv[1:5], sys.argv[5] == "deploy", sys.argv[6])))
