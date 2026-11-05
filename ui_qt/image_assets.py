from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QStandardPaths, Signal
from PySide6.QtGui import QPixmap

from ui_qt.asset_catalog import image_asset_key
from uma_legacy_linker.local_image_paths import local_game_image_path


if TYPE_CHECKING:
    from ui_qt.context import AppContext


def default_image_cache_dir() -> Path:
    root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    if root:
        return Path(root) / "images"
    return Path.home() / ".cache" / "UmaLegacyLinker" / "images"


class ImageRepository(QObject):
    """Load only game images decoded into the application-owned local cache."""

    image_ready = Signal(str, object)
    cache_changed = Signal()

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        *,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.cache_dir = Path(cache_dir or default_image_cache_dir())
        self.local_cache_dir = self.cache_dir / "local-game"
        self._pixmaps: dict[str, QPixmap] = {}
        self._requested: dict[str, tuple[str, int]] = {}
        self._remove_legacy_remote_cache()

    def cached_pixmap(self, kind: str, asset_id: object) -> QPixmap | None:
        """Return only an already decoded image; safe to call while painting."""

        key = image_asset_key(kind, asset_id)
        if key is None:
            return None
        return self._pixmaps.get(key)

    def watch(self, kind: str, asset_id: object) -> None:
        """Track an image for cache refresh without decoding it now."""
        key = image_asset_key(kind, asset_id)
        if key is None:
            return
        try:
            self._requested[key] = (kind, int(asset_id))
        except (TypeError, ValueError):
            return

    def pixmap(self, kind: str, asset_id: object) -> QPixmap | None:
        key = image_asset_key(kind, asset_id)
        if key is None:
            return None
        resolved_id = int(asset_id)
        self._requested[key] = (kind, resolved_id)
        cached = self._pixmaps.get(key)
        if cached is not None and not cached.isNull():
            return cached

        path = local_game_image_path(self.cache_dir, kind, resolved_id)
        if not path.is_file():
            return None
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            try:
                path.unlink()
            except OSError:
                pass
            return None
        self._pixmaps[key] = pixmap
        return pixmap

    def reload_local_images(self) -> None:
        """Refresh requested images after the extraction worker writes new files."""

        self._pixmaps.clear()
        for key, (kind, asset_id) in tuple(self._requested.items()):
            pixmap = self.pixmap(kind, asset_id)
            if pixmap is not None:
                self.image_ready.emit(key, pixmap)
        self.cache_changed.emit()

    def cache_stats(self) -> tuple[int, int]:
        files = (
            [path for path in self.local_cache_dir.rglob("*.png") if path.is_file()]
            if self.local_cache_dir.is_dir()
            else []
        )
        total = 0
        for path in files:
            try:
                total += path.stat().st_size
            except OSError:
                pass
        return len(files), total

    def clear_cache(self) -> None:
        self._pixmaps.clear()
        local_images = (
            tuple(self.local_cache_dir.rglob("*.png"))
            if self.local_cache_dir.is_dir()
            else ()
        )
        for path in local_images:
            try:
                path.unlink()
            except OSError:
                pass
        manifest = self.local_cache_dir / "manifest.json"
        try:
            manifest.unlink()
        except OSError:
            pass
        self._remove_legacy_remote_cache()
        self.cache_changed.emit()

    def _remove_legacy_remote_cache(self) -> None:
        """Discard opaque remote-image downloads left by older application versions."""

        if not self.cache_dir.is_dir():
            return
        for pattern in ("*.img", "*.tmp"):
            for path in self.cache_dir.glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    pass


def image_repository(context: AppContext) -> ImageRepository:
    repository = getattr(context, "_image_repository", None)
    if not isinstance(repository, ImageRepository):
        repository = ImageRepository(parent=context)
        setattr(context, "_image_repository", repository)
    return repository
