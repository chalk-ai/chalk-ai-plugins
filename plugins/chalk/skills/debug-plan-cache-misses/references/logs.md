# Search Chalk logs with the CLI

For users who prefer local tools or have no MCP connection, use the configured
Chalk CLI for that environment. Never print the CLI configuration or credentials.
For offline diagnosis use redacted plan computations from the user.

Narrow the sample windows to the incident. Search first for miss warnings.

```sh
chalk logs --query 'message:"missed the plan cache"' \
  --start-time "24h ago" --end-time "now"
```

Find plan computations for the affected query.

```sh
chalk logs --query 'message:"Computed plan for" message:example_query' \
  --start-time "24h ago" --end-time "now"
```

Count warnings in ten-minute buckets.

```sh
chalk logs --aggregate --window-period 10m \
  --query 'message:"missed the plan cache"' --start-time "6h ago"
```

For an authorized reproduction, stop following once you have matching requests.

```sh
chalk logs --follow --query 'message:"missed the plan cache"'
```

## Query syntax

`field:value` pairs, space-separated (implicit AND). Quote any value that
contains a space or a `.` — e.g. `message:"missed the plan cache"`,
`query_name:"my.query"`. Fields include

- `message` — substring match on the log message (use this for the two lines above)
- `component` — Chalk component, e.g. `component:engine`
- `query_name` — filter to a specific named query
- `operation_id` — internal query ID and `correlation_id` — caller-supplied query ID
- `trace_id`, `pod_name`, `resource_group`, `deployment`, `app`
- `all_filter` — match across multiple fields at once

The time flags `--start-time` / `--end-time` accept `'1h ago'`, `'now'`, or
ISO-8601 (`'2024-01-01T00:00:00Z'`). Add `--tui` for an interactive viewer.
