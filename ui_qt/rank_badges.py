"""Charter rank artwork, selected by logical display size before rasterisation."""
from pathlib import Path
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QColor
from PySide6.QtSvg import QSvgRenderer
from ui_qt import theme
from uma_legacy_linker.paths import resource_base_dir


def rank_asset(rank: str, size: int, scheme: str | None = None) -> Path | None:
    rank = str(rank).upper()
    if rank not in "SABCDEFG" or len(rank) != 1:
        return None
    scheme = scheme or theme.CURRENT_SCHEME
    suffix = ("" if size >= 28 else "-sm") if scheme == "dark" else ("-light" if size >= 28 else "-light-sm")
    return resource_base_dir() / "rank-badges" / f"rank-{rank}{suffix}.svg"


def rank_pixmap(rank: str, size: int, dpr: float = 1.0) -> QPixmap:
    image = QImage(round(size * dpr), round(size * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    asset = rank_asset(rank, size)
    if asset is not None:
        renderer = QSvgRenderer(str(asset))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
    return QPixmap.fromImage(image)


def rank_html(rank: str, size: int = 24) -> str:
    if rank_asset(rank, size) is None:
        return "—"
    # QTextDocument otherwise rasterises SVGs at their intrinsic 24px, then
    # enlarges that bitmap on 125/150/200% screens. Supply a high-density PNG.
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    import base64
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    rank_pixmap(rank, size, 3.0).save(buffer, "PNG")
    uri = "data:image/png;base64," + base64.b64encode(bytes(data)).decode("ascii")
    return f'<img src="{uri}" width="{size}" height="{size}" alt="{rank}">'


def accent_square_uri() -> str:
    """A tiny PNG works in QTextDocument without a font or stretched table cell."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    import base64
    image = QImage(7, 7, QImage.Format.Format_RGB32)
    image.fill(QColor(theme.COLORS["accent"]))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(bytes(data)).decode("ascii")
