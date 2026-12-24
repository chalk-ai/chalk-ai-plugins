# Submit Chalk for review

Use the same released commit and the same hosted MCP URL for both directories.
A GitHub merge and a successful package build do not publish a listing.

| Distribution | Source | MCP permissions | Python language server |
| --- | --- | --- | --- |
| GitHub marketplace | [plugins/chalk](plugins/chalk) | Both client formats | Claude Code only |
| Anthropic plugin bundle | [marketplaces/anthropic/chalk](marketplaces/anthropic/chalk) | `scopes` | No |
| OpenAI upload | `dist/chalk-openai.zip` | `extensions.com.openai.auth.baseScopes` | No |

All three include the same six skills. Never upload a ZIP of the GitHub
plugin folder. Use the [release commands](README.md#develop-and-verify).

## Listing details

| Field | Value |
| --- | --- |
| Name and publisher | Chalk by Chalk AI |
| Category | Developer Tools |
| Subtitle | Debug AI traces & serve models |
| Connector description | Connect Claude to Chalk, the platform for production AI. Work with agents, models and data in your Chalk environment. Your existing Chalk permissions apply. Some actions can change resources and incur charges. |
| Plugin bundle | Debug AI traces, evaluate agents on test data, serve and benchmark models with vLLM, optimize resolvers, diagnose plan cache misses and deploy Python functions. |
| Server | `https://api.chalk.ai/v1/mcp/sse` (Streamable HTTP) |
| Authentication | Required, OAuth 2.0 with dynamic client registration and PKCE S256. Request `mcp:read` and `mcp:write`. |
| Website and docs | [Chalk](https://chalk.ai) · [MCP guide](https://docs.chalk.ai/docs/mcp-server) · [Plugin setup](plugins/chalk/README.md) |
| Legal and support | [Privacy](https://chalk.ai/legal/privacy) · [Terms](https://chalk.ai/legal/terms-of-use) · [Support](https://github.com/chalk-ai/chalk-ai-plugins/issues) · support@chalk.ai |
| Icon | [1024 × 1024 PNG](plugins/chalk/assets/icon.png) |

## Release checks

- Deploy the API changes first. From a clean checkout run the
  [package checks](README.md#develop-and-verify) and `node scripts/check-mcp.mjs`.
  This checks public discovery, including RFC 9207 support. Allow cached
  metadata to refresh. It does not sign in or run tools.
- Use a dedicated account with an isolated team and selected environment.
  Seed one stopped `agent-review` sandbox owned by this account and a
  `support-review` dataset with a revision. Use synthetic data only.
  Grant access to inspect these fixtures and list scaling groups. An empty
  group list is fine. Preapprove a budget for the temporary Python sandbox
  case and check that creation, execution and cleanup are permitted.
  Verify fresh sign-in and keep the account available for re-review.
  Keep all credentials out of Git and recordings.
- Connect from each client. Decline once, then approve a fresh login. Check
  that `whoami` identifies the right environment. Inspect `tools/list` for
  titles and accurate safety hints. Verify a read-only grant omits write tools.
  Reconnect with both scopes and check for `start_sandbox`, `exec_in_sandbox`
  and `terminate_sandbox`. Revoke the grant, check access stops, then reconnect.
- Confirm the data disclosures with the publisher. Tool arguments go to Chalk,
  results can enter the conversation and write access can affect resources.
  Check the [SDK and local workflows](plugins/chalk/README.md#what-runs-and-what-leaves-your-machine)
  separately. Verify planning a deployment or estimating cost alone launches nothing.

## Claude

Use [Claude's developer portal](https://claude.ai/directory/manage) from the
Chalk organization that should own both listings. An organization Owner or a
member with the applicable Directory permission should submit.

1. Choose **MCP connector**, enter the server above and authenticate. Check
   the synced tools, prompts and resources. Run every exposed tool in MCP
   Inspector or a custom Claude connector before attesting. Use disposable
   fixtures and obtain explicit approval for mutations, code execution or
   billable work. Record the tool, input, outcome and cleanup in a private log.
2. Supply the listing details, data handling and compliance answers. Submit the
   connector. If Anthropic requests test access during review, follow its
   instructions. Keep credentials out of the public submission.
3. Choose **Plugin bundle**. Connect GitHub with push access to
   `chalk-ai/chalk-ai-plugins`, select the release branch or tag and enter
   `marketplaces/anthropic/chalk` as the plugin path. Validate that folder
   and check the resolved commit, six skills and hosted MCP server. The
   bundle omits the LSP launcher and OpenAI extensions. Complete the disclosures
   and submit. Pair both listings in the same organization when available.
4. Check the portal for review findings and publish the approved listings.

See [submitting a connector](https://claude.com/docs/connectors/building/submission),
[plugin validation](https://claude.com/docs/plugins/pre-submission-checklist) and
[pairing listings](https://claude.com/docs/directory/publish).

## OpenAI

1. In [OpenAI Plugins](https://platform.openai.com/plugins), select Chalk's
   organization, project and verified business identity. Use an owner account
   or a role with Apps Management Write. Upload `dist/chalk-openai.zip` from
   the release build. It includes the remote server, OAuth configuration,
   six skills, icon and license. Only the GitHub install includes the LSP. For an existing
   listing, upload a new version and compare the live and uploaded MCP
   configuration. Choose **Stage Update** for the new scopes and reconnect
   before testing.
2. Serve the portal's exact challenge token as plain text at its specified
   `https://<host>/.well-known/openai-apps-challenge` URL. Use the eligible
   host shown there and check for an existing challenge before deployment.
   Complete verification. Confirm the callback shown by OpenAI exactly matches
   `https://chatgpt.com/connector_platform_oauth_redirect`. Resolve any
   mismatch before continuing. Never allow wildcard redirect paths.
3. Connect the server. Verify the consent screen requests both
   `mcp:read` and `mcp:write`. Check the discovered tools and resolve any scan
   findings. In **Review details**, enter the reviewer login URL, credentials,
   team, environment and sign-in steps in the secure fields. Use an
   isolated account that requires no MFA approval, email link, one-time
   code or private network.
4. Run all eight cases under `extensions.com.openai.review.test_cases` in the
   [manifest](plugins/chalk/.codex-plugin/plugin.json). They are imported
   from the ZIP. Change them in source and rebuild if needed. In a fresh
   chat for each case, confirm the tool calls and results match expectations.
   The negative prompts should make no Chalk calls. Confirm the sandbox
   case prints `4` without delegated identity and terminates only the new
   sandbox, including on execution failure. Check its ID after cleanup.
5. Record setup, consent, the four inspections (account, stopped sandbox,
   dataset and scaling groups), the sandbox action and the three negative
   cases. Hide secrets. Add a reviewer-accessible recording URL, check playback
   signed out, confirm the imported release notes, availability, commerce
   and policy declarations, then submit. Publish after approval.

See [OAuth callback requirements](https://developers.openai.com/plugins/build/auth)
and the [submission guide](https://developers.openai.com/plugins/deploy/submission).
