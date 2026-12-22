---
name: deploy-chalk-function
description: Prepare, deploy or troubleshoot a standalone Python function on Chalk with the chalkcompute SDK. Use for remote execution, deployment examples and image build permission errors.
---

# Deploy a Chalk function

Without a terminal, prepare code and commands for review. For an existing
function, Chalk MCP `list_functions` and `inspect_function` can check its
configuration in the intended environment. Inspect only what the user needs.
Do not invoke or deploy a function as part of inspection.

Use a Python environment with the `chalkcompute` SDK installed. Start with
a standalone file and review what will be uploaded. Importing the decorated
module can build an image, upload source and register the function immediately.
Calling the function runs it remotely and sends the arguments to Chalk.

Confirm the target environment and authorization to deploy or invoke before
running or importing the file. If the user wants a code example, stop after
writing it. Use synthetic inputs for a smoke test and explain potential charges.

```py
import chalkcompute


@chalkcompute.function()
def some_function(arg_1: str) -> str:
    return f"hi {arg_1}"


if __name__ == "__main__":
    print(some_function("world"))
```

Use `@chalkcompute.function()` with parentheses. The bare decorator passes
the function as a positional argument and raises `TypeError`.

## Authentication and troubleshooting

Use an environment the user has already configured for the SDK. The SDK looks
for `CHALK_API_SERVER`, `CHALK_CLIENT_ID`, `CHALK_CLIENT_SECRET` and
`CHALK_ENVIRONMENT_ID`. Never retrieve credentials from CLI output, ask for
secret values, or include them in the file or command line.

If building the image fails with `permission_denied`, ask the user to verify
the environment ID and deployment permissions. If dependencies fail to
build with a newer Python release, try a project environment with Python
3.12 or 3.13. Report the deployment and invocation results separately.
