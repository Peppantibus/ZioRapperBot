from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from typing import Callable, Iterable, TypeVar


logger = logging.getLogger(__name__)

T = TypeVar("T")

# Dedicated executor for yt-dlp operations to avoid starving the default executor.
# This prevents audio send operations from being blocked by yt-dlp extraction.
_ytdl_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=3, thread_name_prefix="ytdl"
)


async def run_blocking(
    func: Callable[[], T],
    timeout: float,
    retries: int,
    backoff: float = 1.0,
    retry_exceptions: Iterable[type[BaseException]] = (Exception,),
    use_dedicated_executor: bool = True,
) -> T:
    """Run blocking work in a thread with timeout and retries.

    Args:
        func: The blocking function to run.
        timeout: Maximum time to wait for the function to complete.
        retries: Number of retry attempts on failure.
        backoff: Base backoff time between retries (exponential).
        retry_exceptions: Exception types that trigger a retry.
        use_dedicated_executor: If True, use the dedicated yt-dlp executor
            to avoid starving the default executor.

    Returns:
        The result of the blocking function.

    Raises:
        The last exception if all retries fail.
    """
    loop = asyncio.get_running_loop()
    last_exc: BaseException | None = None

    for attempt in range(retries + 1):
        try:
            if use_dedicated_executor:
                future = loop.run_in_executor(_ytdl_executor, func)
            else:
                future = loop.run_in_executor(None, func)

            return await asyncio.wait_for(future, timeout=timeout)
        except tuple(retry_exceptions) as exc:
            last_exc = exc
            if attempt >= retries:
                break
            wait_time = backoff * (2 ** attempt)
            logger.debug(
                "run_blocking attempt %d failed, retrying in %.1fs: %s",
                attempt + 1,
                wait_time,
                exc,
            )
            await asyncio.sleep(wait_time)

    if last_exc:
        raise last_exc
    raise RuntimeError("run_blocking failed without an exception")


def get_executor_stats() -> dict[str, int]:
    """Get statistics about the dedicated executor for debugging."""
    return {
        "max_workers": _ytdl_executor._max_workers,
        "queue_size": _ytdl_executor._work_queue.qsize(),
        "threads_active": len(_ytdl_executor._threads),
    }

