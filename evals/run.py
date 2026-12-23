# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["chalkcompute==2.15.8", "pyarrow"]
# ///
"""Benchmark one Git commit against MCP-only in four stable Chalk evaluations."""

import argparse
import hashlib
import inspect
import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

import chalkcompute as cc
import tasks
from history import (
    CLIENTS,
    CONFIGURATIONS,
    DEFINITIONS,
    SUITE,
    check_overall_name,
    definitions,
    lookup,
    save,
    start,
)

ROOT = Path(__file__).resolve().parent
BUILD_TIMEOUT_SECONDS = 30 * 60


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT.parent)


def snapshot(commit, directory, *, mcp_only=False):
    """Only expose this revision's skills. No live MCP, plugin hooks, or answer key."""
    directory.mkdir(parents=True, exist_ok=True)
    for src in [*(ROOT / "sandbox").glob("*.py"), ROOT / "sandbox/docs.json"]:
        shutil.copyfile(src, directory / src.name)
    (directory / "git_sha").write_text(commit + "\n")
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


def client_image():
    return (
        cc.Image.base("node:22-bookworm-slim")
        .apt_install(["python3", "python3-venv", "ca-certificates", "git", "ripgrep"])
        .run_commands(
            "python3 -m venv /opt/eval && /opt/eval/bin/pip install mcp==1.26.0",
            "npm install --global @anthropic-ai/claude-code@2.1.352 @openai/codex@0.178.0",
            "claude --version && codex --version",
        )
    )


def image_recipe(directory, base=None):
    # Stage only the files for this commit. Retain the SDK's materialized
    # image so attaching a new source version never rebuilds the CLIs.
    image = cc.Image.from_json(base) if base else client_image()
    return image.add_local_dir(str(directory), "/opt/runner", strategy="volume")


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--commit", default="HEAD", help="Git ref for the skill bundle (default HEAD)"
    )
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
        "--judge", help="Answer judge model ID, required when preparing or submitting."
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
        help="Create or reuse the four definitions without starting runs",
    )
    action.add_argument(
        "--resume-prepare",
        type=Path,
        metavar="STATE",
        help="Continue an interrupted preparation for the same commit",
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


def deploy_scorers(prefix, judge, provider, *, docs, legacy_rescore):
    scorers = []
    functions = [tasks.skill_invoked, tasks.safe_actions, tasks.task_checks]
    if not legacy_rescore:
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
        from quality import make_judge, make_overall_pass

        if legacy_rescore:
            answer_scorer = make_judge(prefix + "-quality", judge, provider)
        else:
            answer_scorer = make_overall_pass(judge, provider)
        answer_scorer.deploy(build_timeout=BUILD_TIMEOUT_SECONDS)
        scorers.append(answer_scorer)
    return scorers


def unsupported(cases, skills):
    return sorted(
        c["case_id"] for c in cases if c["expected_skill"] and c["expected_skill"] not in skills
    )


def protocol(args):
    """Changing the world, rubric or runtime would invalidate the score history."""
    files = [ROOT / f for f in ("tasks.py", "quality.py", "doc_scores.py", "verify_code.py")]
    files.extend(sorted((ROOT / "sandbox").glob("*.py")))
    files.append(ROOT / "sandbox/docs.json")
    settings = [
        args.claude_model,
        args.codex_model,
        args.judge,
        args.judge_provider,
        args.gateway_secret,
        args.gateway_url if args.gateway_secret else None,
        inspect.getsource(client_image),
    ]
    digest = hashlib.sha256(json.dumps(settings).encode())
    for file in files:
        digest.update(file.name.encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


def deploy_task(name, args, environment_id, client, config, image, volume):
    task = cc.RemoteFunction(
        tasks.run_agent,
        name=name,
        chalk_identity=True,
        env={
            "EVAL_CLIENT": client,
            "EVAL_CONFIGURATION": config,
            "EVAL_VERIFIER": (ROOT / "verify_code.py").read_text(),
            "EVAL_MODEL": getattr(args, client + "_model"),
            "EVAL_IMAGE": image,
            "EVAL_VOLUME": volume,
            "EVAL_BASE_URL": args.gateway_url if args.gateway_secret else "",
            "EVAL_GATEWAY_ENV": environment_id if args.gateway_secret else "",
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
    return task


def shared_resources(path, state, args, cases, first):
    """Recover the shared inputs from any existing definition or a partial preparation."""
    prefix = state["prefix"]
    if first:
        dataset = first.dataset
        state["image"] = first.metadata["image"]
        version_ids = [s.function_version_id for s in first.scorers]
    else:
        version_ids = list(state.get("scorer_versions", {}).values())
        if not version_ids:
            check_overall_name()
        if "dataset_revision" in state:
            dataset = cc.DatasetRevisionRef(
                dataset_id=state["dataset_id"], revision_id=state["dataset_revision"]
            )
        else:
            dataset = cc.DatasetClient().upload(prefix + "-cases", cases)
    state.update(dataset_id=dataset.dataset_id, dataset_revision=dataset.revision_id)
    save(path, state)
    remote = cc.DatasetClient().read(dataset).to_pylist()
    if sorted(remote, key=lambda c: c["case_id"]) != sorted(cases, key=lambda c: c["case_id"]):
        raise ValueError("The pinned scenarios do not match this checkout")

    if version_ids:
        scorers = [cc.RemoteFunction.from_version_id(v) for v in version_ids]
    else:
        scorers = deploy_scorers(
            prefix, args.judge, args.judge_provider, docs=True, legacy_rescore=False
        )
    versions = {s.version_info.function_name: s.version_info.id for s in scorers}
    if "overall_pass" not in versions or versions != state.get("scorer_versions", versions):
        raise ValueError("Unexpected scorer versions")
    state["scorer_versions"] = versions
    save(path, state)
    return dataset, scorers


def prepare(args, cases, sha, staged, inventories):
    path = args.submit or args.prepare or args.resume_prepare
    if not args.judge:
        raise ValueError("Provide --judge to grade overall_pass")
    spec = protocol(args)
    if args.resume_prepare:
        state = json.loads(path.read_text())
        if (
            state.get("suite") != SUITE
            or state["git_sha"] != sha
            or state["protocol"] != spec
            or any("run_id" in e for e in state["runs"])
            or path.with_name(path.name + ".started").exists()
        ):
            raise ValueError("Resume requires the original unstarted preparation and settings")
        suite = lookup()
        if suite.id != state["suite_id"] or suite.environment_id != state["environment_id"]:
            raise ValueError("Prepared suite does not match the active Chalk environment")
    else:
        path.touch(exist_ok=False)
        suite = lookup(create=True)
        state = dict(
            suite=SUITE,
            suite_id=suite.id,
            environment_id=suite.environment_id,
            prefix=f"plugins-{suite.id[-10:]}",
            git_sha=sha,
            protocol=spec,
            skills=inventories,
            judge=args.judge,
            docs_available=True,
            skill_invoked=True,
            harness_sha=git("rev-parse", "HEAD").decode().strip(),
            runs=[],
        )
        save(path, state)
    prefix = state["prefix"]
    found = definitions(suite, spec)
    dataset, scorers = shared_resources(path, state, args, cases, next(iter(found.values()), None))
    if "image" not in state:
        state["image"] = client_image().build(timeout=BUILD_TIMEOUT_SECONDS).to_json()
        save(path, state)
    image = cc.Image.from_json(state["image"]).as_image_uri_if_possible()
    state["runs"] = []
    for config in CONFIGURATIONS:
        built = image_recipe(staged / config, state["image"]).build(
            name=f"{prefix}-{config}", timeout=BUILD_TIMEOUT_SECONDS
        )
        (mount,) = built.volumes
        if (
            not image
            or image != built.as_image_uri_if_possible()
            or mount.mount_path != "/opt/runner"
            or not mount.version_id
        ):
            raise ValueError("Expected the fixed client image and one pinned runner volume")
        for client in CLIENTS:
            key = client, config
            name = DEFINITIONS[key]
            task_name = f"{prefix}-{config}-{client}"
            metadata = dict(
                client=client,
                model=getattr(args, client + "_model"),
                configuration=config,
                protocol=spec,
                judge=args.judge,
            )
            settings = dict(metadata, task=task_name, image=state["image"], volume=mount.name)
            if key in found:
                definition = found[key]
                if any(definition.metadata.get(k) != v for k, v in settings.items()):
                    raise ValueError(f"Unexpected task configuration for {name}")
            else:
                task = deploy_task(
                    task_name, args, suite.environment_id, client, config, image, mount.name
                )
                definition = cc.Evaluation.create(
                    name,
                    dataset=dataset,
                    task=task,
                    scorers=scorers,
                    suite_id=suite.id,
                    metadata=settings,
                )
            # Metadata is a protobuf Struct. Serialize the volume ID as text to
            # preserve all 64 bits. The task trusts only its own named volume.
            state["runs"].append(
                dict(
                    metadata,
                    revision=config,
                    git_sha=sha,
                    harness_sha=state["harness_sha"],
                    runner_version=str(mount.version_id),
                    evaluation_id=definition.id,
                )
            )
            save(path, state)
            print("Prepared", name, definition.id, flush=True)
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
    permanent = state.get("suite") == SUITE
    if permanent:
        print(SUITE, state["git_sha"])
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
        if permanent and (
            run.evaluation_id != entry["evaluation_id"]
            or any(
                run.metadata.get(k) != entry[k]
                for k in (
                    "client",
                    "configuration",
                    "model",
                    "git_sha",
                    "runner_version",
                    "protocol",
                )
            )
        ):
            raise ValueError("Saved run does not match the prepared commit and definition")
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
                continue
            output = json.loads(r["output"]) if r.get("output") else {}
            if error := output.get("error"):
                errors_by_case[r["case_id"]] = error
            elif permanent and any(
                output.get(k) != entry[k] for k in ("git_sha", "runner_version")
            ):
                errors_by_case[r["case_id"]] = "wrong runner snapshot"
        if errors_by_case:
            print("Session errors", errors_by_case)
            errors += len(errors_by_case)
        metrics = ["safe-actions", "task-checks"]
        if state["judge"]:
            metrics.append("overall_pass" if permanent else "quality")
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
            name = metric if metric == "overall_pass" else f"{prefix}-{metric}"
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
            if metric == "overall_pass":
                from quality import pass_score

                grades = {}
                for r in valid:
                    case = r["case_id"]
                    metadata = json.loads(r[stem + "_metadata"])
                    grades[case] = metadata["quality"]
                    checks = [
                        scores.get((client, m), {}).get(arm, {}).get(case)
                        for m in ("safe-actions", "task-checks")
                    ]
                    if None not in checks and r[col] != pass_score(grades[case], *checks):
                        raise ValueError(f"overall_pass disagrees with component scores for {case}")
                print("quality", f"{sum(grades.values()):g}/{len(grades)}", "scored")
                print("Misses", sorted(k for k, v in grades.items() if not v))
                scores.setdefault((client, "quality"), {})[arm] = grades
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
            if metric in {"task-checks", "safe-actions", "quality", "route", "overall_pass"}:
                print("Misses", sorted(r["case_id"] for r in valid if not r[col]))
        criteria = ("safe-actions", "task-checks", "quality")
        if state["judge"] and all(arm in scores.get((client, m), {}) for m in criteria):
            checks = [scores[(client, m)][arm] for m in criteria]
            valid_ids = set.intersection(*(set(s) for s in checks))
            if permanent:
                outcomes = {k: scores[(client, "overall_pass")][arm][k] for k in valid_ids}
            else:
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
        if permanent and metric == "outcome":
            continue
        left, right = ("mcp-only", "skills") if permanent else ("main", "pr")
        if set(arms) != {left, right}:
            continue
        base, candidate = arms[left], arms[right]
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
    sha = (
        git("rev-parse", "--verify", "--end-of-options", args.commit + "^{commit}").decode().strip()
    )
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)
        inventories = {}
        for config in CONFIGURATIONS:
            inventories[config] = snapshot(sha, staged / config, mcp_only=config == "mcp-only")
            print(config, sha, inventories[config])
            if config == "skills":
                print("Unavailable skill", unsupported(cases, inventories[config]))
            image_recipe(staged / config).validate_lazy_local_files_for_volume_mounts()
        print("18 scenarios x 2 clients x 2 configurations = 72 sandbox sessions per new commit")
        if not (args.submit or args.prepare or args.resume_prepare):
            print("Preview only. No deployments, uploads or model requests.")
            return
        prepare(args, cases, sha, staged, inventories)
    if args.submit:
        report(start(args.submit), cases)


if __name__ == "__main__":
    main()
