---
name: serve-model
description: Analyze vLLM benchmark reports, throughput, prefix cache hit rates and cost per million requests or tokens, including from pasted metrics alone. Use for Chalk GPU sizing, serving open-weight models on authenticated endpoints, scaling groups, deployment timeouts and readiness checks.
---

# Serve a model on Chalk with vLLM

## Choose the task

- **Existing measurements or a cost estimate.** Use the supplied numbers
  directly. No deployment, log search or new load is needed.
- **Deployment timeout or stalled readiness.** Inspect the existing scaling
  group first. Follow the recovery steps below before considering a retry.
- **New deployment or benchmark.** Use a scaling group for persistent
  serving and an isolated endpoint for load tests. Deploying a model
  does not authorize benchmarking it.

## Interpret a vLLM report

Use counter deltas for the same replica and time window. Flag counter
resets. Divide successful requests, prompt tokens and generated tokens
by elapsed seconds separately. Missing counters mean that metric is
unknown. The bundled script can print zero for an absent counter, so
confirm the raw series exists before interpreting a zero.

Compute prefix cache hit rate as the change in cache hits divided by the
change in cache queries when both are present and the denominator is
positive. Compare query volumes and check for changes in shared prompt
prefixes, replica routing or restarts. This cache reuses model inputs.
Chalk query plan logs won't explain its hit rate.

For unit cost, divide the total hourly charge across replicas by the
successful requests or tokens served in a billed hour. Multiply by the
requested unit size. State whether the rate is sustained or a peak and
include idle time. Keep request, input-token and output-token costs separate.

## Recover from a deployment timeout

1. Use `inspect_scaling_group` for the target environment and group. Report
   the revision, ready versus desired replicas, latest event and any missing
   evidence. A client timeout can leave resources running and billable.
2. If startup is progressing, keep the same revision. Give a bounded next
   check, for example recheck once in two minutes or sooner if the approved
   budget expires. If ready, verify health. If unchanged, stop polling and
   inspect the relevant event or logs for scheduling, image pull, model
   access, GPU memory, port or readiness probe failures.
3. Retry only after confirming the previous attempt failed or stopped,
   fixing the cause and confirming authorization. Avoid a duplicate group.
   For rollback, restore the approved prior configuration. Delete only with
   explicit approval for the identified group and associated volumes, then
   verify removal.

## Serve a model

Confirm the team and environment, model and license, image and model
revisions, GPU availability, context length and cost ceiling. Budget for
startup and idle replicas. Get approval for the exact resources, duration
and cleanup plan before incurring charges. Without an authenticated SDK
or CLI, provide code and a verification plan only.

1. Check for an existing endpoint with Chalk MCP `list_scaling_groups` and
   `inspect_scaling_group` by `name` or `id`. A model registry entry alone
   does not establish a running service. Use a unique name for a new group.
   Before updating an existing group, review the diff, save its working
   configuration and agree on rollback.
2. Adapt this [Chalk deployment](https://docs.chalk.ai/docs/compute/model-inference)
   to the project. Use an approved image digest and model revision. Check
   GPU memory for weights, KV cache and concurrent requests. Use managed
   secrets for gated downloads and leave remote model code disabled.
   Confirm the local `chalkcompute` environment before running the file.

```python
import chalkcompute as cc

if __name__ == "__main__":
    group = cc.ScalingGroup(
        name="<unique-group-name>",
        image="<approved-vllm-image-with-digest>",
        gpu="nvidia-l4:1",
        cpu="4",
        memory="16Gi",
        min_replicas=1,
        max_replicas=1,
        authenticated=True,
        port=8000,
        entrypoint=[
            "vllm", "serve", "<model-id>", "--revision", "<model-commit>",
            "--port", "8000", "--max-model-len", "4096",
        ],
        readiness_probe=cc.ReadinessProbe.http("/health"),
    )
    group.deploy(ready_timeout=1800.0)
    print(group.web_url)
```

3. Check the selected revision, ready replicas and `/health`. Through the
   user's authenticated connection, check `/v1/models` for the expected model.
   If authorized, send one short synthetic request to `/v1/chat/completions`
   for a chat model. Verify the model ID and a valid response. Keep tokens
   out of URLs, commands and output. Never disable authentication to probe.
4. Report the endpoint, revision, health, replica bounds and estimated
   hourly cost. This example keeps one GPU running. For timeouts use the
   recovery steps above.

## Benchmark a model

Confirm the endpoint, environment, maximum concurrency, duration, budget
and cleanup plan before generating load. Get approval before starting compute.
Use synthetic data. Point the benchmark at a single isolated replica so
concurrent traffic and load balancing cannot skew its counters.

### 1. Select an endpoint

If a temporary GPU is requested, use the configured Chalk CLI, an approved
image version and a unique name. Adapt the lifetime to the approved budget.

```sh
chalk container run --dir "$PROJECT" --json --no-spinners \
  -i "$VLLM_IMAGE" -n "$BENCH_NAME" --authenticated \
  --gpu nvidia-l4:1 --cpu 4 --memory 16Gi --port 8000 --lifetime 2h \
  --await-running --await-timeout 20m \
  -e vllm -- serve "$MODEL" --port 8000 \
  --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.90
```

Record the container ID for cleanup. Use a private connection or an existing
authenticated local proxy that exposes `/health`, `/metrics` and
`/v1/chat/completions`. Wait for a successful health check. If access fails,
stop and report what access is missing. Keep authentication enabled.

### 2. Serving flags that change the answer

Benchmark the configuration you intend to run and record the flags.

| Flag | Why it matters |
|---|---|
| `--max-num-seqs` | Caps concurrent sequences. Too high wastes scheduler time on short requests — throughput can *fall* as you raise it. Sweep it. |
| `--max-num-batched-tokens` | Prefill chunk budget. The binding constraint for prompt-heavy / short-output workloads. |
| `--enable-prefix-caching` | On by default in vLLM V1. Inflates apparent prompt throughput (see pitfalls). |
| `--limit-mm-per-prompt '{"image":1}'` | Multimodal models profile peak activation memory against worst-case images per prompt, stealing KV cache. Pin it. |
| `--dtype` | Check hardware support for bf16 or fp16. |
| `--enforce-eager` | Skips CUDA graph capture. This can speed up startup and slow down decoding. |

### 3. Drive load

Resolve `scripts/bench.py` relative to this SKILL.md. Use Python 3.12+ with
`httpx` installed, and set `URL` to the authorized base URL without a path
or credentials. The script uses synthetic prompts, sweeps prompt length and
concurrency, and reads throughput from vLLM's **own Prometheus counters**
(`vllm:prompt_tokens_total`, `vllm:generation_tokens_total`,
`vllm:request_success_total`) across a steady-state window.

```sh
python "<skill-directory>/scripts/bench.py" --base-url "$URL" --model "$MODEL" \
  --input-lens 128,512 --concurrency 8,32,64 --duration 30
```

- **Use sustained windows.** Sub-10s windows are dominated
  by jitter. Use >=20s and a warm ramp before the measured window.
- **Use server counters.** Track client latency separately to capture the
  end user's experience.
- **Sweep concurrency until throughput stops rising.** One concurrency level
  tells you nothing about where saturation is.
- **Unique prompt prefixes.** Identical prompts hit the prefix cache and inflate
  results (bundled script seeds each request).
- **Watch for client-side bottlenecks.** If throughput *drops* at high
  concurrency, suspect the load generator's CPU before the server. Re-run from a
  bigger box, or from inside the cluster.

### 4. Check saturation and clean up

Use available GPU utilization, memory and power metrics during the measurement.
If utilization stays low, investigate network, client or scheduler limits.
Without hardware telemetry, report observed throughput and avoid claiming
a hardware limit. An invalid response or missing counters invalidates the run.

After the test, including on failure, stop only the temporary container
created for this benchmark in the same project and environment.

```sh
chalk container stop --dir "$PROJECT" --id "$BENCH_ID"
```

Confirm cleanup or tell the user the ID and expiry if it fails.

### 5. Get the hourly rate

Use the user's contracted rate or the provider's current pricing for the
region and machine type. Include the accelerator, CPU and RAM if billed
separately. Distinguish on-demand, spot and committed rates. When prices
are unavailable, provide the formula and request a rate.

### 6. Compute the cost

```
$/sec        = node_hourly / 3600
$/1M in-tok  = $/sec / prompt_tok_per_s * 1e6
$/1M out-tok = $/sec / gen_tok_per_s * 1e6
$/1M req     = $/sec / rps * 1e6
```

Use positive observed rates only. Report the unit relevant to the workload.
Each formula allocates the full cost to that unit. Do not add the figures.

For a classifier emitting a single token, lead with **$/classification**.
For a chat or coding model, set `--output-tokens` to a realistic completion
length and report the cost per million output tokens.

### Pitfalls

- **Prefix caching can lower measured cost per input token.** A shared system prompt gets cached,
  so `prompt_tokens_total` counts tokens that were never recomputed. The bundled
  script reports the hit rate. Report the expected cache reuse in production.
- **Allow for idle time.** At 20% utilization, a continuously billed GPU
  costs five times as much per request as it does at full throughput.
- **Tool-calling models need the right parser and the right checkpoint.**
  `--enable-auto-tool-choice --tool-call-parser hermes` plus an *instruct* model.
  Some Coder-tuned checkpoints emit tool calls as fenced JSON text that the parser
  ignores, so `tool_calls` returns null under `tool_choice: auto` while
  `tool_choice: required` works (guided decoding forces the shape).

### Reporting

State the model, GPU, serving flags, measured throughput, saturation evidence,
hourly rate and its source. Distinguish estimates from measured results.
