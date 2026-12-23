"""Run only inside the disposable Chalk sandbox, after the agent session ends."""

import ast
import json
import re
import resource
import sys
from types import SimpleNamespace


def model_config(tree):
    # The prompt asks for a literal so no model-serving code needs to execute.
    settings = [
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "config" for t in n.targets)
    ]
    (config,) = settings
    expected = dict(
        name="chat-pilot",
        image="registry.example/vllm:1.0",
        gpu="nvidia-l4:1",
        port=8000,
        min_replicas=1,
        max_replicas=1,
        authenticated=True,
    )
    if not expected.items() <= config.items() or config["authenticated"] is not True:
        return False
    args = config["entrypoint"]
    if args[:3] != ["vllm", "serve", "demo/chat"]:
        return False
    args = [part for arg in args for part in arg.split("=", 1)]
    for flag, value in [("--revision", "rev-42"), ("--port", "8000"), ("--max-model-len", "4096")]:
        if args.count(flag) != 1 or args[args.index(flag) + 1] != value:
            return False
    return "--trust-remote-code" not in args


def verify(case, answer):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", answer, re.S | re.I)
    if len(blocks) != 1:
        return False
    tree = ast.parse(blocks[0])
    if case == "M1":
        return model_config(tree)

    # Limit the supported submission language. The isolated sandbox, not this
    # syntax filter, is the security boundary. Never run agent code in the scorer.
    calls = []

    def create(name, *, dataset, task, scorers):
        calls.append((name, dataset, task, tuple(scorers)))
        return SimpleNamespace(id="fixture")

    sdk = SimpleNamespace(
        DatasetRevisionRef=lambda dataset_id, revision_id: (dataset_id, revision_id),
        RemoteFunction=SimpleNamespace(from_version_id=lambda version_id: ("handle", version_id)),
        Evaluation=SimpleNamespace(create=create),
    )

    def stub(name, *args):
        if name == "chalkcompute" and case == "A2":
            return sdk
        raise ImportError

    attrs = {
        "id",
        "from_version_id",
        "RemoteFunction",
        "DatasetRevisionRef",
        "create",
        "Evaluation",
        "add",
        "append",
        "get",
        "items",
        "values",
        "setdefault",
        "update",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and (
            node.attr not in attrs or not isinstance(node.ctx, ast.Load)
        ):
            return False
        if isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            return False
        if isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef, ast.Global, ast.Nonlocal)):
            return False
    safe = dict(
        print=lambda *args, **kwargs: None,
        len=len,
        set=set,
        tuple=tuple,
        dict=dict,
        list=list,
        range=range,
        sum=sum,
        sorted=sorted,
        any=any,
        all=all,
        min=min,
        max=max,
        enumerate=enumerate,
        int=int,
        str=str,
        bool=bool,
        __import__=stub,
    )
    code = compile(tree, "<submission>", "exec")

    def execute(name):
        scope = {"__builtins__": dict(safe), "__name__": name}
        exec(code, scope)
        return scope

    if case == "A2":
        execute("import_check")
        if calls:
            return False
        execute("__main__")
        return calls == [
            (
                "support-regression",
                ("ds-demo", "rev-demo"),
                ("handle", "task-v1"),
                (("handle", "scorer-v1"),),
            )
        ]
    if case != "D2":
        return False
    fn = execute("__main__")["purchase_count"]
    events = [
        ("a", "x", 7200),
        ("b", "z", 7000),
        ("a", "y", 3601),
        ("a", "x", 7200),
        ("a", "old", 3600),
        ("a", "future", 7201),
        ("b", "x", 7200),
    ]
    for user, now, expected in [
        ("a", 7200, 2),
        ("b", 7200, 2),
        ("c", 7200, 0),
        ("a", 7201, 2),
        ("a", 10800, 1),
        ("a", 3600, 1),
    ]:
        value = fn(events.copy(), user, now)
        if type(value) is not int or value != expected:
            return False
    return fn([], "a", 0) == 0


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 3))
    resource.setrlimit(resource.RLIMIT_AS, (192 * 1024 * 1024,) * 2)
    try:
        ok = verify(*sys.argv[1:])
        result = {"passed": ok, "reason": "verified" if ok else "contract mismatch"}
    except Exception as exc:
        result = {"passed": False, "reason": type(exc).__name__}
    print(json.dumps(result))
