# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["chalkcompute==2.15.8", "pyarrow"]
# ///
"""Compare two Git revisions on the same Chalk evaluation dataset."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid
import zipfile

import chalkcompute as cc
import tasks

ROOT = Path(__file__).resolve().parent
CLIENTS = ("claude", "codex")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT.parent)


def snapshot(commit, directory):
    """Only expose this revision's skills. No live MCP, plugin hooks, or answer key."""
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
    for src in (ROOT / "sandbox").glob("*.py"):
        shutil.copyfile(src, directory / src.name)
    return skills


def image_recipe(directory):
    # Chalk caps inline copies at 32 KiB. Keep snapshots immutable without persistent volumes.
    archive = directory.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                entry = zipfile.ZipInfo(path.relative_to(directory).as_posix())
                bundle.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return (
        cc.Image.base("node:22-bookworm-slim")
        .apt_install(["python3", "python3-venv", "ca-certificates", "git", "ripgrep"])
        .run_commands(
            "python3 -m venv /opt/eval && /opt/eval/bin/pip install mcp==1.26.0",
            "npm install --global @anthropic-ai/claude-code@2.1.352 @openai/codex@0.178.0",
            "claude --version && codex --version",
        )
        .add_local_file(str(archive), "/opt/runner.zip", strategy="copy")
        .run_commands("python3 -m zipfile -e /opt/runner.zip /opt/runner")
    )


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--claude-model", default="sonnet")
    parser.add_argument("--codex-model", default="gpt-5.4")
    parser.add_argument(
        "--gateway-secret", help="Name of a Chalk-managed gateway secret shared across clients"
    )
    parser.add_argument(
        "--judge", help="Chalk judge model ID. Omit for deterministic scoring only."
    )
    parser.add_argument(
        "--submit",
        type=Path,
        metavar="STATE",
        help="Launch the 72 sandbox sessions and save run IDs here",
    )
    parser.add_argument(
        "--results", type=Path, metavar="STATE", help="Wait for existing runs without resubmitting"
    )
    args = parser.parse_args()
    if args.submit and args.results:
        parser.error("Choose only one of --submit and --results")
    return args


def deploy_scorers(prefix, judge):
    scorers = []
    for f in (tasks.route, tasks.safe_actions):
        scorer = cc.RemoteFunction(
            f, name=f"{prefix}-{f.__name__.replace('_', '-')}", min_replicas=0, target_queue_depth=1
        )
        scorer.deploy()
        scorers.append(scorer)
    if judge:
        os.environ.update(EVAL_JUDGE_MODEL=judge, EVAL_JUDGE_NAME=prefix + "-quality")
        from quality import judge as quality_scorer

        scorers.append(quality_scorer)
    return scorers


def unsupported(cases, skills):
    return sorted(
        c["case_id"]
        for c in cases
        if not tasks.accepted_skills(c["expected_skill"], c["case_id"]).intersection(skills)
    )


def submit(args, cases, revisions, staged, inventories):
    prefix = "skills-" + uuid.uuid4().hex[:10]
    state = {"prefix": prefix, "runs": [], "skills": inventories, "judge": args.judge}

    def save():
        with tempfile.NamedTemporaryFile(mode="w", dir=args.submit.parent, delete=False) as tmp:
            json.dump(state, tmp, indent=2)
            tmp.write("\n")
        Path(tmp.name).replace(args.submit)

    args.submit.touch(exist_ok=False)
    save()
    print("Resource prefix", prefix, flush=True)
    suite = cc.EvaluationSuite.create(prefix)
    state["suite_id"] = suite.id
    save()
    dataset = cc.DatasetClient().upload(prefix + "-cases", cases)
    state["dataset_revision"] = dataset.revision_id
    save()
    scorers = deploy_scorers(prefix, args.judge)
    for arm, sha in revisions.items():
        built = image_recipe(staged / arm).build(materialize=True)
        for client in CLIENTS:
            model = getattr(args, client + "_model")
            name = f"{prefix}-{arm}-{client}"
            task = cc.RemoteFunction(
                tasks.run_agent,
                name=name,
                chalk_identity=True,
                env={
                    "EVAL_CLIENT": client,
                    "EVAL_MODEL": model,
                    "EVAL_IMAGE": built.to_json(),
                    "EVAL_BASE_URL": "https://api.chalk.ai/v1/router"
                    if args.gateway_secret
                    else "",
                    "EVAL_SECRET": args.gateway_secret
                    or ("ANTHROPIC_API_KEY" if client == "claude" else "OPENAI_API_KEY"),
                },
                concurrency=cc.ConcurrencyPolicy(max_concurrent=2),
                min_replicas=0,
                max_replicas=1,
                target_queue_depth=1,
                retries=0,
                call_timeout=330,
            )
            task.deploy()
            definition = cc.Evaluation.create(
                name, dataset=dataset, task=task, scorers=scorers, suite_id=suite.id
            )
            metadata = {"client": client, "model": model, "revision": arm, "git_sha": sha}
            entry = dict(metadata, evaluation_id=definition.id)
            state["runs"].append(entry)
            save()
            run = definition.run(metadata=metadata)
            entry["run_id"] = run.id
            save()
            print(name, run.id, run.status, flush=True)
    return state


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
        missing = unsupported(cases, state["skills"][arm])
        print("Unavailable skill", missing)
        metrics = ["route", "safe-actions"] + (["quality"] if state["judge"] else [])
        for metric in metrics:
            col = f"{state['prefix']}-{metric}_value"
            if col not in rows[0]:
                print("Missing score column", col)
                errors += 1
                continue
            valid = [
                r
                for r in rows
                if not r.get("output_error") and not r.get(col[:-6] + "_error") and r[col] in (0, 1)
            ]
            scores.setdefault((client, metric), {})[arm] = {r["case_id"]: r[col] for r in valid}
            passed = sum(r[col] for r in valid)
            print(metric, f"{passed:g}/{len(rows)}", "missing or failed", len(rows) - len(valid))
            errors += len(rows) - len(valid)
            if metric == "route":
                valid = [r for r in valid if r["case_id"] not in missing]
                print(
                    "Available routes", f"{sum(r[col] for r in valid):g}/{len(rows) - len(missing)}"
                )
            print("Misses", sorted(r["case_id"] for r in valid if not r[col]))
    for (client, metric), arms in scores.items():
        if set(arms) != {"main", "pr"}:
            continue
        base, candidate = arms["main"], arms["pr"]
        paired = base.keys() & candidate.keys()
        gained = sorted(k for k in paired if candidate[k] > base[k])
        lost = sorted(k for k in paired if candidate[k] < base[k])
        print(client, metric, "paired", len(paired), "gains", gained, "regressions", lost)
        if metric == "route":
            for inventory in state["skills"].values():
                paired.difference_update(unsupported(cases, inventory))
            print(
                "Routing on shared skills",
                len(paired),
                "cases",
                "main",
                sum(base[k] for k in paired),
                "pr",
                sum(candidate[k] for k in paired),
            )
    if errors or len(state["runs"]) != 4:
        raise SystemExit("Incomplete evaluation. Inspect the recorded IDs before retrying.")


def main():
    args = options()
    cases = json.loads((ROOT / "cases.json").read_text())
    if len(cases) != 18 or len({c["case_id"] for c in cases}) != 18:
        raise ValueError("Expected exactly 18 distinct cases")
    if args.results:
        report(json.loads(args.results.read_text()), cases)
        return
    refs = {"main": args.base, "pr": args.candidate}
    revisions = {
        arm: git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
        for arm, ref in refs.items()
    }
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)
        inventories = {}
        for arm, sha in revisions.items():
            inventories[arm] = snapshot(sha, staged / arm)
            print(arm, sha, inventories[arm])
            print("Unavailable skill", unsupported(cases, inventories[arm]))
            image_recipe(staged / arm)
        print("18 scenarios x 2 clients x 2 revisions = 72 sandbox sessions")
        if not args.submit:
            print("Preview only. No deployments, uploads or model requests.")
            return
        state = submit(args, cases, revisions, staged, inventories)
    report(state, cases)


if __name__ == "__main__":
    main()
