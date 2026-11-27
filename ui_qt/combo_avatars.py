"""Keep combo-box trainee avatars in sync with the local image cache."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QComboBox

from ui_qt.asset_catalog import image_asset_key
from ui_qt.avatar import circular_avatar
from ui_qt.image_assets import ImageRepository


ICON_SIZE = 32
# Decoding a PNG and rounding it costs ~2 ms; a full roster (~240 items) used
# to freeze the first opening of Search for ~0.5 s. The first slice is applied
# at once, the rest in slices between event-loop iterations.
SLICE_SIZE = 24


class ComboAvatarLoader:
    """Apply trainee artwork to combo items by position as images become ready.

    Call :meth:`apply` after each repopulation with the same ordered card-id
    sequence as the combo items.  Cached images are installed immediately;
    assets are read from the shared local :class:`ImageRepository`.
    """

    def __init__(self, combo: QComboBox, repository: ImageRepository) -> None:
        self._combo = combo
        self._repository = repository
        self._pending: dict[str, list[int]] = {}
        self._queue: list[tuple[int, object]] = []
        self._timer = QTimer(combo)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._apply_slice)
        repository.image_ready.connect(self._on_image_ready)

    def apply(self, card_ids: Sequence[object]) -> None:
        """Synchronise the combo icons with ``card_ids`` in item order."""

        self._pending.clear()
        self._queue = list(enumerate(card_ids))
        self._apply_slice()

    def _apply_slice(self) -> None:
        batch, self._queue = self._queue[:SLICE_SIZE], self._queue[SLICE_SIZE:]
        for index, card_id in batch:
            key = image_asset_key("trainee", card_id)
            if not key:
                continue
            pixmap = self._repository.pixmap("trainee", card_id)
            if pixmap is not None:
                self._set_icon(index, pixmap)
            else:
                self._pending.setdefault(key, []).append(index)
        if self._queue:
            self._timer.start()

    def _on_image_ready(self, key: str, pixmap: object) -> None:
        indexes = self._pending.pop(key, None)
        if not indexes or not isinstance(pixmap, QPixmap):
            return
        for index in indexes:
            self._set_icon(index, pixmap)

    def _set_icon(self, index: int, pixmap: QPixmap) -> None:
        if 0 <= index < self._combo.count():
            avatar = circular_avatar(pixmap, ICON_SIZE)
            if not avatar.isNull():
                self._combo.setItemIcon(index, QIcon(avatar))
