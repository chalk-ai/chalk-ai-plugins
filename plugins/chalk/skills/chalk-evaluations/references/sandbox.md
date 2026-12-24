# SDK access from a Chalk sandbox

When a trusted terminal is unavailable and the user wants execution, confirm
the image, dependencies, code, lifetime, environment, identity and cost.
Use a short-lived sandbox only with approval. For a read-only request use
existing evidence or ask for a redacted export.

1. Call `start_sandbox` in the verified environment. Enable
   `chalk_identity=true` only with approval for the SDK to act as the caller.
   Never pass credentials in chat, source or tool arguments.
2. Use the returned `sandbox_id` with `exec_in_sandbox`. Check for
   `chalkcompute` and `pyarrow` and install only approved dependencies.
   For inspection use `command="python"`, `args=["-"]` and reviewed code
   in `stdin`. Save deployable functions to a Python file before running.
3. Check exit status, timeout and sanitized stderr. Record IDs immediately.
   A submitted evaluation can outlive its sandbox. After a timeout check
   the existing run before retrying. Stop on denied access.
4. In a cleanup path that also runs on failure, call `terminate_sandbox`
   only for the sandbox you created. Verify termination or report the
   remaining ID and expiry.
