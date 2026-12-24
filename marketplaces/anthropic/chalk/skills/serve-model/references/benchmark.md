# Benchmark an isolated vLLM endpoint

Confirm the endpoint, environment, maximum concurrency, duration, budget
and cleanup plan before generating load. Get approval before starting compute.
Use synthetic data. Point the benchmark at a single isolated replica so
concurrent traffic and load balancing cannot skew its counters.

## 1. Select an endpoint

If a temporary GPU is requested, use the configured Chalk CLI, an approved
image version and a unique name. Adjust the lifetime, hardware and model
revision to the approved budget and configuration.

```sh
chalk container run --dir "$PROJECT" --json --no-spinners \
  -i "$VLLM_IMAGE" -n "$BENCH_NAME" --authenticated \
  --gpu nvidia-l4:1 --cpu 4 --memory 16Gi --port 8000 --lifetime 2h \
  --await-running --await-timeout 20m \
  -e vllm -- serve "$MODEL" --revision "$MODEL_REVISION" --port 8000 \
  --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.90
```

Record the container ID for cleanup. Use a private connection or an existing
authenticated local proxy that exposes `/health`, `/metrics` and
`/v1/chat/completions`. Wait for a successful health check. If access fails,
clean up any temporary container and report the missing access. Keep authentication enabled.

## 2. Serving flags that change the answer

Benchmark the configuration you intend to run and record the flags.

| Flag | Why it matters |
|---|---|
| `--max-num-seqs` | Caps concurrent sequences. Too high wastes scheduler time on short requests — throughput can *fall* as you raise it. Sweep it. |
| `--max-num-batched-tokens` | Prefill chunk budget. Check this for prompt-heavy workloads with short outputs. |
| `--enable-prefix-caching` | Record the effective setting. Shared prefixes can inflate apparent prompt throughput. |
| `--limit-mm-per-prompt '{"image":1}'` | Multimodal models profile peak activation memory against worst-case images per prompt, stealing KV cache. Pin it. |
| `--dtype` | Check hardware support for bf16 or fp16. |
| `--enforce-eager` | Skips CUDA graph capture. This can speed up startup and slow down decoding. |

## 3. Drive load

Use the bundled [benchmark helper](../scripts/bench.py) from the skill root. Use Python 3.12+ with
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
- **Sweep within the approved limits.** Stop at the first throughput plateau,
  latency breach or budget limit.
- **Unique prompt prefixes.** Identical prompts hit the prefix cache and inflate
  results (bundled script seeds each request).
- **Watch for client-side bottlenecks.** If throughput *drops* at high
  concurrency, check CPU and network on the load generator before attributing
  the bottleneck to the endpoint.

## 4. Check saturation and clean up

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

## 5. Get the hourly rate

Use the user's contracted rate or the provider's current pricing for the
region and machine type. Include the accelerator, CPU and RAM if billed
separately. Distinguish on-demand, spot and committed rates. When prices
are unavailable, provide the formula and request a rate.

## 6. Compute the cost

```
$/sec        = node_hourly / 3600
$/1M in-tok  = $/sec / prompt_tok_per_s * 1e6
$/1M out-tok = $/sec / gen_tok_per_s * 1e6
$/1M req     = $/sec / rps * 1e6
```

Use positive observed rates only. Report the unit relevant to the workload.
Each formula allocates the full cost to that unit. Do not add the figures.

For one request per classification, use the cost per successful request.
For a chat or coding model, set `--output-tokens` to a realistic completion
length and report the cost per million output tokens.

## Pitfalls

- **Prefix caching can lower measured cost per input token.** A shared system prompt gets cached,
  so `prompt_tokens_total` counts tokens that were never recomputed. The bundled
  script reports the hit rate. Report the expected cache reuse in production.
- **Allow for idle time.** At 20% utilization, a continuously billed GPU
  costs five times as much per request as it does at full throughput.
- **Tool-calling models need compatible parsers and checkpoints.** Verify a synthetic tool call with the intended `tool_choice` and the deployed chat template before measuring traffic.

## Reporting

State the model, GPU, serving flags, measured throughput, saturation evidence,
hourly rate and its source. Distinguish estimates from measured results.
