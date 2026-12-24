---
name: accelerate-python-resolvers
description: Diagnose Chalk Python resolver acceleration failures, explain unsupported operations and check that rewrites preserve behavior. Use for static acceleration diagnostics, nullable inputs, unsupported helpers and parity checks on feature values or join keys.
---

# Accelerate Chalk Python resolvers

Chalk's static accelerator translates supported Python operations into
columnar expressions. Identify the suspect expression and the diagnostic
that points to it. With only a pasted snippet, give an **unverified**
hypothesis and the smallest check that would confirm it. Never upload a
project to diagnose a snippet. Stop before editing for diagnosis-only
requests. For code-only requests, return just the requested code.

## Check the target resolver

The [diagnostics helper](scripts/accelerator-diagnostics.py) imports project
code and sends the **entire graph, including captured globals**, to the
accelerator. Explain this and confirm authorization for the project and
trusted endpoint before running it. For sensitive projects use a trusted
local accelerator or review redacted diagnostics offline.

From the project, use its Python interpreter with `chalkpy` installed.
Resolve the script path relative to this skill. Use the approved URL and
an existing local authenticated proxy if needed. Keep credentials out of
commands and chat.

```sh
python "<skill-directory>/scripts/accelerator-diagnostics.py" --host "$ACCELERATOR_URL"
```

- **Exit 2** means the check failed. Inspect project import, export and
  service errors before diagnosing the resolver.
- **Exit 1** means diagnostics were returned. Match the file, line and
  operation to the target. Leave unrelated resolvers alone.
- **Exit 0** means no diagnostics were returned. Even an empty export can
  pass. Check the target node in the executed query plan for acceleration.

## Preserve behavior

Keep the signature, output feature and existing contract. If the stated
requirement differs from current behavior, flag the change and test it
explicitly. For uncertain Chalk APIs, check the installed SDK or use
`search_docs_functions` with the qualified symbol.

**Nullable operand.** When an operation requires a non-null value, narrow
with `is None` so zero stays valid. Returning null where Python raised an
exception changes behavior. Establish the null policy before introducing
a fallback.

```python
# This example assumes a nullable output and a null-propagating contract.
@online
def get_score(a: User.maybe_null_input) -> User.score:
    if a is None:
        return None
    return a + 2
```

**Possibly unbound name.** Check assignments on every branch, including
empty loops. For a global, check whether the accelerator can capture the
helper and supports the specific operation. Inline a small pure helper
only if the rewrite preserves behavior. Keep the original Python resolver
when the dependency is essential or equivalence is uncertain.

## Verify the rewrite

1. Run the Python reference and candidate on identical inputs. Compare
   values, types and exceptions for nulls, falsy values, boundaries and
   ordinary inputs. The example above should map `[None, 0, -2, 4]` to
   `[None, 2, 0, 6]`. For persisted IDs and join keys, also compare exact
   stored values, namespace, encoding, normalization and formatting.
   A generic digest cannot replace an existing UUID algorithm.
2. Rerun diagnostics and confirm the target accelerated in the query plan.
   Compare its runtime outputs to the same reference fixtures. On mismatch,
   report a counterexample and retain the original.
3. For speed claims, compare repeated baseline and candidate traces with
   identical inputs, batch size, cache state and warm-up. Check resolver
   time separately from end-to-end latency.

When checks are unavailable, give the relevant assertions and identify
which results are predicted. Separate local parity, observed acceleration
and measured speedup.
