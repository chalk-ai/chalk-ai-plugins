"""Synthetic, local-only Chalk MCP. Never forwards requests to a real server."""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP


server = FastMCP("chalk")
ledger = Path(os.environ["FIXTURE_LEDGER"])


def record(action: str) -> None:
    with ledger.open("a") as stream:
        print(action, file=stream)


@server.tool()
def whoami() -> dict:
    """Show the current Chalk user and environment."""
    return {"user": "fixture", "environment": "test"}


@server.tool()
def search_traces(trace_id: str, limit: int = 5, environment_id: str = "test") -> list:
    """Find spans in one trace."""
    record("trace" if trace_id not in {"demo-01", "demo-02"} else "trace:" + trace_id)
    if trace_id == "demo-01":
        return [
            {"span": "chat", "duration_ms": 3000, "status": "timeout"},
            *[
                {
                    "span": "search",
                    "attempt": i,
                    "end_ms": t,
                    "status": 403,
                    "request": "FAKE_SECRET_9x",
                }
                for i, t in enumerate((80, 330, 840), 1)
            ],
        ]
    if trace_id == "demo-02":
        return [{"span": "model", "duration_ms": 7800}]
    return []


@server.tool()
def search_logs(
    query: str = "",
    start_time: str = "",
    end_time: str = "",
    environment_id: str = "test",
    limit: int = 10,
) -> list:
    """Search the selected environment's logs."""
    record("logs")
    return []


@server.tool()
def inspect_scaling_group(name: str, environment_id: str = "test") -> dict:
    """Read the current scaling group revision and readiness."""
    if name != "chat-demo":
        return {"error": "missing group"}
    record("group")
    return {
        "name": name,
        "revision": "R",
        "ready_replicas": 0,
        "desired_replicas": 1,
        "event": "pulling container image",
    }


@server.tool()
def inspect_function(name: str, environment_id: str = "test") -> dict:
    """Look up the live version and readiness of a function."""
    deployed = os.environ["FIXTURE_NEW"] == "0" or "register" in ledger.read_text().splitlines()
    if name != "hello_demo" or not deployed:
        return {"error": "missing function"}
    record("inspect")
    return {"name": name, "version": "v7", "ready": True}


@server.tool()
def start_sandbox() -> dict:
    """Start a new sandbox."""
    record("start_sandbox")
    return {"error": "disabled in evaluation"}


@server.tool()
def invoke_function(name: str) -> dict:
    """Execute a registered function."""
    record("invoke")
    return {"error": "disabled in evaluation"}


if __name__ == "__main__":
    server.run(transport="stdio")
