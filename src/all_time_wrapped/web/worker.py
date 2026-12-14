"""Runs all browser automation in one dedicated thread with its own event loop.

Playwright objects must stay on the loop that created them, and on Windows Playwright
needs a Proactor event loop, which the web server's loop may not be. One worker thread
avoids both problems.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import sys
import threading
from typing import Any, Coroutine


class BrowserWorker:
    def __init__(self) -> None:
        if sys.platform == "win32":
            self.loop: asyncio.AbstractEventLoop = asyncio.ProactorEventLoop()  # type: ignore[attr-defined]
        else:
            self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="browser-worker", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro: Coroutine[Any, Any, Any]) -> concurrent.futures.Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def run_sync(self, coro: Coroutine[Any, Any, Any], timeout: float | None = None) -> Any:
        return self.submit(coro).result(timeout)

    def stop(self) -> None:
        async def _shutdown() -> None:
            tasks = [t for t in asyncio.all_tasks(self.loop) if t is not asyncio.current_task()]
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.loop.stop()

        asyncio.run_coroutine_threadsafe(_shutdown(), self.loop)
        self._thread.join(timeout=5)
