"""One action on many items, a few of them at a time."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from itertools import batched
from typing import Final


#: How many threads one request takes at a time to read many tables. All requests share one pool of threads, which starts
#: its jobs in the order they came: a request that asked for one job per table would keep every other waiting for them all.
MOST_THREADS_AT_ONCE: Final = 4


async def in_waves[Item, Answer](items: Iterable[Item], act: Callable[[Item], Awaitable[Answer]], *, at_once: int = MOST_THREADS_AT_ONCE) -> list[Answer]:
    """What `act` answers for each item, in their order, at most `at_once` of them at a time.

    A failure is raised once the others of its wave have ended: a thread cannot be stopped, and the request would give up its
    turn over reads that still run. Only a cancelled request leaves them running, as when the server shuts down.
    """
    answers: list[Answer] = []
    for wave in batched(items, at_once, strict=False):
        for answer in await asyncio.gather(*map(act, wave), return_exceptions=True):
            if isinstance(answer, BaseException):
                raise answer
            answers.append(answer)
    return answers
