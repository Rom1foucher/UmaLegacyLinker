"""Compact character-avatar rendering shared by selectors.

Trained-uma portraits are much taller than the tiny selector icon that uses
them. A centred crop can therefore miss the face. This helper scales the
portrait to fill the requested square, keeps the crop horizontally centred and
biases it toward the top before applying a circular clip.
"""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRunnable, QRectF, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap

from ui_qt.asset_catalog import image_asset_key
from uma_legacy_linker.local_image_paths import local_game_image_path

if TYPE_CHECKING:
    from ui_qt.image_assets import ImageRepository


_ACTIVE_LOADS: set["_AvatarLoadTask"] = set()
_ACTIVE_LOADS_LOCK = Lock()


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


class _AvatarLoadSignals(QObject):
    loaded = Signal(str, object)


class _AvatarLoadTask(QRunnable):
    """Decode a local portrait into QImage away from the UI thread."""

    def __init__(self, key: str, path: Path) -> None:
        super().__init__()
        self.key = key
        self.path = path
        self.signals = _AvatarLoadSignals()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            self.signals.loaded.emit(self.key, QImage(str(self.path)))
        finally:
            with _ACTIVE_LOADS_LOCK:
                _ACTIVE_LOADS.discard(self)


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
        self._attempted_keys: set[str] = set()
        self._pending: dict[str, _AvatarLoadTask] = {}
        repository.image_ready.connect(self._on_image_ready)

    def avatar(self, card_id: object) -> QPixmap | None:
        key = image_asset_key("trainee", card_id)
        if key is None:
            return None
        cached = self._cache.get(key)
        if cached is not None and not cached.isNull():
            return cached
        if key not in self._watched_keys:
            self._watched_keys.add(key)
            watcher = getattr(self._repository, "watch", None)
            if callable(watcher):
                watcher("trainee", card_id)
        cached_reader = getattr(self._repository, "cached_pixmap", None)
        if callable(cached_reader):
            source = cached_reader("trainee", card_id)
        else:
            # Keep small test doubles and older repository adapters usable;
            # ImageRepository itself always takes the already-decoded branch.
            reader = getattr(self._repository, "pixmap", None)
            source = reader("trainee", card_id) if callable(reader) else None
        if source is not None and not source.isNull():
            avatar = circular_avatar(source, self._size)
            if not avatar.isNull():
                self._cache[key] = avatar
                return avatar

        if key not in self._pending and key not in self._attempted_keys:
            cache_dir = getattr(self._repository, "cache_dir", None)
            if cache_dir is None:
                return None
            try:
                asset_id = int(card_id)
            except (TypeError, ValueError):
                return None
            path = local_game_image_path(cache_dir, "trainee", asset_id)
            task = _AvatarLoadTask(key, path)
            task.signals.loaded.connect(self._on_image_loaded)
            self._pending[key] = task
            self._attempted_keys.add(key)
            # Keep the task and its signal object alive if this provider is
            # destroyed while a background decode is still finishing.
            with _ACTIVE_LOADS_LOCK:
                _ACTIVE_LOADS.add(task)
            QThreadPool.globalInstance().start(task)
        return None

    def _on_image_loaded(self, key: str, image: object) -> None:
        self._pending.pop(key, None)
        if key in self._cache or not isinstance(image, QImage) or image.isNull():
            return
        avatar = circular_avatar(QPixmap.fromImage(image), self._size)
        if avatar.isNull():
            return
        self._pending.pop(key, None)
        self._attempted_keys.discard(key)
        self._cache[key] = avatar
        self.changed.emit()

    def _on_image_ready(self, key: str, pixmap: object) -> None:
        if key not in self._watched_keys or not isinstance(pixmap, QPixmap):
            return
        avatar = circular_avatar(pixmap, self._size)
        if avatar.isNull():
            return
        self._pending.pop(key, None)
        self._attempted_keys.discard(key)
        self._cache[key] = avatar
        self.changed.emit()
