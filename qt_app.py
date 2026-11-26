from __future__ import annotations

import os
import sys
from multiprocessing import freeze_support


def _set_windows_app_user_model_id() -> None:
    """Keep a ``pythonw`` launch associated with the application's icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Rom1foucher.UmaLegacyLinker"
        )
    except (AttributeError, OSError):
        # The packaged app should still start if the optional Windows API is
        # unavailable (for example under a compatibility layer).
        return


def configure_windows_font_backend() -> None:
    """Use FreeType grayscale rendering for source and packaged launches."""
    if sys.platform == "win32":
        platform = os.environ.get("QT_QPA_PLATFORM", "")
        if not platform:
            os.environ["QT_QPA_PLATFORM"] = "windows:fontengine=freetype"
        elif platform == "windows" or (platform.startswith("windows:") and "fontengine=" not in platform):
            separator = ":" if ":" not in platform else ","
            os.environ["QT_QPA_PLATFORM"] = platform + separator + "fontengine=freetype"


def main() -> int:
    configure_windows_font_backend()
    from ui_qt import profiling

    profiling.session_header()
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        print(
            "PySide6 is required to run Uma Legacy Linker. "
            "Install it with: python -m pip install -r requirements-qt.txt "
            f"(import error: {exc})",
            file=sys.stderr,
        )
        return 2
    profiling.mark("import PySide6")

    # Qt 6 already follows per-monitor Windows scaling. Keep fractional DPRs
    # explicitly instead of silently rounding 125/150/175% displays to a very
    # different integer scale; dense canvases provide their own user zoom.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    _set_windows_app_user_model_id()
    arguments = [argument for argument in sys.argv if argument != "--diagnose-fonts"]
    application = QApplication(arguments)
    application.setApplicationName("Uma Legacy Linker")
    application.setOrganizationName("UmaLegacyLinker")
    profiling.mark("QApplication")

    application.setStyle("Fusion")
    from ui_qt.context import AppContext
    from ui_qt.theme import apply_application_theme, load_application_fonts
    from ui_qt.typography import application_font, set_text_scale

    profiling.mark("import context/theme")
    context = AppContext()
    profiling.mark("AppContext")
    set_text_scale(context.ui_text_scale)
    load_application_fonts()
    application.setFont(application_font())
    profiling.mark("fonts")
    apply_application_theme(
        application,
        *context.appearance_preferences(),
        application.styleHints().colorScheme(),
    )
    profiling.mark("theme")

    if "--diagnose-fonts" in sys.argv:
        import json
        from ui_qt.font_diagnostics import font_diagnostics

        print(json.dumps(font_diagnostics(application), ensure_ascii=False, indent=2))
        return 0

    # Load UI modules only after the shared theme is selected. A few custom
    # painters and diagnostic panels capture token colours when imported.
    from ui_qt.app_icon import application_icon
    from ui_qt.components import install_no_wheel_filter
    from ui_qt.main_window import MainWindow

    profiling.mark("import UI modules")
    app_icon = application_icon()
    if not app_icon.isNull():
        application.setWindowIcon(app_icon)
    install_no_wheel_filter(application)
    profiling.install_freeze_watchdog()
    window = MainWindow(context)
    profiling.mark("MainWindow + home page")
    window.show()
    profiling.mark("window.show")
    if profiling.enabled():
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, lambda: profiling.mark("first event-loop idle"))
        QTimer.singleShot(
            0,
            lambda: profiling.record(
                "startup",
                "total since process creation",
                profiling.process_age_ms(),
            ),
        )
    return application.exec()


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
