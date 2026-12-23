---
name: accelerate-python-resolvers
description: Diagnose Chalk Python resolver acceleration failures, explain unsupported operations and check that rewrites preserve behavior. Use for static acceleration diagnostics, nullable inputs, unsupported helpers and parity checks on feature values or join keys.
---

# Accelerate Chalk Python resolvers

Without a terminal, review the supplied resolver and any redacted diagnostics.
Use Chalk MCP `search_docs_functions` for function signatures if needed.
For a pasted snippet, label the diagnosis as **unverified** unless you
have matching accelerator results. Name the suspect expression, explain
the evidence and say what would confirm it. For an explanation-only
request, stop there.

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

3. Establish the behavior to preserve before proposing a rewrite. Keep
   the signature and output feature. If the stated contract differs from
   the original code, flag the discrepancy and test the required behavior
   explicitly. Leave the original resolver unaccelerated when equivalence
   is uncertain.

4. Recheck the targeted diagnostics and verify behavior separately.
   A clean accelerator check cannot establish that outputs match.

## Verify behavior before switching

- Derive cases from the contract and existing tests. Cover nulls, falsy
  values, ordinary inputs, boundaries and relevant exceptions. Compare
  values, types and error behavior on the same inputs. Compare accelerated
  output with the Python reference when the runtime is available.
- Run the relevant authorized parity tests. If you cannot run them, show
  the proposed assertions and ask for the specific test or fixture needed
  to verify them. Label expected results as predictions. Report only
  checks actually performed and distinguish local Python tests from
  accelerator verification.
- Treat persisted IDs and downstream join keys as compatibility contracts.
  Keep the original implementation unaccelerated until a candidate matches
  the documented algorithm and exact stored outputs on representative
  fixtures. Check namespace, encoding, normalization and formatting. If
  any comparison fails, report the counterexample and keep the original.

## Rewrite recipes

### Nullable input used where a non-null value is required

The most common diagnostic. A feature annotated `int | None` may be None at
runtime; operations like `+`, `-`, `*`, comparisons, and most method calls
require proven-non-null operands. Add an explicit guard so the symbolic
executor can narrow the type:

```python
# This example assumes a nullable output and a null-propagating contract.
@online
def get_score(a: User.maybe_null_input) -> User.score:
    if a is None:
        return None
    return a + 2
```

Use `is None` so zero remains a valid input. If the null behavior is
unspecified, ask what the output should be before introducing a default.
Returning null changes the behavior of code that previously raised.

### Unsupported library or helper

The accelerator supports a fixed set of builtins and modules (including
`math`, `statistics`, `re`, `hashlib`, `datetime`, `json`, common `str` /
`list` / `dict` / `set` methods, `numpy`, `pandas`, and protobuf message
access). A reference to anything else (e.g. `uuid`, `requests`-adjacent
helpers, custom classes) fails with a "possibly-unbound name" or
"Unsupported" diagnostic.

Fixes, in order of preference:

1. Re-express the logic only if supported operations preserve the contract.
   A generic digest cannot replace a UUID generator for existing keys.
2. Inline small pure helpers into the resolver body, or make sure helpers are
   module-level functions the accelerator can capture.
3. If the dependency is essential, leave the resolver unaccelerated and
   explain which operation blocks it.

### Possibly-unbound local variable

Check every path, including empty loops. Bind the variable on each path
according to the existing contract or return early where appropriate.
Avoid inventing a fallback to silence the diagnostic.

## Notes

- The script exports the whole project (`python -m chalk.cli export`), so
  syntax errors or import failures anywhere in the project fail the check
  before diagnostics run; fix those first (exit code 2).
- Diagnostics cover every resolver in the project. If the user asked about
  one resolver, fix that one and leave unrelated diagnostics alone unless
  asked.
- A clean run means every resolver either accelerates fully or was explicitly
  marked never-accelerate by its author.
