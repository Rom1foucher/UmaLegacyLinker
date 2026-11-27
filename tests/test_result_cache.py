from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from uma_legacy_linker.output_history import (
    CURRENT_REVISION,
    PREVIOUS_REVISION,
    write_json_with_history,
)

try:
    from ui_qt import result_cache
except ImportError:  # pragma: no cover - PySide6 missing
    result_cache = None  # type: ignore[assignment]


@unittest.skipIf(result_cache is None, "PySide6 is not installed")
class OutputCacheTests(unittest.TestCase):
    def _counting_cache(self, budget: int = 10**9):
        cache = result_cache.OutputCache(budget_bytes=budget)
        reader = mock.Mock(wraps=result_cache.read_json_output_revision)
        patcher = mock.patch.object(result_cache, "read_json_output_revision", reader)
        patcher.start()
        self.addCleanup(patcher.stop)
        return cache, reader

    def test_same_revision_is_parsed_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "rankings.json"
            write_json_with_history(path, {"results": [1]})
            cache, reader = self._counting_cache()

            first = cache.read(path, CURRENT_REVISION)
            second = cache.read(path, CURRENT_REVISION)

            self.assertIs(first, second)
            self.assertEqual(reader.call_count, 1)

    def test_rewritten_output_is_read_again(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "rankings.json"
            write_json_with_history(path, {"generation": 1})
            cache, reader = self._counting_cache()
            cache.read(path, CURRENT_REVISION)

            write_json_with_history(path, {"generation": 2, "padding": "x" * 10})
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
            payload, _ = cache.read(path, CURRENT_REVISION)

            self.assertEqual(payload["generation"], 2)
            self.assertEqual(reader.call_count, 2)
            # The stale generation of the same file is not kept alongside.
            self.assertEqual(len(cache), 1)

    def test_current_and_previous_coexist_within_budget(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "rankings.json"
            write_json_with_history(path, {"generation": 1})
            write_json_with_history(path, {"generation": 2})
            cache, reader = self._counting_cache()

            cache.read(path, CURRENT_REVISION)
            cache.read(path, PREVIOUS_REVISION)
            cache.read(path, CURRENT_REVISION)

            self.assertEqual(len(cache), 2)
            self.assertEqual(reader.call_count, 2)

    def test_budget_keeps_only_the_newest_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "rankings.json"
            write_json_with_history(path, {"generation": 1})
            write_json_with_history(path, {"generation": 2})
            cache, _reader = self._counting_cache(budget=1)

            cache.read(path, CURRENT_REVISION)
            payload, _ = cache.read(path, PREVIOUS_REVISION)

            self.assertEqual(len(cache), 1)
            self.assertEqual(payload["generation"], 1)


if __name__ == "__main__":
    unittest.main()
