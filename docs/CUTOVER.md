# Cutover runbook — rocketchat-mcp-go → rocketchat-mcp-server

Migrate from the Go server (`rocketchat-mcp-go`) to this FastMCP server, then
retire the Go implementation. Steps marked **[human]** require an operator
decision or admin access and are not performed automatically.

## 0. Tool parity (verified 2026-07-13)

Both servers expose the **same 28 tools** with the same names and response
envelopes:

```
add_reaction, delete_message, download_file, edit_message, get_channel_digest,
get_channel_info, get_channel_members, get_channel_messages, get_mentions,
get_message_context, get_pinned_messages, get_thread_messages,
get_unread_channels, get_user_info, list_channels, list_dms, list_groups,
list_joined_channels, list_room_files, list_users, mark_as_read, pin_message,
reply_to_thread, search_messages, send_dm, send_file, send_message, unpin_message
```

Behavioural improvements over the Go server: `mark_as_read` is a guarded write;
display-name / discussion resolution; per-principal identity; structured
logging, `/metrics`, `/readyz`, gateway auth. Envelopes remain drop-in
compatible.

## 1. Deploy side by side

1. Build the image: `docker build -t rocketchat-mcp-fastmcp:rc .`
2. Run on a **distinct port** from the Go server, gateway-guarded and bound to
   localhost (or behind Traefik):
   ```bash
   docker run -d --name rc-mcp-fastmcp -p 127.0.0.1:8012:8000 \
     --env-file .env rocketchat-mcp-fastmcp:rc
   ```
3. Confirm health: `/healthz` = 200, `/readyz` = 200 (reaches Rocket.Chat).

## 2. Validate against the live instance

- `pytest -m live` against a dedicated test channel (see README). Expect green
  (pin/react may skip if the account lacks permission).
- Spot-check reads (`get_channel_messages`, `get_channel_digest`) and a
  send→edit→delete cycle on the test channel.
- Compare a few tool outputs against the Go server for envelope parity.

## 3. Switch clients **[human]**

- Repoint each MCP client from the Go endpoint to the FastMCP one:
  - HTTP: `http://<host>:8012/mcp` with `Authorization: Bearer <gateway token>`.
  - stdio: `rocketchat-mcp --mode stdio`.
- Roll clients over incrementally; keep the Go server running as fallback.

## 4. Soak

- Watch structured logs and `/metrics` (per-tool counters, error rate, latency)
  for a soak period under real traffic. Investigate any error-rate change.

## 5. Decommission the Go server **[human]**

Only after clients are migrated and the soak is clean:

- Stop and remove the Go container/service.
- Archive the `rocketchat-mcp-go` repository (GitHub archive / GitLab archive) —
  **an operator decision; do not archive automatically.**
- Update any docs, dashboards, and links to point at `rocketchat-mcp-server`.
- Mark EPIC OP#9810 P5 complete.

## Rollback

If problems appear during switch or soak, repoint clients back to the Go
endpoint (kept running through step 4) and triage before retrying.
