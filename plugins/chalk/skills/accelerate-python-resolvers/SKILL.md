---
name: accelerate-python-resolvers
description: Make Chalk Python resolvers statically accelerable. Use when the user asks to accelerate resolvers, fix static-acceleration diagnostics, check why a resolver "can't be accelerated", or speed up Python feature pipelines in a Chalk project (a repo with chalk.yaml/chalk.yml).
---

# Accelerate Chalk Python resolvers

Without a terminal, review the supplied resolver and any redacted diagnostics.
Use Chalk MCP `search_docs_functions` for function signatures if needed.
Distinguish suggested changes from verified acceleration.

Chalk's static accelerator translates Python resolver functions into native
columnar expressions via symbolic execution of the function's bytecode.
A resolver can only be accelerated when every operation it performs can be
proven safe and is supported by the accelerator.

Before running diagnostics, explain that the export imports project code and
sends the entire project graph, including captured global values, to the
selected accelerator. Confirm the project and destination with the user. If
the project contains sensitive values, use a trusted local accelerator or
review the resolver offline. Never upload a project to diagnose a pasted
snippet. If the user only wants a diagnosis, stop before editing.

## The loop

1. Resolve `scripts/accelerator-diagnostics.py` relative to this SKILL.md.
   From the Chalk project, run the script by absolute path using the project's
   Python interpreter with `chalkpy` installed. Only run this step when the
   user has provided a trusted accelerator endpoint. Otherwise explain likely
   blockers from the code and existing diagnostics, and mark them as unverified.

   ```sh
   python "<skill-directory>/scripts/accelerator-diagnostics.py" --host "$ACCELERATOR_URL"
   ```

   Use the approved address for `ACCELERATOR_URL`. If authentication
   is required, use an existing local authenticated proxy. Keep credentials
   out of commands and chat.

2. Read the diagnostics. Each line is `file:line: severity: message` and the
   message explains exactly which operation blocked acceleration, e.g.:

   - `'int.__add__(int)' is only supported for non-null values; guard this
     'option<int>' argument against None` — a nullable input (annotated
     `int | None` / `Optional[int]` on the feature class) flows into an
     operation that requires a non-null value.
   - `reference to possibly-unbound name 'uuid'` — the resolver uses an
     import or helper the accelerator cannot capture (an unsupported
     library), or a local variable that is not assigned on every path.

3. Rewrite the resolver to remove the failure point (see recipes below).
   Preserve the resolver's signature, output feature, and Python semantics —
   the accelerated version must compute the same values the Python version
   would.

4. Recheck the authorized changes. Stop when the targeted diagnostics clear,
   a safe rewrite is unavailable, or the check fails. Report remaining issues
   and test the changed resolvers against their existing tests.

## Rewrite recipes

### Nullable input used where a non-null value is required

The most common diagnostic. A feature annotated `int | None` may be None at
runtime; operations like `+`, `-`, `*`, comparisons, and most method calls
require proven-non-null operands. Add an explicit guard so the symbolic
executor can narrow the type:

```python
@online
def get_score(a: User.maybe_null_input) -> User.score:
    if a is None:
        return 0          # pick a semantically sensible default
    return a + 2          # `a` is now provably non-null
```

Both `if a is None: return <default>` early-returns and
`x = 0 if a is None else a` conditional expressions work. If no sensible
default exists, ask the user what the None case should produce — do not
invent business logic silently.

### Unsupported library or helper

The accelerator supports a fixed set of builtins and modules (including
`math`, `statistics`, `re`, `hashlib`, `datetime`, `json`, common `str` /
`list` / `dict` / `set` methods, `numpy`, `pandas`, and protobuf message
access). A reference to anything else (e.g. `uuid`, `requests`-adjacent
helpers, custom classes) fails with a "possibly-unbound name" or
"Unsupported" diagnostic.

Fixes, in order of preference:

1. Re-express the logic with supported operations (e.g. replace
   `uuid.uuid5(...)` with a supported `hashlib` digest if the user agrees the
   semantics are acceptable).
2. Inline small pure helpers into the resolver body, or make sure helpers are
   module-level functions the accelerator can capture.
3. If the dependency is essential, leave the resolver un-accelerated and tell
   the user why; do not fake the behavior.

### Possibly-unbound local variable

If a variable is only assigned inside a conditional or loop, assign a default
before the conditional so every path binds it.

## Notes

- The script exports the whole project (`python -m chalk.cli export`), so
  syntax errors or import failures anywhere in the project fail the check
  before diagnostics run; fix those first (exit code 2).
- Diagnostics cover every resolver in the project. If the user asked about
  one resolver, fix that one and leave unrelated diagnostics alone unless
  asked.
- A clean run means every resolver either accelerates fully or was explicitly
  marked never-accelerate by its author.
