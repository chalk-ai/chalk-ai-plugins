# Chalk

Chalk is the platform for production AI. Connect Claude to your Chalk environment
to evaluate and debug agents, serve and benchmark models, and work with real-time data.

## Get started

1. Connect the [Chalk MCP server](https://docs.chalk.ai/docs/mcp-server)
   in Claude. In Claude Code, open `/mcp` and select Chalk. Keep one
   connection to `https://api.chalk.ai/v1/mcp/sse` to avoid duplicate tools.
2. Sign in to Chalk, check the team and environment, and review the requested
   `mcp:read` and `mcp:write` scopes. Your Chalk permissions still apply.
3. Ask “Which user and environment is Chalk connected to?” If the answer
   is unexpected, reconnect before working with project data. Revoke access
   in Chalk under **Global settings → Permissions → MCP Grants**.

## Try these workflows

| Area | Example |
| --- | --- |
| Agents | Which model request or tool call failed first in this trace? |
| Agents | Write a Chalk evaluation for my test set in Python without running it. |
| Models | Estimate what it would cost to serve this model with vLLM before starting a GPU. |
| Data | Why does this Python resolver fail static acceleration? |
| Data | Why does my query keep missing the plan cache? |
| Compute | Prepare my Python function for deployment and show me how to verify it. |

## Data and execution

Tool arguments go to Chalk. Results can include source code, logs and project
data in your conversation. Remove sensitive values from shared examples.
Write actions can change resources, run code and incur charges. Check the
environment, permissions, cost and cleanup plan before authorizing work.

Some workflows need a terminal and the Chalk CLI or Python SDK. MCP sign-in
does not grant terminal access. Local checks can import project code. Resolver
diagnostics can send the feature graph to an endpoint you choose, and
benchmarks send synthetic requests to your model endpoint. See the
[workflow data disclosures](https://github.com/chalk-ai/chalk-ai-plugins/blob/main/plugins/chalk/README.md#what-runs-and-what-leaves-your-machine).

[Documentation](https://docs.chalk.ai/docs/mcp-server) · [Privacy](https://chalk.ai/legal/privacy) · [Support](https://github.com/chalk-ai/chalk-ai-plugins/issues) · [Terms](https://chalk.ai/legal/terms-of-use) · [MIT license](LICENSE)
