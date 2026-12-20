# Architecture decision records

ADRs record decisions that should outlive the plan that made them. `impl-plan` proposes them when a plan closes and writes them from its ADR template as `NNNN-<slug>.md`, numbered one past the highest existing ADR.

- Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it.
- Smaller decisions, and decisions made outside a plan, go in the [decision log](../decision-log.md).

- [ADR-0001](0001-fuse-parallel-engines-with-rrf.md): search fuses parallel engines with reciprocal rank fusion (superseded by ADR-0006).
- [ADR-0002](0002-docker-image-holds-the-app.md): the Docker image holds the app, and a tag pins its code.
- [ADR-0003](0003-structured-search-failure-contract.md): search tools expose explicit failure, partial and extraction states (superseded by ADR-0004).
- [ADR-0004](0004-structured-search-failure-and-extraction-errors.md): scraping engines recognize blocked/malformed pages and extraction failures expose stable codes with sanitized messages (superseded by ADR-0005).
- [ADR-0005](0005-search-reliability-diagnostics-and-url-integrity.md): search outcomes, fallback decisions, request-correlated diagnostics, guarded URL resolution and media-type extraction classification (supersedes ADR-0004; superseded by ADR-0006).
- [ADR-0006](0006-searxng-sole-search-backend.md): SearXNG is the sole search backend with compatible diagnostics and retained safety/extraction rules (supersedes ADR-0001 and ADR-0005; superseded by ADR-0007).
- [ADR-0007](0007-refine-aggregate-search-status-semantics.md): aggregate search status separates requested-limit fulfillment from upstream provider health while retaining diagnostics (supersedes ADR-0006).
