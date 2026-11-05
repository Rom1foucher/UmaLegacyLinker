from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.error_guidance import SECRET_STORAGE_GUIDANCE, actionable_error
from uma_legacy_linker.secret_store import SecretStoreError
from ui_qt.accessibility import describe_control, label_control
from ui_qt.components import PageHeader, muted_label, section_label
from ui_qt.context import AppContext
from ui_qt.theme import ACCENT_PRESETS, accent_color_for


class ToolsPage(QWidget):
    def __init__(self, context: AppContext, parent=None):
        super().__init__(parent)
        self.context = context
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        content = QWidget()
        content.setMaximumWidth(1440)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)
        self.header = PageHeader("", "")
        root.addWidget(self.header)

        self.appearance_panel = QFrame()
        self.appearance_panel.setObjectName("panel")
        appearance = QGridLayout(self.appearance_panel)
        appearance.setContentsMargins(18, 16, 18, 16)
        appearance.setHorizontalSpacing(12)
        appearance.setVerticalSpacing(8)
        self.appearance_title = section_label("")
        self.appearance_hint = muted_label("")
        self.theme_label = QLabel("")
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("themeMode")
        self.accent_label = QLabel("")
        self.accent_combo = QComboBox()
        self.accent_combo.setObjectName("themeAccent")
        self.accent_combo.setIconSize(QPixmap(14, 14).size())
        appearance.addWidget(self.appearance_title, 0, 0, 1, 2)
        appearance.addWidget(self.appearance_hint, 1, 0, 1, 2)
        appearance.addWidget(self.theme_label, 2, 0)
        appearance.addWidget(self.theme_combo, 2, 1)
        appearance.addWidget(self.accent_label, 3, 0)
        appearance.addWidget(self.accent_combo, 3, 1)
        self.text_scale_label = QLabel("")
        self.text_scale_combo = QComboBox()
        self.text_scale_combo.setObjectName("textScale")
        appearance.addWidget(self.text_scale_label, 4, 0)
        appearance.addWidget(self.text_scale_combo, 4, 1)
        appearance.setColumnStretch(1, 1)
        root.addWidget(self.appearance_panel)

        self.integration_panel = QFrame()
        self.integration_panel.setObjectName("panel")
        integration = QGridLayout(self.integration_panel)
        integration.setContentsMargins(18, 16, 18, 16)
        integration.setHorizontalSpacing(12)
        integration.setVerticalSpacing(8)
        self.integration_title = section_label("")
        self.integration_hint = muted_label("")
        self.api_base_label = QLabel("")
        self.api_base = QLineEdit(context.uma_moe_api_base)
        self.api_key_label = QLabel("")
        self.api_key = QLineEdit(context.uma_moe_api_key)
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_key = QPushButton("")
        self.remember_key = QCheckBox("")
        self.remember_key.setChecked(context.uma_moe_remember_api_key)
        self.save_integration_button = QPushButton("")
        self.save_integration_button.setObjectName("primary")
        self.integration_status = muted_label("")
        integration.addWidget(self.integration_title, 0, 0, 1, 3)
        integration.addWidget(self.integration_hint, 1, 0, 1, 3)
        integration.addWidget(self.api_base_label, 2, 0)
        integration.addWidget(self.api_base, 3, 0, 1, 3)
        integration.addWidget(self.api_key_label, 4, 0)
        integration.addWidget(self.api_key, 5, 0, 1, 2)
        integration.addWidget(self.show_key, 5, 2)
        integration.addWidget(self.remember_key, 6, 0, 1, 2)
        integration.addWidget(self.save_integration_button, 6, 2)
        integration.addWidget(self.integration_status, 7, 0, 1, 3)
        integration.setColumnStretch(0, 1)
        integration.setColumnStretch(1, 1)
        root.addWidget(self.integration_panel)
        root.addStretch(1)
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll)

        self.show_key.clicked.connect(self._toggle_key)
        self.save_integration_button.clicked.connect(self.save_integration)
        self.theme_combo.currentIndexChanged.connect(self._theme_selected)
        self.accent_combo.currentIndexChanged.connect(self._accent_selected)
        self.text_scale_combo.currentIndexChanged.connect(self._text_scale_selected)
        context.integration_changed.connect(self._sync_integration)
        context.language_changed.connect(self._language_changed)
        self.retranslate()

    def _language_changed(self, _language: str) -> None:
        self.retranslate()

    def retranslate(self) -> None:
        t = self.context.t
        self.header.set_text(
            t("Paramètres"),
            t("Thème, intégrations et affichage."),
        )
        self.appearance_title.setText(t("Apparence"))
        self.appearance_hint.setText(
            t("Thème et couleur d’accent appliqués immédiatement.")
        )
        self.theme_label.setText(t("Thème"))
        self.accent_label.setText(t("Couleur d’accent"))
        self.text_scale_label.setText(t("Échelle du texte"))
        self.theme_combo.blockSignals(True)
        self.theme_combo.clear()
        for label, code in (
            ("Suivre le système", "system"),
            ("Clair", "light"),
            ("Sombre", "dark"),
        ):
            self.theme_combo.addItem(t(label), code)
        self.theme_combo.setCurrentIndex(
            max(0, self.theme_combo.findData(self.context.ui_theme_mode))
        )
        self.theme_combo.blockSignals(False)
        self.accent_combo.blockSignals(True)
        self.accent_combo.clear()
        for label, code in (
            ("Chromate — UmaLegacyLinker", "olive"),
            ("Violet", "violet"),
            ("Cyan", "cyan"),
            ("Magenta", "pink"),
            ("Rouge", "red"),
            ("Bleu", "blue"),
        ):
            if code not in ACCENT_PRESETS:
                continue
            pixmap = QPixmap(14, 14)
            pixmap.fill(QColor(accent_color_for(code)))
            self.accent_combo.addItem(QIcon(pixmap), t(label), code)
        self.accent_combo.setCurrentIndex(
            max(0, self.accent_combo.findData(self.context.ui_theme_accent))
        )
        self.accent_combo.blockSignals(False)
        self.text_scale_combo.blockSignals(True)
        self.text_scale_combo.clear()
        for label, scale in (("90 %", 0.9), ("100 %", 1.0), ("110 %", 1.1), ("120 %", 1.2)):
            self.text_scale_combo.addItem(label, scale)
        scale_index = self.text_scale_combo.findData(self.context.ui_text_scale)
        self.text_scale_combo.setCurrentIndex(max(0, scale_index))
        self.text_scale_combo.blockSignals(False)
        label_control(self.theme_label, self.theme_combo, self.appearance_hint.text())
        label_control(self.accent_label, self.accent_combo, self.appearance_hint.text())
        label_control(self.text_scale_label, self.text_scale_combo, self.appearance_hint.text())
        self.integration_title.setText(t("Intégration uma.moe"))
        self.integration_hint.setText(
            t("Utilisées pour les recherches distantes.")
        )
        self.api_base_label.setText(t("Base API"))
        self.api_key_label.setText(t("Clé API"))
        hidden = self.api_key.echoMode() == QLineEdit.EchoMode.Password
        self.show_key.setText(t("Afficher" if hidden else "Masquer"))
        if os.name == "nt":
            remember_text = "Mémoriser la clé sur ce PC — chiffrée par Windows"
            remember_tooltip = "La clé mémorisée est chiffrée par Windows pour ce compte utilisateur."
        else:
            remember_text = "Mémoriser la clé sur ce PC — fichier local non chiffré"
            remember_tooltip = (
                "La clé mémorisée est stockée localement dans un fichier lisible uniquement "
                "par ton compte utilisateur ; elle n’est pas chiffrée."
            )
        self.remember_key.setText(t(remember_text))
        self.remember_key.setToolTip(t(remember_tooltip))
        self.save_integration_button.setText(t("Enregistrer l’intégration"))
        description = self.integration_hint.text()
        label_control(self.api_base_label, self.api_base, description)
        label_control(self.api_key_label, self.api_key, description)
        describe_control(
            self.show_key,
            self.show_key.text(),
            self.api_key_label.text(),
        )
        describe_control(
            self.remember_key,
            self.remember_key.text(),
            self.remember_key.toolTip(),
        )
        describe_control(
            self.save_integration_button,
            self.save_integration_button.text(),
            description,
        )
        describe_control(
            self.integration_status,
            t("État"),
            self.integration_status.text(),
        )
        self._update_integration_status()

    def _theme_selected(self, _index: int) -> None:
        mode = str(self.theme_combo.currentData() or "system")
        self.context.update_appearance(theme_mode=mode)

    def _accent_selected(self, _index: int) -> None:
        accent = str(self.accent_combo.currentData() or "olive")
        self.context.update_appearance(accent=accent)

    def _text_scale_selected(self, _index: int) -> None:
        scale = self.text_scale_combo.currentData()
        if scale is not None:
            self.context.update_text_scale(float(scale))

    def _toggle_key(self) -> None:
        hidden = self.api_key.echoMode() == QLineEdit.EchoMode.Password
        self.api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        )
        self.show_key.setText(self.context.t("Masquer" if hidden else "Afficher"))
        describe_control(
            self.show_key,
            self.show_key.text(),
            self.api_key_label.text(),
        )

    def _sync_integration(self) -> None:
        self.api_base.setText(self.context.uma_moe_api_base)
        self.api_key.setText(self.context.uma_moe_api_key)
        self.remember_key.setChecked(self.context.uma_moe_remember_api_key)
        self._update_integration_status()

    def _update_integration_status(self, saved: bool = False) -> None:
        t = self.context.t
        if self.api_key.text().strip():
            status = t("Clé API configurée")
        else:
            status = t("Aucune clé API configurée")
        if saved:
            status = t("Intégration enregistrée") + f" · {status}"
        self.integration_status.setText(status)
        self.integration_status.setAccessibleDescription(status)

    def save_integration(self) -> None:
        try:
            self.context.update_uma_moe_integration(
                api_base=self.api_base.text(),
                api_key=self.api_key.text(),
                remember_api_key=self.remember_key.isChecked(),
            )
        except (OSError, SecretStoreError) as exc:
            message = actionable_error(
                f"La clé n’a pas pu être mémorisée.\n\n{exc}",
                action=SECRET_STORAGE_GUIDANCE,
                translate=self.context.t,
            )
            QMessageBox.warning(
                self,
                self.context.t("Clé API"),
                message,
            )
            return
        self._update_integration_status(saved=True)
