# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["chalkcompute==2.15.8"]
# ///
"""Check the frozen documentation offline or refresh its selected excerpts and signatures."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import inspect
import json
from operator import attrgetter
from pathlib import Path
import re
from urllib.request import urlopen

import chalkcompute as cc

SNAPSHOT = Path(__file__).parent / "sandbox/docs.json"
BASE = "https://docs.chalk.ai"
PATHS = {
    "compute": r"/compute-docs",
    "api": r"/api-docs",
    "chalksql": r"/docs/chalksql/functions/[a-z0-9-]+",
}
SEPARATOR = "\n\n[…]\n\n"


def digest(snapshot):
    data = [snapshot["pages"], snapshot["functions"]]
    return sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def page_file(path):
    if not re.fullmatch(r"/docs(?:/[A-Za-z0-9_-]+)+", path):
        raise ValueError(f"Invalid page path {path}")
    return f"llms-pages{path}.txt"


def ranges(spec):
    previous = 0
    for span in spec.split(", "):
        start, end = map(int, span.split("-"))
        if not previous < start <= end:
            raise ValueError(f"Invalid or overlapping line ranges in {spec}")
        yield start - 1, end
        previous = end


def excerpt(raw, spec):
    lines = raw.decode().splitlines()
    parts = []
    for start, end in ranges(spec):
        part = "\n".join(lines[start:end]).strip()
        if not part or end > len(lines):
            raise ValueError(f"Empty or out-of-bounds excerpt at lines {start + 1}-{end}")
        parts.append(part)
    return dict(
        title=lines[0].removeprefix("# "),
        sha256=sha256(raw).hexdigest(),
        lines=spec,
        content=SEPARATOR.join(parts),
    )


def check_sdk(fn):
    name = fn["name"]
    if not re.fullmatch(r"chalkcompute(?:\.[A-Za-z]\w*)+", name):
        raise ValueError(f"Invalid compute function name {name}")
    obj = attrgetter(name.removeprefix("chalkcompute."))(cc)
    sig = inspect.signature(obj)
    params = [p for p in sig.parameters.values() if p.name != "self"]
    if inspect.isclass(obj):
        sig = sig.replace(return_annotation=inspect.Signature.empty)
    expected = name + str(sig.replace(parameters=params))
    if (
        fn["sdk_version"] != version("chalkcompute")
        or fn["signatures"] != [expected]
        or [p["name"] for p in fn["parameters"]] != [p.name for p in params]
    ):
        raise ValueError(f"Signature for {name} does not match the pinned chalkcompute SDK")


def validate(snapshot):
    for path, page in snapshot["pages"].items():
        page_file(path)
        header = f"# {page['title']}\nsource: {BASE}{path}\n"
        if (
            not page["content"].startswith(header)
            or not re.fullmatch("[0-9a-f]{64}", page["sha256"])
            or len(page["content"].split(SEPARATOR)) != len(list(ranges(page["lines"])))
        ):
            raise ValueError(f"Invalid page excerpt for {path}")
    seen = set()
    for fn in snapshot["functions"]:
        key = source, name = fn["source"], fn["name"]
        signatures = fn["signatures"]
        if (
            key in seen
            or source not in PATHS
            or not isinstance(signatures, list)
            or not signatures
            or not all(isinstance(s, str) and s.strip() for s in signatures)
        ):
            raise ValueError(f"Duplicate or invalid signature for {key}")
        seen.add(key)
        anchor = name.removeprefix("chalkcompute.") if fn.get("class_name") else fn["name_brief"]
        if not re.fullmatch(re.escape(BASE) + PATHS[source] + "#" + re.escape(anchor), fn["url"]):
            raise ValueError(f"Invalid reference URL for {name}")
        if source == "compute":
            check_sdk(fn)
    if snapshot["snapshot_sha256"] != digest(snapshot):
        raise ValueError("Documentation snapshot checksum mismatch")


def signatures(selected, exported):
    # Preserve the public module spelling used by the fixture and the export's example.
    aliases = {"chalk.streams.windowed": "chalk.windowed"}
    for old in selected:
        source, name = old["source"], old["name"]
        key = source, aliases.get(name, name)
        matches = [f for f in exported if (f["source"], f["name"]) == key]
        if len(matches) != 1:
            raise ValueError(f"Expected one signature record for {key}, found {len(matches)}")
        (entry,) = matches
        result = {
            k: entry[k] for k in ("name", "name_brief", "source", "section", "url", "signatures")
        }
        result["name"] = name
        if entry.get("class_name"):
            result.update(class_name=entry["class_name"], sdk_version=entry["sdk_version"])
        if entry["parameters"]:
            result["parameters"] = [
                {"name": p["name"], "type": p["type"]} for p in entry["parameters"]
            ]
        summary = entry["description"].splitlines()[0]
        if source == "compute" and "." in summary:
            summary = summary.split(".", 1)[0] + "."
        result["description"] = summary
        if "examples" in old:
            result["examples"] = entry["examples"][:1]
        yield result


def refresh(snapshot, read):
    pages = {
        path: excerpt(read(page_file(path)), page["lines"])
        for path, page in snapshot["pages"].items()
    }
    exported = json.loads(read("function-signatures.json"))
    result = {
        "source": "https://docs.chalk.ai/llms-pages{page_path}.txt and /function-signatures.json. Page hashes cover the full file. Line ranges are one-based and inclusive.",
        "pages": pages,
        "functions": list(signatures(snapshot["functions"], exported)),
    }
    result["snapshot_sha256"] = digest(result)
    validate(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--public-dir", type=Path, help="Local docs site public directory")
    sources.add_argument("--live", action="store_true", help="Download exports from docs.chalk.ai")
    parser.add_argument("--signatures", type=Path, help="Use a downloaded function-signatures.json")
    parser.add_argument(
        "--write", action="store_true", help="Replace the snapshot after validation"
    )
    args = parser.parse_args()
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if not (args.public_dir or args.live):
        if args.write or args.signatures:
            parser.error("Choose --public-dir or --live to refresh")
        validate(snapshot)
        print("Documentation snapshot verified offline")
        return

    def read(path):
        if path == "function-signatures.json" and args.signatures:
            return args.signatures.read_bytes()
        if args.public_dir:
            return (args.public_dir / path).read_bytes()
        url = f"{BASE}/{path}"
        with urlopen(url, timeout=20) as response:
            if response.url != url:
                raise ValueError(f"Unexpected redirect for {url}")
            return response.read()

    updated = refresh(snapshot, read)
    if updated == snapshot:
        print("Documentation snapshot matches the selected exports")
    elif args.write:
        SNAPSHOT.write_text(
            json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Updated {SNAPSHOT}")
    else:
        parser.error(
            "Documentation snapshot differs from the selected exports. Review with --write."
        )


if __name__ == "__main__":
    main()
