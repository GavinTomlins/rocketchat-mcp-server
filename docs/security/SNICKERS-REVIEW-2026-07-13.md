# Snickers Security Review — rocketchat-mcp-go (adoption baseline)

**Scan date:** 2026-07-13
**Target:** `~/repos/personal/rocketchat-mcp-go` (28-tool MCP server being adopted into `rocketchat-mcp-fastmcp`)
**Tools:** Trivy (fs/misconfig), gosec, govulncheck, Snyk CLI 1.1305.2, snyk-agent-scan 0.5.12, manual architectural review (Snickers A1–A7 protocol).
**Canonical baseline report:** `rocketchat-mcp-go/2026-7-13 rocketchat-mcp-go-snickers-security-report.md` (commit `1786aef`) — this file cross-references it and maps every finding to a rewrite control. Totals reconciled to the updated report: **1 Critical, 3 High, 3 Medium, 5 Low, 3 Info**.

**Snyk scan note:** `snyk-agent-scan scan_workspace` found no MCP config files (expected — this repo is MCP *server source*, not a client config), so E001–E004/TF001 codes were assessed manually: no prompt-injection, tool-shadowing, tool-poisoning, or automated toxic-flow patterns found in the tool definitions. `snyk test` surfaced 3 Go stdlib issues across 7 vulnerable paths (see S5). The S3 lethal-trifecta entry below is a design-level risk of the tool *capabilities*, not an automated scanner finding.

## Findings

| ID | Sev | Finding | Evidence | Disposition in fastmcp rewrite |
|----|-----|---------|----------|-------------------------------|
| S1 (A1) | **CRITICAL** | **No authentication on the HTTP transport.** `/mcp` (Streamable HTTP) and `/` (SSE) are served on `:$MCP_PORT` on all interfaces with no auth middleware; anyone with network reach can drive every tool with the server's Rocket.Chat token. | `main.go:60-90` — bare `http.ServeMux`, no auth check anywhere | **Fixed by design §5.6:** bearer-token→principal gateway (constant-time compare), health paths exempt. Must be default-on for HTTP mode. |
| S2 (A2) | **HIGH** | **Shared identity.** One global PAT (`ROCKETCHAT_AUTH_TOKEN`/`USER_ID`) for all clients — audit attribution impossible, every caller has the token owner's full permission ceiling. | `main.go:33-34, 57` | Partially mitigated: gateway principals + audit events give attribution per client. Per-user upstream tokens remain a v2 option (multi-tenant). Document the single-identity ceiling in README. |
| S3 (TF001) | **HIGH** | **Toxic flow — lethal trifecta.** Server combines (a) untrusted content ingestion (channel messages/DMs readable by tools), (b) private data access, (c) outbound channels (`send_message`, `send_dm`, `send_file`, `download_file`). A prompt-injection payload in any chat message can steer an agent to exfiltrate via a write tool. | inherent to tool set | Mitigations in design: HITL approval gate on outward writes (§5.3), READ_ONLY deployments for ingestion-only use, server instructions warning that message content is untrusted data, audit trail (§5.4). Residual risk documented. |
| S4 | **HIGH** | **Container runs as root.** Distroless `static-debian12` default user is root; no `USER` directive (Trivy DS-0002). | `Dockerfile` | Fixed by design §9: non-root uid 10001; Podman rootless-friendly. |
| S5 | **HIGH** | **Reachable stdlib vulnerabilities in shipped binary (5 total).** `snyk test` + govulncheck: **High** `SNYK-GOLANG-STDOS-17905377` (symlink attack, std/os), **High** `SNYK-GOLANG-STDMIME-17135844` (unbounded MIME allocation, std/mime); **Medium** `SNYK-GOLANG-STDNETTEXTPROTO-17135843` (log output neutralization), GO-2026-5039 (net/textproto error escaping), GO-2026-5037 (crypto/x509 hostname parsing). Fixed in Go 1.26.5. | `snyk test` (3 issues / 7 paths) + govulncheck | Go repo: rebuild with Go ≥1.26.5. Rewrite: dependency-audit CI job (uv lock + pip-audit/trivy) per ADR 0001 §17. |
| S6 (A6) | MEDIUM | **No URL scheme validation.** `ROCKETCHAT_URL` only gets `TrimRight("/")`; SSRF guard on `download_file` compares host only — an http:// URL on the same host would send auth headers in plaintext. | `main.go:54, 161-165` | Rewrite: pydantic `HttpUrl` validation at startup; download guard checks scheme+host+port equality. |
| S7 (A4) | MEDIUM | **Unbounded `count`/`offset` pass-through.** No upper bound on list parameters (`count=100000` forwarded verbatim); token-overflow and upstream-load risk. 25 MB download cap is good. | `main.go:656` `paging()` | Rewrite: `Field(ge=1, le=…)` boundary validation + default result cap (§7). |
| S8 | MEDIUM | **Governance gap: `mark_as_read` mutates state but bypasses `READ_ONLY`.** | `main.go` writeGuard usage | Fixed by design D7: reclassified as a write tool. |
| S9 (A3/I1) | LOW | **Upstream error text/endpoints echoed to the model.** 37× `fail(err.Error())` pass RC errors + endpoint paths verbatim to the LLM; no scrubbing layer. | `rcRequest`, main.go (37 sites) | Rewrite: central error translator + secret-scrub table before egress (§7). |
| **S10 (M1)** | MEDIUM | **Slowloris — no `ReadHeaderTimeout`** on the `http.Server` (gosec G112). Slow clients can hold connections and exhaust resources. | `main.go:76` | Rewrite: ASGI server (uvicorn) header/read/idle timeouts + connection limits set in `app.py`. |
| **S11 (L1)** | LOW | **Unhandled errors** in `srv.Shutdown`, `part.Write`, `writer.WriteField/Close`, and `json.Unmarshal` in `rcUpload` (gosec G104) — malformed upload responses can look like success. | `main.go:84,211,213,215,234` | Rewrite: typed client raises on non-2xx/parse failure; no swallowed returns; shutdown errors logged. |
| I2 | INFO | **Plaintext HTTP** — server is HTTP-only; TLS must be offloaded to a reverse proxy. | `main.go:76-87` | TLS terminated at Traefik gateway; documented as a deployment requirement in SETUP. |
| I3 | INFO | **Single upstream API key** for all clients (see S2). | `main.go:54-57` | Gateway principals + audit; per-user tokens deferred to v2; caveat documented. |
| A5/A7 | — | Constant-time comparison n/a (no server-side keys today — becomes relevant with S1 fix); no legacy/dead files. | — | Gateway uses `hmac.compare_digest` (§5.6). |

**Positive controls confirmed** (keep in rewrite): no hardcoded secrets, env-var credentials, SSRF host check + 25 MB cap on downloads, multipart filename escaping, READ_ONLY write gating, 30s HTTP client timeout, minimal (distroless) base image.

## Risk posture (Go server as deployed today)

**HIGH RISK** (1 Critical, 3 High, 3 Medium, 5 Low, 3 Info) — gate thresholds: 1 critical (S1) *and* ≥3 high (S2, S3, S4, S5) both fail the default compliance gate. The unauthenticated network-exposed transport combined with the shared PAT is the dominant risk; if the port is reachable beyond localhost, treat as exposed credentials. The two new stdlib Highs (std/os symlink, std/mime unbounded allocation) are resolved simply by rebuilding on Go ≥1.26.5.

### Immediate recommendations for the existing Go deployment (pre-cutover)
1. Bind `MCP_PORT` to localhost or place behind the Traefik gateway with auth + TLS (Agent Bureau `bureau-mcp` already fronts services) — closes S1 and I2.
2. Rebuild the image with Go ≥1.26.5 (S5/M2, covers the crypto/tls ECH leak too) and a `USER 65532:65532` directive (S4).
3. Set `ReadHeaderTimeout` (~10s) on the `http.Server` (S10) — a one-line change.
4. Set `READ_ONLY=true` anywhere write tools aren't required (noting S8's gap for mark_as_read).

## Rewrite gate

All findings map to design controls (column 4). **P4 release gate:** re-run this review (including Snyk Agent Scan with `SNYK_TOKEN`, Trivy on the built image, pip-audit) — unresolved high/critical findings block release, per ADR 0001 §17.
