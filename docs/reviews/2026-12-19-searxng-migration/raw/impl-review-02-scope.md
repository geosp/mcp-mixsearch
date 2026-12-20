# Implementation review — SearXNG migration phase 01 — scope lens (follow-up round 2)

Reviewed diff: `git diff 566707abe1b1ef2636356e4fd96bb87e1b502b44..62f7df2`.
Contract read: `docs/plans/2026-12-19-searxng-migration/plan.md`, `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md`, `docs/plans/2026-12-19-searxng-migration/notes.md`, `docs/plans/2026-12-19-searxng-migration/reviews.md`.
Prior review read for context: `docs/reviews/2026-12-19-searxng-migration/raw/impl-review-01-scope.md`; prior rounds' accepted items (I5 aclose/kit cleanup, I20 nits) were not re-raised.

Checks run on the reviewed checkout (`62f7df2`): `uv run pytest -q` → 438 passed, 2 skipped, 4 deselected; `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run .agents/sync_agents.py --check` all pass.

Overall: no Blocker or Major findings. The previously reported scope defects are fixed at their promised scope: the probe budget now covers the whole `limit + 10` candidate window (`probe_budget=[len(candidates)]`, service.py:335) with a wrapper-URL regression test; retry delay caps `Retry-After` by `retry_max_delay_seconds`; the second attempt is bounded by the remaining deadline; `aclose()` attempts every close; injected clients cannot follow redirects; `language`/`country` are stripped; unresponsive engine names are stripped; config rejects control chars and a trailing-colon port; the demo record, AGENTS status and ADR/cross-links are present; and the schema/live/docker/retry tests are restored/extended. The remaining items below are test-scope gaps for mechanisms that are currently implemented correctly, plus one documentation typo and log-assertion nits.

## Findings

### 1. Minor — Nonzero retry delay vs. remaining deadline is not exercised; the two skip-retry tests run with `retry_max_delay_seconds=0.0`

- **Location:** `features/web_search/service.py:524-531` (delay cap and fit check); `tests/conftest.py:167-168` (`make_service` forces both retry delays to 0.0); `tests/test_search_reliability.py:172-187`; `tests/test_service.py:654-718`.
- **Requirement/decision:** R3 ("at most two attempts with capped backoff/`Retry-After` apply"), D5 (`SEARXNG_TIMEOUT_SECONDS` is "client and service deadline"), D6 (bounded retries).
- **Concrete failure scenario:** Default production config (`SEARXNG_TIMEOUT_SECONDS=15`, `RETRY_MAX_DELAY_SECONDS=5.0`). Attempt 1 takes ~13 s and returns `429` with `Retry-After: 10`. Correct code computes `delay = min(10, 5) = 5.0`, sees `remaining_after ≈ 2 s`, and skips the retry (`5.05 <= 2` is false), returning `SearXNG` `error`/`rate_limited`, `retryable=True`, `upstream_status=429` within the 15 s deadline. Now suppose a regression drops `delay` from the fit check (e.g. `if MIN_RETRY_ATTEMPT_SECONDS <= remaining_after:`). Every current test still passes: `make_service` zeroes `retry_max_delay_seconds`, so `test_retry_after_larger_than_deadline_skips_retry_and_keeps_diagnostic` (timeout 0.05, `Retry-After: 10`) actually computes `delay=0.0` and skips on the 0.05 s minimum-attempt margin, not on `Retry-After`; `test_tiny_deadline_skips_retry_and_preserves_rate_limit` likewise uses delay 0; `test_retry_delay_uses_backoff_and_caps_retry_after` uses timeout 15 so a 5 s delay fits; `test_endpoint_second_attempt_is_cut_by_remaining_deadline` uses `retry_after_seconds=0` so it exercises `wait_for` on attempt 2, not the sleep fit. With that regression the service sleeps 5 s past the deadline (total ~18 s), then the next loop iteration records `deadline_timed_out` and returns `timeout/timeout` instead of the endpoint `rate_limited`/observed 429, violating both the deadline scope and retry diagnostics.
- **Evidence:** `service.py:524-531`:
  ```python
  raw_delay = (
      last_info.retry_after_seconds
      if last_info.retry_after_seconds is not None
      else self.retry_base_delay_seconds * (2 ** (attempts - 1))
  )
  delay = min(raw_delay, self.retry_max_delay_seconds)
  remaining_after = deadline - time.monotonic()
  if delay + MIN_RETRY_ATTEMPT_SECONDS <= remaining_after:
  ```
  `tests/conftest.py:167-168` sets both delays to `0.0`; no test combines a nonzero capped delay with `remaining_after < delay`.
- **How to expose:** Add a test with `WebSearchConfig(searxng_timeout_seconds=1.0)`, `retry_base_delay_seconds=0.5`, `retry_max_delay_seconds=5.0`, a backend raising `SearchEngineRateLimitError(..., upstream_status=429, retry_after_seconds=10)`, and monkeypatched `asyncio.sleep` recording calls; assert `delays == []`, `searxng.calls == 1`, and outcome `(status="error", error_code="rate_limited", retryable=True, upstream_status=429)` (or with real sleep assert elapsed stays near the 1 s deadline).

### 2. Minor — Probe/wrapper lookahead test exercises 12 rows, below the `limit + 10 = 15` window edge, so an off-by-one probe budget passes

- **Location:** `features/web_search/service.py:332-335`; `tests/test_service.py:524-538`; `tests/test_service.py:212-223`.
- **Requirement/decision:** R1 (order/limit preserved after guarded resolution), D8 ("resolve at most `limit + 10` ranked valid rows"), notes.md#d3.
- **Concrete failure scenario:** `limit=5`, SearXNG returns 20 Brave wrapper rows (`https://search.brave.com/go/v1/...`) with ranks 1-10 resolving unsafe and ranks 11-15 valid. Correct code selects `candidates = valid_rows[:15]`, sets `probe_budget=[15]`, resolves all 15 and returns the 5 rows at ranks 11-15. If a future edit computes the probe budget off-by-one (`limit + RESOLUTION_LOOKAHEAD - 1 = 14`, or `len(candidates) - 1`), rank 15 is skipped and only 4 results are returned, even though rank 15 was inside the promised `limit + 10` window. Current tests miss this because the wrapper test has only 12 rows (`limit=5`), so budgets 12, 13 and 14 all resolve all 12 rows, call the resolver 12 times, and return `urls[5:10]`; the 40-row lookahead test (`tests/test_service.py:212-223`) uses direct URLs for which `needs_network_probe` is False and never consumes the probe budget.
- **Evidence:** `service.py:332-335` slices to `filters.limit + RESOLUTION_LOOKAHEAD` and passes `probe_budget=[len(candidates)]`; `test_service.py:524-538` builds 12 `https://search.brave.com/go/v1/rank{i}` URLs and asserts `len(resolver.calls) == 12`.
- **How to expose:** Add a wrapper-URL case with `limit=5` and 20 rows where the first 10 fail resolution; assert results are the 5 rows from ranks 11-15, `len(resolver.calls) == 15`, and ranks 16-20 were never resolved.

## Nits

- `docs/plans/2026-12-19-searxng-migration/notes.md:43` — stray single-character line `X` between the D2 error-code mapping bullets and the "Top-level status" paragraph; why: notes.md is the detailed contract for D2 and the token reads as a corrupted edit.
- `features/web_search/service.py:343-356` / `tests/test_service.py:562-578` — the new validation log fields `resolved`, `unique`, `returned`, and `skipped_beyond_window` have no assertion; the test pins only `raw_results`, `malformed`, and `validation_reasons` even though reviews.md I10 records counts as pinned; why: the D8 lookahead-truncation diagnostics could regress silently.
- `tests/test_searxng.py:197-224,303-320` / `tests/test_service.py:583-651` — R4's 302 path is pinned at the client level and service wiring is pinned separately with 200 responses (plus a FakeSearxng `unexpected_response` 200 test), with no single service-level 302-through-real-client case; why: components compose to the guarantee, but an end-to-end assertion of one request, `upstream_status=302`, and `search_failed` would pin the combined scope directly.
- `docs/compatibility.md:81-82` — wording still says `Retry-After` is "clipped to the engine deadline" and does not mention the `retry_max_delay_seconds` (5 s) cap now implemented; why: not false (the deadline fit still clips it), but `tool-contract.md` and the code now cap at max retry delay too, so the migration note is slightly less specific than the behavior.

## Context note (not a finding)

`docs/plans/2026-12-19-searxng-migration/plan.md` remains `status: in-progress`, `adr_review: null`, phase task 5.1 unchecked, and `reviews.md` records "plan closes after round 2"; ADR-0006, the ADR index entry, decision log, demo record (`docs/demos/2026-12-19-searxng-migration/README.md` with Result/Machine/Versions/Who ran it/Commands/Observations/PR #38) and AGENTS status are present, so closing the plan/phase after this review round is the expected remaining workflow step rather than a defect in this diff.
