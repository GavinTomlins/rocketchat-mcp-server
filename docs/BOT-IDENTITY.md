# Bot identity

How posted messages are attributed, and how to give the server a first-class
"AgentBureau" identity.

## Two approaches

### 1. Message alias (zero-admin, implemented)

The server authenticates as one Rocket.Chat account and sets a per-message
**alias** so posts *display* a custom name. Configure in the environment:

```bash
RCMCP_BOT_ALIAS=AgentBureau
RCMCP_BOT_EMOJI=:memo:          # optional avatar (emoji shortname)
RCMCP_BOT_AVATAR_URL=           # optional avatar image URL (overrides emoji)
```

Applied to `send_message`, `send_dm`, and `reply_to_thread`.

**Trade-off:** the message *display name* becomes "AgentBureau", but the
underlying author, permissions, membership, and audit attribution remain the
configured account (e.g. `helpdesk`). Good enough for a labelled bot; not a
distinct identity.

### 2. Dedicated bot account (recommended for a first-class identity)

Give the server its own Rocket.Chat account with its own avatar, permissions,
and audit trail. **Account creation is a Rocket.Chat admin action — it is not
performed by this server.**

Admin steps in Rocket.Chat:

1. **Admin → Users → New user**: username `AgentBureau`, set a name and avatar,
   mark it a bot if your policy uses the `bot` role.
2. Grant the minimum roles needed (typically `user`; add `bot` for `alias`
   support if required by your instance).
3. Add the account to the channels/discussions it must post to.
4. **My Account → Personal Access Tokens** (while logged in as AgentBureau, or
   via admin impersonation): create a token; record the **token** and the
   **user id** shown once.

Then point the server at it:

```bash
ROCKETCHAT_AUTH_TOKEN=<AgentBureau token>
ROCKETCHAT_USER_ID=<AgentBureau user id>
# alias no longer needed since the account name is already AgentBureau:
RCMCP_BOT_ALIAS=
```

Restart the server. Messages now post as a first-class AgentBureau identity with
its own avatar and correct audit attribution.

## Token rotation

Tokens live in the environment / `.env` (never committed — `.env` is gitignored).
To rotate: create a new PAT for the account, update `ROCKETCHAT_AUTH_TOKEN`,
restart, then revoke the old token in Rocket.Chat. A secrets manager is a
recommended later improvement over plain env vars.

## Multi-tenant note

If different callers should act as themselves rather than one bot, see
[ADR 0002 — Per-principal upstream identity](adr/0002-per-principal-upstream-identity.md)
and `RCMCP_PRINCIPAL_TOKENS`.
