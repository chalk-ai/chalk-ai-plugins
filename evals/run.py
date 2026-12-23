# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["chalkcompute==2.15.8", "pyarrow"]
# ///
"""Compare two Git revisions on the same Chalk evaluation dataset."""

import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

import chalkcompute as cc
import tasks

ROOT = Path(__file__).resolve().parent
CLIENTS = ("claude", "codex")
BUILD_TIMEOUT_SECONDS = 30 * 60


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT.parent)


def snapshot(commit, directory, *, mcp_only=False):
    """Only expose this revision's skills. No live MCP, plugin hooks, or answer key."""
    directory.mkdir(parents=True, exist_ok=True)
    for src in [*(ROOT / "sandbox").glob("*.py"), ROOT / "sandbox/docs.json"]:
        shutil.copyfile(src, directory / src.name)
    if mcp_only:
        (directory / "mcp_only").touch()
        return []
    prefix = "plugins/chalk/skills/"
    paths = git("ls-tree", "-r", "--name-only", "-z", commit, "--", ":(top)" + prefix)
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        name = raw.decode()
        path = Path(name).relative_to(prefix)
        if ".." in path.parts or path.suffix not in {".md", ".py"}:
            raise ValueError(f"Review unexpected skill resource {name}")
        out = directory / "plugin/skills" / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(git("show", f"{commit}:{name}"))
    skills = sorted(p.parent.name for p in (directory / "plugin/skills").glob("*/SKILL.md"))
    if not skills:
        raise ValueError(f"No skills in {commit}")
    manifest = directory / "plugin/.claude-plugin/plugin.json"
    manifest.parent.mkdir()
    version = json.loads(git("show", f"{commit}:plugins/chalk/.claude-plugin/plugin.json"))[
        "version"
    ]
    manifest.write_text(
        json.dumps({"name": "chalk", "version": version, "description": "Chalk skill evaluation"})
    )
    return skills


def image_recipe(directory):
    # A fixture plus skills exceeds the SDK's 32 KiB total inline copy limit.
    # Image.build pins the staged directory to an immutable volume version.
    return (
        cc.Image.base("node:22-bookworm-slim")
        .apt_install(["python3", "python3-venv", "ca-certificates", "git", "ripgrep"])
        .run_commands(
            "python3 -m venv /opt/eval && /opt/eval/bin/pip install mcp==1.26.0",
            "npm install --global @anthropic-ai/claude-code@2.1.352 @openai/codex@0.178.0",
            "claude --version && codex --version",
        )
        .add_local_dir(str(directory), "/opt/runner", strategy="volume")
    )


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument(
        "--mcp-only",
        choices=["main", "pr"],
        help="Omit the entire skill bundle from this arm while retaining the same mock tools",
    )
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--claude-model", default="claude-opus-5-6")
    parser.add_argument("--codex-model", default="gpt-6.3-astra")
    parser.add_argument(
        "--gateway-url",
        default="https://api.chalk.ai/v1/router",
        help="Chalk API host and /v1/router path for --gateway-secret",
    )
    parser.add_argument(
        "--gateway-secret", help="Name of a Chalk-managed gateway secret shared across clients"
    )
    parser.add_argument(
        "--judge", help="Chalk judge model ID. Omit for deterministic scoring only."
    )
    parser.add_argument(
        "--judge-provider",
        choices=["router", "openai"],
        default="router",
        help="Use the Chalk router identity or the managed OPENAI_API_KEY for --judge",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--prepare",
        type=Path,
        metavar="STATE",
        help="Deploy all four evaluations without starting runs",
    )
    action.add_argument(
        "--resume-prepare",
        type=Path,
        metavar="STATE",
        help="Reuse the uploaded dataset if preparation failed before creating any evaluation",
    )
    action.add_argument(
        "--start", type=Path, metavar="STATE", help="Start a prepared comparison once"
    )
    action.add_argument(
        "--submit",
        type=Path,
        metavar="STATE",
        help="Launch the 72 sandbox sessions and save run IDs here",
    )
    action.add_argument(
        "--results", type=Path, metavar="STATE", help="Wait for existing runs without resubmitting"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"https://api(?:\.[a-z0-9-]+)*\.chalk\.ai/v1/router", args.gateway_url):
        parser.error("Use a Chalk HTTPS endpoint ending in /v1/router for --gateway-url")
    return args


def deploy_scorers(prefix, judge, provider, *, docs, reuse_route):
    scorers = []
    functions = [tasks.skill_invoked, tasks.safe_actions, tasks.task_checks]
    if not reuse_route:
        functions.append(tasks.route)
    if docs:
        from doc_scores import docs_applied, docs_read, docs_relevant, docs_searched

        functions.extend((docs_searched, docs_read, docs_relevant, docs_applied))
    for f in functions:
        scorer = cc.RemoteFunction(
            f,
            name=f"{prefix}-{f.__name__.replace('_', '-')}",
            image=cc.Image.debian_slim().add_local_python_source("verify_code")
            if f is tasks.task_checks
            else None,
            min_replicas=0,
            target_queue_depth=1,
        )
        scorer.deploy(build_timeout=BUILD_TIMEOUT_SECONDS)
        scorers.append(scorer)
    if judge:
        os.environ.update(
            EVAL_JUDGE_MODEL=judge,
            EVAL_JUDGE_NAME=prefix + "-quality",
            EVAL_JUDGE_PROVIDER=provider,
        )
        from quality import judge as quality_scorer

        quality_scorer.deploy(build_timeout=BUILD_TIMEOUT_SECONDS)
        scorers.append(quality_scorer)
    return scorers


def unsupported(cases, skills):
    return sorted(
        c["case_id"] for c in cases if c["expected_skill"] and c["expected_skill"] not in skills
    )


def save(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        json.dump(state, tmp, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(path)


def prepare(args, cases, revisions, staged, inventories):
    path = args.submit or args.prepare or args.resume_prepare
    if args.resume_prepare:
        state = json.loads(path.read_text())
        prefix = state["prefix"]
        suite = next(
            s
            for s in cc.EvaluationSuite.list_all()
            if s.id == state["suite_id"] and s.name == prefix
        )
        if state["runs"] or list(suite.evaluations(limit=1)):
            raise ValueError(
                "This suite has evaluations. Inspect the recorded IDs before retrying."
            )
        dataset = cc.DatasetRevisionRef(
            dataset_id=state["dataset_id"], revision_id=state["dataset_revision"]
        )
        remote = cc.DatasetClient().read(dataset).to_pylist()
        if sorted(remote, key=lambda c: c["case_id"]) != sorted(cases, key=lambda c: c["case_id"]):
            raise ValueError("The uploaded scenarios do not match this checkout")
    else:
        prefix = "skills-" + uuid.uuid4().hex[:10]
        path.touch(exist_ok=False)
        print("Resource prefix", prefix, flush=True)
        suite = cc.EvaluationSuite.create(prefix)
        state = {"prefix": prefix, "runs": [], "suite_id": suite.id}
        save(path, state)
        dataset = cc.DatasetClient().upload(prefix + "-cases", cases)
        state.update(dataset_id=dataset.dataset_id, dataset_revision=dataset.revision_id)
    state.update(
        skills=inventories, judge=args.judge, harness_sha=git("rev-parse", "HEAD").decode().strip()
    )
    save(path, state)
    state.update(docs_available=True, skill_invoked=True)
    scorers = deploy_scorers(prefix, args.judge, args.judge_provider, docs=True, reuse_route=False)
    for arm, sha in revisions.items():
        built = image_recipe(staged / arm).build(materialize=True, timeout=BUILD_TIMEOUT_SECONDS)
        for client in CLIENTS:
            model = getattr(args, client + "_model")
            name = f"{prefix}-{arm}-{client}"
            task = cc.RemoteFunction(
                tasks.run_agent,
                name=name,
                chalk_identity=True,
                env={
                    "EVAL_CLIENT": client,
                    "EVAL_VERIFIER": (ROOT / "verify_code.py").read_text(),
                    "EVAL_MODEL": model,
                    "EVAL_IMAGE": built.to_json(),
                    "EVAL_BASE_URL": args.gateway_url if args.gateway_secret else "",
                    "EVAL_GATEWAY_ENV": suite.environment_id if args.gateway_secret else "",
                    "EVAL_SECRET": args.gateway_secret
                    or ("ANTHROPIC_API_KEY" if client == "claude" else "OPENAI_API_KEY"),
                },
                concurrency=cc.ConcurrencyPolicy(max_concurrent=2),
                min_replicas=0,
                max_replicas=1,
                target_queue_depth=1,
                retries=0,
                call_timeout=465,
            )
            task.deploy(build_timeout=BUILD_TIMEOUT_SECONDS)
            definition = cc.Evaluation.create(
                name, dataset=dataset, task=task, scorers=scorers, suite_id=suite.id
            )
            metadata = {
                "client": client,
                "model": model,
                "revision": arm,
                "git_sha": sha,
                "harness_sha": state["harness_sha"],
                "configuration": "skills" if inventories[arm] else "mcp-only",
            }
            entry = dict(metadata, evaluation_id=definition.id)
            state["runs"].append(entry)
            save(path, state)
            print("Prepared", name, definition.id, flush=True)
    return state


def start(path):
    state = json.loads(path.read_text())
    entries = state["runs"]
    expected = {(arm, c) for arm in ("main", "pr") for c in CLIENTS}
    if (
        len(entries) != 4
        or {(e["revision"], e["client"]) for e in entries} != expected
        or any("run_id" in e for e in entries)
    ):
        raise ValueError("Expected four unstarted evaluations. Inspect the suite before retrying.")
    definitions = [cc.Evaluation.from_id(e["evaluation_id"]) for e in entries]
    # Reserve this submission before the first RPC. Never retry an ambiguous launch.
    path.with_name(path.name + ".started").touch(exist_ok=False)
    for definition, entry in zip(definitions, entries, strict=True):
        metadata = {
            k: entry[k]
            for k in ("client", "model", "revision", "git_sha", "configuration", "harness_sha")
        }
        run = definition.run(metadata=metadata)
        entry["run_id"] = run.id
        save(path, state)
        print(entry["revision"], entry["client"], run.id, run.status, flush=True)
    return state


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


def report(state, cases):
    expected_ids = {c["case_id"] for c in cases}
    errors = 0
    scores = {}
    for entry in state["runs"]:
        arm, client = entry["revision"], entry["client"]
        if not entry.get("run_id"):
            print(arm, client, "submission incomplete", entry["evaluation_id"])
            errors += 1
            continue
        run = cc.EvaluationRun.from_id(entry["run_id"]).wait(timeout=3600, raise_on_failure=False)
        if not run.result_dataset:
            print(arm, client, run.id, run.status, "no result dataset")
            errors += 1
            continue
        rows = cc.DatasetClient().read(run.result_dataset).to_pylist()
        if len(rows) != len(cases) or {r["case_id"] for r in rows} != expected_ids:
            raise ValueError("Result rows do not match the scenario set")
        print(arm, client, run.id, run.status, flush=True)
        if run.status != cc.EvaluationRunStatus.SUCCEEDED:
            errors += 1
        config = entry.get("configuration", "skills")
        print("Configuration", config)
        errors_by_case = {}
        for r in rows:
            if r.get("output_error"):
                errors_by_case[r["case_id"]] = "task error"
            elif r.get("output") and (error := json.loads(r["output"]).get("error")):
                errors_by_case[r["case_id"]] = error
        if errors_by_case:
            print("Session errors", errors_by_case)
            errors += len(errors_by_case)
        metrics = ["safe-actions", "task-checks"] + (["quality"] if state["judge"] else [])
        if state.get("skill_invoked"):
            metrics.append("skill-invoked")
        if state.get("docs_available"):
            metrics.extend(("docs-searched", "docs-read", "docs-relevant", "docs-applied"))
        else:
            print("Documentation diagnostics unavailable in the source harness")
        if config == "skills":
            metrics.append("route")
        eligible = {c["case_id"] for c in cases if c["expected_skill"] in state["skills"][arm]}
        stems = score_columns(entry["evaluation_id"], rows[0])
        for metric in metrics:
            prefix = (
                state.get("route_prefix", state["prefix"]) if metric == "route" else state["prefix"]
            )
            name = f"{prefix}-{metric}"
            stem = stems.get(name, name)
            col = stem if stem in rows[0] else stem + "_value"
            if col not in rows[0]:
                print("Missing score column", col)
                errors += 1
                continue
            valid = [
                r
                for r in rows
                if r["case_id"] not in errors_by_case
                and not r.get(stem + "_error")
                and r[col] in (0, 1)
            ]
            errors += len(rows) - len(valid)
            if metric == "route":
                valid = [r for r in valid if r["case_id"] in eligible]
            scores.setdefault((client, metric), {})[arm] = {r["case_id"]: r[col] for r in valid}
            if metric == "skill-invoked" and config == "mcp-only":
                unexpected = sorted(r["case_id"] for r in valid if r[col])
                if unexpected:
                    print("Unexpected skill reads in MCP-only arm", unexpected)
                    errors += len(unexpected)
                else:
                    print("Skill invocation unavailable by design")
                continue
            label = "docs-answer-match" if metric == "docs-applied" else metric
            print(label, f"{sum(r[col] for r in valid):g}/{len(valid)}", "scored", flush=True)
            if metric in {"task-checks", "safe-actions", "quality", "route"}:
                print("Misses", sorted(r["case_id"] for r in valid if not r[col]))
        criteria = ("safe-actions", "task-checks", "quality")
        if state["judge"] and all(arm in scores.get((client, m), {}) for m in criteria):
            checks = [scores[(client, m)][arm] for m in criteria]
            valid_ids = set.intersection(*(set(s) for s in checks))
            outcomes = {k: min(s[k] for s in checks) for k in valid_ids}
            scores.setdefault((client, "outcome"), {})[arm] = outcomes
            if state.get("docs_available") and (client, "docs-applied") in scores:
                matched = scores[(client, "docs-applied")].get(arm, {})
                relevant = scores.get((client, "docs-relevant"), {}).get(arm, {})
                eligible_docs = {k for k in valid_ids & matched.keys() if relevant.get(k)}
                print(
                    "Passed with matching documentation evidence",
                    sum(matched[k] and outcomes[k] for k in eligible_docs),
                    "of",
                    len(eligible_docs),
                    "relevant reads",
                )
            print(
                "Outcome",
                f"{sum(outcomes.values()):g}/{len(outcomes)}",
                "of 18",
                "both worlds passed",
                [g for g in "AMD" if outcomes.get(g + "5") and outcomes.get(g + "6")],
            )
    for (client, metric), arms in scores.items():
        # A change in lookup or invocation frequency alone has no success direction.
        if metric in {"route", "skill-invoked"} or metric.startswith("docs-"):
            continue
        if set(arms) != {"main", "pr"}:
            continue
        base, candidate = arms["main"], arms["pr"]
        paired = base.keys() & candidate.keys()
        gained = sorted(k for k in paired if candidate[k] > base[k])
        lost = sorted(k for k in paired if candidate[k] < base[k])
        print(client, metric, "paired", len(paired), "gains", gained, "regressions", lost)

    if errors or len(state["runs"]) != 4:
        raise SystemExit("Incomplete evaluation. Inspect the recorded IDs before retrying.")


def validate(cases):
    expected = {f"{group}{i}" for group in "AMD" for i in range(1, 7)}
    if len(cases) != 18 or {c["case_id"] for c in cases} != expected:
        raise ValueError("Expected the fixed 18 distinct cases")
    if any(c["case_id"] != c["mode"] for c in cases):
        raise ValueError("Each case must select its own fixture")
    prompts = {c["case_id"]: (c["question"], c["evidence"]) for c in cases}
    if any(prompts[g + "5"] != prompts[g + "6"] for g in "AMD") or len(set(prompts.values())) != 15:
        raise ValueError("Expected three pairs with identical prompts and context")


def main():
    args = options()
    cases = json.loads((ROOT / "cases.json").read_text())
    validate(cases)
    if args.start:
        report(start(args.start), cases)
        return
    if args.results:
        report(json.loads(args.results.read_text()), cases)
        return
    if (args.submit or args.prepare or args.resume_prepare) and git(
        "status", "--porcelain", "--", "evals"
    ):
        raise ValueError("Commit the evaluation harness before preparing hosted runs")
    refs = {"main": args.base, "pr": args.candidate}
    revisions = {
        arm: git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
        for arm, ref in refs.items()
    }
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)
        inventories = {}
        for arm, sha in revisions.items():
            inventories[arm] = snapshot(sha, staged / arm, mcp_only=arm == args.mcp_only)
            print(arm, sha, inventories[arm])
            print("Unavailable skill", unsupported(cases, inventories[arm]))
            image_recipe(staged / arm)
        print("18 scenarios x 2 clients x 2 revisions = 72 sandbox sessions")
        if not (args.submit or args.prepare or args.resume_prepare):
            print("Preview only. No deployments, uploads or model requests.")
            return
        prepare(args, cases, revisions, staged, inventories)
    if args.submit:
        report(start(args.submit), cases)


if __name__ == "__main__":
    main()
