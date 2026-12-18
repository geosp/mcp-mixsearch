# Design review 01 — Zoom-out

Reviewed `plan.md`, `phases/01-failure-semantics.md`, `notes.md`, ADR-0001 and ADR-0002, and the relevant service, schema, tool, URL-safety and protocol-test code.

## Findings

### Major 1 — Rollout order and rollback assumption break pinned consumers
**Where:** `docs/plans/2026-12-17-structured-search-failure-semantics/plan.md`, “Rollout & rollback” (lines 236–241), with D5/R9.

**What is wrong:** The plan makes the contract breaking — new required `engine_outcomes`, new `status` values and `search_failed` — then says to “Deploy the provider before consumers adopt new codes”. Provider-first deployment can break existing consumers that validate against the 2.0 schema or only expect the old error envelope. Rollback is also described only as redeploying the previous provider tag while saying consumers must tolerate “older text-only framework failures”; a consumer that adopted `engine_outcomes`/`search_failed` will also fail on rollback because 2.0 omits `engine_outcomes`, still reports total outages as `status: "success"`, and uses different framework-error shapes. The current models forbid unknown fields (`features/web_search/schemas.py:19`, `features/web_search/schemas.py:35`, `features/web_search/schemas.py:55`), so stale schemas reject new fields.

**Evidence:** Plan lines 238–241: “Deploy the provider before consumers adopt new codes (kit rollout order). Rollback is redeploying the previous provider tag; consumers must still tolerate older text-only framework failures while migrating.” Plan lines 50–52 call required `engine_outcomes` and the new vocabularies breaking. Also `features/web_search/schemas.py:35` sets `extra="forbid"` on `SearchResponse`.

**What to change:** Specify a consumer-first or dual-tolerant deployment (old and new consumers accepted on both sides), or a versioned endpoint; state explicitly what rollback means for consumers that have already adopted 3.0 fields/codes, and test rollback compatibility.

### Major 2 — `url_not_allowed` still leaks raw exception text and logs it
**Where:** `plan.md` R5 (lines 123–131), D4 (lines 190–196), and `phases/01-failure-semantics.md` task 3.2 (lines 49–54).

**What is wrong:** R5 says “No error result exposes raw exception text”, but the plan only specifies fixed safe messages for `search_failed` and `internal_error`; it says the single-page tool “keeps `url_not_allowed`” without replacing its message. The current hander returns `f"URL not allowed: {e}"` and logs `{e}`. `UnsafeURLError` can itself embed a raw `OSError` from DNS resolution (`url_safety.py:103`), so this path still violates the redaction requirement.

**Evidence:** `features/web_search/tool.py:170-172`:
```python
except UnsafeURLError as e:
    logger.warning(f"Blocked get_single_web_page_content for {url}: {e}")
    return error_envelope("url_not_allowed", f"URL not allowed: {e}")
```
`features/web_search/url_safety.py:100-105` raises `UnsafeURLError(f"could not resolve host '{host}': {e}")`. R5 requires no raw exception text, but its Given only tests the other two codes.

**What to change:** Give `url_not_allowed` a fixed safe message (and class-only logging), and add a regression assertion for it in task 3.3/4.2.

### Major 3 — Non-daemon server threads leave the protocol-fixture hang risk intact
**Where:** `notes.md`, D6 (lines 94–105), and `plan.md`, Risks (lines 233–234).

**What is wrong:** The mitigation for “protocol fixture can still hang on startup/shutdown” uses “named non-daemon thread” plus a bounded join. A bounded join only unblocks the test thread; it does not stop a stuck uvicorn thread, and a live non-daemon thread can keep the pytest process alive at interpreter exit. The current protocol test uses daemon threads (`tests/test_protocol_compliance.py:73`), so this is a regression in hang resistance. The notes require “join all threads with a bounded timeout” but no forced termination/cancellation path when the join expires.

**Evidence:** `notes.md:99-105` says: “Run each server in a named non-daemon thread … join all threads with a bounded timeout, close all sockets and raise a descriptive error.” The current fixture has `threading.Thread(target=server.run, daemon=True).start()` at `tests/test_protocol_compliance.py:73`. A bounded join does not guarantee the thread stops.

**What to change:** Keep test server threads daemon, or add an explicit cancellation/termination path and test an injected startup/shutdown hang. Make the cleanup assertion not depend on a live non-daemon thread exiting cleanly.

### Nit — Notes D4 wrongly claims raw exception text is not logged today
**Where:** `notes.md`, D4 (lines 90–92). Evidence: the claim is false — `features/web_search/service.py:205` logs `f"Search engine {engine.name} failed: {e!r}"`, `features/web_search/service.py:233` logs `f"Content extraction failed for {result.url}: {e}"`, and `tests/test_service.py:108` asserts `"boom"` in `caplog.text`; either clarify that only tool-level logs are redacted or include service logging/tests in the redaction scope.

### Nit — Rollout contradicts itself on cache migration
**Where:** `plan.md`, “Rollout & rollback” (lines 240–241). Evidence: it says “No data migration or cache change is needed, though consumers should discard cached empty-outage results” without naming a cache, key, backfill, owner, or order; say that no current cache exists because `mx-knowledge` has no adapter, and make the discard instruction conditional.

### Nit — Advertised `outputSchema` will not encode extraction-state consistency
**Where:** `plan.md` R4/D3 (lines 113–121, 182–188) and phase task 3.1 (lines 45–48). Evidence: the plan says states are “schema-enforced” and “each state has consistent content fields”, but Pydantic `model_validator` rules in `features/web_search/schemas.py` do not appear in `model_json_schema()`. The advertised schema can encode the `fetch_status` enum, not the cross-field combinations; either describe this as boundary validation only or add JSON Schema conditionals.

## Assessment by question

1. **Root cause:** No Blocker/Major root-cause miss. The plan addresses all five reproduced gaps: total failure vs empty result, misclassified/raw-text errors, unrestricted status vocabularies, skipped extraction reported as success, and the protocol fixture race/sleeps.
2. **Simplicity:** No finding. `supported_sources` and `EngineOutcome` are justified by the no-applicable-engine and partial/unsupported distinctions; no clearly unstated future feature is being built.
3. **Placement:** No finding. Outcome/status logic belongs in `service.py`, boundary constraints in `schemas.py`, tool error mapping in `tool.py`, and the fixture in `tests/_protocol_support.py`/`test_protocol_compliance.py`, matching the existing split.
4. **Failure modes:** Production result volume is bounded by `MAX_LIMIT=10` and outcomes are proportional to configured engines; no new shared mutable state is introduced for overlapping runs. The main failure-mode gaps are the non-daemon fixture threads (Major 3), the unredacted URL-safety path (Major 2), and the logging premise in the Nit above. The listed Risk mitigations for pinned clients and fixture hangs need the fixes above to actually work.
5. **Rollout:** Gaps described in Major 1 and the cache Nit; ADR-0002's image is rebuilt from `uv.lock` on a version tag, so the plan should also state that the new kit is baked into the new image and that the Docker smoke test is part of the release path.
