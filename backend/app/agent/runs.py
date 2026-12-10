"""Answers that run on the server independently of the browser.

Each turn runs in its own thread and records its events (status, token, reset, done, error).
A browser follows a run by reading those events from the start; if the page is reloaded or
closed, the run carries on and is saved, and a reopened page can follow it again.
One run at a time per chat; different chats run in parallel.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

log = logging.getLogger(__name__)

Event = tuple[str, dict[str, Any]]

# how long a reader waits for the next event before yielding a keep-alive (None)
KEEPALIVE_S = 15.0


class ChatBusy(Exception):
    """The chat is already answering a message."""


class Run:
    def __init__(self, conversation_id: str, question: str) -> None:
        self.conversation_id = conversation_id
        self.question = question
        self.started_at = time.time()
        self.events: list[Event] = []
        self.finished = False
        self.stop_requested = False
        self._cond = threading.Condition()

    def push(self, event: str, data: dict[str, Any]) -> None:
        with self._cond:
            self.events.append((event, data))
            self._cond.notify_all()

    def finish(self) -> None:
        with self._cond:
            self.finished = True
            self._cond.notify_all()

    def stop(self) -> None:
        self.stop_requested = True

    def follow(self, keepalive: float = KEEPALIVE_S) -> Iterator[Event | None]:
        """Every event from the start, then new ones as they come, until the run ends.
        Yields None after `keepalive` seconds without news (lets the server notice a
        reader that has gone away)."""
        i = 0
        while True:
            with self._cond:
                if i >= len(self.events) and not self.finished:
                    self._cond.wait(keepalive)
                batch = self.events[i:]
                i += len(batch)
                over = self.finished and i >= len(self.events)
            if not batch and not over:
                yield None
            yield from batch
            if over:
                return


_runs: dict[str, Run] = {}
_lock = threading.Lock()


def get_run(conversation_id: str) -> Run | None:
    with _lock:
        return _runs.get(conversation_id)


def is_running(conversation_id: str) -> bool:
    return get_run(conversation_id) is not None


def reserve(conversation_id: str, question: str) -> Run:
    """Claim the chat for a new run (ChatBusy if it is already answering)."""
    with _lock:
        if conversation_id in _runs:
            raise ChatBusy(conversation_id)
        run = _runs[conversation_id] = Run(conversation_id, question)
        return run


def release(run: Run) -> None:
    with _lock:
        if _runs.get(run.conversation_id) is run:
            del _runs[run.conversation_id]


def start(run: Run, produce: Callable[[Run], Iterator[Event]],
          on_error: Callable[[Exception], str], on_end: Callable[[], None] | None = None) -> None:
    """Run `produce(run)` in a background thread, recording every event it yields.
    The final done/error event is published after the chat is released, so a reader that
    refetches the chat on `done` sees it saved and no longer answering."""

    def work() -> None:
        final: Event | None = None  # done/error: published last, once the chat is free again
        try:
            for event, data in produce(run):
                if event in ("done", "error"):
                    final = (event, data)
                else:
                    run.push(event, data)
        except Exception as exc:  # never leave a reader waiting
            log.exception("run failed for %s", run.conversation_id)
            final = ("error", {"message": on_error(exc)})
        finally:
            try:
                if on_end:
                    on_end()
            except Exception:
                log.exception("after-run step failed for %s", run.conversation_id)
            release(run)
            if final is None:
                final = ("error", {"message": "The answer stopped unexpectedly."})
            run.push(*final)
            run.finish()

    threading.Thread(target=work, name=f"turn-{run.conversation_id[:8]}", daemon=True).start()
