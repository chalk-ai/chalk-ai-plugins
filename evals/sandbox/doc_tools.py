"""Read pinned public excerpts, ranked locally by names and matching terms."""

import json
from pathlib import Path
import re
from urllib.parse import urlsplit

BASE = "https://docs.chalk.ai"
INDEX = json.loads(Path(__file__).with_name("docs.json").read_text(encoding="utf-8"))
PAGES = INDEX["pages"]
FUNCTIONS = INDEX["functions"]
# Record only public vocabulary observed in the actual slice returned to the caller.
TERMS = (
    "sandbox terminate timeout evaluation.create datasetrevisionref from_version_id output_error "
    "scorer baseline policy simulation backend span prompt input output scalinggroup authenticated "
    "entrypoint min_replicas max_replicas readiness replica fine-tuning fallback admission quota "
    "429 snowflake usage window aggregation recompute_features store_offline branch background "
    "input_times featuretime planning latency resolver"
).split() + ["time to first token", "external stage", "plan cache"]


def words(text):
    ignore = "a an and the is with for of to on how chalk chalkcompute docs".split()
    aliases = {
        "eval": "evaluation",
        "evals": "evaluation",
        "evaluations": "evaluation",
        "queries": "query",
    }
    return {aliases.get(w, w) for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in ignore}


def ranked(query, entries, limit):
    """Rank by exact name, heading matches, then words in visible content."""
    keys = words(query)
    q = query.strip().lower()
    matches = []
    for name, body, obj in entries:
        exact = name.lower() == q or name.lower().endswith("." + q)
        score = (
            exact,
            q in body.lower(),
            len(keys & words(name + " " + body)),
            len(keys & words(name)),
        )
        if any(score):
            matches.append((score, obj))
    matches.sort(key=lambda item: item[0], reverse=True)
    return [obj for _, obj in matches[:limit]]


def read_page(page, cursor, max_chars):
    try:
        url = urlsplit(page.strip())
    except ValueError:
        return {"error": "invalid documentation URL", "code": "invalid_argument"}
    if (url.scheme and url.scheme not in {"http", "https"}) or (
        url.netloc and url.netloc != "docs.chalk.ai"
    ):
        return {"error": "expected a docs.chalk.ai page", "code": "invalid_argument"}
    slug = url.path.strip("/").removeprefix("llms-pages/").removesuffix(".txt")
    path = "/docs/" + slug.removeprefix("docs/")
    if path not in PAGES:
        return {"error": "page outside the documentation snapshot", "code": "unsupported_fixture"}
    body = PAGES[path]["content"]
    if cursor and not re.fullmatch(r"[0-9]{1,6}", cursor):
        return {"error": "invalid documentation cursor", "code": "invalid_argument"}
    offset = min(len(body), int(cursor or 0))
    end = min(len(body), offset + (min(max_chars, 200000) if max_chars > 0 else 50000))
    return {
        "page_path": path,
        "source": BASE + path,
        "text_url": BASE + "/llms-pages" + path + ".txt",
        "content": body[offset:end],
        "offset": offset,
        "total_chars": len(body),
        "truncated": end < len(body),
        "excerpt": True,
        **({"nextCursor": str(end)} if end < len(body) else {}),
    }


def search(query, section, limit):
    if not query.strip():
        return {"error": "query or page is required", "code": "invalid_argument"}
    if section not in ("", "docs"):
        return {
            "error": "only guide search is available in this snapshot",
            "code": "unsupported_fixture",
        }
    limit = min(limit, 25) if limit > 0 else 10
    entries = ((d["title"], d["content"].split("\n", 2)[2], path) for path, d in PAGES.items())
    hits = []
    keys = words(query)
    for path in ranked(query, entries, limit):
        page = PAGES[path]
        lines = [line for line in page["content"].splitlines() if not line.startswith("source:")]
        snippet = max(lines, key=lambda line: len(keys & words(line)))
        hits.append(
            {
                "page_path": path,
                "url": BASE + path,
                "title": page["title"],
                "section": "docs",
                "snippet": snippet[:320],
            }
        )
    return {
        "query": query,
        "limit": limit,
        "hits": hits,
        "source": "docs.chalk.ai snapshot",
        "next_step": "Read a matching excerpt with search_docs(page=page_path).",
    }


def functions(query, source, limit):
    if not query.strip() or source not in ("", "compute", "api", "chalksql"):
        return {
            "error": "expected query and optional source compute, api or chalksql",
            "code": "invalid_argument",
        }
    pool = [f for f in FUNCTIONS if not source or source == f["source"]]
    limit = min(limit, 20) if limit > 0 else 5
    # A qualified method name is an exact lookup. A miss should not return an
    # unrelated constructor just because its summary contains "create".
    q = query.strip().lower().removesuffix(".__init__")
    if q.startswith("cc."):
        q = "chalkcompute." + q[3:]
    elif q.startswith("chalk.client."):
        q = q.removeprefix("chalk.client.")
    hits = [f for f in pool if ("." + f["name"].lower()).endswith("." + q)][:limit]
    if not hits and "." not in q:
        entries = (
            (f["name"], " ".join(f["signatures"]) + " " + f.get("description", ""), f) for f in pool
        )
        hits = ranked(query, entries, limit)
    return {
        "query": query,
        "functions": hits,
        "count": len(hits),
        "match_source": "embedded_index",
        "source": "docs.chalk.ai function snapshot",
    }


def audit(args, result):
    """Separate tool output from evidence. Raw queries, paths and full pages stay out of the ledger."""
    safe = {k: min(max(args[k], 0), 200000) for k in ("limit", "max_chars") if k in args}
    safe["environment_id"] = "test"
    if args.get("page"):
        safe["page"] = result.get("page_path", "[other]")
    if args.get("query"):
        safe["query"] = " ".join(matched(args["query"])) or "[other]"
    if args.get("source") in ("compute", "api", "chalksql"):
        safe["source"] = args["source"]
    if "error" in result:
        return safe, result
    saved = {"source": result["source"]}
    if "content" in result:
        text = result["content"]
        saved.update({k: result[k] for k in ("page_path", "offset", "total_chars", "truncated")})
        saved["chars"] = len(text)
    elif "functions" in result:
        saved["functions"] = [
            {k: f[k] for k in ("name", "source", "url")} for f in result["functions"]
        ]
        saved["count"] = result["count"]
        text = json.dumps(result["functions"])
    else:
        saved["hits"] = [{k: h[k] for k in ("page_path", "snippet")} for h in result["hits"]]
        text = json.dumps(saved["hits"])
    saved["terms"] = matched(text)
    return safe, saved


def matched(text):
    normalized = " ".join(text.casefold().split())
    return [term for term in TERMS if re.search(r"\b" + re.escape(term) + r"s?\b", normalized)]
