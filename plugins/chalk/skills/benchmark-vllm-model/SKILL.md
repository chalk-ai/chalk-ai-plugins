---
name: benchmark-vllm-model
description: Measure vLLM throughput and estimate cost per token or request on Chalk. Use when sizing a GPU for inference or comparing a model served on Chalk with a hosted API.
---

# Benchmark $/token for a model on vLLM in Chalk

Without a terminal, use supplied measurements to estimate cost. With Chalk
MCP, `list_models` can identify a registered model in the intended environment.
A registry entry alone does not establish throughput or cost.

Measure throughput on an isolated endpoint the user controls. Agree on the
model, target, maximum concurrency, duration and budget before generating load
or starting billable infrastructure. For an estimate alone, use existing
measurements and state assumptions. Avoid sending customer data or credentials.

## 1. Select an endpoint

Prefer an existing test server. If the user requests a new deployment, use
their configured Chalk CLI, an approved image version and a unique name. For
example, adapt this command to the project's GPU capacity and cost limits:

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

## 2. Serving flags that change the answer

Benchmark the config you intend to run, and say which flags you set. These
materially move the result:

| Flag | Why it matters |
|---|---|
| `--max-num-seqs` | Caps concurrent sequences. Too high wastes scheduler time on short requests — throughput can *fall* as you raise it. Sweep it. |
| `--max-num-batched-tokens` | Prefill chunk budget. The binding constraint for prompt-heavy / short-output workloads. |
| `--enable-prefix-caching` | On by default in vLLM V1. Inflates apparent prompt throughput (see pitfalls). |
| `--limit-mm-per-prompt '{"image":1}'` | Multimodal models profile peak activation memory against worst-case images per prompt, stealing KV cache. Pin it. |
| `--dtype` | bf16 on Ada/Hopper; fp16 on Turing. |
| `--enforce-eager` | Skips CUDA graph capture: faster startup, slower decode. Fine for 1-token outputs, wrong for general serving. Don't leave it on in a benchmark you intend to generalize. |

## 3. Drive load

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

Methodology rules, each of which fixes a real failure mode:

- **Sustained windows, not fixed request counts.** Sub-10s windows are dominated
  by jitter. Use >=20s and a warm ramp before the measured window.
- **Server-side counters, not client timing.** Removes client overhead and WAN
  latency from the measurement.
- **Sweep concurrency until throughput stops rising.** One concurrency level
  tells you nothing about where saturation is.
- **Unique prompt prefixes.** Identical prompts hit the prefix cache and inflate
  results (bundled script seeds each request).
- **Watch for client-side bottlenecks.** If throughput *drops* at high
  concurrency, suspect the load generator's CPU before the server. Re-run from a
  bigger box, or from inside the cluster.

## 4. Check saturation and clean up

Use available GPU utilization, memory and power metrics during the measurement.
If utilization stays low, investigate network, client or scheduler limits.
Without hardware telemetry, report observed throughput and avoid claiming
a hardware limit. An invalid response or missing counters invalidates the run.

After the test, including on failure, stop only the temporary container
created for this benchmark in the same project and environment:

```sh
chalk container stop --dir "$PROJECT" --id "$BENCH_ID"
```

Confirm cleanup or tell the user the ID and expiry if it fails.

## 5. Get the hourly rate

Use the user's contracted rate or the provider's current pricing for the
region and machine type. Include the accelerator, CPU and RAM if billed
separately. Distinguish on-demand, spot and committed rates. When prices
are unavailable, provide the formula and request a rate.

## 6. Compute the cost

```
$/sec        = node_hourly / 3600
$/1M in-tok  = $/sec / prompt_tok_per_s * 1e6
$/1M req     = $/sec / rps * 1e6
```

Report **$/1M input tokens** and **$/1M requests**, plus the on-demand / spot /
CUD variants.

**Pick the right unit.** For a classifier or guardrail that emits a single token,
output tokens are identical to requests and "$/output token" is a degenerate
metric — lead with **$/classification**. For a chat or coding model, decode
dominates and $/output token is the meaningful figure; set `--output-tokens` to a
realistic completion length rather than 1.

## Pitfalls

- **Prefix caching inflates $/input-token.** A shared system prompt gets cached,
  so `prompt_tokens_total` counts tokens that were never recomputed. The bundled
  script reports the hit rate. It is a *fair* comparison against a vendor who
  bills you for every input token, but it is **not** your real compute headroom —
  say which one you are quoting.
- **Saturation numbers are a floor, not a forecast.** These are 100%-duty-cycle
  figures. At 20% real utilization, multiply by 5. Idle GPU time is the dominant
  cost in most production deployments.
- **Tool-calling models need the right parser and the right checkpoint.**
  `--enable-auto-tool-choice --tool-call-parser hermes` plus an *instruct* model.
  Some Coder-tuned checkpoints emit tool calls as fenced JSON text that the parser
  ignores, so `tool_calls` returns null under `tool_choice: auto` while
  `tool_choice: required` works (guided decoding forces the shape).

## Reporting

State the model, GPU, serving flags, measured throughput, saturation evidence,
hourly rate and its source. Distinguish estimates from measured results.
