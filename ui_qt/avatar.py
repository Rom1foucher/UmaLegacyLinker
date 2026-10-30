"""Compact character-avatar rendering shared by selectors.

Trained-uma portraits are much taller than the tiny selector icon that uses
them. A centred crop can therefore miss the face. This helper scales the
portrait to fill the requested square, keeps the crop horizontally centred and
biases it toward the top before applying a circular clip.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap

from ui_qt.asset_catalog import image_asset_key

if TYPE_CHECKING:
    from ui_qt.image_assets import ImageRepository


def circular_avatar(source: QPixmap, size: int) -> QPixmap:
    """Return ``source`` scaled and cropped to fill a ``size`` px circle."""

    if source.isNull() or size <= 0:
        return QPixmap()
    scaled = source.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size) // 2)
    # Standing portraits put the face near the top.  Keeping the crop at the
    # top avoids the chin/body crop produced by vertically centring tall art.
    cropped = scaled.copy(x, 0, size, size)

    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, size, size))
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return result


class AsyncAvatarProvider(QObject):
    """Return cached circular avatars backed by an :class:`ImageRepository`.

    Table models ask for decoration data repeatedly while painting and sorting.
    Cropping the same standing art on every data() call would be wasteful, so
    this adapter caches rendered avatars by local asset ID and emits ``changed``
    when a later extraction makes a requested portrait available.
    """

    changed = Signal()

    def __init__(
        self,
        repository: "ImageRepository",
        size: int,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._size = max(1, int(size))
        self._cache: dict[str, QPixmap] = {}
        self._watched_keys: set[str] = set()
        repository.image_ready.connect(self._on_image_ready)

    def avatar(self, card_id: object) -> QPixmap | None:
        key = image_asset_key("trainee", card_id)
        if key is None:
            return None
        cached = self._cache.get(key)
        if cached is not None and not cached.isNull():
            return cached
        self._watched_keys.add(key)
        source = self._repository.pixmap("trainee", card_id)
        if source is None or source.isNull():
            return None
        avatar = circular_avatar(source, self._size)
        if avatar.isNull():
            return None
        self._cache[key] = avatar
        return avatar

    def _on_image_ready(self, key: str, pixmap: object) -> None:
        if key not in self._watched_keys or not isinstance(pixmap, QPixmap):
            return
        avatar = circular_avatar(pixmap, self._size)
        if avatar.isNull():
            return
        self._cache[key] = avatar
        self.changed.emit()
