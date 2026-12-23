# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["chalkcompute==2.15.8", "pyarrow"]
# ///
"""Add scorers to a saved comparison without starting any client tasks."""

import argparse
import json
from pathlib import Path
import uuid

import chalkcompute as cc
from run import CLIENTS, ROOT, deploy_scorers, git, report, save, validate


def preflight(source, environment, cases):
    if source.get("suite"):
        raise ValueError(
            "This legacy rescore creates copies. Keep the permanent suite at four definitions."
        )
    entries = source["runs"]
    if (
        len(entries) != 4
        or {(e["client"], e["revision"]) for e in entries}
        != {(c, arm) for c in CLIENTS for arm in ("main", "pr")}
        or len({e["run_id"] for e in entries}) != 4
    ):
        raise ValueError("Expected four distinct completed comparison runs")
    dataset = cc.DatasetRevisionRef(
        dataset_id=source["dataset_id"], revision_id=source["dataset_revision"]
    )
    rows = cc.DatasetClient().read(dataset).to_pylist()
    if sorted(rows, key=lambda r: r["case_id"]) != sorted(cases, key=lambda r: r["case_id"]):
        raise ValueError("Saved dataset differs from the fixed scenarios")
    sources = []
    versions = None
    for entry in entries:
        run = cc.EvaluationRun.from_id(entry["run_id"])
        evaluation = cc.Evaluation.from_id(entry["evaluation_id"])
        if (
            run.status != cc.EvaluationRunStatus.SUCCEEDED
            or not run.result_dataset
            or run.environment_id != environment
            or evaluation.environment_id != environment
            or run.evaluation_id != evaluation.id
            or evaluation.suite_id != source["suite_id"]
            or evaluation.dataset_revision_id != source["dataset_revision"]
            or evaluation.dataset_id != source["dataset_id"]
        ):
            raise ValueError(f"Unmatched, incomplete or wrong-environment run {run.id}")
        ids = {s.function_version_id for s in evaluation.scorers}
        if not ids or None in ids or (versions is not None and versions != ids):
            raise ValueError("Expected the same pinned function scorers on all four runs")
        versions = ids
        outputs = cc.DatasetClient().read(run.result_dataset).to_pylist()
        if len(outputs) != len(cases) or {r["case_id"] for r in outputs} != {
            c["case_id"] for c in cases
        }:
            raise ValueError("Incomplete source results")
        for row in outputs:
            if any(v for k, v in row.items() if k.endswith("_error")):
                raise ValueError("An original call failed and may be retried by rescore")
            data = json.loads(row["output"])
            if data.get("error") or bool(data.get("docs_available")) != source.get(
                "docs_available", False
            ):
                raise ValueError("Failed session or inconsistent documentation availability")
        sources.append((entry, run, evaluation))
    scorers = [cc.RemoteFunction.from_version_id(v) for v in sorted(versions)]
    route = source.get("route_prefix", source["prefix"]) + "-route"
    if route not in {s.version_info.function_name for s in scorers}:
        raise ValueError("Missing expected skill scorer")
    return sources, scorers


def rescore(source, environment, cases, path, provider, prefix):
    sources, original = preflight(source, environment, cases)
    # An ambiguous RPC must be reconciled against the suite, never resubmitted.
    path.touch(exist_ok=False)
    state = dict(
        source,
        prefix=prefix,
        runs=[],
        route_prefix=source.get("route_prefix", source["prefix"]),
        skill_invoked=True,
        scorer_sha=git("rev-parse", "HEAD").decode().strip(),
    )
    save(path, state)
    additional = deploy_scorers(
        prefix,
        state["judge"],
        provider,
        docs=source.get("docs_available", False),
        legacy_rescore=True,
    )
    scorers = original + additional
    state["scorer_versions"] = {f.version_info.function_name: f.version_info.id for f in scorers}
    save(path, state)
    for entry, run, evaluation in sources:
        name = f"{prefix}-{entry['revision']}-{entry['client']}"
        print("Rescoring", run.id, "as", name, flush=True)
        # Passing scorers keeps the original task version and dataset. Never call
        # evaluation.run() on the copy: that would start new client sandboxes.
        new = run.rescore(
            scorers=scorers,
            name=name,
            metadata={**run.metadata, "source_run": run.id, "scorer_sha": state["scorer_sha"]},
        )
        state["runs"].append(
            dict(
                entry,
                evaluation_id=new.evaluation_id,
                run_id=new.id,
                source_run_id=run.id,
                source_evaluation_id=evaluation.id,
            )
        )
        save(path, state)
        copy = cc.Evaluation.from_id(new.evaluation_id)
        if (
            copy.task_function_version_id != evaluation.task_function_version_id
            or copy.dataset_revision_id != evaluation.dataset_revision_id
            or copy.suite_id != evaluation.suite_id
            or {s.function_version_id for s in copy.scorers}
            != set(state["scorer_versions"].values())
        ):
            raise ValueError(f"Unexpected evaluation copy {new.evaluation_id}")
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--judge-provider", choices=("router", "openai"), default="router")
    parser.add_argument(
        "--submit", type=Path, help="Deploy and score saved answers into a new state file"
    )
    args = parser.parse_args()
    cases = json.loads((ROOT / "cases.json").read_text())
    validate(cases)
    source = json.loads(args.source.read_text())
    if not args.submit:
        sources, _ = preflight(source, args.environment, cases)
        print(f"Verified {len(sources)} runs with {len(cases)} cases each. No submission.")
        return
    if git("status", "--porcelain", "--", "evals"):
        raise ValueError("Commit the evaluation harness before rescoring")
    prefix = "skills-" + uuid.uuid4().hex[:10]
    report(
        rescore(source, args.environment, cases, args.submit, args.judge_provider, prefix), cases
    )


if __name__ == "__main__":
    main()
