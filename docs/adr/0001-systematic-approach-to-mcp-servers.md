# ADR 0001 — A Systematic Approach to Building MCP Servers

**Status:** Proposed (pending Plannotator review of the system design)
**Date:** 2026-07-13
**Deciders:** Gavin Tomlins
**Applies to:** `rocketchat-mcp-fastmcp`, and as the house standard for future MCP servers
**Informed by:** `openproject-gt-mcp-server` (ADRs 0001–0006), `rocketchat-mcp-go` (v2.0 retrospective), `redmine-mcp-server`

## Context

We now maintain several MCP servers (OpenProject, Redmine, Rocket.Chat). They were built at different times with different stacks and disciplines:

- `rocketchat-mcp-go` proved the *product* (28 tools, token-economy features, READ_ONLY mode) but is a single 1,400-line file with untyped `map[string]any` parsing, swallowed errors in async paths, a test suite that requires a live server and never runs in CI, and no logging/metrics/tracing.
- `openproject-gt-mcp-server` proved the *architecture*: strict layering, typed models, pluggable observability, human-in-the-loop approval, boundary-mocked tests, ADR discipline.
- `redmine-mcp-server` proved *governed tool surface*: feature-flagged tool registration and an `{"error", "hint"}` self-correcting error convention for agents.

Rebuilding the Rocket.Chat server is the occasion to codify one systematic approach so every future MCP server starts from the same standard instead of rediscovering it.

## Decision

Every MCP server we build follows this template:

### 1. Architecture

1. **Layered, thin adapters:** `mcp_tools` (protocol adapters) → `services` (business logic) → `client` (one pooled async HTTP client) → upstream API. Services never import the MCP framework; tools contain no business logic. Domain transforms (formatting, aggregation) are pure functions.
2. **Typed everything:** Pydantic models for upstream payloads and settings (`pydantic-settings`, prefixed env vars, cwd-independent `.env` discovery); mypy strict in CI. No untyped dict plumbing.
3. **Factory composition:** a `build_mcp(settings)` factory registers tools per module; nothing registers at import time. Dependency injection via a lifespan-managed runtime (`deps.py`), not module globals.
4. **Client discipline:** single pooled `httpx.AsyncClient`; retries with exponential jitter on idempotent reads only; writes never retried; `Retry-After` honoured on 429; typed error hierarchy mapped from status codes; pagination helpers; TTL caches (never process-lifetime) for name→ID metadata.
5. **Stack:** Python ≥3.11, FastMCP ≥3.0, uv + hatchling, src/ layout — unless a documented ADR argues otherwise for a specific server.

### 2. AI governance

6. **Least-visible surface, defense in depth:** tools carry capability tags (`read`/`write`/`admin`/plugin flags); deployments hide unneeded tools via tag-based visibility so they vanish from `tools/list`, **and** every write tool keeps a call-time guard — hidden is not the same as inaccessible. Tool registration is idempotent (safe re-runs for tests/hot-reload).
7. **Honest annotations:** every tool declares `readOnlyHint` / `destructiveHint` / `idempotentHint`. Anything that mutates upstream state is a write tool — no exceptions (the Go server's unguarded `mark_as_read` is the cautionary example).
8. **Human-in-the-loop for consequential writes:** outward-facing or destructive actions (messaging people, deleting content) support an approval gate — elicitation or app UI — funnelling through *one* service function; approval backends invisible to the model so the gate cannot be bypassed. Headless mode may auto-deny or auto-approve by explicit policy, never by default.
9. **Audit trail:** every write emits a structured audit event (tool, principal, target, outcome) suitable for downstream ingestion (Langfuse per Agent Bureau roadmap).
10. **AuthN/AuthZ at the edge:** HTTP transports sit behind a bearer-token→principal gateway with constant-time comparison; health endpoints exempt; stdio trusted as local.
11. **Input safety:** SSRF host allow-listing on any URL-fetching tool, size caps on downloads/uploads, header-injection escaping on filenames, secrets redacted from all logs.

### 3. Observability & monitoring

12. **Three log seams, structured:** edge (ASGI middleware), per-tool (MCP middleware: name, latency, outcome), HTTP client (event hooks) — structlog JSON with contextvar correlation IDs (`request_id`, `tool`, `principal`).
13. **Health as a contract:** `/healthz` (liveness) and `/readyz` (upstream reachability, 503 when degraded); Docker HEALTHCHECK via a built-in subcommand — no curl dependency.
14. **Tracing and metrics first-class:** OpenTelemetry hooks (ASGI + HTTP-client auto-instrumentation, a span per tool call) behind an extra, every helper import-safe no-op when absent; a `/metrics` endpoint with per-tool call/error counters and latency histograms ships in v1, not "later".
15. **Agent-legible errors:** a central translator renders every failure — including argument-validation errors, via middleware — as `{"error", "hint", "code"}` where the hint tells the agent how to correct the call. Secrets are scrubbed from every message before egress. Errors in parallel fan-outs are collected and reported, never swallowed. List results carry a token-safety cap with pagination guidance.

### 4. Engineering practice

16. **Tests run in CI, period.** Upstream API mocked at the HTTP boundary (respx); pure domain logic unit-tested; tool round-trips exercised via in-memory `fastmcp.Client`; live-server tests exist only behind an env-gated marker and never gate CI.
17. **CI gates:** ruff, mypy strict, pytest (+coverage threshold), container build. Release by tag through the shared nexus multi-arch workflow. **Agent supply-chain security scanning (Snickers/Snyk agent-security)** — tool-description prompt-injection vectors, toxic tool flows, dependency payloads — runs at design time and as a release gate; unresolved high/critical findings block release.
17a. **Runtime-agnostic containers:** images are OCI-compliant and rootless-friendly, running identically under Docker and Podman; Podman deployments get systemd quadlet units alongside compose files.
18. **Token economy is a feature:** compact modes, message/result grouping, server-side aggregation (digests) are designed in, not bolted on — they move computation off the LLM and cut context cost.
19. **Docs as part of done:** README with quick start + tool table, `ARCHITECTURE.md`, ADRs for every consequential decision (this template itself is ADR 0001 of each new repo, by reference).
20. **Compatibility is explicit:** when replacing an existing server, env vars and response envelopes are preserved (or deviations documented) so it is a drop-in replacement.

## Consequences

**Positive:** new servers start production-grade (governance, observability, CI) instead of accreting it; agents get a consistent, self-correcting tool UX across all our servers; auditability supports the Agent Bureau observability roadmap; rewrites like this one become mechanical.

**Negative / costs:** more upfront structure than a single-file server (~15 modules vs 1 file); Python runtime image is larger than a distroless Go binary; strict typing and boundary mocking cost test-authoring time; HITL gates add latency to consequential writes (by design).

**Neutral:** multi-protocol faces (REST/GraphQL) remain optional per server; the layering keeps that seam open at no extra cost.

## Alternatives considered

- **Evolve `rocketchat-mcp-go` in place** — rejected: the monolith + untyped parsing + live-only tests make each governance/observability feature a bolt-on; the ecosystem's HITL/observability tooling (FastMCP middleware, elicitation, structlog/OTel) has no Go equivalent at parity.
- **Fork `openproject-gt-mcp-server` and search-replace** — rejected: shared *approach*, not shared code; domain differs (chat vs work packages). Copy named template files, not the repo.
- **One shared internal framework package** — deferred: premature abstraction; after this second FastMCP server, extract commonalities (logging, gateway, client base) only if a third server confirms the shape.
