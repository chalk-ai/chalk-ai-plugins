---
name: deploy-chalk-function
description: Prepare, deploy or troubleshoot a standalone Python function on Chalk with the chalkcompute SDK. Use for remote execution, deployment examples and image build permission errors.
---

# Deploy a Chalk function

- **Draft** a Python example or file as requested. For code-only requests return just the requested
  code. Check syntax with `python -m py_compile deploy.py` if useful. Never
  import or run the file to validate a draft.
- **Inspect** an existing function with Chalk MCP `list_functions` or
  `inspect_function` in the intended environment. Preserve its registered
  name and settings on updates. Inspection requires no deployment or invocation.
- **Deploy or invoke** only as authorized. Check the target environment,
  source, dependencies and potential charges first. Keep credentials out of
  code, commands and chat. Without an execution environment, provide the steps
  for review.

For uncertain SDK calls, check the installed `chalkcompute` signature or use
`search_docs_functions` with the qualified name, e.g. `chalkcompute.function`.

## Deploy without invoking

Both `@cc.function` and `@cc.function()` start deployment when Python evaluates
the decorator. Even importing this module can upload source, build an image
and register a version. The main guard protects only the readiness check.

```py
import chalkcompute as cc


@cc.function()
def greet(name: str) -> str:
    return f"hi {name}"


if __name__ == "__main__":
    greet.wait_ready(timeout=300)
    print(greet.version_info.id, greet.version_info.version)
```

Run the reviewed file with the configured SDK. Record the function name,
version ID and observed readiness. On timeout, inspect the registered revision
and its scaling group before retrying. A build may still be running. For
`permission_denied`, check the effective environment (`CHALK_ENVIRONMENT`
takes precedence over `CHALK_ENVIRONMENT_ID`) and image build permissions.

## Verify an authorized invocation

`greet("world")` runs the local body. To check the deployed version from a
separate script, use its returned `version_info.id` without importing the
deployment file. Send a synthetic input and verify the response.

```py
import chalkcompute as cc

fn = cc.RemoteFunction.from_version_id("<version-id>")
result = fn.remote("world")
assert result == "hi world", result
```

Report the invocation outcome separately. A ready revision may still fail
a request. For MCP tools that accept a numeric `revision`, use the function
name and `version_info.version`.
