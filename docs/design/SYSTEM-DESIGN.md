# rocketchat-mcp-fastmcp — System Design

**Status:** v0.2 — Plannotator review of 2026-07-13 incorporated (5 annotations)
**Date:** 2026-07-13
**Epic:** OpenProject [AI and Automation] WP #9810 — *rocketchat-mcp-fastmcp*
**Sources:** `rocketchat-mcp-go` (adopted server), `openproject-gt-mcp-server` (reference architecture), `redmine-mcp-server` (governance/UX lessons)

---

## 1. Purpose

Adopt the production `rocketchat-mcp-go` server (28 tools, Streamable HTTP + SSE, Docker/nexus release) into a completely new **Python FastMCP** server, `rocketchat-mcp-fastmcp`, engineered to the systematic standard established by `openproject-gt-mcp-server`: layered architecture, typed models, AI governance, observability, and CI-runnable tests.

> Note: per review, the second lessons-learnt source is confirmed as `~/repos/personal/redmine-mcp-server` (the brief's reference to "rocketchat-mcp-server" meant this repo). The only Rocket.Chat prior art is `rocketchat-mcp-go` itself.

## 2. Goals

- **G1 — Tool parity:** all 28 Go tools ported with identical names, parameters, and response envelopes (client compatibility).
- **G2 — Preserve the token-economy features:** message grouping (60s same-user merge), compact mode (200-char truncation), parallel thread expansion, channel digest analytics.
- **G3 — Governance by design:** READ_ONLY mode, MCP tool annotations (`readOnlyHint`/`destructiveHint`), optional human-in-the-loop approval for writes, audit logging.
- **G4 — Observability:** structured JSON logs with correlation IDs, three log seams (edge / tool / HTTP client), **OpenTelemetry hooks as in openproject-gt** (`observability/tracing.py` pattern: ASGI + httpx auto-instrumentation, a span per tool call via FastMCP middleware, `span()`/`annotate_current_span()` helpers — shipped behind the `[otel]` extra, import-safe no-ops when absent), `/healthz` + `/readyz`, **per-tool metrics in v1** (§6), Langfuse-ready (Agent Bureau roadmap).
- **G5 — CI-runnable tests:** HTTP boundary mocked (`respx`) so the full suite runs in CI without a live Rocket.Chat; optional live-integration marker.
- **G6 — Operational parity:** OCI-compliant container image (multi-stage, non-root) that runs identically under **Docker and Podman**, with **systemd quadlet units** provided for Podman deployments; healthcheck, graceful shutdown, GitHub Actions CI + nexus-release multi-arch workflow.
- **G7 — Security review:** agent supply-chain security findings from a **Snickers** (Snyk agent-security) scan are triaged and incorporated before release; scan repeated as a release gate (§12).

### Non-goals (v1)

- Rocket.Chat Realtime API (DDP/WebSocket) — REST only, as today.
- OAuth / login flows — Personal Access Token only.
- Multi-protocol faces (REST/GraphQL) from openproject-gt — MCP only, but the layering leaves the seam open.
- Admin/user-management tools beyond the current 28.

## 3. Architecture

Strict downward layering (per openproject-gt ADR 0002): adapters → services → client. Services never import FastMCP.

```
src/rocketchat_mcp/
├── config.py            # pydantic-settings, env_prefix ROCKETCHAT_ / RCMCP_
├── logging.py           # structlog: JSON/console, redaction, contextvars
├── errors.py            # typed error hierarchy + to_text() rendering
├── deps.py              # runtime singleton (client + settings), set in lifespan
├── server.py            # build_mcp() factory, middleware, per-module register()
├── app.py               # ASGI composition: /mcp, /healthz, /readyz, gateway
├── __main__.py          # entrypoint: --mode http|stdio, exit 78 on misconfig
├── rocketchat/          # API client layer
│   ├── client.py        # pooled httpx.AsyncClient, tenacity retries (GET-only)
│   ├── rooms.py         # room resolution + TTL name→ID cache
│   └── models.py        # typed Pydantic models for RC payloads
├── domain/              # message formatting, grouping, compact, digest
│   ├── messages.py      # fmt_msg, group_messages(window=60s), compact
│   └── digest.py        # channel digest aggregation
├── services/            # business logic (channels, messages, threads, files…)
├── mcp_tools/           # thin @mcp.tool adapters, one module per domain
│   ├── channels.py  messages.py  threads.py  users.py  files.py  admin.py
└── observability/       # middleware (gateway+edge log), tracing (optional OTel)
```

### Key decisions

| # | Decision | Rationale |
|---|----------|-----------|
| D1 | Python ≥3.11, FastMCP ≥3.0 (uv + hatchling, src/ layout) | matches openproject-gt template; ASGI model |
| D2 | Typed Pydantic models for all RC responses | eliminates Go server's `map[string]any` silent-drift failures |
| D3 | Retries (tenacity, exp jitter, 3 attempts) on idempotent GETs only; writes never retried | duplicate-message safety |
| D4 | `429 Retry-After` honoured in the client (the Go server had no rate-limit handling at all) | RC rate-limits aggressively; today 429s surface raw |
| D5 | Room cache = TTL cache (e.g. 15 min), not process-lifetime | fixes stale-rename bug in Go's `sync.Map` |
| D6 | Room-type-aware history: resolve room type and call `channels.history` / `groups.history` / `im.history` accordingly | fixes Go's channels-only bias that breaks groups/DMs |
| D7 | `mark_as_read` moved behind the write guard | it mutates server state; unguarded in Go (bug) |
| D8 | Response envelopes preserved byte-compatible where practical (`{channel, room_id, count, messages}`, grouped shape, `null`→`[]` normalised) | drop-in replacement for existing clients |
| D9 | Transports: Streamable HTTP `/mcp` + **stdio** (new); legacy SSE dropped unless a client still needs it *(reviewer: confirm)* | stdio enables local Claude/agent use; SSE is deprecated in MCP |
| D10 | Tool results: JSON text blocks (as Go) rather than prose rendering | agents parse them; parity |

## 4. Tool surface (28 tools, parity)

Same groups as Go: Channels (5), Messages (6 incl. context/edit/delete), Threads (2), DMs (2), Files (3), Users (2), Reactions/Pins (4), Analytics (4: digest, mentions, unread, mark_as_read).

Ported behaviours: room resolution heuristic (ObjectID detection) + cache; grouping default-on for `get_channel_messages`; compact on all message readers; parallel thread expansion and before/after context via `asyncio.gather` (with errors *reported*, not swallowed — fixes Go gap); SSRF host guard + 25 MB cap on `download_file`; filename header-injection escaping on `send_file`; content-type-aware download returns (image → ImageContent, text → text, else base64 blob).

Write tools (now 10, with mark_as_read): `send_message`, `send_dm`, `reply_to_thread`, `add_reaction`, `send_file`, `edit_message`, `delete_message`, `pin_message`, `unpin_message`, `mark_as_read`.

## 5. AI governance

1. **READ_ONLY mode** (`RCMCP_READ_ONLY=true`), redmine pattern — defense in depth: tools are tagged (`read`/`write`/`admin`), always registered, then **hidden via FastMCP tag-based visibility** (`mcp.disable(tags={"write"})`) so they vanish from `tools/list`; every write tool *additionally* keeps a call-time guard returning the shared read-only error (hidden ≠ inaccessible). Registration is idempotent (`on_duplicate="replace"`, transform tracking) for tests/hot-reload.
2. **Tool annotations** on every tool: `readOnlyHint`, `destructiveHint` (delete_message, edit_message), `idempotentHint`.
3. **Optional HITL approval gate** (`RCMCP_APPROVE_WRITES=true`): destructive/outward tools (`send_message`, `send_dm`, `delete_message`, `edit_message`) route through `ctx.elicit()` confirmation, per openproject-gt `gui/elicitation.py`. Approval logic lives in one service function; degraded modes (batch tool / headless deny) follow ADR 0006 of openproject-gt.
4. **Audit log:** every write tool emits a structured `audit` event (tool, principal, room, message id, outcome) — the basis for Langfuse/monitoring ingestion.
5. **Feature-flag tool hiding** (redmine lesson): conditionally register tool groups (e.g. admin/file tools) so unused surface is invisible to the model.
6. **Gateway auth** for HTTP mode: Bearer token → principal map, constant-time compare (openproject-gt ADR 0005); health endpoints exempt; stdio bypasses.

## 6. Observability & monitoring

- **structlog** JSON logs; secret redaction processor (auth token never logged); noisy libs → WARNING.
- **Correlation:** `request_id`, `tool`, `principal`, `room` bound via contextvars at the three seams: ASGI edge middleware, FastMCP `on_call_tool` middleware (name, latency, outcome, span), httpx event hooks.
- **Tracing:** optional `[otel]` extra — import-safe no-ops when absent; instruments ASGI + httpx.
- **Health:** `/healthz` liveness; `/readyz` checks RC reachability (`/api/info`), 503 when down. Docker HEALTHCHECK hits `/healthz` (python -m rocketchat_mcp healthcheck subcommand, as Go).
- **Metrics (v1, per review):** `/metrics` endpoint ships in v1 — per-tool call counters, error counters, and latency histograms (prometheus-client or OTel metrics exporter), plus upstream-request counters from the httpx seam.
- **Langfuse-readiness:** audit + tool-call events carry stable IDs so an exporter can be added without schema change (Agent Bureau `bureau-mcp` roadmap already lists Langfuse).

## 7. Error handling

Typed exception hierarchy (`RocketChatError` → `Unauthorized`, `Forbidden`, `NotFound`, `RateLimited(retry_after)`, `RCTimeout`) mapped from status codes with RC error-body parsing. A **central error translator** (redmine `_handle_redmine_error` pattern) renders every tool failure as `{"error", "hint", "code"}` — e.g. 401 → hint "check ROCKETCHAT_AUTH_TOKEN / ROCKETCHAT_USER_ID". Supporting conventions:

- **Secret scrubbing before egress:** a regex scrub table (auth tokens, user IDs in URLs) applied to every error message and a logging filter; `mask_error_details=True` masks unexpected raises.
- **Validation middleware:** Pydantic argument errors reshaped into the same envelope with `code: INVALID_ARGUMENTS` and an actionable hint, so agents can self-correct.
- **Fan-out errors surfaced:** errors in parallel calls (thread expansion, context fetch) are collected into `"errors": [...]` in the response, never silently dropped (fixes a Go gap).
- **Token-safety cap:** a default result cap on list-returning tools guards context overflow; server instructions tell the agent to paginate.

## 8. Testing

- **Unit/contract:** `respx`-mocked httpx boundary; fixtures build RC payloads (message/channel builders). Covers client error mapping, pagination, room resolution/cache TTL, grouping/compact/digest domain logic (pure functions — heavily unit-tested).
- **Tool round-trip:** in-memory `fastmcp.Client(mcp)` tests calling real registered tools against the mocked HTTP layer (a gap in openproject-gt worth closing here) — includes READ_ONLY hiding and annotation assertions.
- **Live integration (optional):** `-m live` marker, env-gated, targets a `test` channel only — ported from Go's suite, excluded from CI.
- **CI gates:** ruff, mypy strict, pytest with coverage threshold (≥85% target).

## 9. Packaging, CI/CD, release

- `pyproject.toml` (uv, hatchling), extras: `dev`, `otel`, `apps` (if HITL UI apps added later).
- **Container image (OCI):** multi-stage uv build → `python:3.11-slim`, non-root uid 10001, `ENTRYPOINT python -m rocketchat_mcp`, default http mode, HEALTHCHECK subcommand, graceful shutdown. Built with BuildKit/buildah-compatible syntax so it runs identically under Docker and **Podman** (rootless-friendly: no privileged ports, writable paths confined to `/tmp`).
- **Podman quadlets:** `deploy/quadlet/rocketchat-mcp.container` (+ optional `.env` template) provided for systemd-managed Podman deployments (`podman generate systemd`-free, quadlet-native); documented in SETUP.
- **GitHub Actions:** `ci.yml` — ruff + mypy + pytest + docker build (tests now actually run in CI, unlike Go). `nexus-release.yml` — tag `v*` → reusable `enyonee/.github/nexus-push.yml`, `image_name: rocketchat-mcp-fastmcp`, linux/amd64+arm64.
- **Env compatibility:** honours the Go server's `ROCKETCHAT_URL`, `ROCKETCHAT_AUTH_TOKEN`, `ROCKETCHAT_USER_ID`, `READ_ONLY`, `MCP_PORT` for drop-in replacement; new settings use `RCMCP_` prefix; `.env` discovery independent of cwd.

## 10. Delivery phases

| Phase | Scope | Exit criteria |
|-------|-------|---------------|
| P1 Scaffold | repo layout, config, logging, errors, client + models, CI | `uv run pytest` green in CI; /healthz+/readyz live |
| P2 Read tools | channels, messages (grouping/compact), threads, users, files-read, analytics | parity tests vs recorded Go fixtures |
| P3 Write tools + governance | 10 write tools, READ_ONLY, annotations, audit log, HITL gate | READ_ONLY + approval tests green |
| P4 Ops | Docker, healthcheck, nexus-release, docs (README, ADRs) | image runs; side-by-side smoke vs Go server |
| P5 Cutover | side-by-side validation on live RC, deprecate Go server | clients switched; Go repo archived |

## 11. Risks & open questions (please annotate)

1. **SSE transport:** drop or keep? Go serves legacy SSE at `/`; MCP has deprecated it. (D9)
2. **READ_ONLY semantics:** design now adopts redmine's hybrid (hide by tag + call-time guard). Confirm this is acceptable as a behaviour change vs Go (which registered-and-errored). (§5.1)
3. **HITL default:** should `RCMCP_APPROVE_WRITES` default on for `delete_message`/`send_dm`, or stay opt-in?
4. **Response-envelope fidelity:** exact JSON parity vs normalising quirks (`null` arrays, error strings)?
5. **FastMCP version:** pin ≥3.0 as openproject-gt, or track latest 3.x?
6. **Rate limiting:** client-side token bucket in addition to honouring Retry-After?
7. ~~Metrics in v1 or defer to v1.1?~~ **Resolved by review: metrics ship in v1.** (§6)

## 12. Security review (Snickers)

Per review annotation 1, the Snickers scan of the adoption baseline **has been run** (2026-07-13, Trivy + gosec + govulncheck + Snyk CLI 1.1305.2 + snyk-agent-scan 0.5.12 + A1–A7 architectural review). Canonical report: [`rocketchat-mcp-go/2026-7-13 rocketchat-mcp-go-snickers-security-report.md`](../../../rocketchat-mcp-go/2026-7-13%20rocketchat-mcp-go-snickers-security-report.md); dispositions cross-referenced in [`docs/security/SNICKERS-REVIEW-2026-07-13.md`](../security/SNICKERS-REVIEW-2026-07-13.md). Result: **HIGH RISK** for the Go server as deployed (1 Critical, 3 High, 3 Medium, 5 Low, 3 Info) — findings and their dispositions in this design:

| Finding | Sev | Design control |
|---------|-----|----------------|
| S1 unauthenticated HTTP transport (`/mcp`, SSE, all interfaces) | CRITICAL | §5.6 bearer gateway, **default-on for HTTP mode** |
| S2 shared PAT identity, no attribution | HIGH | gateway principals + §5.4 audit events; per-user tokens deferred to v2 |
| S3 toxic flow: untrusted chat content + write/exfil tools | HIGH | §5.3 HITL gates on outward writes, READ_ONLY deployments, untrusted-content warning in server instructions |
| S4 container runs as root | HIGH | §9 non-root uid 10001 |
| S5 reachable stdlib vulns in Go binary (5: std/os symlink **High**, std/mime unbounded alloc **High**, net/textproto ×2 + crypto/x509 Medium) | HIGH | dependency-audit CI job (pip-audit/trivy on lockfile); pinned patched runtime; (interim: rebuild Go image ≥1.26.5) |
| S6 no URL scheme validation; SSRF guard host-only | MEDIUM | pydantic `HttpUrl` at startup; scheme+host+port guard |
| S7 unbounded count/offset pass-through | MEDIUM | §7 `Field(ge/le)` bounds + result cap |
| S8 `mark_as_read` bypasses READ_ONLY | MEDIUM | D7 reclassified as write |
| S9 unscrubbed error egress | LOW | §7 secret-scrub table |
| S10 no `ReadHeaderTimeout` → Slowloris DoS (gosec G112) | MEDIUM | ASGI server (uvicorn) request/header timeouts + connection limits configured in `app.py` |
| S11 unhandled errors in upload/shutdown/JSON paths (gosec G104) | LOW | typed client raises on non-2xx/parse failure; no swallowed returns; graceful-shutdown errors logged |
| I2 plaintext HTTP (TLS offload required) | INFO | TLS terminated at Traefik gateway; requirement documented in SETUP |
| I3 single upstream identity | INFO | see S2; documented permission-ceiling caveat |

- **Release gate (P4):** re-run the full scan (Snyk Agent Scan with token, Trivy on built image, pip-audit); unresolved high/critical findings block release.
- **Interim action on the live Go server (pre-cutover):** bind to localhost or front with the authenticated Traefik gateway; rebuild with Go ≥1.26.4 and `USER nonroot`; prefer `READ_ONLY=true`.
