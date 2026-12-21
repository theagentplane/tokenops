"""Raw, ungoverned provider transports.

Prefer routing calls through :func:`tokenops.capabilities.wrap_complete` or
:func:`tokenops.capabilities.wrap_stream` (passing ``complete`` / ``stream_complete``
as the dispatch callable). Direct calls raise
:class:`~tokenops.capabilities.dispatch_guard.UngovernedDispatchError` when
``tokenops_run(..., strict=True)`` is active.
"""

from tokenops.providers.factory import complete, stream_complete
from tokenops.providers.types import ModelResponse

__all__ = ["complete", "stream_complete", "ModelResponse"]
