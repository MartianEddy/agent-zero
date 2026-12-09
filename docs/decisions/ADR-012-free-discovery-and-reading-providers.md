# ADR-012: Free discovery and reading providers (Fact Check Tools, GDELT, trafilatura)

**Status: Proposed. Adapters are built and tested; nothing is wired in, and every provider is off by default.**

## Context

The break-testing plan (`docs/engineering/plans/break-testing-and-hardening.md`, search options table) lists free ways to find and read sources. Today discovery is Exa plus OpenAI hosted web search (ADR-004), and page reading goes through Jina Reader (ADR-003). Jina receives every URL we read, and a paid or rate-limited tier can stop it. Fact-check leads from African publishers are not searched directly at all.

Figures from the research table:

| Option | Cost | Caveat |
|---|---|---|
| Google Fact Check Tools API (`claims:search`) | Free with a Google Cloud API key | Only publishers that mark up ClaimReview appear |
| GDELT DOC 2.0 | Free, no key | At most 1 request per 5 seconds; last 3 months only; metadata and links, no full text; 65 languages |
| `trafilatura` | Free, local | Static HTML only; JavaScript pages need Crawl4AI or Playwright later |
| SearXNG | Free, AGPL, needs a server | Upstream engines may block the server IP; snippets only |
| Tavily | 1,000 free credits a month, then USD 8 per 1,000 | Paid beyond free tier |
| Brave Search API | No free plan; USD 5 monthly credit needs a card | Card required |
| `ddgs` | Free | Unofficial scraping, grey terms; not for production |
| Exa (current) | About USD 7 per 1,000 searches; reported USD 10 free credit a month | Confirm on our account |
| Local model via Ollama | Free | About 2 GB RAM free, no GPU; 1B to 3B models only |

The plan's recommended order is: (1) Fact Check Tools, (2) GDELT, (3) trafilatura with Jina as fallback, (4) SearXNG later.

The evidence policy (`docs/architecture/evidence-quality-and-assessment-policy.md`) fixes how these results may be used: fact-checks are leads and context only and cannot count toward a threshold; candidates become evidence only through a retrieved page and a verbatim, validated quotation.

## Decision

Add three provider modules under `backend/app/modules/sources/`. Each follows the existing adapter pattern (narrow stdlib HTTP, a module-specific error type, no new required dependency, results shaped like Exa results so `search_stage` can store them unchanged).

1. **`factcheck_search.py`**: `search_fact_checks(api_key=..., query=..., language_code, max_age_days, review_publisher_site_filter, page_size)` calls `GET https://factchecktools.googleapis.com/v1alpha1/claims:search`. The key goes in the `x-goog-api-key` header, so it never appears in URLs or exception text. Each ClaimReview becomes one candidate: `url`, `title`, `author` (publisher), `publishedDate` (review date), `highlights`, plus `publisher_name`, `publisher_site`, `review_date`, `textual_rating`, `claim_text`, `claimant`, `language`. Every candidate carries `tier_semantics="FACT_CHECK"` and `lead_only=True`. `registry_tier` is the tier from `source_tiers.json` for the review's domain (`FACT_CHECK` for Africa Check, PesaCheck and AFP; `UNKNOWN` for an unlisted publisher), so a site that merely publishes ClaimReview markup gains no standing. Without a key it raises `FactCheckNotConfigured` before any request.
2. **`gdelt_search.py`**: `search_gdelt(enabled=..., query, source_country, source_lang, domains, timespan, max_records)` calls GDELT DOC 2.0 with `mode=artlist&format=json`. A process-wide limiter allows one request per 5 seconds (it waits, but fails with category `rate_limited_locally` if the wait would exceed the caller's time budget; the wait counts against that budget). Failed requests also use up the slot. An empty body is an error (`empty_reply`) and a non-JSON body is an error (`non_json`), because GDELT can answer a throttled request that way and it must never be read as "no coverage". `{}` and `{"articles": []}` mean zero matches. GDELT's `seendate` is when GDELT saw the page, so it is returned as `seenDate` and is not reported as `publishedDate`. Operators are built from validated tokens (country, language, domain), and quotes and parentheses in the free text are stripped so query text cannot add operators. Results are `lead_only` candidates with the registry tier for their domain. `search_gdelt` refuses to run unless called with `enabled=True`.
3. **`trafilatura_reader.py`**: `read_public_page_local(url, *, timeout_seconds)` has the same contract as `retrieval.read_public_page` and returns a `RetrievedPage` with `provider="trafilatura"`. Failures raise `LocalReaderError` (a `SourceRetrievalError` subclass) with a `category`: `NEEDS_JAVASCRIPT`, `UNSAFE_URL`, `TIMEOUT`, `TOO_LARGE`, `UNSUPPORTED_CONTENT`, `HTTP_STATUS`, `EMPTY`, `FETCH_FAILED`, `NOT_INSTALLED`.
   - SSRF: `validate_public_http_url` (reused from `retrieval.py`) runs on the URL and on every redirect target (at most 3). Because that check resolves DNS separately from the connection, the connection classes also check the address actually connected to and refuse anything non-global, which closes DNS rebinding.
   - No cookie processor, no credentials, `Accept-Encoding: identity` (no decompression bombs), at most 2,000,000 bytes of HTML, a wall-clock deadline across the whole read, only HTML or text content types, text capped at the shared `MAX_PAGE_CHARS`.
   - `trafilatura` does the extraction only; its own downloader is not used.
   - A page that yields little text and shows JavaScript signs (SPA root element, `__NEXT_DATA__`, "enable JavaScript", five or more scripts) fails as `NEEDS_JAVASCRIPT` rather than returning boilerplate.
   - Status failures use "Page returned status N", not "HTTP N", so the existing string mapping in `sourcing.py` does not misreport them as Jina quota or authentication errors.

`trafilatura` is added to `backend/pyproject.toml` only as the optional extra `free-sources`. `poetry.lock` has **not** been regenerated (see Consequences).

Prompt-injection handling: every string from a provider or page is data. Text is stripped of control and bidirectional-override characters, length-bounded, and stored only in descriptive fields. No field a provider returns can change `tier_semantics`, `lead_only`, `registry_tier` or the URL.

## Options considered

- **Wire all three on by default.** Rejected: unproven on the Kenya claim set, and GDELT's rate limit needs deliberate budgeting.
- **Replace Jina outright with trafilatura.** Rejected: static HTML only. The plan keeps Jina as the fallback for JavaScript pages.
- **`trafilatura.fetch_url` for downloading.** Rejected: it does its own networking, so the SSRF controls and limits above could not be enforced.
- **Treat fact-check results as the highest tier.** Rejected by policy. They are leads that must be followed to the records they cite.
- **SearXNG, Tavily, Brave, ddgs.** Not built now. SearXNG needs a server; Tavily and Brave are paid or need a card; `ddgs` is unofficial scraping. Revisit SearXNG once there is a host.
- **Keep Exa and OpenAI search.** Yes. They stay until a side-by-side evaluation on the Kenya claim set shows the free options are good enough.

## Consequences

- No behaviour changes until the wiring below is applied and settings are turned on.
- Google Cloud API key needed for Fact Check Tools; GDELT needs none. GDELT adds at least 5 seconds between calls, so enable it for at most one query per investigation, or run it on the first query of each claim.
- Fact-check and GDELT candidates still need retrieval and a verbatim validated quotation before they can support a finding. Fact-check candidates stay context-only even when retrieved.
- GDELT covers only the last 3 months and returns links and titles, so it will not help with older claims.
- Local reading means our server's IP makes the request, so publishers can block or rate-limit us, and the page now sees our IP instead of Jina's. Jina remains as fallback for `NEEDS_JAVASCRIPT`, `HTTP_STATUS` and `FETCH_FAILED`, but not for `UNSAFE_URL`.
- **Lockfile:** `pyproject.toml` changed, so `poetry.lock` is out of date until someone runs `poetry lock`. CI runs `poetry install` without extras, so trafilatura is not installed there; the trafilatura-dependent tests skip when it is missing (one test checks the `NOT_INSTALLED` category). To run them in CI, use `poetry install --extras free-sources`. The Dockerfile must also install the extra before `trafilatura_reader` is enabled.
- trafilatura 2.4.0 was installed only into `backend/.venv` for testing (pulls `courlan`, `htmldate`, `justext`, `lxml`, `charset-normalizer`).
- Not tested: live calls to Google or GDELT (tests use mocked HTTP only); real-world extraction quality on Kenyan publisher pages. Run a small side-by-side against Jina on 20 to 30 real URLs before making trafilatura primary.

## Rollback

Leave `GOOGLE_FACTCHECK_API_KEY` empty, `GDELT_SEARCH_ENABLED=false` and `SOURCE_READER_PROVIDER=jina_reader`. These are the defaults, so rollback is a configuration change. The modules are inert unless called. To remove entirely, delete the three modules, the test file and the `free-sources` extra. No migration is involved. Stored `retrieval_provider` values of `trafilatura` and `discovery_method` values of `FACT_CHECK_TOOLS` and `GDELT` are plain strings and need no cleanup.

## Wiring (proposed diffs for the lead; none applied)

### 1. `backend/app/core/config.py`

```diff
-    source_reader_provider: Literal["disabled", "jina_reader"] = "jina_reader"
+    source_reader_provider: Literal[
+        "disabled", "jina_reader", "trafilatura", "trafilatura_then_jina"
+    ] = "jina_reader"
     jina_api_key: SecretStr | None = None
+    # Free discovery providers (ADR-012). Both off by default.
+    google_factcheck_api_key: SecretStr | None = None
+    gdelt_search_enabled: bool = False
```

`.env.example` additions: `GOOGLE_FACTCHECK_API_KEY=` and `GDELT_SEARCH_ENABLED=false`.

### 2. `backend/app/modules/investigations/orchestrator/ports.py`

```diff
 from app.modules.sources.exa_search import search_exa
+from app.modules.sources.factcheck_search import search_fact_checks
+from app.modules.sources.gdelt_search import search_gdelt
 from app.modules.sources.openai_web_search import search_openai_web
 from app.modules.sources.retrieval import (
     read_public_page,
 )
+from app.modules.sources.trafilatura_reader import read_public_page_local
@@
-    "read_public_page",
+    "read_public_page",
+    "read_public_page_local",
     "search_exa",
+    "search_fact_checks",
+    "search_gdelt",
     "search_openai_web",
```

### 3. `backend/app/modules/investigations/orchestrator/planning.py` (both `for provider in ("EXA", "OPENAI_WEB_SEARCH")` loops)

```diff
+def _search_providers(settings) -> tuple[str, ...]:
+    providers = ["EXA", "OPENAI_WEB_SEARCH"]
+    if factcheck_is_configured(settings):
+        providers.append("FACT_CHECK_TOOLS")
+    if gdelt_is_enabled(settings):
+        providers.append("GDELT")
+    return tuple(providers)
@@
-        for provider in ("EXA", "OPENAI_WEB_SEARCH"):
+        for provider in _search_providers(settings):
```

(The second loop needs `settings = get_settings()` in scope. To limit cost and the 5-second GDELT spacing, only plan `FACT_CHECK_TOOLS` and `GDELT` once per claim, not once per query.)

### 4. `backend/app/modules/investigations/orchestrator/search_stage.py`

Budget: the cap is `max_search_queries * 2`; extra providers need room.

```diff
-    max_calls = settings.max_search_queries * 2
+    max_calls = settings.max_search_queries * 2 + (
+        settings.max_claims_per_investigation * (
+            int(factcheck_is_configured(settings)) + int(gdelt_is_enabled(settings))
+        )
+    )
```

Unavailable check (next to the EXA and OpenAI check):

```diff
-        if (provider == "EXA" and not key) or (provider == "OPENAI_WEB_SEARCH" and not openai_key):
+        factcheck_key = (
+            settings.google_factcheck_api_key.get_secret_value().strip()
+            if getattr(settings, "google_factcheck_api_key", None)
+            else ""
+        )
+        if (
+            (provider == "EXA" and not key)
+            or (provider == "OPENAI_WEB_SEARCH" and not openai_key)
+            or (provider == "FACT_CHECK_TOOLS" and not factcheck_key)
+            or (provider == "GDELT" and not gdelt_is_enabled(settings))
+        ):
```

The social-lane `continue` stays where it is. In the provider dispatch, before `else:`:

```diff
+            elif provider == "FACT_CHECK_TOOLS":
+                response = ports.search_fact_checks(
+                    api_key=factcheck_key,
+                    query=trace.query or "",  # the bare claim text, not query_context
+                    max_age_days=3650,
+                    page_size=settings.max_search_results_per_query,
+                    timeout_seconds=min(15.0, remaining_seconds),
+                )
+                provider_results = response.results
+                provider_citations = []
+                request_id = response.request_id
+            elif provider == "GDELT":
+                response = ports.search_gdelt(
+                    enabled=True,
+                    query=trace.query or "",
+                    source_country="KE",  # take from route_metadata jurisdiction when present
+                    timespan="12w",  # about 3 months, GDELT's window
+                    max_records=settings.max_search_results_per_query,
+                    timeout_seconds=min(20.0, remaining_seconds),
+                )
+                provider_results = response.results
+                provider_citations = []
+                request_id = response.request_id
```

Catch the new errors:

```diff
-        except (ExaSearchError, OpenAIWebSearchError):
+        except (ExaSearchError, OpenAIWebSearchError, FactCheckSearchError, GdeltSearchError):
```

Imports: `from app.modules.sources.factcheck_search import FactCheckSearchError, factcheck_is_configured`, and `from app.modules.sources.gdelt_search import GdeltSearchError, gdelt_is_enabled`.

Result normalisation already copies each result dict into `trace.sources`, so `lead_only`, `tier_semantics`, `registry_tier`, `textual_rating` and `review_date` are stored in the trace. `_create_source_candidate(..., discovery_method=provider)` gets `FACT_CHECK_TOOLS` or `GDELT` (both fit the 40-character column). For these two providers `published_at` comes from `publishedDate` (review date; GDELT has none).

Follow-up needed in the evidence stage (not in this change): when a source's `discovery_method` is `FACT_CHECK_TOOLS`, force its role to context-only regardless of domain tier. Today `source_tier_for_domain` gives `UNKNOWN` to an unlisted publisher and `FACT_CHECK` to a listed one, and the policy already treats `FACT_CHECK` as context-only, so listed publishers are safe. An unlisted ClaimReview publisher falls under the "unregistered sites corroborate with an anchor" rule, which could count it as an independent group. Add a guard before enabling `GOOGLE_FACTCHECK_API_KEY` in production.

### 5. `backend/app/modules/investigations/orchestrator/sourcing.py` (reader choice and failure reason)

```diff
-        page = ports.read_public_page(source.url, timeout_seconds=timeout_seconds or 12.0)
+        page = _read_page(source.url, timeout_seconds or 12.0, settings.source_reader_provider)
     except SourceRetrievalError as exc:
         source.retrieval_status = "FAILED"
         error_text = str(exc)
-        if "HTTP 429" in error_text:
+        category = getattr(exc, "category", None)
+        if category:
+            source.retrieval_failure_reason = f"LOCAL_READER_{category}"[:120]
+        elif "HTTP 429" in error_text:
```

```python
def _read_page(url: str, timeout: float, provider: str):
    if provider == "trafilatura":
        return ports.read_public_page_local(url, timeout_seconds=timeout)
    if provider == "trafilatura_then_jina":
        try:
            return ports.read_public_page_local(url, timeout_seconds=timeout)
        except SourceRetrievalError as exc:
            # Never re-send a URL we refused as unsafe to a third party.
            if getattr(exc, "category", None) == "UNSAFE_URL":
                raise
            return ports.read_public_page(url, timeout_seconds=timeout)
    return ports.read_public_page(url, timeout_seconds=timeout)
```

Also note the existing `if settings.source_reader_provider == "disabled"` branch is unchanged, and `retrieval_provider` already records `page.provider` (`trafilatura` or `jina_reader`).

### 6. Packaging and CI

- `.github/workflows/ci.yml`: `poetry install --no-interaction --extras free-sources`.
- Run `poetry lock` after approving the extra.
- `backend/Dockerfile`: install with `--extras free-sources` before switching `SOURCE_READER_PROVIDER` to a trafilatura value.
- `render.yaml`: add `GOOGLE_FACTCHECK_API_KEY` (sync: false) and `GDELT_SEARCH_ENABLED` to API and worker services.

## References

- [ADR-003](ADR-003-agent-reach-source-access.md), [ADR-004](ADR-004-optional-exa-search.md)
- [Break-testing and hardening plan](../engineering/plans/break-testing-and-hardening.md)
- [Evidence quality and assessment policy](../architecture/evidence-quality-and-assessment-policy.md)
- [Fact Check Tools API](https://developers.google.com/fact-check/tools/api/reference/rest/v1alpha1/claims/search)
- [GDELT DOC 2.0 API](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)
- [trafilatura](https://trafilatura.readthedocs.io/)
