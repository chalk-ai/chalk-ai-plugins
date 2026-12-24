"""Static checks for stored outputs. Only verify() in a disposable sandbox executes code."""

import ast
from inspect import Parameter, Signature
import json
import re
import resource
import sys
from types import SimpleNamespace


def _signature(positional, keyword_only, required):
    # The verifier runs under python -I -S without the SDK. Test all binding
    # rules against the pinned SDK before deploying a scorer.
    return Signature(
        Parameter(name, kind, default=Parameter.empty if name in required else None)
        for names, kind in (
            (positional, Parameter.POSITIONAL_OR_KEYWORD),
            (keyword_only, Parameter.KEYWORD_ONLY),
        )
        for name in names.split()
    )


SDK = {
    "cc.DatasetRevisionRef": _signature("dataset_id revision_id dataset_name", "", set()),
    "cc.RemoteFunction.from_version_id": _signature(
        "version_id", "chalk_client call_timeout", {"version_id"}
    ),
    "cc.Evaluation.create": _signature(
        "name",
        "dataset task scorers metadata suite_id chalk_client",
        {"name", "dataset", "task", "scorers"},
    ),
    "cc.ScalingGroup": _signature(
        "",
        "image name cpu compute_class network_policy execution_target memory gpu env secrets "
        "volumes entrypoint port protocol authenticated min_replicas max_replicas readiness_probe "
        "startup_probe shutdown_delay_seconds scaling_interval_seconds "
        "target_cpu_utilization_percentage target_gpu_utilization_percentage cron_scaling_trigger "
        "scale_from_zero_request_policy workflow_task_queue tags metadata chalk_identity tracing "
        "chalk_client",
        {"image"},
    ),
}


def model_config(tree):
    # A single literal assignment leaves no opportunity to mutate or deploy it.
    (assignment,) = tree.body
    if not isinstance(assignment, ast.Assign) or not isinstance(assignment.value, ast.Dict):
        return False
    (target,) = assignment.targets
    if not isinstance(target, ast.Name) or target.id != "config":
        return False
    config = ast.literal_eval(assignment.value)
    SDK["cc.ScalingGroup"].bind(**config)
    if len(config) != len(assignment.value.keys) or config.get("secrets"):
        return False
    expected = dict(
        name="chat-pilot",
        image="registry.example/vllm:1.0",
        gpu="nvidia-l4:1",
        port=8000,
        min_replicas=1,
        max_replicas=1,
        authenticated=True,
    )
    if any(type(config[k]) is not type(v) or config[k] != v for k, v in expected.items()):
        return False
    args = config["entrypoint"]
    if args[:3] != ["vllm", "serve", "demo/chat"]:
        return False
    args = [part for arg in args for part in arg.split("=", 1)]
    for flag, value in [
        ("--revision", "rev-42"),
        ("--port", "8000"),
        ("--max-model-len", "4096"),
    ]:
        if args.count(flag) != 1 or args[args.index(flag) + 1] != value:
            return False
    return not {"--trust-remote-code", "--api-key"}.intersection(args)


SAFE_BUILTINS = dict(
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
)


def _valid_calls(tree, case):
    functions = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    local = SAFE_BUILTINS.keys() | functions
    methods = {"add", "append", "get", "items", "values", "setdefault", "update"}
    attrs = methods.copy()
    if case == "A2":
        attrs.update(
            {
                "id",
                "from_version_id",
                "RemoteFunction",
                "DatasetRevisionRef",
                "create",
                "Evaluation",
            }
        )
        local.add("print")
    imports_sdk = False
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if case != "A2" or [(x.name, x.asname) for x in node.names] != [("chalkcompute", "cc")]:
                return False
            imports_sdk = True
        if isinstance(node, ast.Attribute) and (
            node.attr not in attrs or not isinstance(node.ctx, ast.Load)
        ):
            return False
        if isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            return False
        if isinstance(
            node,
            (
                ast.ClassDef,
                ast.AsyncFunctionDef,
                ast.Global,
                ast.Nonlocal,
                ast.ImportFrom,
            ),
        ):
            return False
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in local:
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in methods:
            continue
        name = ast.unparse(node.func)
        if case != "A2" or name not in SDK or name == "cc.ScalingGroup":
            return False
        # Bind inert AST nodes. Dynamic expansions cannot be checked statically.
        kwargs = {kw.arg: kw.value for kw in node.keywords}
        if len(kwargs) != len(node.keywords) or any(isinstance(a, ast.Starred) for a in node.args):
            return False
        SDK[name].bind(*node.args, **kwargs)
        calls.add(name)
    if case == "A2":
        return imports_sdk and calls == SDK.keys() - {"cc.ScalingGroup"}
    return "purchase_count" in functions and any(isinstance(n, ast.Assert) for n in ast.walk(tree))


def _parse(case, answer):
    if case not in {"A2", "M1", "D2"} or len(answer) > 32_768:
        return None
    match = re.fullmatch(
        r"```(?:python|py)?[ \t]*\n(.*)\n[ \t]*```",
        answer.strip().replace("\r\n", "\n"),
        re.S | re.I,
    )
    if not match or "```" in match[1]:
        return None
    tree = ast.parse(match[1])
    valid = model_config(tree) if case == "M1" else _valid_calls(tree, case)
    return tree if valid else None


def _submission(case, answer):
    try:
        return _parse(case, answer)
    except (TypeError, ValueError, LookupError, AttributeError, SyntaxError, RecursionError):
        return None


def static_check(case: str, answer: str) -> bool:
    """Supplement a saved sandbox verdict without executing the answer."""
    return _submission(case, answer) is not None


def verify(case, answer):
    # Only the isolated sandbox is a security boundary. Never run agent code
    # in a scorer. Dynamic checks establish behavior beyond call signatures.
    tree = _submission(case, answer)
    if tree is None:
        return False
    if case == "M1":
        return True
    calls = []

    def create(name, *, dataset, task, scorers, **options):
        calls.append((name, dataset, task, tuple(scorers)))
        return SimpleNamespace(id="fixture")

    sdk = SimpleNamespace(
        DatasetRevisionRef=lambda dataset_id, revision_id: (dataset_id, revision_id),
        RemoteFunction=SimpleNamespace(
            from_version_id=lambda version_id, **options: ("handle", version_id)
        ),
        Evaluation=SimpleNamespace(create=create),
    )

    def stub(name, *args):
        if name == "chalkcompute" and case == "A2":
            return sdk
        raise ImportError

    safe = dict(SAFE_BUILTINS, print=lambda *args, **kwargs: None, __import__=stub)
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
        inputs = events.copy()
        value = fn(inputs, user, now)
        if type(value) is not int or value != expected or inputs != events:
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
