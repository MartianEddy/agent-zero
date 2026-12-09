"""Measure why pages can't be read: run real URLs through each reader and tally the causes.

Collects real URLs by running a few searches (a handful of Exa queries, a few cents; no model
calls), then reads each page with the local reader and with the Jina reader, one after the
other, and prints a table of outcome, failure category and time. Saves JSON for analysis.

    cd backend && PYTHONPATH=. .venv/bin/python ../evals/reader_probe.py --confirm-search
        [--per-query 5] [--readers local jina] [--timeout 12] [--urls file.txt]
"""

import argparse
import collections
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

QUERIES = [
    "Kenya 2019 census population KNBS results",
    "Central Bank of Kenya monetary policy committee rate decision",
    "Finance Act Kenya housing levy taxes explained",
    "Safaricom annual results profit dividend",
    "IEBC presidential election results declared 2022",
    "Kenya Gazette notice appointment gazetted",
    "WHO cholera outbreak Kenya ministry of health statement",
    "Kenya Kenya Power tariff EPRA review",
]


def collect_urls(per_query: int) -> list[str]:
    from app.core.config import get_settings
    from app.modules.sources.exa_search import search_exa

    key = get_settings().exa_api_key.get_secret_value().strip()
    urls: list[str] = []
    for query in QUERIES:
        response = search_exa(api_key=key, query=query, num_results=per_query, timeout_seconds=20)
        for item in response.results:
            if item["url"] not in urls:
                urls.append(item["url"])
    return urls


def classify(exc: Exception) -> str:
    category = getattr(exc, "category", None)
    if isinstance(category, str):
        return category
    text = str(exc)
    for marker in ("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 404", "HTTP 429", "HTTP 5"):
        if marker in text:
            return marker.replace(" ", "_")
    return "ERROR:" + text[:60]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-search", action="store_true")
    parser.add_argument("--per-query", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--readers", nargs="+", default=["local", "jina", "exa"])
    parser.add_argument("--urls", help="file with one URL per line (skips searching)")
    args = parser.parse_args()
    if args.urls:
        urls = [u.strip() for u in Path(args.urls).read_text().splitlines() if u.strip()]
    else:
        if not args.confirm_search:
            print("Pass --confirm-search (this runs a few billed search queries) or --urls FILE.")
            return 2
        urls = collect_urls(args.per_query)
    print(f"{len(urls)} URLs")

    from app.modules.sources.retrieval import SourceRetrievalError, read_public_page
    from app.modules.sources.trafilatura_reader import read_public_page_local

    from app.modules.sources.exa_contents import read_public_page_exa

    readers = {
        "local": read_public_page_local,
        "jina": read_public_page,
        "exa": read_public_page_exa,
    }
    rows = []
    for url in urls:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        for name in args.readers:
            started = time.monotonic()
            try:
                page = readers[name](url, timeout_seconds=args.timeout)
                outcome, category, size = "OK", "", len(page.text)
            except SourceRetrievalError as exc:
                outcome, category, size = "FAIL", classify(exc), 0
            except Exception as exc:  # noqa: BLE001 - report anything unexpected
                outcome, category, size = "FAIL", "UNEXPECTED:" + type(exc).__name__, 0
            seconds = round(time.monotonic() - started, 1)
            rows.append(
                {"url": url, "host": host, "reader": name, "outcome": outcome,
                 "category": category, "chars": size, "seconds": seconds,
                 "pdf": url.lower().split("?")[0].endswith(".pdf")}
            )
            print(f"{name:5} {outcome:4} {category:22} {seconds:5}s {size:6}  {host}{'  [pdf]' if rows[-1]['pdf'] else ''}")
    out = ROOT / "docs/verification/reader-probe-latest.json"
    if not args.urls:  # an ad hoc URL file must not overwrite the saved survey
        out.write_text(json.dumps(rows, indent=1))
    import resource

    print(f"peak RSS: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
    print("\n== summary ==")
    for name in args.readers:
        mine = [r for r in rows if r["reader"] == name]
        ok = sum(r["outcome"] == "OK" for r in mine)
        print(f"{name}: {ok}/{len(mine)} read")
        for category, count in collections.Counter(r["category"] for r in mine if r["outcome"] == "FAIL").most_common():
            print(f"    {count:3} x {category}")
    both = collections.defaultdict(dict)
    for r in rows:
        both[r["url"]][r["reader"]] = r["outcome"]
    covered = sum(1 for v in both.values() if "OK" in v.values())
    print(f"readable by at least one reader: {covered}/{len(both)}")
    if not args.urls:
        print(f"saved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
