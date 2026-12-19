# Design review — zoom-out · 2026-12-18-search-reliability-integrity

## 1. Root cause

### Major — Partial/success diagnostics are still invisible to text-only hosts
- **Where:** `plan.md` R8/D8, lines 153–159 and 230–234; `notes.md` D8 finding 2, lines 219 and 227.
- **What is wrong:** The plan only renders diagnostics into provider **error** `content[0].text`; successful and partial Markdown stays unchanged. The Why says 5/11 searches were `partial` with no engine error detail/fallback visibility, and a text-only agent missed diagnostics. A text-only host still gets no `status: "partial"`, `engine_outcomes` or `fallback` decision on partial success, so the visibility cause remains for those cases.
- **Evidence:** `plan.md:156` “successful Markdown stays unchanged”; `plan.md:158` only specifies total-failure text; `notes.md:219` says partial results had “no engine error detail/fallback visibility” and `notes.md:227` says “Fix: R7/D5” / text projection only for errors. `features/web_search/tool.py:126-142` writes only result titles/URLs/descriptions/content to Markdown.

### Major — `202` extraction contract contradicts itself
- **Where:** `plan.md` R5 lines 127–133; `notes.md` D4 lines 132–133; phase 02 task 2.2 lines 28–31.
- **What is wrong:** R5 says every explicit 202 is an error (`fetch_failed` or `blocked`). `notes.md` says “202 with no usable body” and then classifies “other non-2xx as `fetch_failed`”; 202 is a 2xx, and a 202 with a body appears to be success under that wording. Phase 02 task 2.2 also maps only “other non-2xx to `fetch_failed`/`timeout`”, leaving 202 unmapped. Tests/fixtures cannot pin an unambiguous contract.
- **Evidence:** `plan.md:133` “Given HTTP 202 or 429, when extraction runs, then the item is an error (`fetch_failed` or `blocked`) and never success”; `notes.md:132-133` “or 202 with no usable body … other non-2xx as `fetch_failed`”.

### Major — The merged-row/parser defect is mitigated only by an undefined heuristic
- **Where:** `notes.md` D3 lines 103–106; `plan.md` R3 line 115 and Risks line 250.
- **What is wrong:** The plan identifies `ddgs`’ XPath join as the root cause, then only files an upstream issue and adds a heuristic described as “repeated title/snippet boundaries/implausible concatenated metadata”. No predicate, threshold or false-positive guard is specified, so the heuristic cannot be implemented or tested deterministically and may reject valid rows with separators in titles. It also does not state the engine-outcome status when some or all rows are rejected (`invalid_result`, `empty`, or `success` with dropped rows).
- **Evidence:** `notes.md:103-106` quote above; `plan.md:250` “Malformed-row heuristic drops valid results → conservative validation with explicit fixture and upstream issue”.

## 2. Simplicity

No overbuilt future feature found beyond the contract items required by R1–R10. One contract-vocabulary ambiguity is worth resolving to avoid extra state: `notes.md:29-30` adds `invalid_result` for rejected rows, but the row-rejection outcome mapping is not defined (covered under merged-row finding above). No separate simplicity finding.

## 3. Placement

### Minor — URL integrity/resolver placement is unspecified and `DdgsEngine` has no client/guard
- **Where:** Phase 01 task 1.3 lines 33–36; `notes.md` D3 lines 94–110; `features/web_search/engines.py:171-178, 281-288`; `features/web_search/fusion.py:41-76`.
- **What is wrong:** Existing sync helpers live in `engines.py` (`unwrap_ddg_redirect`) and `fusion.py` (`normalize_url`), but the planned resolver is async network I/O requiring `http_client` and `URLGuard`. `DdgsEngine.__init__` currently takes only `backend` and `ddgs_factory`, and parsers such as `parse_ddg_html`/`convert_ddgs_result` are sync. The plan does not say whether resolution/validation belongs in a new helper, in each engine (requiring injected client/guard), or post-engine in `service._run_engine`; putting network I/O in sync parsers or duplicating normalization across layers is likely.
- **Evidence:** `engines.py:171-178` constructor has no HTTP client/guard; `notes.md:94` “At the provider boundary” vs `plan.md:269` files listed “as needed”.

### Nit — Block-marker vocabularies are duplicated across extraction and engines
`extraction.py:26-33` `BOT_PHRASES` and `engines.py:35-54` `BLOCKED_PAGE_PHRASES`/selectors are separate; D4 adds consent-wall markers without saying to share one set, so the two layers can drift and classify pages differently.

## 4. Failure modes

### Major — Redirect resolution has no deadline/error isolation and can multiply load
- **Where:** `notes.md` D3 lines 98–102; `plan.md` R3 lines 108–110, R2 lines 96–104; `features/web_search/service.py:44, 83–91, 266–282`.
- **What is wrong:** Resolution is only bounded by “max 5 hops”; no per-hop timeout, overall budget, concurrency limit or catch-all per-row error handling is specified. The shared client has `HTTP_TIMEOUT_SECONDS = 15.0`, so 5 hops can take 75 s per URL, and up to `limit` (10) rows across two engines plus retries multiply outbound requests. If resolution runs inside `engine.search`, it is inside `asyncio.wait_for(..., engine_timeout)`; a single slow hop consumes the engine deadline, and an uncaught resolver network/timeout exception turns the whole engine into `error`/`timeout`, dropping otherwise valid results. If resolution runs after the engine call it has no deadline at all. Transient resolution failure also makes the same query non-deterministic because the row is dropped.
- **Evidence:** `notes.md:100-102` lists only unsafe/non-http(s)/too-many/non-usable as drop conditions; `service.py:44` `HTTP_TIMEOUT_SECONDS = 15.0`; `service.py:83` `engine_timeout`; `service.py:274` `asyncio.wait_for(search_once(), timeout)`.

### Major — Assuming Brave origin for relative `/go/v1/...` links is wrong for DDGS/multi-provider output
- **Where:** `plan.md` Assumptions line 240; `notes.md` D3 lines 98–100.
- **What is wrong:** Resolution builds `/go/v1/...` against `https://search.brave.com` based only on the path. But DDGS aggregates multiple providers (`ddgs_backend = "auto"`, `config.py:37-39`; `DdgsEngine` delegates to `ddgs`, `engines.py:165-189`) and `convert_ddgs_result` has no provider-origin metadata. A relative link emitted by another ddgs backend/provider would be resolved against the wrong host (or dropped), and a path-only decision can cause a fetch to an unintended public host. The origin must come from the engine/provider that emitted the row or from an explicit per-provider allowlist.
- **Evidence:** `plan.md:240` “Relative `/go/v1/...` redirects originate from supported Brave-provider output and map to that provider origin”; `notes.md:99` “build the candidate URL against the supported provider origin (Brave `https://search.brave.com`)”.

### Major — Fallback-decision precedence and error-path propagation are undefined
- **Where:** `plan.md` R1 lines 89–94; `notes.md` D1 lines 38–51; `features/web_search/service.py:211-238`; `features/web_search/models.py:91-97`; `features/web_search/tool.py:63-70`.
- **What is wrong:** Conditions overlap — no fallback engine + non-web source + results at limit — and the reason vocabulary contains both `source_not_web` and `fallback_unsupported_source` for `not_eligible`. No precedence table says which status/reason wins. More importantly, `search_failed.details` is required to include the fallback decision, but `SearchExecutionError` stores only `reason` and `outcomes`; `_multi_engine_search` raises before returning and `_search_failure_details` has no fallback source. The plan never says to extend the exception to carry it, so R1/R8 cannot be satisfied by the current error path.
- **Evidence:** `service.py:212-217` compound condition; `notes.md:44-47` two reasons for `not_eligible`; `models.py:94-97` constructor `(reason, outcomes)`; `plan.md:185` requires fallback in `search_failed` details.

### Major — Block-marker detection scope can misclassify valid JSON/text/long pages
- **Where:** `notes.md` D4 lines 134–140; `plan.md` Risks line 251; `features/web_search/extraction.py:24-25, 48-55`.
- **What is wrong:** D4 says a 200 whose “extracted/raw content matches block/consent/challenge markers” raises `blocked` immediately. This is applied to raw content without excluding JSON/`text/plain`/markdown responses, so a legitimate JSON API or text page containing words like “captcha”, “access denied” or consent text could be marked `blocked`. For HTML, the existing code deliberately checks bot phrases only on short pages to avoid long articles mentioning them; D4 simultaneously drops length-only failure and does not restate the short-page/DOM qualification for the new marker scan. Risk fixtures cover short legitimate and long-article bot words, not JSON/text or consent banners.
- **Evidence:** `notes.md:134-139` “extracted/raw content matches block/consent/challenge markers … raises blocked immediately” and “not rejected solely by length”; `extraction.py:24-25` “Bot-check phrases are only looked for on short pages; long articles may mention them”; `plan.md:251` mitigation only mentions short legitimate pages and long articles.

### Major — Retrying after a timeout can start a second DDGS call while the first worker thread is still running
- **Where:** `notes.md` D2 lines 58–64; `features/web_search/service.py:266-282`; `features/web_search/engines.py:184-189`.
- **What is wrong:** `asyncio.wait_for` cancels the coroutine, but `DdgsEngine.search` executes the synchronous `ddgs` call in `asyncio.to_thread`, which cannot be cancelled. A retry after a timeout therefore launches another attempt while the timed-out thread and its outbound requests continue. At production volume this worsens the rate-limit/latency problem retries are meant to bound and can accumulate worker threads. D2 only bounds attempts and backoff, not cancellation/ownership of the underlying work.
- **Evidence:** `engines.py:188` `raw_results = await asyncio.to_thread(run)`; `service.py:274` `asyncio.wait_for(search_once(), timeout)`; `service.py:269-270` only converts engine-raised `TimeoutError`.

### Major — Third-party `primp` logs break R7’s “never logged” rule; mitigation only documents it
- **Where:** `plan.md` R7 lines 147–151 and Risks line 252; `notes.md` D5 lines 169–172.
- **What is wrong:** R7 requires raw queries and URL query/path secrets never to appear in logs, and the Risk mitigation claims safe fields/redaction regression tests. But `notes.md` admits `ddgs`’ third-party `primp` logs “may contain provider URLs” and are outside the project logger namespace; the only response is to mention it in the demo and redact when recording. Search queries are sent as provider URL query parameters, so runtime logs can still contain raw queries/URLs; suppressing/filtering the third-party logger (e.g. logging config) or narrowing R7 is required.
- **Evidence:** `notes.md:169-172` quote above; `plan.md:147` “raw queries, URL query/path secrets … are never logged”.

### Major — Rollout omits consumer deploy order and added load, and rollback assumes a consumer rollback it does not describe
- **Where:** `plan.md` Rollout & rollback lines 254–261; `docs/adrs/0002-docker-image-holds-the-app.md:25-27`; `plan.md` Impact line 270.
- **What is wrong:** Merging moves `:main`/`:latest` before the owner tags `v4.0.0`, so floating-tag deployments pick up the breaking schema before the tag/consumer migration; the plan says to “pin immutable digests/tags” but gives no server/consumer deploy order or migration gate. Rollback says redeploy 3.0.0 “with a 3.0.0-aware consumer”, which requires rolling back consumers too, but no such step is given. It also does not state the added load from retries and per-row redirect resolution (see failure-mode findings). “discard caches keyed to incompatible schemas/error states” is vague when line 270 says there is no persistent state and only the in-memory URL guard cache.
- **Evidence:** `plan.md:257-261`; `ADR-0002:26-27` “moves `main` and `latest` only from the tip of `main`”; `plan.md:270` “Data: none; no persistent state/database; in-memory URL guard cache only”.

## 5. Notes / nits

- **Minor — Retry-After propagation is not designed:** `notes.md:33-35` adds only optional `upstream_status`; `notes.md:59-60` requires honoring `Retry-After`, but engines call `response.raise_for_status()` (`engines.py:128`, `engines.py:349`), so the header is only reachable from `httpx.HTTPStatusError.response.headers`; no field/transport, parsing (delta-seconds vs HTTP-date), or precedence against the remaining deadline is specified. Add this to the error mapping design and tests.

- **Nit — JSON-looking text precedence is contradictory:** `notes.md:127-131` pretty-prints JSON media types “or a validated JSON-looking text body”, then says `text/plain`/`text/markdown` return raw text; the rule for a JSON body served as `text/plain` is unspecified.
- **Nit — Rollout cache wording contradicts Data section:** `plan.md:259-260` says discard schema-keyed caches, while `plan.md:270` says there is no persistent state and only the in-memory URL guard cache; clarify whether this means consumer-side caches.
- **Nit — Duplicate block-phrase vocabularies:** `extraction.py:26-33` and `engines.py:35-54` define separate marker lists; adding consent markers should consolidate or explicitly justify divergence.
- **Nit — `invalid_result` cannot represent partial row rejection:** `notes.md:29-30` defines `invalid_result` for rejected rows, but `plan.md` R3 only says rejected rows are logged/dropped; state the engine outcome when some rows are rejected versus all rows rejected.
