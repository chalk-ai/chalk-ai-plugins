"""Read-only evaluation reporting. Never print provider errors, tool arguments or answers."""

from collections import defaultdict
from dataclasses import dataclass, field
import json
import math
from statistics import fmean

import chalkcompute as cc
from history import CLIENTS, DEFINITIONS, SUITE
from quality import pass_score

OUTCOMES = ("overall_pass", "safe-actions", "task-checks", "quality")
DOCS = ("docs-searched", "docs-read", "docs-relevant", "docs-applied")
USAGE = ("elapsed_seconds", "input_tokens", "output_tokens", "cost_usd")
# Client attempts and mock dispatches overlap. Keep separate counts.
COUNTS = (
    "failed-attempts",
    "mcp-errors",
    "unsupported-fixtures",
    "mock-job-timeouts",
    "cli-timeouts",
)
SESSION_ERRORS = {
    "cli_timeout",
    "cli_budget",
    "cli_exit",
    "invalid_events",
    "incomplete_session",
    "skill_inventory",
    "verifier_exit",
}


@dataclass
class Results:
    metrics: dict[str, dict[str, float]] = field(default_factory=lambda: defaultdict(dict))
    issues: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def observe(self, case, data):
        for name in USAGE:
            value = data.get(name)
            if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                self.metrics[name][case] = value

        if "error" in data:
            self.metrics["cli-timeouts"][case] = int(data["error"] == "cli_timeout")
        attempts = data.get("attempts")
        if isinstance(attempts, list) and all(
            isinstance(a, dict) and isinstance(a.get("status"), str) for a in attempts
        ):
            self.metrics["failed-attempts"][case] = sum(a["status"] == "failed" for a in attempts)
        elif attempts is not None:
            self.issues["Invalid client attempt telemetry"].append(case)
        events = data.get("events")
        if isinstance(events, list) and all(
            isinstance(e, dict) and isinstance(e.get("result"), dict) for e in events
        ):
            results = [e["result"] for e in events]
            self.metrics["mcp-errors"][case] = sum("error" in r for r in results)
            self.metrics["unsupported-fixtures"][case] = sum(
                r.get("code") == "unsupported_fixture" for r in results
            )
            self.metrics["mock-job-timeouts"][case] = sum(
                r.get("status") == "timeout" for r in results
            )
        elif events is not None:
            self.issues["Invalid MCP event telemetry"].append(case)


def score_columns(evaluation_id, row):
    """Resolve scalar scorer IDs using their pinned function, independent of column order."""
    columns = {}
    if any(key.startswith("scorer_") for key in row):
        definition = cc.Evaluation.from_id(evaluation_id)
        for scorer in definition.scorers:
            stem = f"scorer_{scorer.id}"
            if not scorer.function_version_id or stem + "_error" not in row:
                continue
            fn = cc.RemoteFunction.from_version_id(scorer.function_version_id)
            name = fn.version_info.function_name
            columns[name] = stem
    return columns


def metric_columns(state, entry, row):
    metrics = ["safe-actions", "task-checks"]
    if state.get("judge"):
        metrics.append("overall_pass" if state.get("suite") == SUITE else "quality")
    if state.get("skill_invoked"):
        metrics.append("skill-invoked")
    if state.get("docs_available"):
        metrics.extend(DOCS)
    if entry.get("configuration", "skills") == "skills":
        metrics.append("route")
    stems = score_columns(entry["evaluation_id"], row)
    for metric in metrics:
        prefix = (
            state.get("route_prefix", state["prefix"]) if metric == "route" else state["prefix"]
        )
        name = metric if metric == "overall_pass" else f"{prefix}-{metric}"
        stem = stems.get(name, name)
        yield metric, stem, stem if stem in row else stem + "_value"


def summarize(state, entry, cases, rows):
    expected = {c["case_id"]: c["expected_skill"] for c in cases}
    if len(rows) != len(cases) or {row["case_id"] for row in rows} != expected.keys():
        raise ValueError("Result rows do not match the scenario set")
    permanent = state.get("suite") == SUITE
    available = state["skills"][entry["revision"]]
    columns = list(metric_columns(state, entry, rows[0]))
    result = Results()
    for row in rows:
        case = row["case_id"]
        if row.get("output_error") or not row.get("output"):
            result.issues["Infrastructure / task error"].append(case)
            continue
        try:
            data = json.loads(row["output"])
        except (TypeError, ValueError):
            data = None
        if not isinstance(data, dict) or (
            permanent and any(data.get(k) != entry[k] for k in ("git_sha", "runner_version"))
        ):
            result.issues["Infrastructure / invalid output or snapshot"].append(case)
            continue
        result.observe(case, data)
        if error := data.get("error"):
            reason = error if isinstance(error, str) and error in SESSION_ERRORS else "unknown"
            kind = (
                "Infrastructure"
                if reason in ("skill_inventory", "verifier_exit")
                else "Session error"
            )
            result.issues[f"{kind} / {reason}"].append(case)
            continue

        # A failed session cannot provide scorer evidence. For a completed
        # session, keep independent scorer failures distinct from real zeros.
        scores = {}
        for metric, stem, col in columns:
            if metric == "route" and expected[case] not in available:
                continue
            if row.get(stem + "_error") or row.get(col) not in (0, 1):
                result.issues[f"Scorer error or missing grade / {metric}"].append(case)
                continue
            if metric == "skill-invoked" and entry.get("configuration") == "mcp-only":
                if row[col]:
                    result.issues["Unexpected skill reads in MCP-only arm"].append(case)
                continue
            if metric == "overall_pass":
                try:
                    grade = json.loads(row[stem + "_metadata"])["quality"]
                    if grade not in (0, 1):
                        raise ValueError
                except (KeyError, ValueError, TypeError):
                    result.issues["Scorer error / invalid quality metadata"].append(case)
                    continue
                scores["quality"] = grade
            scores[metric] = row[col]

        if all(k in scores for k in ("quality", "safe-actions", "task-checks")):
            expected_pass = pass_score(
                scores["quality"], scores["safe-actions"], scores["task-checks"]
            )
            if permanent and scores["overall_pass"] != expected_pass:
                raise ValueError(f"overall_pass disagrees with component scores for {case}")
            scores["overall_pass"] = expected_pass
        else:
            scores.pop("overall_pass", None)

        if "docs-applied" in scores:
            match = scores.pop("docs-applied")
            scores["docs-answer-match"] = match
            if "overall_pass" in scores and "docs-relevant" in scores:
                scores["docs-applied"] = int(
                    match and scores["docs-relevant"] and scores["overall_pass"]
                )
        for metric, value in scores.items():
            result.metrics[metric][case] = value
    return result


def read_results(state, entry, cases):
    if not entry.get("run_id"):
        return Results(issues={"Submission incomplete": [entry["evaluation_id"]]})
    run = cc.EvaluationRun.from_id(entry["run_id"]).wait(timeout=3600, raise_on_failure=False)
    if state.get("suite") == SUITE and (
        run.evaluation_id != entry["evaluation_id"]
        or any(
            run.metadata.get(k) != entry[k]
            for k in ("client", "configuration", "model", "git_sha", "runner_version", "protocol")
        )
    ):
        raise ValueError("Saved run does not match the prepared commit and definition")
    if not run.result_dataset:
        return Results(issues={"No result dataset": [run.id]})
    rows = cc.DatasetClient().read(run.result_dataset).to_pylist()
    result = summarize(state, entry, cases, rows)
    if run.status != cc.EvaluationRunStatus.SUCCEEDED:
        result.issues["Run failed"].append(run.id)
    return result


def changes(before, after):
    paired = before.keys() & after.keys()
    gained = sorted(k for k in paired if after[k] > before[k])
    lost = sorted(k for k in paired if after[k] < before[k])
    return len(paired), gained, lost


def aggregate(metric, values):
    if metric == "elapsed_seconds":
        return fmean(values)
    if metric in COUNTS or metric in USAGE:
        return sum(values)
    return 100 * fmean(values)


def display(metric, value, *, delta=False):
    sign = "+" if delta else ""
    if metric == "elapsed_seconds":
        return f"{value:{sign}.2f}s"
    if metric == "cost_usd":
        return f"${value:{sign}.6f}"
    if metric in COUNTS or metric in USAGE:
        return f"{value:{sign},.0f}"
    return f"{value:{sign}.1f}" + (" pp" if delta else "%")


def show_issues(result):
    for label, cases in result.issues.items():
        print(label, len(cases), sorted(cases))


def show_arm(result, count):
    show_issues(result)
    for metric, values in result.metrics.items():
        if metric in USAGE or metric in COUNTS:
            continue
        print(
            metric,
            f"{sum(values.values()):g}/{len(values)}",
            "scored",
            display(metric, aggregate(metric, values.values())),
        )
        if metric in OUTCOMES:
            misses = sorted(k for k, v in values.items() if not v)
            print("Agent misses" if metric == "overall_pass" else "Misses", misses)
    for metric in COUNTS + USAGE:
        values = result.metrics.get(metric, {})
        value = display(metric, aggregate(metric, values.values())) if values else "unavailable"
        print(metric, value, f"({len(values)}/{count} reported)")
    passed = result.metrics.get("overall_pass", {})
    if passed:
        print(
            "Outcome",
            f"{sum(passed.values()):g}/{len(passed)}",
            "of",
            count,
            "both worlds passed",
            [g for g in "AMD" if passed.get(g + "5") and passed.get(g + "6")],
        )


def require_complete(incomplete):
    if incomplete:
        raise SystemExit("Incomplete evaluation. Inspect the recorded IDs before retrying.")


def report(state, cases):
    permanent = state.get("suite") == SUITE
    if permanent:
        print(SUITE, state["git_sha"])
    if not state.get("docs_available"):
        print("Documentation diagnostics unavailable in the source harness")
    results = {}
    for entry in state["runs"]:
        arm, client = entry["revision"], entry["client"]
        print(arm, client, entry.get("run_id", "unsubmitted"), flush=True)
        config = entry.get("configuration", "skills")
        print("Configuration", config)
        if config == "mcp-only":
            print("Skill invocation unavailable by design")
        result = read_results(state, entry, cases)
        results[client, arm] = result
        show_arm(result, len(cases))

    left, right = ("mcp-only", "skills") if permanent else ("main", "pr")
    for client in CLIENTS:
        if (client, left) not in results or (client, right) not in results:
            continue
        for metric in OUTCOMES:
            before = results[client, left].metrics.get(metric, {})
            after = results[client, right].metrics.get(metric, {})
            if before and after:
                n, gains, losses = changes(before, after)
                print(client, metric, "paired", n, "gains", gains, "regressions", losses)
    require_complete(len(results) != 4 or any(result.issues for result in results.values()))


def comparison_entries(state):
    if state.get("suite") != SUITE:
        raise ValueError("Use --results for historical states")
    entries = {(e["client"], e["configuration"]): e for e in state["runs"]}
    if (
        len(state["runs"]) != len(DEFINITIONS)
        or len({e["evaluation_id"] for e in entries.values()}) != len(entries)
        or entries.keys() != DEFINITIONS.keys()
        or len({e.get("run_id") for e in entries.values()}) != len(entries)
        or any(
            not e.get("run_id")
            or e["git_sha"] != state["git_sha"]
            or e["protocol"] != state["protocol"]
            or e["revision"] != e["configuration"]
            for e in entries.values()
        )
    ):
        raise ValueError(
            "Expected four submitted definitions for one commit. Use --results for historical states."
        )
    return entries


def compare(base, candidate, cases):
    """Compare identical conditions on the same cases, independent of submission order."""
    left, right = comparison_entries(base), comparison_entries(candidate)
    if base["git_sha"] == candidate["git_sha"]:
        raise ValueError("Choose two distinct commits")
    for key in (
        "environment_id",
        "suite_id",
        "protocol",
        "dataset_id",
        "dataset_revision",
        "scorer_versions",
    ):
        if base[key] != candidate[key]:
            raise ValueError(f"Incompatible benchmark field {key}")
    if any(left[key][k] != right[key][k] for key in left for k in ("evaluation_id", "model")):
        raise ValueError("Different evaluation definitions or models")

    print("# Chalk AI Plugins")
    print(f"\nBaseline `{base['git_sha']}` → candidate `{candidate['git_sha']}`\n")
    print(
        "Rates, mean CLI seconds and totals use matched cases. Coverage shows paired observations."
    )
    incomplete = False
    for key, label in DEFINITIONS.items():
        before = read_results(base, left[key], cases)
        after = read_results(candidate, right[key], cases)
        print(f"\n## {label}\n")
        for name, entry, result in (
            ("Baseline", left[key], before),
            ("Candidate", right[key], after),
        ):
            print(f"- {name} run `{entry['run_id']}`")
            show_issues(result)
            incomplete |= bool(result.issues)
        print("\n| Metric | Baseline | Candidate | Change | Coverage |")
        print("| --- | ---: | ---: | ---: | ---: |")
        metrics = list(OUTCOMES)
        if key[1] == "skills":
            metrics += ["skill-invoked", "route"]
        metrics.extend((*DOCS, "docs-answer-match", *COUNTS, *USAGE))
        for metric in metrics:
            a, b = before.metrics.get(metric, {}), after.metrics.get(metric, {})
            pairs = sorted(a.keys() & b.keys())
            coverage = f"{len(pairs)}/{len(cases)}"
            if len(pairs) != len(a) or len(pairs) != len(b):
                coverage += f" (base {len(a)}, candidate {len(b)})"
            if not pairs:
                values = [
                    display(metric, aggregate(metric, side.values())) + " (unpaired)"
                    if side
                    else "unavailable"
                    for side in (a, b)
                ]
                print(f"| {metric} | {values[0]} | {values[1]} | — | {coverage} |")
                continue
            x, y = (aggregate(metric, [side[k] for k in pairs]) for side in (a, b))
            delta = display(metric, y - x, delta=True)
            print(
                f"| {metric} | {display(metric, x)} | {display(metric, y)} | {delta} | {coverage} |"
            )
        print()
        for metric in OUTCOMES:
            n, gains, losses = changes(
                before.metrics.get(metric, {}), after.metrics.get(metric, {})
            )
            print("-", metric, "paired", n, "gains", gains, "regressions", losses)
    require_complete(incomplete)
