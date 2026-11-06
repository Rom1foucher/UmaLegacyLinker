from __future__ import annotations

from functools import partial
from pathlib import Path
import stat as stat_module

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.error_guidance import actionable_error
from ui_qt.components import PageHeader, PathPicker, StatusCard, muted_label, section_label
from ui_qt.context import AppContext
from ui_qt.image_assets import default_image_cache_dir, image_repository
from uma_legacy_linker.application import (
    CatalogRequest,
    ExtractRequest,
    LinkRequest,
    LocalGameImagesRequest,
    collection_size,
    latest_rankings_path,
    linked_data_freshness,
    linked_veterans_path,
    open_path,
    run_catalog,
    run_extract_and_link,
    run_link,
    run_prepare_local_game_images,
)
from uma_legacy_linker.local_game_images import local_game_image_status


def _command_card(button: QPushButton) -> tuple[QFrame, QLabel]:
    card = QFrame()
    card.setObjectName("subtlePanel")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(7)
    detail = muted_label("")
    layout.addWidget(button)
    layout.addWidget(detail)
    layout.addStretch(1)
    return card, detail


def _available_file_mtime(path: Path) -> float | None:
    """Return a file's mtime when its volume is reachable and accessible."""
    try:
        metadata = path.stat()
    except OSError:
        return None
    return metadata.st_mtime if stat_module.S_ISREG(metadata.st_mode) else None


class HomePage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, context: AppContext, parent=None):
        super().__init__(parent)
        self.context = context
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        self.header = PageHeader("", "")
        root.addWidget(self.header)

        cards = QGridLayout()
        cards.setHorizontalSpacing(12)
        cards.setVerticalSpacing(12)
        self.master_card = StatusCard("", "", "")
        self.collection_card = StatusCard("", "", "")
        self.results_card = StatusCard("", "", "")
        cards.addWidget(self.master_card, 0, 0)
        cards.addWidget(self.collection_card, 0, 1)
        cards.addWidget(self.results_card, 0, 2)
        cards.setColumnStretch(0, 1)
        cards.setColumnStretch(1, 1)
        cards.setColumnStretch(2, 1)
        root.addLayout(cards)

        action_panel = QFrame()
        action_panel.setObjectName("panel")
        action_layout = QVBoxLayout(action_panel)
        action_layout.setContentsMargins(18, 16, 18, 16)
        action_layout.setSpacing(10)
        self.quick_title = section_label("")
        self.quick_detail = muted_label("")
        buttons = QHBoxLayout()
        self.data_button = QPushButton("")
        self.data_button.setObjectName("primary")
        self.search_button = QPushButton("")
        self.transfer_button = QPushButton("")
        self.refresh_button = QPushButton("")
        buttons.addWidget(self.data_button)
        buttons.addWidget(self.search_button)
        buttons.addWidget(self.transfer_button)
        buttons.addStretch(1)
        buttons.addWidget(self.refresh_button)
        action_layout.addWidget(self.quick_title)
        action_layout.addWidget(self.quick_detail)
        action_layout.addLayout(buttons)
        root.addWidget(action_panel)

        preview_panel = QFrame()
        preview_panel.setObjectName("panel")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(18, 16, 18, 16)
        self.preview_title = section_label("")
        self.preview_text = muted_label("")
        preview_layout.addWidget(self.preview_title)
        preview_layout.addWidget(self.preview_text)
        root.addWidget(preview_panel)
        root.addStretch(1)

        self.data_button.clicked.connect(lambda: self.navigate_requested.emit("data"))
        self.search_button.clicked.connect(lambda: self.navigate_requested.emit("search"))
        self.transfer_button.clicked.connect(lambda: self.navigate_requested.emit("transfer"))
        self.refresh_button.clicked.connect(self.refresh)
        self.context.configuration_changed.connect(self._schedule_refresh)
        self.context.language_changed.connect(self._language_changed)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self.retranslate()
        self.refresh()

    def _schedule_refresh(self) -> None:
        self._refresh_timer.start(120)

    def _language_changed(self, _language: str) -> None:
        self.retranslate()

    def retranslate(self) -> None:
        t = self.context.t
        self.header.set_text(
            t("Vue d’ensemble"),
            t("Prépare les données, lance un calcul et retrouve immédiatement le dernier état utile."),
        )
        self.quick_title.setText(t("Actions rapides"))
        self.quick_detail.setText(
            t("Prépare ta collection, optimise une lignée ou lance directement une analyse ciblée.")
        )
        self.data_button.setText(t("Configurer les données"))
        self.search_button.setText(t("Rechercher une lignée"))
        self.transfer_button.setText(t("Analyser mes vétérans"))
        self.refresh_button.setText(t("Actualiser"))
        self.preview_title.setText(t("Recherche locale et uma.moe"))
        self.preview_text.setText(
            t("Les recherches locales et uma.moe partagent désormais le même contexte, le même espace de résultats et le même rendu de lignée.")
        )
        self.refresh()

    def refresh(self) -> None:
        t = self.context.t
        master = Path(self.context.master_path).expanduser()
        if _available_file_mtime(master) is not None:
            self.master_card.set_content(
                t("Base du jeu"), t("Détectée"), master.name, "ok"
            )
        else:
            self.master_card.set_content(
                t("Base du jeu"), t("À configurer"), t("master.mdb est requis"), "warning"
            )

        data_path = Path(self.context.veterans_json_path).expanduser()
        count = collection_size(data_path)
        if count is not None:
            self.collection_card.set_content(
                t("Collection locale"),
                t("{count} vétérans").replace("{count}", str(count)),
                data_path.name,
                "ok",
            )
        elif _available_file_mtime(data_path) is not None:
            self.collection_card.set_content(
                t("Collection locale"), t("JSON invalide"), data_path.name, "error"
            )
        else:
            self.collection_card.set_content(
                t("Collection locale"),
                t("À sélectionner"),
                t("Un export de collection est requis"),
                "warning",
            )

        rankings = latest_rankings_path(self.context.output_dir)
        output = Path(self.context.output_dir).expanduser()
        result_candidates = [
            (path, modified) for path in (
                rankings,
                output / "uma_moe_parent_pairs.json",
                output / "uma_moe_grandparent_pairs.json",
                output / "transfer_helper_report.json",
            )
            if (modified := _available_file_mtime(path)) is not None
        ]
        linked = linked_veterans_path(self.context.output_dir)
        freshness = linked_data_freshness(
            self.context.master_path,
            self.context.veterans_json_path,
            self.context.output_dir,
        )
        linked_available = _available_file_mtime(linked) is not None
        if linked_available and freshness.state != "ready":
            self.results_card.set_content(
                t("Dernier calcul"),
                t("Sources modifiées"),
                t("Relie à nouveau la collection avant une optimisation"),
                "warning",
            )
        elif result_candidates:
            latest, _modified = max(result_candidates, key=lambda item: item[1])
            self.results_card.set_content(
                t("Dernier calcul"), t("Disponible"), latest.name, "ok"
            )
        elif linked_available:
            self.results_card.set_content(
                t("Dernier calcul"), t("Données liées"), t("Prêt pour une optimisation"), "neutral"
            )
        else:
            self.results_card.set_content(
                t("Dernier calcul"), t("Aucun"), t("Commence par préparer les données"), "neutral"
            )


class DataPage(QWidget):
    task_requested = Signal(object, str, object)

    def __init__(self, context: AppContext, parent=None):
        super().__init__(parent)
        self.context = context
        self._busy = False
        self._local_images_need_update = True
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("dataPageScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scroll.setAccessibleName("Local data")
        content = QWidget()
        content.setObjectName("dataPageContent")
        content.setMinimumWidth(0)
        content.setMaximumWidth(1440)
        root.addWidget(self.scroll)
        self.scroll.setWidget(content)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(28, 24, 28, 24)
        content_layout.setSpacing(16)

        self.header = PageHeader("", "")
        content_layout.addWidget(self.header)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(18, 17, 18, 17)
        panel_layout.setSpacing(11)
        self.files_title = section_label("")
        panel_layout.addWidget(self.files_title)

        self.master_label = QLabel("")
        self.master_picker = PathPicker(
            self.context.master_path,
            title="Sélectionner master.mdb",
            file_filter="master.mdb (*.mdb);;Tous les fichiers (*)",
        )
        self.data_label = QLabel("")
        self.data_picker = PathPicker(
            self.context.veterans_json_path,
            title="Sélectionner un export de collection",
            file_filter="JSON (*.json);;Tous les fichiers (*)",
        )
        self.extractor_label = QLabel("")
        self.extractor_label.setWordWrap(True)
        self.extractor_picker = PathPicker(
            self.context.extractor_path,
            title="Sélectionner UmaExtractor ou umadump",
            file_filter="Extracteur (*.exe *.py);;Tous les fichiers (*)",
        )
        self.output_label = QLabel("")
        self.output_picker = PathPicker(
            self.context.output_dir,
            mode="directory",
            title="Sélectionner le dossier de sortie",
        )
        sources = QGridLayout()
        self._sources_grid = sources
        self._source_fields = (
            (self.master_label, self.master_picker),
            (self.data_label, self.data_picker),
            (self.extractor_label, self.extractor_picker),
            (self.output_label, self.output_picker),
        )
        self._source_columns = 2
        sources.setHorizontalSpacing(14)
        sources.setVerticalSpacing(7)
        for index, (label, picker) in enumerate(self._source_fields):
            row = (index // 2) * 2
            column = index % 2
            sources.addWidget(label, row, column)
            sources.addWidget(picker, row + 1, column)
            sources.setColumnStretch(column, 1)
        panel_layout.addLayout(sources)

        self.prepare_title = section_label("")
        panel_layout.addWidget(self.prepare_title)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.link_button = QPushButton("")
        self.force_link_button = QPushButton("")
        self.extract_button = QPushButton("")
        self.extract_button.setObjectName("primary")
        self.catalog_button = QPushButton("")
        self.open_button = QPushButton("")
        self.extract_card, self.extract_detail = _command_card(self.extract_button)
        self.link_card, self.link_detail = _command_card(self.link_button)
        actions.addWidget(self.extract_card, 1)
        actions.addWidget(self.link_card, 1)
        panel_layout.addLayout(actions)
        resources = QHBoxLayout()
        self.extractor_download = QPushButton("")
        self.umadump_link = QPushButton("")
        resources.addWidget(self.extractor_download)
        resources.addWidget(self.umadump_link)
        resources.addStretch(1)
        panel_layout.addLayout(resources)
        content_layout.addWidget(panel)

        self.result_card = StatusCard("", "", "")
        content_layout.addWidget(self.result_card)

        self.local_images_panel = QFrame()
        self.local_images_panel.setObjectName("subtlePanel")
        local_images_layout = QVBoxLayout(self.local_images_panel)
        local_images_layout.setContentsMargins(14, 11, 14, 11)
        local_images_layout.setSpacing(7)
        local_images_heading = QHBoxLayout()
        self.local_images_title = section_label("")
        self.local_images_button = QPushButton("")
        self.local_images_button.setObjectName("primary")
        local_images_heading.addWidget(self.local_images_title)
        local_images_heading.addStretch(1)
        local_images_heading.addWidget(self.local_images_button)
        self.local_images_detail = muted_label("")
        self.local_images_detail.setWordWrap(True)
        local_images_layout.addLayout(local_images_heading)
        local_images_layout.addWidget(self.local_images_detail)
        content_layout.addWidget(self.local_images_panel)

        maintenance = QFrame()
        maintenance.setObjectName("subtlePanel")
        maintenance_layout = QVBoxLayout(maintenance)
        maintenance_layout.setContentsMargins(14, 11, 14, 11)
        maintenance_layout.setSpacing(7)
        self.maintenance_title = section_label("")
        self.maintenance_detail = muted_label("")
        maintenance_actions = QHBoxLayout()
        maintenance_actions.addWidget(self.catalog_button)
        maintenance_actions.addWidget(self.force_link_button)
        maintenance_actions.addStretch(1)
        maintenance_actions.addWidget(self.open_button)
        maintenance_layout.addWidget(self.maintenance_title)
        maintenance_layout.addWidget(self.maintenance_detail)
        maintenance_layout.addLayout(maintenance_actions)
        content_layout.addWidget(maintenance)

        self.help_text = muted_label("")
        content_layout.addWidget(self.help_text)
        content_layout.addStretch(1)

        self.master_picker.path_changed.connect(
            lambda value: self.context.update_paths(master_path=value)
        )
        self.data_picker.path_changed.connect(
            lambda value: self.context.update_paths(veterans_json_path=value)
        )
        self.output_picker.path_changed.connect(
            lambda value: self.context.update_paths(output_dir=value)
        )
        self.extractor_picker.path_changed.connect(
            lambda value: self.context.update_paths(extractor_path=value)
        )
        self.link_button.clicked.connect(lambda: self.start_link())
        self.force_link_button.clicked.connect(lambda: self.start_link(force=True))
        self.extract_button.clicked.connect(self.start_extract)
        self.local_images_button.clicked.connect(self.start_local_images)
        self.catalog_button.clicked.connect(self.start_catalog)
        self.open_button.clicked.connect(self.open_output)
        self.extractor_download.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://github.com/xancia/UmaExtractor/releases/latest"))
        )
        self.umadump_link.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://github.com/Werseter/umadump"))
        )
        self.context.configuration_changed.connect(self.sync_from_context)
        self.context.language_changed.connect(self._language_changed)
        self._local_images_timer = QTimer(self)
        self._local_images_timer.setInterval(60_000)
        self._local_images_timer.timeout.connect(self._refresh_local_images_status)
        self._local_images_timer.start()
        self.retranslate()
        self.refresh_status()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not hasattr(self, "_sources_grid"):
            return
        columns = 1 if self.scroll.viewport().width() < 760 else 2
        if columns == self._source_columns:
            return
        while self._sources_grid.count():
            self._sources_grid.takeAt(0)
        self._source_columns = columns
        for index, (label, picker) in enumerate(self._source_fields):
            if columns == 1:
                row, column = index * 2, 0
            else:
                row, column = (index // 2) * 2, index % 2
            self._sources_grid.addWidget(label, row, column)
            self._sources_grid.addWidget(picker, row + 1, column)
        self._sources_grid.setColumnStretch(0, 1)
        self._sources_grid.setColumnStretch(1, int(columns == 2))

    def _language_changed(self, _language: str) -> None:
        self.retranslate()

    def sync_from_context(self) -> None:
        self.master_picker.set_text(self.context.master_path)
        self.data_picker.set_text(self.context.veterans_json_path)
        self.extractor_picker.set_text(self.context.extractor_path)
        self.output_picker.set_text(self.context.output_dir)
        self.refresh_status()

    def retranslate(self) -> None:
        t = self.context.t
        self.scroll.setAccessibleName(t("Données locales"))
        self.header.set_text(
            t("Données locales"),
            t("Extrais ou sélectionne ta collection, puis prépare-la pour les analyses."),
        )
        self.files_title.setText(t("Sources et sortie"))
        self.prepare_title.setText(t("Préparer la collection"))
        self.master_label.setText(t("Base actuelle du jeu — master.mdb"))
        self.data_label.setText(
            t("Collection exportée — data.json ou trained_chara_data.json")
        )
        self.extractor_label.setText(t("Extracteur — UmaExtractor ou umadump, optionnel pour créer le JSON"))
        self.output_label.setText(t("Dossier de sortie"))
        self.master_picker.dialog_title = t("Sélectionner master.mdb")
        self.master_picker.file_filter = f"master.mdb (*.mdb);;{t('Tous les fichiers')} (*)"
        self.data_picker.dialog_title = t("Sélectionner un export de collection")
        self.data_picker.file_filter = f"JSON (*.json);;{t('Tous les fichiers')} (*)"
        self.extractor_picker.dialog_title = t("Sélectionner UmaExtractor ou umadump")
        self.extractor_picker.file_filter = f"{t('Extracteur')} (*.exe *.py);;{t('Tous les fichiers')} (*)"
        self.output_picker.dialog_title = t("Sélectionner le dossier de sortie")
        for picker in (self.master_picker, self.data_picker, self.extractor_picker, self.output_picker):
            picker.set_button_text(t("Parcourir…"))
        self.extract_button.setText(t("Extraire ma collection"))
        self.local_images_title.setText(t("Visuels locaux du jeu"))
        self.local_images_button.setText(t("Préparer les visuels locaux"))
        self.local_images_button.setToolTip(
            t("Recherche et extrait les portraits, icônes de skills et bannières G1 depuis les fichiers du jeu. Cette action est indépendante de l’extraction des vétérans.")
        )
        self.extract_detail.setText(
            t("Lance l’extracteur configuré, puis relie automatiquement le JSON obtenu.")
        )
        self.link_button.setText(t("Relier un export existant"))
        self.link_detail.setText(
            t("Utilise le JSON déjà sélectionné, sans lancer d’extracteur.")
        )
        self.force_link_button.setText(t("Relier quand même"))
        self.catalog_button.setText(t("Générer les catalogues"))
        self.open_button.setText(t("Ouvrir la sortie"))
        self.maintenance_title.setText(t("Maintenance et fichiers"))
        self.maintenance_detail.setText(
            t("La liaison génère déjà les catalogues ; ces commandes servent surtout au diagnostic et à la reprise.")
        )
        self.extractor_download.setText(t("Télécharger UmaExtractor"))
        self.umadump_link.setText(t("Télécharger umadump"))
        self.help_text.setText(
            t("Les exports restent intacts ; les résultats vont dans le dossier de sortie.")
        )
        self.master_picker.setToolTip(
            t("Base de données du jeu utilisée pour résoudre les costumes, Sparks, skills et courses G1.")
        )
        self.data_picker.setToolTip(
            t("Export JSON de tes vétérans. Il peut être créé par UmaExtractor ou umadump.")
        )
        self.extractor_picker.setToolTip(
            t("Programme externe utilisé uniquement par « Extraire ma collection ».")
        )
        self.output_picker.setToolTip(
            t("Dossier qui reçoit les JSON, CSV, catalogues et rapports générés.")
        )
        self.extract_button.setToolTip(
            t("Exécute l’extracteur configuré, sélectionne le JSON produit et lance sa liaison.")
        )
        self.link_button.setToolTip(
            t("Ne lance aucun extracteur : relie directement le fichier JSON sélectionné.")
        )
        self.force_link_button.setToolTip(
            t("Ignore le cache et reconstruit toutes les sorties. Normalement inutile si l’état est « Prête ».")
        )
        self.catalog_button.setToolTip(
            t("Régénère uniquement les catalogues. La liaison les génère déjà automatiquement.")
        )
        self.open_button.setToolTip(
            t("Ouvre le dossier contenant les fichiers générés.")
        )
        self._refresh_local_images_status()
        for label, picker in (
            (self.master_label, self.master_picker),
            (self.data_label, self.data_picker),
            (self.extractor_label, self.extractor_picker),
            (self.output_label, self.output_picker),
        ):
            label.setBuddy(picker.edit)
            picker.set_accessible_label(label.text(), picker.toolTip())
        self.refresh_status()

    def refresh_status(self) -> None:
        t = self.context.t
        output = Path(self.context.output_dir).expanduser()
        linked = linked_veterans_path(output)
        freshness = linked_data_freshness(
            self.context.master_path,
            self.context.veterans_json_path,
            output,
        )
        self.force_link_button.setVisible(_available_file_mtime(linked) is not None)
        if freshness.state == "ready":
            self.result_card.set_content(
                t("État de la liaison"),
                t("Prête"),
                t("Les artefacts liés correspondent aux sources sélectionnées."),
                "ok",
            )
        elif freshness.state == "inputs_changed":
            self.result_card.set_content(
                t("État de la liaison"),
                t("Sources modifiées"),
                t("Le master.mdb ou l’export de collection a changé depuis la dernière liaison."),
                "warning",
            )
        else:
            self.result_card.set_content(
                t("État de la liaison"),
                t("Pas encore générée"),
                t("Le fichier enrichi apparaîtra ici après la liaison."),
                "neutral",
            )
        self._refresh_local_images_status()

    def _refresh_local_images_status(self) -> None:
        if self._busy:
            return
        status = local_game_image_status(
            self.context.master_path,
            default_image_cache_dir(),
        )
        t = self.context.t
        self._local_images_need_update = status.state not in {
            "ready",
            "unavailable",
        }
        if status.state == "ready":
            detail = t(
                "{count} visuels locaux prêts. Aucun changement détecté dans les fichiers du jeu."
            ).replace("{count}", str(status.extracted_count))
            self.local_images_button.setText(t("Visuels à jour"))
        elif status.state == "updated":
            detail = t(
                "Les fichiers du jeu ont changé depuis la dernière préparation. De nouveaux visuels peuvent être disponibles."
            )
            self.local_images_button.setText(t("Mettre à jour les visuels"))
        elif status.state == "incomplete":
            detail = t(
                "Préparation partielle : {count} visuels extraits, {missing} indisponibles. Tu peux relancer la préparation."
            ).replace("{count}", str(status.extracted_count)).replace(
                "{missing}", str(status.missing_count)
            )
            self.local_images_button.setText(t("Réessayer la préparation"))
        elif status.state == "cache_missing":
            detail = t(
                "Il manque {missing} fichiers dans le cache local. Relance la préparation pour les recréer."
            ).replace("{missing}", str(status.missing_count))
            self.local_images_button.setText(t("Réparer le cache local"))
        elif status.state == "not_prepared":
            detail = t(
                "Les visuels du jeu n’ont pas encore été préparés. Cette tâche est séparée de l’extraction des vétérans."
            )
            self.local_images_button.setText(t("Préparer les visuels locaux"))
        else:
            detail = t(
                "Sélectionne le master.mdb de l’installation du jeu contenant les dossiers meta et dat."
            )
            self.local_images_button.setText(t("Préparer les visuels locaux"))
        self.local_images_detail.setText(detail)
        self.local_images_button.setAccessibleName(
            self.local_images_button.text()
        )
        self.local_images_button.setAccessibleDescription(detail)
        self.local_images_button.setEnabled(
            not self._busy and self._local_images_need_update
        )

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.link_button.setEnabled(not busy)
        self.force_link_button.setEnabled(not busy)
        self.extract_button.setEnabled(not busy)
        self.local_images_button.setEnabled(
            not busy and self._local_images_need_update
        )
        self.catalog_button.setEnabled(not busy)
        if not busy:
            self._refresh_local_images_status()

    def start_link(self, *, force: bool = False) -> None:
        self.context.update_paths(
            master_path=self.master_picker.text(),
            veterans_json_path=self.data_picker.text(),
            output_dir=self.output_picker.text(),
        )
        request = LinkRequest(
            Path(self.context.master_path).expanduser(),
            Path(self.context.veterans_json_path).expanduser(),
            Path(self.context.output_dir).expanduser(),
            force_relink=force,
        )
        operation = partial(run_link, request)
        self.task_requested.emit(operation, self.context.t("Liaison de la collection…"), self._link_done)

    def _link_done(self, result: object) -> None:
        self.refresh_status()
        veteran_count = getattr(result, "veteran_count", 0)
        self.result_card.set_content(
            self.context.t("État de la liaison"),
            self.context.t("Prête"),
            self.context.t("{count} vétérans enrichis").replace("{count}", str(veteran_count)),
            "ok",
        )

    def start_extract(self) -> None:
        self.context.update_paths(
            master_path=self.master_picker.text(),
            output_dir=self.output_picker.text(),
            extractor_path=self.extractor_picker.text(),
        )
        request = ExtractRequest(
            Path(self.context.extractor_path).expanduser(),
            Path(self.context.master_path).expanduser(),
            Path(self.context.output_dir).expanduser(),
        )
        self.task_requested.emit(
            partial(run_extract_and_link, request),
            self.context.t("Extraction et liaison…"),
            self._extract_done,
        )

    def _extract_done(self, result: object) -> None:
        data_path = Path(getattr(result, "data_json_path"))
        self.context.update_paths(veterans_json_path=str(data_path))
        self.data_picker.set_text(str(data_path))
        linked = getattr(result, "link_result", None)
        self._link_done(linked)

    def start_local_images(self) -> None:
        self.context.update_paths(master_path=self.master_picker.text())
        request = LocalGameImagesRequest(
            Path(self.context.master_path).expanduser(),
            default_image_cache_dir(),
        )
        self.task_requested.emit(
            partial(run_prepare_local_game_images, request),
            self.context.t("Préparation des visuels locaux…"),
            self._local_images_done,
        )

    def _local_images_done(self, task_result: object) -> None:
        extraction = getattr(task_result, "extraction", None)
        if extraction is not None:
            image_repository(self.context).reload_local_images()
        self._refresh_local_images_status()

    def start_catalog(self) -> None:
        self.context.update_paths(
            master_path=self.master_picker.text(), output_dir=self.output_picker.text()
        )
        request = CatalogRequest(
            Path(self.context.master_path).expanduser(),
            Path(self.context.output_dir).expanduser(),
        )
        self.task_requested.emit(
            partial(run_catalog, request),
            self.context.t("Génération des catalogues…"),
            self._catalog_done,
        )

    def _catalog_done(self, result: object) -> None:
        count = getattr(result, "skill_count", 0)
        self.result_card.set_content(
            self.context.t("Catalogues skills"),
            self.context.t("Terminés"),
            self.context.t("{count} skills indexées").replace("{count}", str(count)),
            "ok",
        )

    def open_output(self) -> None:
        output = Path(self.output_picker.text()).expanduser()
        try:
            output.mkdir(parents=True, exist_ok=True)
            open_path(output)
        except OSError as exc:
            QMessageBox.critical(
                self,
                self.context.t("Erreur"),
                actionable_error(exc, translate=self.context.t),
            )
