"""A cached character portrait with a stable fallback while artwork loads."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from ui_qt.avatar import AsyncAvatarProvider
from ui_qt.image_assets import image_repository
from ui_qt.theme import COLORS
from uma_legacy_linker.veteran_identity import veteran_name, technical_veteran_tooltip


class IdentityPortrait(QLabel):
    def __init__(self, context, identity, size=40, parent=None):
        super().__init__(parent)
        self.setObjectName('identityPortrait')
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        display_name = str(identity.get('uma_name') or veteran_name(identity))
        self.setText(''.join(word[0] for word in display_name.split()[:2]))
        self.setStyleSheet(
            f'background:{COLORS["raised"]};color:{COLORS["muted"]};'
            f'border:1px solid {COLORS["line"]};font-weight:600;'
        )
        self.setToolTip(technical_veteran_tooltip(identity))
        self.setAccessibleName(veteran_name(identity))
        self.card_id = identity.get('card_id')
        self.provider = None
        if hasattr(context, 'store'):
            self.provider = AsyncAvatarProvider(image_repository(context), size, self)
            self.provider.changed.connect(self._refresh)
            self._refresh()

    def _refresh(self):
        pixmap = self.provider.avatar(self.card_id) if self.provider else None
        if pixmap is not None and not pixmap.isNull():
            self.setPixmap(pixmap)
