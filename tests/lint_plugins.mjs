#!/usr/bin/env node
// Structural lint for the plugin marketplace.
//
// Complements `claude plugin validate .` (which only checks the Claude
// marketplace manifest schema) with cross-file consistency checks:
//
//   - every plugins/<name>/ directory ships a well-formed
//     .claude-plugin/plugin.json whose name matches the directory
//   - Claude/Codex plugin manifests agree on name and version
//   - every plugin is registered in the matching marketplace catalog(s),
//     and every catalog entry points at a real plugin directory
//   - every skills/<name>/SKILL.md has frontmatter with a matching
//     `name` and a non-empty `description`
//
// Run from anywhere: node tests/lint_plugins.mjs

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pluginsDir = path.join(repoRoot, "plugins");

const failures = [];
const fail = (msg) => failures.push(msg);

function readJson(relPath) {
  const abs = path.join(repoRoot, relPath);
  if (!fs.existsSync(abs)) {
    fail(`${relPath}: file not found`);
    return null;
  }
  try {
    return JSON.parse(fs.readFileSync(abs, "utf8"));
  } catch (err) {
    fail(`${relPath}: invalid JSON (${err.message})`);
    return null;
  }
}

// Minimal frontmatter parser: top-level `key: value` pairs between --- fences.
function parseFrontmatter(relPath) {
  const abs = path.join(repoRoot, relPath);
  const lines = fs.readFileSync(abs, "utf8").split("\n");
  if (lines[0]?.trim() !== "---") {
    fail(`${relPath}: missing frontmatter (file must start with ---)`);
    return null;
  }
  const end = lines.slice(1).findIndex((l) => l.trim() === "---");
  if (end === -1) {
    fail(`${relPath}: unterminated frontmatter (no closing ---)`);
    return null;
  }
  const fields = {};
  for (const line of lines.slice(1, end + 1)) {
    const m = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (m) fields[m[1]] = m[2].trim();
  }
  return fields;
}

function requireField(obj, field, relPath) {
  if (typeof obj?.[field] !== "string" || obj[field].trim() === "") {
    fail(`${relPath}: missing or empty "${field}"`);
    return null;
  }
  return obj[field];
}

// --- Per-plugin manifests -------------------------------------------------

const pluginDirs = fs
  .readdirSync(pluginsDir, { withFileTypes: true })
  .filter((e) => e.isDirectory())
  .map((e) => e.name)
  .sort();

const claudePlugins = new Set();
const codexPlugins = new Set();

for (const dir of pluginDirs) {
  const claudeManifestRel = path.join("plugins", dir, ".claude-plugin", "plugin.json");
  const codexManifestRel = path.join("plugins", dir, ".codex-plugin", "plugin.json");

  const claudeManifest = readJson(claudeManifestRel);
  let claudeVersion = null;
  if (claudeManifest) {
    claudePlugins.add(dir);
    const name = requireField(claudeManifest, "name", claudeManifestRel);
    if (name && name !== dir) {
      fail(`${claudeManifestRel}: name "${name}" does not match directory "${dir}"`);
    }
    claudeVersion = requireField(claudeManifest, "version", claudeManifestRel);
    requireField(claudeManifest, "description", claudeManifestRel);
  }

  if (fs.existsSync(path.join(repoRoot, codexManifestRel))) {
    const codexManifest = readJson(codexManifestRel);
    if (codexManifest) {
      codexPlugins.add(dir);
      const name = requireField(codexManifest, "name", codexManifestRel);
      if (name && name !== dir) {
        fail(`${codexManifestRel}: name "${name}" does not match directory "${dir}"`);
      }
      const codexVersion = requireField(codexManifest, "version", codexManifestRel);
      if (claudeVersion && codexVersion && claudeVersion !== codexVersion) {
        fail(
          `plugins/${dir}: version mismatch between Claude (${claudeVersion}) and Codex (${codexVersion}) manifests`
        );
      }
      requireField(codexManifest, "description", codexManifestRel);
      if (typeof codexManifest.skills === "string") {
        const skillsAbs = path.join(repoRoot, "plugins", dir, codexManifest.skills);
        if (!fs.existsSync(skillsAbs)) {
          fail(`${codexManifestRel}: skills path "${codexManifest.skills}" does not exist`);
        }
      }
    }
  }

  // Skills: every skills/<name>/ directory must contain a SKILL.md whose
  // frontmatter name matches the directory.
  const skillsDir = path.join(repoRoot, "plugins", dir, "skills");
  if (fs.existsSync(skillsDir)) {
    const skillDirs = fs
      .readdirSync(skillsDir, { withFileTypes: true })
      .filter((e) => e.isDirectory())
      .map((e) => e.name);
    if (skillDirs.length === 0) {
      fail(`plugins/${dir}/skills: directory exists but contains no skills`);
    }
    for (const skill of skillDirs) {
      const skillRel = path.join("plugins", dir, "skills", skill, "SKILL.md");
      if (!fs.existsSync(path.join(repoRoot, skillRel))) {
        fail(`${skillRel}: file not found`);
        continue;
      }
      const fm = parseFrontmatter(skillRel);
      if (!fm) continue;
      const name = requireField(fm, "name", skillRel);
      if (name && name !== skill) {
        fail(`${skillRel}: frontmatter name "${name}" does not match directory "${skill}"`);
      }
      requireField(fm, "description", skillRel);
    }
  }
}

// --- Claude marketplace catalog --------------------------------------------

const claudeCatalogRel = path.join(".claude-plugin", "marketplace.json");
const claudeCatalog = readJson(claudeCatalogRel);
if (claudeCatalog) {
  const seen = new Set();
  for (const entry of claudeCatalog.plugins ?? []) {
    const name = entry.name ?? "<unnamed>";
    if (seen.has(name)) fail(`${claudeCatalogRel}: duplicate plugin entry "${name}"`);
    seen.add(name);
    if (typeof entry.source !== "string") {
      fail(`${claudeCatalogRel}: plugin "${name}" has a non-string source`);
      continue;
    }
    const srcAbs = path.join(repoRoot, entry.source);
    if (!fs.existsSync(srcAbs)) {
      fail(`${claudeCatalogRel}: plugin "${name}" source "${entry.source}" does not exist`);
    } else if (path.basename(entry.source) !== name) {
      fail(`${claudeCatalogRel}: plugin "${name}" source "${entry.source}" does not match its name`);
    }
    if (!claudePlugins.has(name)) {
      fail(`${claudeCatalogRel}: plugin "${name}" has no plugins/${name}/.claude-plugin/plugin.json`);
    }
  }
  for (const dir of claudePlugins) {
    if (!seen.has(dir)) {
      fail(`${claudeCatalogRel}: plugins/${dir} has a Claude manifest but is not registered in the catalog`);
    }
  }
}

// --- Codex marketplace catalog ----------------------------------------------

const codexCatalogRel = path.join(".agents", "plugins", "marketplace.json");
const codexCatalog = readJson(codexCatalogRel);
if (codexCatalog) {
  const seen = new Set();
  for (const entry of codexCatalog.plugins ?? []) {
    const name = entry.name ?? "<unnamed>";
    if (seen.has(name)) fail(`${codexCatalogRel}: duplicate plugin entry "${name}"`);
    seen.add(name);
    const srcPath = entry.source?.path;
    if (typeof srcPath !== "string") {
      fail(`${codexCatalogRel}: plugin "${name}" has no source.path`);
      continue;
    }
    if (!fs.existsSync(path.join(repoRoot, srcPath))) {
      fail(`${codexCatalogRel}: plugin "${name}" source path "${srcPath}" does not exist`);
    } else if (path.basename(srcPath) !== name) {
      fail(`${codexCatalogRel}: plugin "${name}" source path "${srcPath}" does not match its name`);
    }
    if (!codexPlugins.has(name)) {
      fail(`${codexCatalogRel}: plugin "${name}" has no plugins/${name}/.codex-plugin/plugin.json`);
    }
  }
  for (const dir of codexPlugins) {
    if (!seen.has(dir)) {
      fail(`${codexCatalogRel}: plugins/${dir} has a Codex manifest but is not registered in the catalog`);
    }
  }
}

// The GitHub install keeps the local launcher and the full source configuration.
if (pluginDirs.length !== 1 || pluginDirs[0] !== "chalk") {
  fail("Expected a single plugin in plugins/chalk");
}
const claude = readJson("plugins/chalk/.claude-plugin/plugin.json");
const codex = readJson("plugins/chalk/.codex-plugin/plugin.json");
const entry = claudeCatalog?.plugins?.find(p => p.name === "chalk");
if (claude?.description !== codex?.description || entry?.description !== claude?.description) {
  fail("Claude and OpenAI listings must share the plugin description");
}
const launcher = claude?.lspServers?.chalk;
if (launcher?.command !== "${CLAUDE_PLUGIN_ROOT}/scripts/chalk-lsp.sh" ||
    launcher?.args?.[0] !== "server" ||
    launcher?.extensionToLanguage?.[".py"] !== "python") {
  fail("Claude Code must register the Chalk language server for Python");
}
if (codex?.lspServers || codex?.skills !== "./skills/" || codex?.requires_local_executor) {
  fail("OpenAI must support remote use and omit the Claude language server");
}
if (claude?.license !== "MIT" || codex?.license !== "MIT" ||
    !fs.readFileSync(path.join(repoRoot, "LICENSE")).equals(
      fs.readFileSync(path.join(pluginsDir, "chalk", "LICENSE")))) {
  fail("Both packages must include the repository MIT license");
}

// Both scope declarations are inputs. Each directory accepts only its own.
const servers = readJson("plugins/chalk/.mcp.json")?.mcpServers;
const server = servers?.chalk;
const auth = server?.extensions?.["com.openai"]?.auth;
const endpoint = "https://api.chalk.ai/v1/mcp/sse";
const hasChalkScopes = scopes => Array.isArray(scopes) && scopes.length === 2 &&
  scopes.includes("mcp:read") && scopes.includes("mcp:write");
if (codex?.mcpServers !== "./.mcp.json" || Object.keys(servers ?? {}).length !== 1 ||
    server?.type !== "http" || server.url !== endpoint || server.headers || server.env ||
    auth?.type !== "oauth" || auth.client?.mode !== "dcr" || auth.resource !== endpoint ||
    auth.authorizationUrl !== "https://api.chalk.ai/v1/oauth/authorize" ||
    auth.tokenUrl !== "https://api.chalk.ai/v1/oauth/token" ||
    auth.registrationUrl !== "https://api.chalk.ai/v1/oauth/register" ||
    !hasChalkScopes(auth.baseScopes) || !hasChalkScopes(server.scopes)) {
  fail("Expected one hosted Chalk MCP server with read and write scopes and dynamic registration");
}

// Anthropic scans the whole submitted folder, including unreferenced scripts.
const directory = "marketplaces/anthropic/chalk";
const bundle = readJson(directory + "/.claude-plugin/plugin.json");
const connection = readJson(directory + "/.mcp.json")?.mcpServers;
if (!bundle || bundle.lspServers || bundle.mcpServers ||
    [".codex-plugin", "scripts"].some(file => fs.existsSync(path.join(repoRoot, directory, file)))) {
  fail("The Anthropic directory must omit the GitHub launcher and Codex manifest");
}
if (Object.keys(connection ?? {}).length !== 1 ||
    Object.keys(connection?.chalk ?? {}).sort().join(",") !== "scopes,type,url" ||
    connection.chalk.type !== "http" || connection.chalk.url !== endpoint ||
    !hasChalkScopes(connection.chalk.scopes)) {
  fail("Expected only the hosted Chalk server and its OAuth scopes in the Anthropic directory");
}

const metadata = codex?.extensions?.["com.openai"];
const cases = metadata?.review?.test_cases;
if (cases?.positive?.length !== 5 || cases.negative?.length !== 3 ||
    cases.positive.some(c => !c.description || !c.prompt || !c.tools_triggered || !c.expected_behavior) ||
    cases.negative.some(c => !c.description || !c.prompt || c.tools_triggered) ||
    !metadata.publication?.release_notes) {
  fail("Expected five positive and three negative MCP review cases and release notes");
}
const listing = codex?.interface;
const prompts = listing?.defaultPrompt;
if (!Array.isArray(prompts) || prompts.length !== 3 || new Set(prompts).size !== 3 ||
    prompts.some(p => typeof p !== "string" || !p.trim() || p.length > 128 || p.includes("@"))) {
  fail("Expected three distinct OpenAI starter prompts of at most 128 characters without mentions");
}
for (const key of ["websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"]) {
  if (!listing?.[key]?.startsWith("https://")) fail(`Expected HTTPS link in interface.${key}`);
}
if (listing?.privacyPolicyURL !== claude?.privacyPolicyUrl) fail("Privacy policy links differ");
for (const [key, max] of Object.entries({
  displayName: 30, shortDescription: 30, longDescription: 4000, developerName: 80,
})) {
  const value = requireField(listing, key, "Codex interface");
  if (value?.length > max) fail(`Codex interface.${key} exceeds ${max} characters`);
}
requireField(listing, "category", "Codex interface");
if (!Array.isArray(listing?.capabilities)) fail("Missing Codex capabilities");
for (const icon of [claude?.icon, listing?.composerIcon, listing?.logo]) {
  if (icon !== "./assets/icon.png" || !fs.existsSync(path.join(pluginsDir, "chalk", icon))) {
    fail("Both manifests must use the packaged assets/icon.png");
  }
}

// --- Report -----------------------------------------------------------------

if (failures.length > 0) {
  console.error(`lint_plugins: ${failures.length} problem(s) found:\n`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(
  `lint_plugins: OK — ${pluginDirs.length} plugin(s), ${claudePlugins.size} Claude manifest(s), ${codexPlugins.size} Codex manifest(s)`
);
