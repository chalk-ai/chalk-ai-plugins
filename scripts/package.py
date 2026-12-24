"""Project the GitHub plugin into the two directory formats."""

import argparse
import json
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "plugins/chalk"
DIRECTORY = ROOT / "marketplaces/anthropic/chalk"
ARCHIVE = ROOT / "dist/chalk-openai.zip"


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def files(target):
    # Only tracked skills and the named assets can enter a release.
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "skills", "assets/icon.png", "LICENSE"],
        cwd=SOURCE,
    )
    for name in paths.decode().split("\0"):
        if name:
            path = SOURCE / name
            if path.is_symlink() or not path.is_file():
                raise SystemExit(f"Expected a regular plugin file: {name}")
            yield (
                name,
                path.read_bytes(),
                0o755 if path.stat().st_mode & 0o111 else 0o644,
            )

    server = json.loads((SOURCE / ".mcp.json").read_text())["mcpServers"]["chalk"]
    # Claude requests scopes on the server. OpenAI reads auth.baseScopes.
    keys = ("type", "url", "extensions" if target == "openai" else "scopes")
    yield (
        ".mcp.json",
        encode({"mcpServers": {"chalk": {k: server[k] for k in keys}}}),
        0o644,
    )

    if target == "openai":
        name = ".codex-plugin/plugin.json"
        yield name, (SOURCE / name).read_bytes(), 0o644
    else:
        name = ".claude-plugin/plugin.json"
        manifest = json.loads((SOURCE / name).read_text())
        del manifest["lspServers"]
        yield name, encode(manifest), 0o644


def openai():
    if subprocess.check_output(["git", "status", "--porcelain", "--", "."], cwd=SOURCE):
        raise SystemExit("Commit the plugin changes before packaging.")
    ARCHIVE.parent.mkdir(exist_ok=True)
    with ZipFile(ARCHIVE, "w") as archive:
        for name, data, mode in files("openai"):
            # A fixed timestamp makes repeated builds independent of checkout time.
            info = ZipInfo(name)
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)


def anthropic(check):
    # The portal reads a GitHub folder. Only its listing README is hand-written.
    if DIRECTORY.is_symlink() or any(p.is_symlink() for p in DIRECTORY.rglob("*")):
        raise SystemExit(
            "The Anthropic directory must be self-contained, without symlinks."
        )
    expected = {"README.md"}
    for name, data, mode in files("anthropic"):
        path = DIRECTORY / name
        expected.add(name)
        if check:
            if (
                not path.is_file()
                or path.read_bytes() != data
                or (path.stat().st_mode ^ mode) & 0o111
            ):
                raise SystemExit(
                    f"Stale {name}. Run python3 scripts/package.py anthropic"
                )
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
    actual = {
        p.relative_to(DIRECTORY).as_posix() for p in DIRECTORY.rglob("*") if p.is_file()
    }
    if actual != expected:
        raise SystemExit(
            f"Check missing or unexpected Anthropic files: {sorted(actual ^ expected)}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["openai", "anthropic", "check-anthropic"])
    action = parser.parse_args().action
    if action == "openai":
        openai()
    else:
        anthropic(check=action == "check-anthropic")
