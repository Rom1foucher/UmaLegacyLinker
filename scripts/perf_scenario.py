"""Scripted UI performance scenario on real data (see docs/PERF_AUDIT.md).

Read-only by design: it opens pages, loads and compares retained results,
opens a lineage view and switches appearance. It never starts a computation
or an uma.moe request. Settings are read from a copy of the user's
config.json, so appearance switches never touch the real one.

Usage:
    python scripts/perf_scenario.py [--log PATH] [--scale 1.25] [--offscreen]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _prepare_environment(args: argparse.Namespace) -> Path:
    real_appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    sandbox = Path(tempfile.mkdtemp(prefix="ull-perf-"))
    source = real_appdata / "UmaLegacyLinker"
    target = sandbox / "UmaLegacyLinker"
    target.mkdir(parents=True)
    for name in ("config.json", "parent_scoring_overrides.json"):
        if (source / name).is_file():
            shutil.copy2(source / name, target / name)
    os.environ["APPDATA"] = str(sandbox)
    os.environ["ULL_PROFILE"] = "1"
    os.environ["ULL_PROFILE_LOG"] = str(Path(args.log).resolve())
    if args.scale:
        os.environ["QT_SCALE_FACTOR"] = str(args.scale)
    if args.offscreen:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    return sandbox


def _rss_mb() -> float | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    psapi = ctypes.WinDLL("psapi")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return counters.WorkingSetSize / 2**20, counters.PeakWorkingSetSize / 2**20


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="ull_perf_scenario.log")
    parser.add_argument("--scale", type=float, default=None)
    parser.add_argument("--offscreen", action="store_true")
    parser.add_argument("--startup-only", action="store_true")
    args = parser.parse_args()
    sandbox = _prepare_environment(args)
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog

    import qt_app
    from ui_qt import profiling

    def memory(label: str) -> None:
        value = _rss_mb()
        if value is not None:
            profiling.record("mem", label, rss_mb=f"{value[0]:.0f}", peak_mb=f"{value[1]:.0f}")

    # Modal dialogs: build them (that cost is real), show them until the event
    # loop is idle once, then close instead of blocking on user input.
    def non_blocking_exec(dialog: QDialog, *_args) -> int:
        dialog.show()
        QApplication.processEvents()
        dialog.close()
        return int(QDialog.DialogCode.Rejected)

    QDialog.exec = non_blocking_exec  # type: ignore[method-assign]

    from PySide6.QtWidgets import QMessageBox

    def message_box(kind: str):
        def show(_parent, title, text, *_args, **_kwargs):
            profiling.record("dialog", f"QMessageBox.{kind}", title=title, text=str(text)[:160])
            return QMessageBox.StandardButton.No

        return staticmethod(show)

    for kind in ("information", "warning", "critical", "question"):
        setattr(QMessageBox, kind, message_box(kind))

    original_exec = QApplication.exec

    def scripted_exec(*_args):
        app = QApplication.instance()
        window = next(w for w in app.topLevelWidgets() if type(w).__name__ == "MainWindow")
        steps: list[tuple[str, object]] = []

        def step(label: str):
            def decorate(function):
                steps.append((label, function))
                return function

            return decorate

        if not args.startup_only:
            for key in ("data", "search", "transfer", "weights", "tools", "home"):
                steps.append((f"open {key}", lambda k=key: window.show_page(k)))

            from ui_qt.result_families import FAMILY_ORDER

            def search_page():
                window.show_page("search")
                return window._pages["search"]

            for family in FAMILY_ORDER:
                for revision in ("current", "previous"):

                    def load(family=family, revision=revision):
                        page = search_page()
                        page.families.set_current_family(family)
                        page.load_revision(revision, show_errors=False)

                    steps.append((f"search {family} load {revision}", load))

                def compare(family=family):
                    page = search_page()
                    page.families.set_current_family(family)
                    with profiling.measure("ui", f"SearchPage.compare_history[{family}]"):
                        page.compare_history()

                steps.append((f"search {family} compare", compare))

                def lineage(family=family):
                    page = search_page()
                    page.families.set_current_family(family)
                    page.load_revision("current", show_errors=False)
                    pane = page._result_pane(family)
                    table = getattr(pane, "table", None)
                    if table is not None and pane.model.rowCount():
                        table.selectRow(0)
                    with profiling.measure("ui", f"lineage dialog[{family}]"):
                        pane.open_lineage()

                steps.append((f"search {family} lineage", lineage))

            def transfer_page():
                window.show_page("transfer")
                return window._pages["transfer"]

            for revision in ("current", "previous"):
                steps.append(
                    (
                        f"transfer load {revision}",
                        lambda r=revision: transfer_page().load_revision(r, show_errors=False),
                    )
                )

            def transfer_compare():
                page = transfer_page()
                with profiling.measure("ui", "TransferPage.compare_history"):
                    page.compare_history()

            steps.append(("transfer compare", transfer_compare))

            context = window.context
            mode, accent = context.appearance_preferences()
            scale = context.ui_text_scale
            for label, change in (
                ("theme dark", lambda: context.update_appearance(theme_mode="dark")),
                ("theme light", lambda: context.update_appearance(theme_mode="light")),
                ("accent blue", lambda: context.update_appearance(accent="blue")),
                ("text scale 0.9", lambda: context.update_text_scale(0.9)),
                ("text scale 1.2", lambda: context.update_text_scale(1.2)),
                ("restore appearance", lambda: (
                    context.update_appearance(theme_mode=mode, accent=accent),
                    context.update_text_scale(scale),
                )),
            ):
                steps.append((label, change))

        def run(index: int = 0) -> None:
            if index >= len(steps):
                memory("end")
                QTimer.singleShot(200, app.quit)
                return
            label, function = steps[index]
            started = profiling.now()
            try:
                with profiling.measure("step", label):
                    function()
            except Exception as exc:  # keep going: one failing step must not hide the others
                profiling.record("error", label, error=repr(exc))
            profiling.after_idle("step", f"{label} until idle", started)
            memory(label)
            QTimer.singleShot(350, lambda: run(index + 1))

        memory("after startup")
        QTimer.singleShot(1500, run)
        return original_exec()

    QApplication.exec = scripted_exec  # type: ignore[method-assign]
    try:
        return qt_app.main()
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
