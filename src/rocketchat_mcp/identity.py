"""Context-scoped caller identity for multi-tenant upstream auth (OP#9818).

The HTTP gateway resolves a *principal* from the bearer token and binds it here
for the duration of the request. The Rocket.Chat client consults it to select
per-principal upstream credentials when configured, so actions are attributable
to the real caller instead of a single shared account (Snickers S2).

Opt-in: with no ``RCMCP_PRINCIPAL_TOKENS`` mapping the default account is used
and this module is a no-op.
"""

from __future__ import annotations

from contextvars import ContextVar

_current_principal: ContextVar[str | None] = ContextVar("rcmcp_principal", default=None)


def set_principal(principal: str | None) -> object:
    """Bind the current principal; returns a token for :func:`reset_principal`."""
    return _current_principal.set(principal)


def reset_principal(token: object) -> None:
    _current_principal.reset(token)  # type: ignore[arg-type]


def get_principal() -> str | None:
    return _current_principal.get()
