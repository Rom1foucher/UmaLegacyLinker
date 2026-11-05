"""Keep one Qt application alive across portable GUI tests on Windows."""
from __future__ import annotations

import os

import pytest

_QT_APPLICATION = None


@pytest.fixture(scope="session", autouse=True)
def qt_application_session():
    global _QT_APPLICATION
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        # Qt-free installations must still be able to run backend tests.
        yield None
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ui_qt.theme import load_application_fonts
    from ui_qt.typography import application_font
    _QT_APPLICATION = QApplication.instance() or QApplication([])
    load_application_fonts()
    _QT_APPLICATION.setFont(application_font())
    yield _QT_APPLICATION
    # Retain the wrapper until process exit: queued Qt deletion events must not
    # destroy/recreate QApplication between test modules.
