"""Patience with SUSEP's site, which goes down and drops downloads halfway."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

import httpx
import structlog

log = structlog.get_logger(__name__)


class BadDownloadError(RuntimeError):
    """The site answered, but not with the file."""


def insist[T](what: str, attempt: Callable[[], T], waits: Sequence[int]) -> T:
    """Call ``attempt`` until it works, sleeping each of ``waits`` (seconds) in between."""
    left = iter(waits)
    while True:
        try:
            return attempt()
        except (httpx.HTTPError, BadDownloadError) as error:
            reason = f"{type(error).__name__}: {str(error).partition('\n')[0]}"
            wait = next(left, None)
            if wait is None:
                tries = len(waits) + 1
                raise RuntimeError(f"{what} failed {tries} times, at last with {reason}") from error
            log.warning("susep.retry", what=what, wait_s=wait, error=reason)
            time.sleep(wait)
