"""Persist a single benchmark per environment and append runs by commit."""

import json
from pathlib import Path
import tempfile

import chalkcompute as cc
from connectrpc.code import Code
from connectrpc.errors import ConnectError

SUITE = "Chalk AI Plugins"
CLIENTS = {"claude": "Claude Code", "codex": "Codex"}
CONFIGURATIONS = {"skills": "Skills + MCP", "mcp-only": "MCP only"}
DEFINITIONS = {
    (client, config): f"{label} / {arm}"
    for client, label in CLIENTS.items()
    for config, arm in CONFIGURATIONS.items()
}


def save(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        json.dump(state, tmp, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(path)


def lookup(*, create=False):
    matches = [s for s in cc.EvaluationSuite.list_all() if s.name == SUITE]
    if not matches and create:
        return cc.EvaluationSuite.create(SUITE)
    if len(matches) != 1:
        raise ValueError(f"Expected one {SUITE} suite in this environment, found {len(matches)}")
    return matches[0]


def definitions(suite, protocol):
    """A partially initialized suite may be completed, never replaced."""
    found = {}
    for d in suite.evaluations():
        key = (d.metadata.get("client"), d.metadata.get("configuration"))
        if key in found or DEFINITIONS.get(key) != d.name or d.metadata.get("protocol") != protocol:
            raise ValueError(f"Unexpected, duplicate or incompatible definition {d.id} in {SUITE}")
        found[key] = d
    if found:
        first = next(iter(found.values()))
        for d in found.values():
            if (
                d.dataset != first.dataset
                or d.metadata["image"] != first.metadata["image"]
                or {s.function_version_id for s in d.scorers}
                != {s.function_version_id for s in first.scorers}
            ):
                raise ValueError("Definitions must share a dataset revision, image and scorers")
    return found


def check_overall_name():
    # This is the only unprefixed catalog name. Don't redeploy an unrelated scorer.
    try:
        cc.RemoteFunction.from_name("overall_pass")
    except ConnectError as exc:
        if exc.code == Code.NOT_FOUND:
            return
        raise
    raise ValueError("overall_pass already exists. Inspect the function before initializing.")


def check_versions(versions):
    # The service dispatches by function name. Decline a changed deployment
    # even though each definition also records the original version ID.
    for name, version in versions.items():
        if cc.RemoteFunction.from_name(name).version_info.id != version:
            raise ValueError(f"{name} no longer serves the expected version")


def existing_run(definition, sha):
    matches = [r for r in definition.runs() if r.metadata.get("git_sha") == sha]
    if len(matches) > 1:
        raise ValueError(f"Multiple runs for {sha} in {definition.name}")
    return matches[0] if matches else None


def start(path):
    state = json.loads(path.read_text())
    entries = state["runs"]
    if (
        state.get("suite") != SUITE
        or len(entries) != len(DEFINITIONS)
        or {(e["client"], e["configuration"]) for e in entries} != DEFINITIONS.keys()
        or any("run_id" in e or e["git_sha"] != state["git_sha"] for e in entries)
    ):
        raise ValueError("Expected four prepared definitions for a single commit")
    suite = lookup()
    if suite.id != state["suite_id"] or suite.environment_id != state["environment_id"]:
        raise ValueError("Prepared suite does not match the active Chalk environment")
    found = definitions(suite, state["protocol"])
    check_versions(state["scorer_versions"])
    pending = []
    for e in entries:
        d = found[e["client"], e["configuration"]]
        if (
            d.id != e["evaluation_id"]
            or d.dataset_revision_id != state["dataset_revision"]
            or d.dataset_id != state["dataset_id"]
            or d.metadata["model"] != e["model"]
            or {s.function_version_id for s in d.scorers} != set(state["scorer_versions"].values())
        ):
            raise ValueError(f"Prepared definition does not match {d.name}")
        check_versions({d.metadata["task"]: d.task_function_version_id})
        prior = existing_run(d, state["git_sha"])
        if prior and any(
            prior.metadata.get(k) != e[k] for k in ("client", "configuration", "model", "protocol")
        ):
            raise ValueError(f"Incompatible prior run {prior.id} for {d.name}")
        pending.append((d, e, prior))

    # Reserve before the first RPC. A fresh preparation can recover a partial
    # submission from server history once any ambiguous RPC has settled.
    path.with_name(path.name + ".started").touch(exist_ok=False)
    for d, entry, prior in pending:
        if prior:
            run = prior
            for field in ("runner_version", "harness_sha"):
                entry[field] = run.metadata[field]
        else:
            metadata = {k: v for k, v in entry.items() if k != "evaluation_id"}
            run = d.run(metadata=metadata)
        entry["run_id"] = run.id
        save(path, state)
        print("Reused" if prior else "Started", d.name, run.id, run.status, flush=True)
    return state
