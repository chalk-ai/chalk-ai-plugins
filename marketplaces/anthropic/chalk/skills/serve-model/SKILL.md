---
name: serve-model
description: Analyze vLLM benchmark reports, throughput, prefix cache hit rates and cost per million requests or tokens, including from pasted metrics alone. Use for Chalk GPU sizing, serving open-weight models on authenticated endpoints, scaling groups, deployment timeouts and readiness checks.
---

# Serve a model on Chalk with vLLM

Use supplied measurements directly. A draft or inspection requires no new
compute. Deployment, inference and benchmarking are separate actions.
Confirm the environment, resource ceiling, duration and cleanup plan before
incurring charges. Keep authentication enabled and credentials out of URLs,
commands, code and output.

## Draft or deploy an endpoint

- For code-only requests return exactly the requested format. If asked for
  configuration, omit deployment calls. Use supplied values. Check uncertain
  SDK parameters against the installed version or, when allowed, call
  `search_docs_functions` with `cc.ScalingGroup` or `cc.ScalingGroup.deploy`
  and `source="compute"`.
- For persistent serving use a named `cc.ScalingGroup` with an approved image,
  `authenticated=True`, explicit GPU count and replica bounds. Use an
  `entrypoint` list starting with `["vllm", "serve", model_id]`. Pin
  `--revision`, set `--max-model-len` and match `--port` to the group's
  `port`. For live serving add `cc.ReadinessProbe.http("/health")`. Check
  the license, memory for weights and KV cache, and concurrency. Use managed
  secrets for gated downloads and leave remote model code disabled.
- Size against measured per-replica capacity at the requested context and
  latency target. Round required replicas up. Compute spend as **replicas ×
  all-in hourly rate × billed hours**, including startup and idle time. Check
  both the minimum and maximum against the budget. If the cap and throughput
  conflict, flag the shortfall before deploying.
- For an authorized deployment check existing groups by name or ID with
  `list_scaling_groups` and `inspect_scaling_group`. Use a unique new name
  or review the intended diff and preserve the working configuration for
  rollback. See the [authenticated deployment example](references/deploy.md).

## Verify readiness or recover after a timeout

1. Inspect the same scaling group. Record selected revision, ready versus
   desired replicas, events and timestamps. A client timeout can leave
   billable resources running. Selection alone cannot establish which
   revision is serving traffic.
2. Through an authorized connection compare the selected revision with a
   read-only version signal when available. Check health and `/v1/models`
   for the expected model. An old replica can still answer successfully.
   If identity or readiness is unclear, hold traffic until both are verified.
3. While startup progresses, recheck once within the budget, for example
   in two minutes. If stalled, inspect scheduling, image pull, model access,
   GPU memory, port and probe events. Retry only after confirming failure
   or termination, correcting the cause and verifying approval. Avoid a
   second group. Rollback or deletion needs authorization for that target.
4. Only if inference is authorized, send one short synthetic request to
   `/v1/chat/completions` for a chat model. Check the model and response.
   Report what was verified, what remains pending and the ongoing cost.

## Diagnose latency and throughput

Compare like requests on the same model and workload. Use matching traces
to quantify changes in queue time, time to first token, prefill and decode
time per output token. Check warm replicas and prompt sizes. Queue growth
alone cannot establish GPU saturation. Propose a bounded experiment with
one variable, a latency target, a spend limit and a stop condition before
recommending more capacity.

Use deltas for one replica over the same steady interval. Check for resets
and absent counters. The helper can print zero for a missing series.
Divide successful requests, prompt tokens and generated tokens by elapsed
seconds separately. Prefix hit rate is the change in hits divided by the
change in queries when positive. Check shared prefixes, routing and restarts.

For cost per million units, divide hourly spend across replicas by
`3600 × sustained units/second` and multiply by one million. Include idle
time. Report request, input and output costs separately. Each allocates the
full cost, so adding them double counts.

For approved load testing, follow the [isolated benchmark procedure](references/benchmark.md)
for flags, synthetic traffic, counters and cleanup. Verify removal of any
temporary resources you created, including on failure.
