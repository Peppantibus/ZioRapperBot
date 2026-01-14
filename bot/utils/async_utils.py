from __future__ import annotations

import asyncio
from typing import Callable, Iterable, TypeVar


T = TypeVar("T")


async def run_blocking(
    func: Callable[[], T],
    timeout: float,
    retries: int,
    backoff: float = 1.0,
    retry_exceptions: Iterable[type[BaseException]] = (Exception,),
) -> T:
    """Run blocking work in a thread with timeout and retries."""

    last_exc: BaseException | None = None
    for attempt in range(retries + 1):
        try:
            return await asyncio.wait_for(asyncio.to_thread(func), timeout=timeout)
        except tuple(retry_exceptions) as exc:
            last_exc = exc
            if attempt >= retries:
                break
            await asyncio.sleep(backoff * (2**attempt))

    if last_exc:
        raise last_exc
    raise RuntimeError("run_blocking failed without an exception")
