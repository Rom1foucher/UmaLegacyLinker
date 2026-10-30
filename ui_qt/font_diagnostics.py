"""Read-only desktop font diagnostics, including the actual selected TTF face."""

from __future__ import annotations

import os
import sys

import PySide6
from PySide6.QtCore import qVersion, QRectF, Qt
from PySide6.QtGui import QFont, QRawFont, QGuiApplication, QImage, QPainter

from ui_qt.theme import load_application_fonts
from uma_legacy_linker.paths import resource_base_dir


def raster_sample(font: QFont, dpr: float = 1.0) -> dict[str, object]:
    """Measure actual grayscale coverage and RGB fringes on an opaque target."""
    image = QImage(round(240 * dpr), round(42 * dpr), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.black)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setPen(Qt.GlobalColor.white)
    painter.setFont(font)
    painter.drawText(QRectF(4, 0, 232, 42), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                     "90.05 415 44.9% Affinity")
    painter.end()
    partial, fringed, opaque = 0, 0, 0
    for y in range(image.height()):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            channels = (colour.red(), colour.green(), colour.blue())
            if max(channels) - min(channels) > 2:
                fringed += 1
            if 0 < max(channels) < 255:
                partial += 1
            if min(channels) == 255:
                opaque += 1
    return {"family": font.family(), "point_size": font.pointSizeF(),
            "weight": font.weight(), "partial_coverage_pixels": partial,
            "rgb_fringe_pixels": fringed, "opaque_pixels": opaque}


def font_diagnostics(application) -> dict[str, object]:
    screen = application.primaryScreen()
    font = application.font()
    weights = []
    for weight in (400, 600, 700, 750, 800):
        requested = QFont(font)
        requested.setWeight(QFont.Weight(weight))
        raw = QRawFont.fromFont(requested)
        os2 = bytes(raw.fontTable("OS/2"))
        weights.append({
            "requested_weight": weight,
            "family": raw.familyName(),
            "style": raw.styleName(),
            "actual_asset_weight": int.from_bytes(os2[4:6], "big") if len(os2) >= 6 else None,
            "variable_asset": bool(raw.fontTable("fvar")),
        })
    from ui_qt.typography import FONT_FAMILY_MONO, FONT_FAMILY_SANS, point_size
    samples = []
    for family in (FONT_FAMILY_SANS, FONT_FAMILY_MONO):
        for role in ("micro", "body", "heading"):
            sample_font = QFont(font)
            sample_font.setFamily(family)
            sample_font.setWeight(QFont.Weight.DemiBold)
            sample_font.setPointSizeF(point_size(role))
            samples.append(raster_sample(sample_font, screen.devicePixelRatio() if screen else 1.0))
    root = resource_base_dir() / "charte-v0.5" / "fonts"
    report = {
        "python_executable": sys.executable,
        "python_version": sys.version,
        "pyside_version": PySide6.__version__,
        "qt_version": qVersion(),
        "platform": QGuiApplication.platformName(),
        "qt_environment": {
            name: os.environ.get(name)
            for name in ("QT_QPA_PLATFORM", "QT_SCALE_FACTOR", "QT_FONT_DPI")
        },
        "screen": {
            "device_pixel_ratio": screen.devicePixelRatio(),
            "logical_dpi": screen.logicalDotsPerInch(),
        } if screen is not None else None,
        "font_family": font.family(),
        "font_point_size": font.pointSizeF(),
        "font_strategy": font.styleStrategy().value,
        "hinting": font.hintingPreference().name,
        "font_resource_directory": str(root),
        "static_font_count": len(list(root.glob("*-[0-9]*.ttf"))),
        "registered_families": list(load_application_fonts()),
        "weights": weights,
        "raster_samples": samples,
    }
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        enabled = wintypes.BOOL()
        smoothing_type = wintypes.UINT()
        spi = ctypes.windll.user32.SystemParametersInfoW
        have_enabled = spi(0x004A, 0, ctypes.byref(enabled), 0)
        have_type = spi(0x200A, 0, ctypes.byref(smoothing_type), 0)
        report["windows_font_smoothing"] = {
            "enabled": bool(enabled.value) if have_enabled else None,
            "type": smoothing_type.value if have_type else None,
        }
    return report
