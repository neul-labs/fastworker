"""Signal handler installation that also works on Windows."""

import asyncio
import logging
import signal
from typing import Any, Callable

logger = logging.getLogger(__name__)


def install_signal_handlers(
    loop: asyncio.AbstractEventLoop,
    handler: Callable[..., Any],
    signals: tuple[signal.Signals, ...] = (signal.SIGTERM, signal.SIGINT),
) -> None:
    """Install signal handlers, falling back to signal.signal on Windows.

    asyncio loops on Windows raise NotImplementedError from
    ``loop.add_signal_handler``. The fallback registers a plain
    ``signal.signal`` handler that schedules the callback on the loop.
    """
    for sig in signals:
        try:
            loop.add_signal_handler(sig, handler, sig)
        except (NotImplementedError, RuntimeError):
            def _fallback(signum, _frame, _sig=sig):
                loop.call_soon_threadsafe(handler, _sig)

            try:
                signal.signal(sig, _fallback)
            except ValueError:
                logger.debug("Could not install signal handler for %s", sig)
