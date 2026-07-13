# Snickers Security Review: rocketchat-mcp-go

**Scan date:** 2026-07-13  
**Repository:** `/Users/gavintomlins/repos/personal/rocketchat-mcp-go`  
**Commit:** `1786aef` — v2.0: 28 tools, message grouping, compact mode, tests, CI (#2)  
**Scanner:** Snickers (Snyk Agent Security Scanner workflow)  
**Tools used:** Trivy 0.70.0, gosec (dev), govulncheck, Snyk CLI 1.1305.2, snyk-agent-scan 0.5.12, manual code review

---

## Executive Summary

`rocketchat-mcp-go` is a Go 1.23 MCP server that exposes 28 tools for Rocket.Chat. The codebase shows several positive security habits: credentials are read from environment variables, file downloads include SSRF protection, multipart filenames are escaped, and a `READ_ONLY` mode gates write operations. However, the **MCP server itself has no authentication or authorization**, meaning any client that can reach the network port can invoke all tools under the server's single Rocket.Chat identity. This is the dominant risk and should be addressed before production use.

| Severity | Count | Categories |
|----------|-------|------------|
| Critical | 1 | Unauthenticated MCP server / shared identity |
| High | 3 | Container runs as root; Go stdlib symlink attack (`std/os`); unbounded MIME allocation (`std/mime`) |
| Medium | 3 | Slowloris potential; Go stdlib vulns (`crypto/tls`, `net/textproto`, `crypto/x509`); log output neutralization (`net/textproto`) |
| Low | 5 | Unhandled errors in multipart/JSON/HTTP shutdown paths |
| Info | 3 | TLS offloading required; LLM-visible error surfaces; single upstream API key |

**Overall risk posture:** **HIGH** — fail Snickers default gate because of one Critical finding.

---

## Critical Findings

### C1 — Unauthenticated MCP server with shared Rocket.Chat identity

- **Severity:** Critical
- **Location:** `main.go:62-88`
- **Issue:** The server binds to `":" + port` (all interfaces) via `http.Server.ListenAndServe`. There is no API key, token, or session validation on incoming MCP requests. The Rocket.Chat credentials (`ROCKETCHAT_AUTH_TOKEN`, `ROCKETCHAT_USER_ID`) are loaded once at startup and used for every request. Any network-adjacent attacker or misconfigured proxy can send messages, read DMs, delete messages, or exfiltrate files as the server identity.
- **Impact:** Complete compromise of the Rocket.Chat account the server is configured with.
- **Remediation:**
  1. Add an API-key middleware that validates an `Authorization` header or query token before routing to `/mcp`.
  2. Document that the server should **never** be exposed to untrusted networks without such authentication.
  3. Consider supporting per-request user impersonation only if Rocket.Chat supports scoped tokens; otherwise treat the server as a privileged singleton and guard it accordingly.

---

## High Findings

### H1 — Dockerfile runs as root

- **Severity:** High
- **Location:** `Dockerfile`
- **Issue:** Trivy misconfiguration `DS-0002` flags the final `gcr.io/distroless/static-debian12` stage because it does not include a `USER` directive. While distroless/static images run a non-root user by default in practice, the Dockerfile does not make this explicit and could regress if the base image changes.
- **Impact:** Container escape / privilege escalation risk.
- **Remediation:** Add `USER nonroot:nonroot` (or the numeric UID/GID used by the distroless image, e.g. `USER 65532:65532`) to the final stage.

---

## Medium Findings

### M1 — Potential Slowloris on HTTP server

- **Severity:** Medium
- **Location:** `main.go:76`
- **Issue:** `gosec G112` reports `http.Server` is created without `ReadHeaderTimeout`.
- **Impact:** A malicious client can keep connections open slowly, exhausting server resources.
- **Remediation:** Set `ReadHeaderTimeout` (e.g. `10 * time.Second`) and consider `ReadTimeout`/`IdleTimeout`.

### M2 — Go standard-library vulnerabilities

- **Severity:** Medium / High
- **Location:** Standard library in the local Go toolchain (`go1.26.3`)
- **Issues:**
  - `GO-2026-5856` / `SNYK-GOLANG-STDNETTEXTPROTO-17135843` — Improper output neutralization for logs in `net/textproto`; fixed in Go `1.25.11` and `1.26.4`.
  - `GO-2026-5039` — Arbitrary inputs included in errors without escaping in `net/textproto`; fixed in `go1.26.4`.
  - `GO-2026-5037` — Inefficient candidate hostname parsing in `crypto/x509`; fixed in `go1.26.4`.
  - `SNYK-GOLANG-STDOS-17905377` — Symlink attack in `std/os`; fixed in Go `1.25.12`, `1.26.5`, `1.27.0-rc.2`.
  - `SNYK-GOLANG-STDMIME-17135844` — Allocation of resources without limits or throttling in `std/mime`; fixed in Go `1.25.11`, `1.26.4`.
- **Impact:** Information leak, potential DoS via certificate parsing, log injection, symlink race conditions, and unbounded MIME parsing.
- **Remediation:** Update the local Go toolchain and CI image to Go 1.26.5 or newer. Update `go.mod` directive to `go 1.26` if the project adopts the newer toolchain.

---

## Low Findings

### L1 — Unhandled errors

- **Severity:** Low
- **Location:** `main.go:84`, `211`, `213`, `215`, `234`
- **Issue:** `gosec G104` flags several ignored return values:
  - `srv.Shutdown(ctx)` in the signal handler.
  - `part.Write(fileData)`, `writer.WriteField(...)`, `writer.Close()` in `rcUpload`.
  - `json.Unmarshal(raw, &result)` in `rcUpload`.
- **Impact:** Silent failures during multipart upload or graceful shutdown; malformed responses could be returned as success.
- **Remediation:** Check and propagate these errors. For `json.Unmarshal`, return an explicit error instead of returning `result` on failure.

---

## Informational / Architectural Observations

### I1 — LLM-visible error surfaces

- **Location:** 37 occurrences of `fail(err.Error())` across `main.go`
- **Observation:** Upstream Rocket.Chat errors and HTTP status details are passed verbatim back to the LLM via tool results. While no malicious instructions were found in tool descriptions, verbose error messages can leak internal paths or be used as a side-channel.
- **Recommendation:** Sanitize or classify errors before returning them to the LLM. Return generic messages for client-facing failures and log detailed errors server-side.

### I2 — No TLS termination

- **Location:** `main.go:76-87`
- **Observation:** The server uses plain HTTP. The README examples show `http://localhost:9886/mcp`.
- **Recommendation:** This is acceptable only when a reverse proxy (Traefik, nginx, Caddy) provides TLS. Document this requirement explicitly and consider adding a `--tls-cert`/`--tls-key` option for direct deployments.

### I3 — Single upstream API key

- **Location:** `main.go:54-57`
- **Observation:** One `ROCKETCHAT_AUTH_TOKEN` is used for all MCP clients. This breaks audit attribution and gives every MCP client the same permission ceiling.
- **Recommendation:** Document this limitation. If per-user access is required, route authentication through to Rocket.Chat rather than sharing a server token.

---

## Positive Security Controls

| Control | Evidence |
|---------|----------|
| No hardcoded secrets | `grep`/`rg` found no embedded tokens or passwords |
| Credentials from environment | `main.go:49-58` |
| SSRF protection on file downloads | `main.go:161-168` validates `parsed.Host == baseParsed.Host` |
| File download size cap | `main.go:154`, `187-192` — 25 MB limit |
| Filename escaping in multipart | `main.go:201-203` escapes `"` and `\` |
| Read-only mode for write tools | `main.go:675-680` gates send/edit/delete/pin/react/upload |
| Distroless final image | `Dockerfile:8` reduces attack surface |
| HTTP client timeout | `main.go:36` — 30 seconds |

---

## Tool Availability Provenance

| Tool | Version | Status |
|------|---------|--------|
| Trivy | 0.70.0 | Available |
| gosec | dev | Installed ad-hoc from `~/go/bin` |
| govulncheck | latest | Installed ad-hoc from `~/go/bin` |
| Snyk CLI | 1.1305.2 | Available via Authpheus `SNYK_TOKEN` |
| snyk-agent-scan | 0.5.12 | Available via `uvx` |

### Snyk scan results

- **`snyk test`** (dependency scan): Found **3 issues** across **7 vulnerable paths** in the Go standard library.
  - High: `SNYK-GOLANG-STDOS-17905377` — Symlink Attack in `std/os`.
  - High: `SNYK-GOLANG-STDMIME-17135844` — Allocation of Resources Without Limits or Throttling in `std/mime`.
  - Medium: `SNYK-GOLANG-STDNETTEXTPROTO-17135843` — Improper Output Neutralization for Logs in `net/textproto`.
- **`snyk code test`** (SAST): Could not run — Snyk Code is not enabled for the current Snyk organization.
- **`snyk-agent-scan scan_workspace .`**: Reported `[X003 info]: File or folder not found no mcp servers or skills found`. This is expected because this repository is the **MCP server source code**, not a client-side MCP configuration file (e.g. `~/.claude/config.json` or `~/.vscode/mcp.json`). The Snyk-specific issue codes (E001–E004, TF001, etc.) were therefore assessed manually against the tool definitions in `main.go`. No prompt-injection, tool-shadowing, tool-poisoning, or toxic-flow patterns were identified.

---

## Recommended Remediation Priority

1. **Critical:** Add authentication middleware to the MCP HTTP/SSE endpoints (C1).
2. **High:** Add an explicit non-root `USER` directive to the Dockerfile (H1).
3. **Medium:** Set `ReadHeaderTimeout` on the HTTP server (M1).
4. **Medium/High:** Update Go toolchain to 1.26.5+ to resolve the `std/os`, `std/mime`, and `net/textproto` findings from `snyk test` and `govulncheck` (M2).
5. **Low:** Handle ignored errors in multipart upload and shutdown paths (L1).
6. **Info:** Sanitize error messages returned to the LLM and document TLS/reverse-proxy requirements.

---

*Report generated by Snickers (Snyk Agent Security Scanner workflow).*
