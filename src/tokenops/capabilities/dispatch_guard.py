"""Fail-closed guard against raw provider dispatch during strict ``tokenops_run`` scopes.

Lives in ``capabilities`` rather than ``framework`` because it governs ``tokenops_run`` and
``tokenops.providers`` (the standalone coding-agent plugins do not bundle either).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

__all__ = [
    "UngovernedDispatchError",
    "check_governed_dispatch",
    "clear_dispatch_guard",
    "governed_dispatch_scope",
    "is_strict_dispatch",
    "reset_governed_dispatch",
    "reset_strict_dispatch",
    "set_governed_dispatch",
    "set_strict_dispatch",
]

_strict_dispatch: ContextVar[bool] = ContextVar("tokenops_strict_dispatch", default=False)
_governed_dispatch: ContextVar[bool] = ContextVar("tokenops_governed_dispatch", default=False)


class UngovernedDispatchError(RuntimeError):
    """A raw provider call bypassed governed dispatch while ``strict=True``."""


def is_strict_dispatch() -> bool:
    """Return True when the active ``tokenops_run`` scope forbids ungoverned dispatch."""
    return _strict_dispatch.get()


def set_strict_dispatch(active: bool) -> Token[bool]:
    """Enable strict dispatch without letting a nested default weaken an outer strict scope."""
    return _strict_dispatch.set(active or _strict_dispatch.get())


def reset_strict_dispatch(token: Token[bool]) -> None:
    """Restore the strict-dispatch flag to its previous value."""
    _strict_dispatch.reset(token)


def set_governed_dispatch(active: bool) -> Token[bool]:
    """Mark whether the current call is inside a governed dispatch wrapper."""
    return _governed_dispatch.set(active)


def reset_governed_dispatch(token: Token[bool]) -> None:
    """Restore the governed-dispatch flag to its previous value."""
    _governed_dispatch.reset(token)


def clear_dispatch_guard() -> None:
    """Reset both guard contextvars (for tests)."""
    _strict_dispatch.set(False)
    _governed_dispatch.set(False)


@contextmanager
def governed_dispatch_scope() -> Iterator[None]:
    """Allow raw provider dispatch within this block after governance checks ran."""
    tok = _governed_dispatch.set(True)
    try:
        yield
    finally:
        _governed_dispatch.reset(tok)


def check_governed_dispatch(entry_point: str, *, wrapper: str = "wrap_complete") -> None:
    """Raise :class:`UngovernedDispatchError` if strict mode forbids this raw call."""
    if _strict_dispatch.get() and not _governed_dispatch.get():
        raise UngovernedDispatchError(
            f"tokenops.providers.{entry_point} called outside governed dispatch while "
            f"tokenops_run(..., strict=True) is active; route calls through {wrapper} "
            "or Chronicle wrap_llm, or pass strict=False for explicit ungoverned use"
        )
