## Follow-up implementation review — Phase 01 contract lens

Diff reviewed: `566707abe1b1ef2636356e4fd96bb87e1b502b44..62f7df2` (commit `6d438c2` code/tests/docs, `62f7df2` plans/demo/review records). Context read only: `d0313794..62f7df2`.
Checks at `62f7df2`: `uv run pytest -q` → **438 passed, 2 skipped, 4 deselected**; `ruff check .`, `ruff format --check .`, `mypy`, `.agents/sync_agents.py --check` all pass. `gh pr view 38` confirms PR #38, `feat/36-searxng-migration`, `Closes #36` / `Related: #35`.

No Blocker or Major finding remains. All round-1 Major findings (I1–I4) are fixed in this diff; remaining items are Minor/Nit test-observability, test-scope and excess issues.

---

## 1. Promise inventory (enforcement re-checked at `62f7df2`)

| Promise | Enforcing code | Test that fails without it |
| --- | --- | --- |
| **R1.1** only `GET <base>/search?format=json`, no legacy call | `features/web_search/searxng.py:199-206` (single `.get`, `follow_redirects=False`); `features/web_search/service.py:201-205,458-460`; legacy stack removed | `tests/test_searxng.py:169-194` (GET, one request, path prefix, params); `tests/test_service.py:583-633` (config→client URL/timeout/GET) |
| **R1.2** order after guarded resolution + dedupe; `engines` fallback to `engine` | `searxng.py:62-70,50-86`; `service.py:331-338,409-436`; `row_validation.py:112-134` | `tests/test_searxng.py:15-54`; `tests/test_service.py:48-69,225-259,753-769` (new out-of-order completion); `tests/test_search_reliability.py:345-386` |
| **R1.3** `publishedDate`/`pubdate` verbatim, empty/absent/null→null | `searxng.py:71-79`; timestamps in `models.py`, `schemas.py` | `tests/test_searxng.py:15-66`; `tests/test_discovery_contract.py:116-166` |
| **R1.4** limit clamp and `total_results == len(results)` | `filters.py:64-67`; `service.py:332-338,360-363,243,283-284` | `tests/test_filters.py:28-33`; `tests/test_service.py:92-101` |
| **R2.1** source→category, unknown→web | `filters.py:9-14,65-69,117` | `tests/test_filters.py:37-44` |
| **R2.2** recency buckets/boundaries | `filters.py:75-92` | `tests/test_filters.py:6-23` |
| **R2.3** locale normalization, 14 defaults, strip/lowercase | `filters.py:94-113` (strip added this diff) | `tests/test_filters.py:47-82` (all 14 defaults + whitespace added this diff) |
| **R2.4** malformed rows isolated/counted, payload errors | `searxng.py:41-134`; `service.py:331,340-359` | `tests/test_searxng.py:69-133`; `tests/test_service.py:172-210,562-581` (new mixed/log test) |
| **R3.1** success outcome count post-limit | `service.py:360-363,374-389` | `tests/test_service.py:48-101` |
| **R3.2** empty / zero-raw+unresponsive partial | `service.py:355-356,364-384` | `tests/test_service.py:147-169`; protocol tests |
| **R3.3** usable + unresponsive partial, order, `retryable=false`/`upstream_status=null` | `service.py:374-384`; `searxng.py:107,137-180` | `tests/test_service.py:104-145`; `tests/test_searxng.py:135-165` |
| **R3.4** all-invalid → `error/invalid_result` + `search_failed` | `service.py:360-377,429-440` | `tests/test_service.py:172-192,540-560` (new all-unsafe) |
| **R3.5** valid rows + resolution timeout → `error/timeout` | `service.py:366-369,417-436` | `tests/test_service.py:183-210` (duplicate removed from reliability this diff) |
| **R3.6** timeout/HTTP/redirect/non-200/malformed classification + status | `searxng.py:199-216`; `service.py:106-152,458-582` | `tests/test_searxng.py:197-243,266-289,302-317`; `tests/test_search_reliability.py:59-130`; `tests/test_service.py:261-343` |
| **R3.7** ≤2 attempts, capped backoff/Retry-After, no timeout/provider retry | `service.py:57,464-540` (cap at `:529`, gate `:531`) | `tests/test_service.py:261-302,654-717`; `tests/test_search_reliability.py:133-194` |
| **R3.8** fallback always `not_configured` | `service.py:62,246,287,326,377,389` | `tests/test_service.py:85-89`; `tests/test_structured_output.py:583-587,656-660` |
| **R4.1** result URLs guarded/resolved, private dropped | `service.py:195-200,391-449`; `url_safety.py` unchanged | `tests/test_service.py:345-372`; `tests/test_search_reliability.py:197-293,562-729` |
| **R4.2** separate unguarded client, `follow_redirects=False`, 3xx never followed | `service.py:185-205`; `searxng.py:195-206` (per-request flag added), `:207-208` | `tests/test_searxng.py:197-217,291-317`; `tests/test_service.py:583-652` |
| **R4.3** extraction behavior unchanged; live extraction observed | `extraction.py`/`browser.py`/`tool.py` unchanged | extraction suites; `tests/test_live.py:31-44` (assertion added this diff) |
| **R5.1** legacy stack/config/tests gone | deleted modules; `config.py`, `filters.py`, `pyproject.toml`/`uv.lock` | No absence test (unchanged from round 1; not re-raised) |
| **R5.2** tool names/args/schemas/envelopes valid | `tool.py`/`schemas.py` unchanged; `test_structured_output.py:821-936` now asserts exact required sets and all enums | `tests/test_structured_output.py:821-936`; discovery/protocol suites |
| **R5.3** instruction wording + byte budgets | `features/web_search/instructions*.md` | `tests/test_discovery_contract.py:333-349` |
| **R5.4** docs explain migration/semantics | `README.md`, `.env.example`, `CHANGELOG.md`, `config.py:16-42`; `docs/tool-contract.md:49-70,105-109` and `docs/compatibility.md:66-70` corrected this diff | Manual; version test |
| **R6.1** Compose endpoint, `service_healthy`, no port, secret interpolation | both Compose files | `tests/test_docker_publish.py:104-133` |
| **R6.2** pinned digest, JSON API, trial settings | `docker/searxng/settings.yml:1-43` | `tests/test_docker_publish.py:135-170` (all 15 engines added this diff) |
| **R6.3** Granian/no UWSGI, `/healthz`, ro single-file mount, caps, logging, no Valkey | Compose files; demo live evidence | `tests/test_docker_publish.py:112-132,167-170`; `docs/demos/2026-12-19-searxng-migration/README.md` |
| **R6.4** fixed names vs separate live project, no secret, host default | Compose files; `config.py:26-29`; demo | Demo records separate `-p`/override names/port; `test_docker_publish.py:144` no `secret_key` |
| **R7.1** docs explain setup/filters/diagnostics/migration/5.0.0 | docs as above; demo added | `tests/test_discovery_contract.py:319-329`; manual |
| **R7.2** #35 disposition + PR keywords | `docs/decision-log.md`, `CHANGELOG.md`; PR #38 verified | Demo README PR field; `gh pr view 38` |
| **R7.3** checks + live evidence + demo + ADR/status | checks pass; `docs/demos/2026-12-19-searxng-migration/README.md` added; `AGENTS.md:7-9` updated; `docs/adrs/0006-...md` present | Plan close/review gate still pending (phase 5.1 unchecked by design before `done`) |
| **D1** single `SearxngClient`, canonical normalize/merge in `row_validation.py` | `searxng.py:183-216`; `row_validation.py:75-134` | `tests/test_search_reliability.py:335-386`; `tests/test_service.py:225-259` |
| **D2** outcome ordering/reason mapping/no raw reasons/no invented counts | `searxng.py:107,137-180`; `service.py:374-384` | `tests/test_searxng.py:135-165`; `tests/test_service.py:104-169` |
| **D3** param mapping + normalized locale + truncation | `filters.py:38-124`; `searxng.py:200-203`; `service.py:337-338` | `tests/test_filters.py`; `tests/test_searxng.py:169-194` |
| **D4** separate client/trust/aclose | `service.py:185-205,313-321`; `searxng.py:183-219` | `tests/test_service.py:583-652,719-751`; `tests/test_searxng.py:291-317` |
| **D5** config migration/validation/timeout as client+service deadline | `config.py:26-70` (control/trailing-colon validation added); `service.py:178,201-205,464` | `tests/test_service.py:446-483,583-633` |
| **D6** bounded retries/classification | `service.py:57,464-540` | `tests/test_service.py:261-343,654-717`; `tests/test_search_reliability.py:133-194` |
| **D7** pinned trial setup + Granian/no UWSGI/no Valkey | Compose + `settings.yml`; notes d7 | `tests/test_docker_publish.py:104-170`; demo |
| **D8** validate all, resolve ≤`limit+10`, dedupe/truncate, post-limit count, safe log partition | `service.py:331-343,340-359`; `row_validation.py:112-134` | `tests/test_service.py:172-259,524-581` (log fields partially pinned — Minor 3) |
| **D9** ADR-0006 supersedes 0001/0005 + index | ADR present/read; index reviewed in round 1 (not changed here) | Manual |
| **D10** release 5.0.0 metadata | `pyproject.toml`/`uv.lock`/changelog/compat/contract (unchanged this diff) | `tests/test_discovery_contract.py:319-329` |

---

## 2. Universal claims checked in this diff

- **"only outbound search request is `GET <base>/search?format=json`"**: single request call site `searxng.py:201-206`; retries reuse the same call; GET/one-request asserted in `test_searxng.py:181-194` and `test_service.py:611-630`. Per-request `follow_redirects=False` closes the injected-client redirect hole (`searxng.py:205`; `test_searxng.py:302-317`).
- **"never followed" (redirects)**: per-request flag applies even to an injected `follow_redirects=True` client; verified by `test_injected_following_client_cannot_follow_redirect`; default client has `follow_redirects=False` and no event hooks (`searxng.py:195-197`; `test_searxng.py:291-300`).
- **"never retried" timeouts/unresponsive providers**: `service.py:491-503,519-523`; `searxng.py:167-180`; tests `test_service.py:303-343,151-169`.
- **"at most two attempts"**: `service.py:57,469-541`; `calls == 2`/`== 1` assertions.
- **"capped backoff/`Retry-After`"**: `service.py:524-529` now caps both branches; `test_service.py:685-717` asserts 0.5, 1.25, 5.0. Gap: `test_retry_after_larger_than_deadline...` no longer observes the Retry-After>deadline path (Minor 2).
- **"attempting every close"**: `service.py:313-321` nested `try/finally`; `test_service.py:719-751` covers first-raise only; middle-close-raise untested (Nit 5).
- **"every result URL passes the guarded resolver" / at most `limit+10` resolved**: `service.py:331-336,391-449`; candidates slice bounds resolution; `probe_budget=[len(candidates)]` is now non-binding (Nit 8). Tests `test_service.py:212-223,345-372,524-538`.
- **"every unresponsive provider after SearXNG in SearXNG order" / no raw reasons/counts/status**: `service.py:374`; `searxng.py:107,137-180`; tests `test_searxng.py:135-165`, `test_service.py:104-145`.
- **"every search response/detail fallback is `not_configured`"**: `service.py:62,246,287,326,377,389`; tests as above.
- **"all 15 trial engines enabled" / "no `UWSGI_*`"**: `tests/test_docker_publish.py:128-168`; demo live check. Test additionally bans all `GRANIAN_*` (Minor 4).
- **"no secrets committed"**: `settings.yml` has no `secret_key`; Compose interpolates `${SEARXNG_SECRET:?…}`; test `:116,144`.
- **"all schema fields/enums preserved"**: exact required sets/enums asserted at `test_structured_output.py:821-936`; production schemas unchanged.

---

## 3. Observability

New tests added by this diff observe: service→client wiring (`test_service.py:583-633`), default client trust (`test_service.py:635-652`, `test_searxng.py:291-317`), GET/non-200 2xx/malformed-unresponsive/client close (`test_searxng.py:266-289`), lookahead wrapper probe (`test_service.py:524-538`), all-unsafe invalid_result (`:540-560`), mixed log (`:562-581`), retry-delay values/cap (`:685-717`), aclose ordering (`:719-751`), order under out-of-order resolution (`:753-769`), config control/port validation (`:460-478`), full trial engine list (`test_docker_publish.py:135-170`), extraction success (`test_live.py:31-44`).

Remaining unobservable/still-weak spots are in Minor 1–3 and Nit 5–7 below.

---

## 4. Reuse and placement

- `FakeResolver` duplicated at old `tests/test_service.py:27-45` and `tests/test_search_reliability.py:55-73` is correctly moved to shared `tests/conftest.py:172-194` beside `FakeSearxng`/`mock_client`; only one definition remains (grep confirms). Its `needs_network_probe` extension (`"/go/v1/" in url`) matches `ProviderURLResolver._prepare` behavior for Brave wrappers.
- New service tests reuse `make_service`, `FakeSearxng`, `FakeResolver`, `mock_client`; wiring test reuses `WebSearchConfig`/`URLGuard`. No duplicate production helpers introduced.
- `service_crash` dead branch removed from `tests/_protocol_support.py`; no remaining references.
- Placement nit: retry-delay/cap and second-attempt deadline tests (`tests/test_service.py:654-717`) sit apart from the existing retry suite (`tests/test_search_reliability.py:129-194`), and the default-client trust assertions appear in both `test_service.py:635-652` and `test_searxng.py:291-300` (Nits 9, 11).
- New docs (`docs/demos/2026-12-19-searxng-migration/README.md`, `docs/plans/...`, `docs/reviews/...`) follow existing layout; demo contains all `docs/demos/README.md` fields.

---

## 5. Findings

### Minor

**Minor 1 — Second-attempt deadline test cannot distinguish the shared deadline from a fresh per-attempt timeout**
- **Location:** `tests/test_service.py:654-683` (`test_endpoint_second_attempt_is_cut_by_remaining_deadline`); code `features/web_search/service.py:464,471-484`.
- **Requirement/decision:** D5 ("`SEARXNG_TIMEOUT_SECONDS` … client and service deadline"), R3 ("at most two attempts"), Task 1.1/2.2 ("timeout wiring"); round-1 I16.
- **Concrete failure scenario:** With `timeout=0.2`, attempt 1 raises immediately and attempt 2 sleeps `5s`. If a regression replaces `remaining` at `service.py:484` with `self.searxng_timeout` (fresh timeout per attempt), attempt 2 still times out at ~0.2s; `elapsed < 0.6`, `calls == 2`, and outcome `timeout/timeout` all still hold. In production with attempt 1 consuming most of the deadline, total time can reach ~2×timeout+backoff, violating the documented single deadline, with tests green.
- **Evidence:** attempt 1 finishes in ~0 time and the elapsed bound is `0.6` against a `0.2` timeout (`tests/test_service.py:679-681`); no attempt-1 delay exists, so both implementations produce ~0.2s.
- **How to expose:** Have attempt 1 consume most of the deadline (e.g., `await asyncio.sleep(0.15)` then raise with timeout `0.2`), attempt 2 sleep `1`; assert elapsed stays near `0.2` (shared) rather than ~`0.35` (per-attempt), e.g. `< 0.3`, or assert the remaining timeout passed to the second wait.

**Minor 2 — `Retry-After`-larger-than-deadline test is neutered by the new cap plus zeroed test delay**
- **Location:** `tests/test_search_reliability.py:172-194`; `tests/conftest.py:167-168`; `features/web_search/service.py:524-531`.
- **Requirement/decision:** R3 ("capped backoff/`Retry-After` apply"), D6; round-1 I6/m1.
- **Concrete failure scenario:** `make_service` sets `retry_max_delay_seconds = 0.0`, so `delay = min(10.0, 0.0) = 0.0`; the retry is skipped only because `timeout=0.05` and `MIN_RETRY_ATTEMPT_SECONDS=0.05` leave `remaining_after < 0.05` (`service.py:531`), not because the 10s `Retry-After` exceeded the deadline. A regression comparing uncapped `retry_after_seconds` to the deadline (skipping a retry that the capped 5s delay legitimately allows, e.g., `timeout=8`, `Retry-After: 10`, `max_delay=5`) passes every test; the same 0-delay gate is already covered by `test_tiny_deadline_skips_retry_and_preserves_rate_limit`.
- **Evidence:** the test asserts `calls == 1` and outcome fields only; both pass with `delay=0.0`. The new cap test (`test_service.py:685-717`) uses `timeout=15`, where 5s always fits, and never exercises capped-but-still-over-deadline or capped-below-deadline-with-large-raw cases.
- **How to expose:** In the reliability test set `service.retry_max_delay_seconds = 15.0` (or > timeout) so the 10s Retry-After actually exceeds the deadline; add a case with `timeout=8`, `retry_max_delay_seconds=5`, `Retry-After: 10` and monkeypatched sleep asserting a retry with delay `5.0`.

**Minor 3 — New validation-log partition fields are not pinned by the log test**
- **Location:** `tests/test_service.py:562-581`; `features/web_search/service.py:340-359`.
- **Requirement/decision:** R2.4 / D8 ("rejected/malformed counts/reasons logged safely"; round-1 I10).
- **Concrete failure scenario:** The new log adds `valid`, `candidates`, `resolved`, `unique`, `returned`, `rejected`, `skipped_beyond_window`, but the new test asserts only `raw_results=3`, `malformed=1`, and `validation_reasons=merged_title`. A regression hard-coding `skipped_beyond_window = 0` or omitting `malformed_count` from `rejected_count` keeps all tests green (the 40-row lookahead test never inspects logs), leaving operators with misleading counts.
- **Evidence:** assertions at `tests/test_service.py:575-581`; `rejected_count`/`skipped_beyond_window` at `service.py:340-343`; `test_resolution_lookahead_is_bounded` (`test_service.py:212-223`) has no `caplog` use.
- **How to expose:** Assert the full field set (`valid=1`, `candidates=1`, `resolved=1`, `unique=1`, `returned=1`, `rejected=2`, `skipped_beyond_window=0`) in the mixed test, and add a caplog assertion to a >`limit+10` case (e.g., 40 rows/limit 5 → `candidates=15`, `skipped_beyond_window=25`).

**Minor 4 — Docker test forbids all `GRANIAN_*` env, stricter than R6/D7 and notes**
- **Location:** `tests/test_docker_publish.py:128-131`; contract `docs/plans/2026-12-19-searxng-migration/plan.md:130`, `notes.md:112-116,133-135`; phase task 4.1 (`phases/01-searxng-backend.md:87-92`).
- **Requirement/decision:** R6 ("runs Granian (`GRANIAN_*`; no ignored `UWSGI_*`)"), D7, notes d7 ("Granian env verified … (e.g. `GRANIAN_BLOCKING_THREADS=4`; no `UWSGI_*`/extra workers)").
- **Concrete failure scenario:** An engineer adds the notes-cited, non-worker `GRANIAN_BLOCKING_THREADS=4` (or another verified Granian setting) to both Compose files; the test fails on `assert not key.startswith("GRANIAN_")` although R6/task 4.1 only prohibit ignored `UWSGI_*` and extra workers (`GRANIAN_WORKERS`). The compose files themselves contain no `GRANIAN_*`, so this is a false-positive constraint rather than a current config defect.
- **Evidence:** test lines 130-131; notes lines 112-116 list image `GRANIAN_*` defaults (`GRANIAN_BLOCKING_THREADS=4`, etc.) and line 133-135 cites Granian env as verified; only `UWSGI_*`/extra workers are described as disallowed.
- **How to expose:** Assert no `UWSGI_*` and no worker override (`GRANIAN_WORKERS`/process scaling), or update R6/notes if all Granian overrides are intentionally forbidden.

### Nits

- `tests/test_service.py:719-751` / `features/web_search/service.py:315-321` — aclose test only makes the first close raise; a refactor to one `finally: http_client.aclose(); browser.close()` would pass it while a middle-close failure skips `browser.close()`; add a case where `http_client.aclose()` raises and assert `browser.close()` ran.
- `tests/test_searxng.py:280-289` — `test_client_malformed_unresponsive_field_through_search` never calls `await backend.aclose()`, leaking the injected `httpx.AsyncClient`.
- `features/web_search/searxng.py:107` — engine names are now stripped in `parse_unresponsive_engines`, but no test asserts `[[" qwant ", ...]]` → `("qwant", ...)`; the behavior could regress silently.
- `features/web_search/service.py:334-335,392-405` — `probe_budget=[len(candidates)]` can never bind (`selected` has at most `len(candidates)` rows and only probe rows decrement), making the `probe_budget` parameter/list dead upkeep; the real bound is the `candidates` slice at `:332`.
- `tests/test_service.py:635-652` vs `tests/test_searxng.py:291-300` — default-client `follow_redirects is False`, empty event hooks, and close assertions are duplicated across both new tests; only the service-identity assertion is unique to the first.
- `tests/test_docker_publish.py:132` — `assert "urllib.request.urlopen" in ...` pins the healthcheck command spelling on top of `/healthz` at `:123`; couples the test to an implementation detail.
- `tests/test_service.py:654-717` vs `tests/test_search_reliability.py:129-194` — new retry-delay/deadline tests are placed in `test_service.py` while the existing retry suite (`FlakySearxng`, `parse_retry_after`, rate-limit retry tests) lives in `test_search_reliability.py`; split placement invites drift.
- `tests/test_service.py:734-750` — `test_aclose_attempts_remaining_closes_when_first_raises` builds a full service with `make_service` then overwrites `searxng_client`/`http_client`/`browser`, leaving the original mock `httpx.AsyncClient`/`FakeBrowser` unclosed; construct stubs directly instead.
- `config.py:47-53` — `raw = value.strip()` runs before the new control-character check, so leading/trailing control whitespace (`"http://host\\n"`, `"\\thttp://host"`) is accepted rather than rejected; tests cover only non-whitespace controls (`\\x00`, `\\x7f`).
- `docs/tool-contract.md:419-422` — still says provider logs record "accepted/rejected counts" while the validation log now reports `resolved`/`unique`/`returned`/`rejected`; harmless wording, could be aligned when touching the contract next.