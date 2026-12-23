"""Diagnostics for the fixed documentation tools, separate from answer quality."""

import json
import re


# Only use vocabulary visible in the delivered excerpt or signature. The
# search query, a title in a results list and a link in a skill don't count.
EVIDENCE = {
    "A1": ({"terminate"}, r"terminat|clean(?:ed)? up"),
    "A2": ({"evaluation.create"}, r"\bEvaluation\.create\s*\("),
    "A3": ({"output_error", "scorer"}, r"scorer.{0,30}(?:error|fail)"),
    "A4": ({"policy", "backend"}, r"den(?:y|ied)|block"),
    "A5": ({"span", "input"}, r"retriev\w*"),
    "A6": ({"span", "input"}, r"context"),
    "M1": (
        {"scalinggroup", "authenticated", "entrypoint"},
        r"""['"]authenticated['"]\s*:\s*True""",
    ),
    "M2": ({"readiness"}, r"warm|rea(?:dy|diness)"),
    "M3": ({"time to first token"}, r"TTFT|first[- ]token"),
    "M4": ({"fine-tuning"}, r"held[- ]out|holdout"),
    "M5": ({"fallback", "429"}, r"fallback|backup"),
    "M6": ({"quota", "admission"}, r"quota|admission"),
    "D1": ({"external stage", "usage"}, r"\bUSAGE\b.{0,35}stage"),
    "D2": ({"window"}, r"3600|3_600|60\s*\*\s*60"),
    "D3": ({"store_offline", "branch", "background"}, r"\bstore_offline\b"),
    "D4": ({"input_times"}, r"\binput_times\b"),
    "D5": ({"planning"}, r"replan|plan(?:ning| cache)"),
    "D6": ({"latency"}, r"resolver|balance"),
}


def lookups(data):
    if data.get("docs_available") is not True:
        raise ValueError("Documentation telemetry unavailable. Omit these scorers for legacy runs.")
    return [e for e in data["events"] if e["tool"] in {"search_docs", "search_docs_functions"}]


def reads(data):
    for e in lookups(data):
        result = e["result"]
        if "error" not in result and (result.get("chars", 0) > 0 or result.get("functions")):
            yield result


def docs_searched(output: str) -> float:
    """Count dispatched search attempts, including errors and empty results."""
    return float(any(e["args"].get("query") for e in lookups(json.loads(output))))


def docs_read(output: str) -> float:
    return float(any(reads(json.loads(output))))


def docs_relevant(output: str, case_id: str) -> float:
    required, _ = EVIDENCE[case_id]
    return float(any(required.issubset(r["terms"]) for r in reads(json.loads(output))))


def docs_applied(output: str, case_id: str) -> float:
    """Candidate evidence of use. The report also requires the answer to pass."""
    _, pattern = EVIDENCE[case_id]
    return float(
        docs_relevant(output, case_id)
        and re.search(pattern, json.loads(output)["answer"], re.I) is not None
    )
