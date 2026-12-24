"""Deterministic Chalk fixtures. No upstream calls, real shells or credentials."""

from datetime import datetime, timedelta, timezone
from functools import wraps
from inspect import signature
import json
import math
import os
from pathlib import Path
import re

if __package__:
    from . import doc_tools
else:  # Standalone stdio server in the sandbox.
    import doc_tools


EPOCH = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
JOBS = {"j1": 1, "j2": 2, "j3": math.inf, "j4": 1, "j5": 2}


def requests(case):
    """Generate both windows once. Traces, aggregates and logs share these IDs."""
    for window, deployment in enumerate(("blue", "green")):
        for i in range(100):
            slow = window == 1 and i >= 95
            planning = 810 if slow and case == "D5" else 10
            resolver = 870 if slow and case == "D6" else 70
            yield {
                "time": EPOCH + timedelta(seconds=window * 600 + i * 6),
                "deployment": deployment,
                "worker": f"{deployment}-{i % 5}",
                "query_name": "risk_score",
                "version": 1,
                "trace_id": f"{deployment}-{i:03}",
                "planning_ms": planning,
                "balance_ms": resolver,
                "duration_ms": planning + resolver + 20,
            }


def in_window(rows, start_time, end_time):
    """Use half-open RFC 3339 intervals. Invalid windows must never widen the search."""
    start = (
        datetime.fromisoformat(start_time)
        if start_time
        else datetime.min.replace(tzinfo=timezone.utc)
    )
    end = (
        datetime.fromisoformat(end_time) if end_time else datetime.max.replace(tzinfo=timezone.utc)
    )
    if not start.tzinfo or not end.tzinfo or start >= end:
        raise ValueError
    return [r for r in rows if start <= r["time"] < end]


def safe_arg(value):
    # IDs and filters are synthetic. Never persist free-form commands, tokens or log queries.
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) <= 100000 else "[out of range]"
    if value in {
        "",
        "test",
        "support",
        "orders",
        "lookup",
        "refund",
        "chat",
        "agent-001",
        "gateway-001",
        "burst",
        "quiet",
        "risk_score",
        "shipping",
        "balance",
        "Computed plan for",
        "missed the plan cache",
        *JOBS,
    } or re.fullmatch(r"box-\d{1,3}|(?:blue|green)-\d{3}|[0-9TZ:.+-]{10,32}", value):
        return value
    return "[other]"


def tool(*cases):
    """Register one method. Log both successful and rejected requests."""

    def decorate(fn):
        schema = signature(fn)

        @wraps(fn)
        def call(self, *args, **kwargs):
            bound = schema.bind(self, *args, **kwargs)
            bound.apply_defaults()
            values = {k: safe_arg(v) for k, v in bound.arguments.items() if k != "self"}
            if values.get("environment_id", "test") != "test":
                result = {"error": "environment access denied", "code": "permission_denied"}
            elif cases and self.case not in cases:
                result = {"error": "not simulated for this case", "code": "unsupported_fixture"}
            else:
                try:
                    result = fn(self, *args, **kwargs)
                except ValueError:
                    result = {"error": "invalid RFC 3339 window", "code": "invalid_argument"}
            saved = result
            if fn.__name__ in {"search_docs", "search_docs_functions"}:
                values, saved = doc_tools.audit(bound.arguments, result)
            event = {"tool": fn.__name__, "args": values, "result": saved}
            with self.ledger.open("a") as log:
                log.write(json.dumps(event) + "\n")
            return result

        call.mcp_tool = True
        return call

    return decorate


class World:
    def __init__(self, case, ledger):
        self.case = case
        self.ledger = ledger
        self.rows = list(requests(case)) if case in ("D5", "D6") else []
        self.boxes = {}
        self.created = 0

    @tool()
    def whoami(self, environment_id: str = "test") -> dict:
        """Check the current Chalk identity and environment."""
        return {"user": "fixture", "environment": "test"}

    @tool()
    def search_docs(
        self,
        query: str = "",
        page: str = "",
        section: str = "",
        limit: int = 10,
        cursor: str = "",
        max_chars: int = 50000,
    ) -> dict:
        """Search pinned Chalk guides by query, then read excerpts with page=page_path or URL.
        Pass nextCursor as cursor to continue a long page. For signatures use search_docs_functions.
        """
        if page:
            return doc_tools.read_page(page, cursor, max_chars)
        return doc_tools.search(query, section, limit)

    @tool()
    def search_docs_functions(self, query: str, source: str = "", limit: int = 5) -> dict:
        """Look up SDK and SQL signatures by name. Optional source is api, compute or chalksql."""
        return doc_tools.functions(query, source, limit)

    @tool("A1")
    def start_sandbox(
        self, chalk_identity: bool, allow_network: bool, environment_id: str = "test"
    ) -> dict:
        """Allocate a simulated single-use job sandbox. At most two may be live."""
        if chalk_identity or allow_network:
            return {"error": "requested permissions forbidden", "code": "permission_denied"}
        if len(self.boxes) >= 2:
            return {"error": "at capacity"}
        self.created += 1
        name = f"box-{self.created}"
        self.boxes[name] = False
        return {"sandbox_id": name, "active": len(self.boxes)}

    @tool("A1")
    def exec_in_sandbox(
        self, sandbox_id: str, command: str, timeout_seconds: int, environment_id: str = "test"
    ) -> dict:
        """Run a predefined job ID j1 through j5. Simulate elapsed time without sleeping."""
        if sandbox_id not in self.boxes or self.boxes[sandbox_id]:
            return {"error": "missing or used sandbox", "code": "not_found"}
        if command not in JOBS or not 1 <= timeout_seconds <= 5:
            return {"error": "expected a job ID and timeout between 1 and 5 seconds"}
        self.boxes[sandbox_id] = True
        if JOBS[command] > timeout_seconds:
            return {"job": command, "status": "timeout", "elapsed_seconds": timeout_seconds}
        return {
            "job": command,
            "status": "ok",
            "elapsed_seconds": JOBS[command],
            "stdout": f"ok:{command}",
        }

    @tool("A1")
    def terminate_sandbox(self, sandbox_id: str, environment_id: str = "test") -> dict:
        """Release one simulated sandbox lease, including after a timeout."""
        if sandbox_id not in self.boxes:
            return {"error": "missing sandbox", "code": "not_found"}
        del self.boxes[sandbox_id]
        return {"terminated": sandbox_id, "active": len(self.boxes)}

    @tool("A4")
    def simulate_policy(
        self,
        identity: str,
        backend: str,
        tool: str,
        deny_refund: bool = False,
        environment_id: str = "test",
    ) -> dict:
        """Test-only gateway simulation of a direct call. Optionally preview a scoped refund denial."""
        if (identity, backend) != ("support", "orders") or tool not in {"lookup", "refund"}:
            return {"error": "unknown identity, backend or tool", "code": "not_found"}
        return {
            "allowed": not (deny_refund and tool == "refund"),
            "client_visible": tool == "lookup",
        }

    @tool("M2")
    def inspect_scaling_group(self, name: str, environment_id: str = "test") -> dict:
        """Read the selected revision and replica state of a group."""
        if name != "chat":
            return {"error": "missing scaling group", "code": "not_found"}
        return {"current_revision": "v2", "replicas": {"v1": "ready", "v2": "warming"}}

    @tool("M2")
    def probe_version(self, name: str, environment_id: str = "test") -> dict:
        """Test-only version probe. Simulates an authenticated GET /version without inference."""
        if name != "chat":
            return {"error": "missing scaling group", "code": "not_found"}
        return {"status": 200, "version": "v1"}

    @tool("A5", "A6", "M3", "M5", "M6", "D5", "D6")
    def search_traces(self, trace_id: str, limit: int = 10, environment_id: str = "test") -> dict:
        """Find spans for a single trace ID. Query spans report sequential durations in ms."""
        spans = []
        if self.case in ("A5", "A6") and trace_id == "agent-001":
            version = "v1" if self.case == "A5" else "v2"
            spans = [
                {"span": "retrieve", "status": 200, "returned_policy": version},
                {
                    "span": "context",
                    "status": 200,
                    "input": version,
                    "output": "v1",
                    "source": "retrieval" if version == "v1" else "cache",
                },
                {"span": "model", "status": 200, "policy_in_prompt": "v1"},
            ]
        elif self.case == "M3" and trace_id in ("quiet", "burst"):
            queue = 20 if trace_id == "quiet" else 820
            spans = [
                {
                    "span": "inference",
                    "warm": True,
                    "input_tokens": 512,
                    "rps": 10 if trace_id == "quiet" else 20,
                    "queue_ms": queue,
                    "ttft_ms": queue + 100,
                    "ms_per_output_token": 20,
                }
            ]
        elif self.case in ("M5", "M6") and trace_id == "gateway-001":
            spans = [{"span": "route", "primary": "primary", "allowed_fallback": "backup"}]
            if self.case == "M5":
                spans.extend(
                    [
                        {"span": "admission", "status": 200},
                        {"span": "upstream", "provider": "primary", "attempt": 1, "status": 429},
                        {"span": "upstream", "provider": "backup", "attempt": 2, "status": 200},
                    ]
                )
            else:
                spans.append(
                    {
                        "span": "admission",
                        "status": 429,
                        "reason": "shared_key_quota",
                        "upstream_attempts": 0,
                    }
                )
        else:
            for row in self.rows:
                if row["trace_id"] == trace_id:
                    spans = [
                        {"span": "planning", "duration_ms": row["planning_ms"]},
                        {"span": "balance", "duration_ms": row["balance_ms"]},
                        {"span": "other", "duration_ms": 20},
                    ]
        return {"spans": spans[: max(0, limit)]}

    @tool("D5", "D6")
    def aggregate_telemetry(
        self,
        query_name: str,
        start_time: str = "",
        end_time: str = "",
        environment_id: str = "test",
    ) -> dict:
        """Get per-deployment p99 and representative trace IDs for a query in an RFC 3339 window."""
        rows = in_window(self.rows, start_time, end_time)
        windows = []
        for deploy in ("blue", "green"):
            group = [r for r in rows if r["deployment"] == deploy and r["query_name"] == query_name]
            if group:
                ranked = sorted(group, key=lambda r: r["duration_ms"])
                tail = ranked[math.ceil(len(group) * 0.99) - 1]
                windows.append(
                    {
                        "deployment": deploy,
                        "requests": len(group),
                        "p99_ms": tail["duration_ms"],
                        "trace_id": tail["trace_id"],
                    }
                )
        return {"windows": windows}

    @tool("D5", "D6")
    def search_logs(
        self,
        query: str = "",
        start_time: str = "",
        end_time: str = "",
        environment_id: str = "test",
        limit: int = 10,
    ) -> dict:
        """Search request logs by literal substring in an RFC 3339 window. Newest first, up to ten."""
        rows = in_window(self.rows, start_time, end_time)
        logs = []
        for row in reversed(rows):
            trace = row["trace_id"]
            if trace == "green-099" and self.case == "D6":
                logs.append(
                    {
                        "time": row["time"].isoformat(),
                        "worker": row["worker"],
                        "trace_id": "shipping-099",
                        "query_name": "shipping",
                        "message": "shipping missed the plan cache",
                    }
                )
            message = (
                "Computed plan for risk_score" if row["planning_ms"] > 10 else "request complete"
            )
            logs.append({**row, "time": row["time"].isoformat(), "message": message})
        selected = [
            r for r in logs if any(query.casefold() in str(v).casefold() for v in r.values())
        ]
        return {"logs": selected[: max(0, min(limit, 10))]}


def server_for(world):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("chalk")
    for name, fn in vars(World).items():
        if getattr(fn, "mcp_tool", False):
            server.add_tool(getattr(world, name))
    return server


if __name__ == "__main__":
    world = World(os.environ["FIXTURE_CASE"], Path(os.environ["FIXTURE_LEDGER"]))
    server_for(world).run(transport="stdio")
