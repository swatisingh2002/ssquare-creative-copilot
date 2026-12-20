"""Event loop selection for the async entry points.

psycopg's async driver cannot run on Windows' default ProactorEventLoop, so every entry point that
talks to PostgreSQL (server, migrations, indexer, evals, tests) runs on a SelectorEventLoop there.
Other platforms keep asyncio's default loop.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Coroutine
from typing import Any


def loop_factory() -> Callable[[], asyncio.AbstractEventLoop] | None:
    return asyncio.SelectorEventLoop if sys.platform == "win32" else None


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    """`asyncio.run` on a loop psycopg can use on every platform."""
    return asyncio.run(coro, loop_factory=loop_factory())
