"""Reuse parsed result files instead of re-parsing them on the UI thread.

Search outputs reach hundreds of MB; ``json.loads`` holds the GIL for its whole
duration, so neither a worker thread nor repetition is affordable. The three
local families share one rankings file, and a history comparison needs the
current revision that is usually already on screen: both become cache hits.

An entry is keyed by the resolved file, its size and its modification time, so
a newly written output is always re-read. Payloads are treated as read-only by
every consumer (rows are shallow-copied before display).
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from uma_legacy_linker.output_history import (
    OutputProvenance,
    output_revision_path,
    read_json_output_revision,
)

# Budget in bytes of JSON on disk; parsed objects take roughly 3-4x more RAM.
# The newest entry is always kept, even above budget.
DEFAULT_BUDGET_BYTES = 450 * 2**20

_Key = tuple[str, int, int]


class OutputCache:
    def __init__(self, budget_bytes: int = DEFAULT_BUDGET_BYTES) -> None:
        self.budget_bytes = budget_bytes
        self._entries: OrderedDict[_Key, tuple[dict[str, Any], OutputProvenance]] = (
            OrderedDict()
        )
        self._sizes: dict[_Key, int] = {}

    def read(
        self,
        path: str | Path,
        revision_key: str,
    ) -> tuple[dict[str, Any], OutputProvenance]:
        revision_path = output_revision_path(path, revision_key)
        stat = revision_path.stat()
        key = (str(revision_path.resolve()), stat.st_size, stat.st_mtime_ns)
        cached = self._entries.get(key)
        if cached is not None:
            self._entries.move_to_end(key)
            return cached
        # Drop stale generations of the same file before parsing the new one,
        # so two copies never coexist at peak memory.
        for stale in [k for k in self._entries if k[0] == key[0]]:
            self._forget(stale)
        value = read_json_output_revision(path, revision_key)
        self._entries[key] = value
        self._sizes[key] = stat.st_size
        self._evict()
        return value

    def clear(self) -> None:
        self._entries.clear()
        self._sizes.clear()

    def __len__(self) -> int:
        return len(self._entries)

    def _forget(self, key: _Key) -> None:
        self._entries.pop(key, None)
        self._sizes.pop(key, None)

    def _evict(self) -> None:
        while len(self._entries) > 1 and sum(self._sizes.values()) > self.budget_bytes:
            oldest = next(iter(self._entries))
            self._forget(oldest)


@contextmanager
def busy_cursor(before_block: Callable[[], None] | None = None) -> Iterator[None]:
    """Show a wait cursor around a blocking UI-thread load.

    ``before_block`` may update and repaint a status label: it runs after the
    cursor is set, while the event loop can still not process anything.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        if before_block is not None:
            before_block()
        yield
    finally:
        QApplication.restoreOverrideCursor()
