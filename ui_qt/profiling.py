"""Opt-in performance instrumentation for the Qt shell.

Enabled only when ``ULL_PROFILE=1`` is set before launch. Disabled, every
public function is a cheap no-op and no thread or timer is created.

What it records, one line per event in ``ull_profile.log`` (next to
``config.json``, or the path given by ``ULL_PROFILE_LOG``):

* ``startup``: elapsed time of each startup phase, plus the process age so a
  frozen build's bootloader/unpack time is visible too;
* ``page``: construction time of a page at its first opening, and the time
  until the event loop is idle again (layout and first paint included);
* ``ui``: time spent on the UI thread by a task's result callback;
* ``freeze``: any stall of the UI thread longer than the threshold
  (``ULL_PROFILE_FREEZE_MS``, default 150), labelled with the measured
  activity in progress.

``ULL_PROFILE_STACKS=1`` also samples the UI thread's Python stack from the
watchdog thread during a stall. Reading another running thread's frames is
not reliable under PySide: it crashed one long session in three during the
1.10 audit, so it is a diagnostic aid for short sessions only. The watchdog
cannot sample while C code holds the GIL (``json.loads`` on a big string, for
example); the stall duration stays exact because it is measured from the
event loop's own heartbeat.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_T0 = time.perf_counter()
_ENABLED = os.environ.get("ULL_PROFILE", "").strip().lower() in {"1", "true", "yes", "on"}
_LOCK = threading.Lock()
_LOG_PATH: Path | None = None
_LAST_MARK = _T0
_WATCHDOG: "_FreezeWatchdog | None" = None
_CURRENT_ACTIVITY = ""


def enabled() -> bool:
    return _ENABLED


def _log_path() -> Path:
    global _LOG_PATH
    if _LOG_PATH is None:
        explicit = os.environ.get("ULL_PROFILE_LOG", "").strip()
        if explicit:
            _LOG_PATH = Path(explicit).expanduser()
        else:
            if os.name == "nt":
                root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
            else:
                root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
            _LOG_PATH = root / "UmaLegacyLinker" / "ull_profile.log"
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    return _LOG_PATH


def log_path() -> Path | None:
    return _log_path() if _ENABLED else None


def record(category: str, name: str, elapsed_ms: float | None = None, **fields: object) -> None:
    """Append one event; ``elapsed_ms`` is the measured duration, if any."""
    if not _ENABLED:
        return
    since_start = (time.perf_counter() - _T0) * 1000.0
    parts = [f"t+{since_start:9.1f}ms", f"{category:<8}", name]
    if elapsed_ms is not None:
        parts.append(f"{elapsed_ms:.1f}ms")
    parts.extend(f"{key}={value}" for key, value in fields.items())
    line = "\t".join(parts)
    with _LOCK:
        try:
            with _log_path().open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        except OSError:
            pass
    if sys.stderr is not None:
        try:
            print(f"[profile] {line}", file=sys.stderr)
        except (OSError, ValueError):
            pass


def session_header() -> None:
    if not _ENABLED:
        return
    frozen = bool(getattr(sys, "frozen", False))
    record(
        "session",
        "start",
        python=sys.version.split()[0],
        frozen=frozen,
        executable=sys.executable,
        qpa=os.environ.get("QT_QPA_PLATFORM", ""),
        process_age_ms=_fmt(process_age_ms()),
    )


def _fmt(value: float | None) -> str:
    return "?" if value is None else f"{value:.0f}"


def process_age_ms() -> float | None:
    """Milliseconds since the OS created this process (Windows only)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [
            ctypes.POINTER(wintypes.FILETIME)
        ] * 4
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        creation, exit_, kernel, user = (wintypes.FILETIME() for _ in range(4))
        handle = kernel32.GetCurrentProcess()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        now = wintypes.FILETIME()
        kernel32.GetSystemTimePreciseAsFileTime(ctypes.byref(now))

        def ticks(value: wintypes.FILETIME) -> int:
            return (value.dwHighDateTime << 32) | value.dwLowDateTime

        return (ticks(now) - ticks(creation)) / 10_000.0
    except (AttributeError, OSError, ValueError):
        return None


def mark(name: str) -> None:
    """Record the time since the previous mark (startup phases)."""
    global _LAST_MARK
    if not _ENABLED:
        return
    now = time.perf_counter()
    record("startup", name, (now - _LAST_MARK) * 1000.0)
    _LAST_MARK = now


@contextmanager
def measure(category: str, name: str, **fields: object) -> Iterator[None]:
    """Time a block on the calling thread and label it as the current activity."""
    if not _ENABLED:
        yield
        return
    global _CURRENT_ACTIVITY
    previous = _CURRENT_ACTIVITY
    _CURRENT_ACTIVITY = f"{category}:{name}"
    start = time.perf_counter()
    try:
        yield
    finally:
        _CURRENT_ACTIVITY = previous
        record(category, name, (time.perf_counter() - start) * 1000.0, **fields)


def after_idle(category: str, name: str, started_at: float) -> None:
    """Record the time from ``started_at`` until the event loop is idle again."""
    if not _ENABLED:
        return
    from PySide6.QtCore import QTimer

    QTimer.singleShot(
        0,
        lambda: record(category, name, (time.perf_counter() - started_at) * 1000.0),
    )


def now() -> float:
    return time.perf_counter()


# --- UI freeze watchdog -----------------------------------------------------

_PROJECT_MARKERS = ("ui_qt", "uma_legacy_linker", "qt_app")


def _format_stack(frame: object) -> str:
    """Project frames of a stack, innermost last, plus the innermost frame."""
    entries = traceback.extract_stack(frame)  # type: ignore[arg-type]
    if not entries:
        return "<no python frame>"
    kept = [
        entry
        for entry in entries
        if any(marker in entry.filename.replace("\\", "/") for marker in _PROJECT_MARKERS)
    ]
    if not kept or kept[-1] is not entries[-1]:
        kept.append(entries[-1])
    return " > ".join(
        f"{Path(entry.filename).name}:{entry.lineno}:{entry.name}" for entry in kept[-8:]
    )


class _FreezeWatchdog:
    """Heartbeat timer on the UI thread, observed from a daemon thread."""

    def __init__(
        self,
        threshold_ms: float,
        sample_ms: float = 100.0,
        *,
        sample_stacks: bool = False,
    ) -> None:
        from PySide6.QtCore import QTimer

        self.sample_stacks = sample_stacks
        self.threshold = threshold_ms / 1000.0
        self.sample = sample_ms / 1000.0
        self.ui_thread_id = threading.get_ident()
        self.last_beat = time.perf_counter()
        self.stall_samples: list[str] = []
        self.stall_activity = ""
        self.next_sample_at = 0.0
        self.stalled = False
        self.timer = QTimer()
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._beat)
        self.timer.start()
        self.thread = threading.Thread(
            target=self._watch, name="ull-freeze-watchdog", daemon=True
        )
        self.thread.start()

    def _beat(self) -> None:
        now = time.perf_counter()
        with _LOCK:
            samples, activity = self.stall_samples, self.stall_activity
            gap = now - self.last_beat
            self.last_beat = now
            self.stalled = False
            self.stall_samples = []
            self.stall_activity = ""
        # The timer's own 25 ms period is part of the gap: report the excess.
        blocked_ms = max(0.0, gap * 1000.0 - 25.0)
        if blocked_ms >= self.threshold * 1000.0:
            distinct: list[str] = []
            for stack in samples:
                if stack not in distinct:
                    distinct.append(stack)
            fields: dict[str, object] = {}
            if self.sample_stacks:
                fields["samples"] = len(samples)
                fields["stacks"] = (
                    " || ".join(distinct[:3]) if distinct else "<not sampled: GIL held>"
                )
            record("freeze", activity or "event-loop", blocked_ms, **fields)

    def _watch(self) -> None:
        while True:
            time.sleep(0.02)
            now = time.perf_counter()
            with _LOCK:
                gap = now - self.last_beat - 0.025
                if gap < self.threshold:
                    continue
                if not self.stalled:
                    self.stalled = True
                    self.stall_activity = _CURRENT_ACTIVITY
                    self.next_sample_at = now
                if (
                    not self.sample_stacks
                    or now < self.next_sample_at
                    or len(self.stall_samples) >= 20
                ):
                    continue
                self.next_sample_at = now + self.sample
            frame = sys._current_frames().get(self.ui_thread_id)
            stack = _format_stack(frame) if frame is not None else "<no frame>"
            with _LOCK:
                if self.stalled:
                    self.stall_samples.append(stack)


def install_freeze_watchdog() -> None:
    """Start the watchdog; call once from the UI thread after QApplication exists."""
    global _WATCHDOG
    if not _ENABLED or _WATCHDOG is not None:
        return
    try:
        threshold = float(os.environ.get("ULL_PROFILE_FREEZE_MS", "150"))
    except ValueError:
        threshold = 150.0
    stacks = os.environ.get("ULL_PROFILE_STACKS", "").strip().lower() in {"1", "true", "yes", "on"}
    _WATCHDOG = _FreezeWatchdog(max(50.0, threshold), sample_stacks=stacks)
    record(
        "session",
        "watchdog",
        threshold_ms=f"{threshold:.0f}",
        stacks=stacks,
        log=str(_log_path()),
    )


def profiled(category: str, name: str | None = None):
    """Decorator form of :func:`measure` for UI-thread entry points."""
    import functools

    def decorate(function):
        label = name or function.__qualname__

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            if not _ENABLED:
                return function(*args, **kwargs)
            with measure(category, label):
                return function(*args, **kwargs)

        return wrapper

    return decorate
