// Public, unauthenticated release check. No registration or sign-in.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const config = new URL("../plugins/chalk/.mcp.json", import.meta.url);
const { url, extensions } = JSON.parse(readFileSync(config, "utf8")).mcpServers.chalk;
const { auth } = extensions["com.openai"];
const { origin, pathname } = new URL(url);
const get = path => fetch(path, { redirect: "error", signal: AbortSignal.timeout(15000) });
const discovery = origin + "/.well-known/oauth-protected-resource";
const challenge = await get(url);
assert.equal(challenge.status, 401);
const metadataURL = challenge.headers.get("www-authenticate")?.match(/resource_metadata="([^"]+)"/)?.[1];
assert.ok(metadataURL === discovery || metadataURL === discovery + pathname, "Unexpected MCP discovery URL");
const resource = await (await get(metadataURL)).json();
assert.equal(resource.resource, auth.resource);
assert.ok(resource.authorization_servers.includes(origin));
for (const scope of auth.baseScopes) assert.ok(resource.scopes_supported.includes(scope));

const issuer = await (await get(origin + "/.well-known/oauth-authorization-server")).json();
assert.equal(issuer.issuer, origin);
assert.equal(issuer.authorization_endpoint, auth.authorizationUrl);
assert.equal(issuer.token_endpoint, auth.tokenUrl);
assert.equal(issuer.registration_endpoint, auth.registrationUrl);
assert.ok(issuer.code_challenge_methods_supported.includes("S256"));
assert.equal(issuer.authorization_response_iss_parameter_supported, true,
  "Chalk has not advertised issuer identification. Check the API rollout and metadata cache before using the stable ChatGPT callback.");
console.log("Chalk MCP discovery matches the packaged OAuth configuration.");
