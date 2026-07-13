# ADR 0002 — Per-principal upstream identity (multi-tenant)

**Status:** Accepted (opt-in, first cut) — 2026-07-13
**Work package:** OP#9818 (EPIC OP#9810)
**Relates to:** Snickers finding S2 (shared identity), ADR 0001 §2 (AI governance)

## Context

The server authenticates to Rocket.Chat with a single shared Personal Access
Token (the `helpdesk` service account). Every caller therefore acts as that one
identity: audit trails cannot attribute actions to the real caller, and all
gateway principals share one Rocket.Chat permission ceiling. This is Snickers
finding **S2 (High)**.

The HTTP gateway (ADR 0001 §2 / config `RCMCP_GATEWAY_TOKENS`) already resolves
a **principal** from the caller's bearer token. What was missing was a way to
carry that principal down to the upstream HTTP call and use per-principal
credentials.

## Decision

Introduce an **opt-in** per-principal upstream identity, off by default:

1. **Config** — `RCMCP_PRINCIPAL_TOKENS` maps a principal to its own Rocket.Chat
   `userId:authToken` (`principal=userId:token,principal2=...`).
   `Settings.credentials_for(principal)` resolves it, returning `None` (use the
   default account) when unset or unmapped.
2. **Context binding** — `identity.py` holds a `ContextVar` for the current
   principal. The gateway middleware binds it for the duration of each HTTP
   request and resets it afterwards. stdio has no gateway, so the default
   account is always used there.
3. **Client override** — `RocketChatClient._auth_override()` reads the bound
   principal and, when mapped, overrides the `X-Auth-Token` / `X-User-Id`
   headers per request (GET/POST/upload/download). Unmapped principals fall back
   to the default account. Tokens are never logged (the existing secret-scrub
   processor and WARNING-level httpx logging still apply).

## Consequences

**Positive:** actions become attributable to the real caller when the map is
configured; each principal is bounded by its own Rocket.Chat permissions;
backward compatible (no map → unchanged single-account behaviour); the mechanism
is reusable by any future face.

**Negative / limits:** credentials live in an env var (as with the default
token) — a secrets manager is a later improvement. The map is static; dynamic
principal onboarding is out of scope. Contextvar propagation through Starlette's
`BaseHTTPMiddleware` must be validated end-to-end on the live HTTP transport as
part of rollout (unit tests prove the client override given a bound principal).

## Alternatives considered

- **Per-request token in the tool call** — rejected: leaks auth into the model-
  visible surface.
- **A client instance per principal** — heavier (connection pools per tenant);
  the header-override approach reuses the single pooled client.
- **OAuth token exchange** — the correct long-term design, but out of scope for
  this first cut; this ADR leaves the seam open.
