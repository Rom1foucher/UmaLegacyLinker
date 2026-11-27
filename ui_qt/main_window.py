from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QSize, Qt, QThreadPool, Slot
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.backend_process import ProcessTask
from uma_legacy_linker.error_guidance import actionable_error
from uma_legacy_linker.i18n import LANGUAGE_LABELS
from ui_qt.accessibility import describe_control, label_control
from ui_qt.components import ThemedComboBox
from ui_qt.context import AppContext
from uma_legacy_linker.application import APP_NAME, APP_VERSION
from ui_qt.icon_catalog import stateful_icon
from ui_qt.presentation import refresh_theme_palette
from ui_qt.theme import COLORS, apply_application_theme
from ui_qt.typography import application_font, set_text_scale

NAV_ICON_SIZE = QSize(18, 18)
NAV_ICON_KEYS = {
    "home": "nav-home",
    "data": "nav-data",
    "search": "nav-search",
    "transfer": "nav-transfer",
    "weights": "nav-weights",
    "tools": "nav-tools",
}
from ui_qt.pages_home_data import DataPage, HomePage
from ui_qt.pages_search import SearchPage
from ui_qt.pages_tools import ToolsPage
from ui_qt.pages_transfer import TransferPage
from ui_qt.pages_weights import WeightsPage
from ui_qt.workers import FunctionWorker, ProcessFunctionWorker
from ui_qt import profiling


TaskWorker = FunctionWorker | ProcessFunctionWorker


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext | None = None):
        super().__init__()
        self.context = context or AppContext()
        self.thread_pool = QThreadPool.globalInstance()
        self._workers: list[TaskWorker] = []
        self._active_worker: TaskWorker | None = None
        self._busy = False
        self._status_source = "Prêt"
        self._nav_order = ["home", "data", "search", "transfer", "weights", "tools"]
        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_sections: dict[str, QLabel] = {}
        self._pages: dict[str, QWidget] = {}
        self._page_factories: dict[str, Callable[[AppContext], QWidget]] = {
            "home": HomePage,
            "data": DataPage,
            "search": SearchPage,
            "transfer": TransferPage,
            "weights": WeightsPage,
            "tools": ToolsPage,
        }
        self._shortcuts: list[QShortcut] = []
        self.context.appearance_changed.connect(self._appearance_changed)
        self.context.text_scale_changed.connect(self._text_scale_changed)
        self._apply_appearance()
        application = QApplication.instance()
        if application is not None:
            style_hints = application.styleHints()
            color_scheme_changed = getattr(style_hints, "colorSchemeChanged", None)
            if color_scheme_changed is not None:
                color_scheme_changed.connect(self._system_color_scheme_changed)

        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1460, 940)
        self.setMinimumSize(900, 600)

        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(252)
        self.sidebar = sidebar
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(16, 15, 16, 13)
        sidebar_layout.setSpacing(4)

        brand = QLabel("Uma Legacy\nLinker")
        brand.setObjectName("brand")
        sidebar_layout.addWidget(brand)
        badges = QHBoxLayout()
        version = QLabel(f"v{APP_VERSION}")
        version.setObjectName("versionBadge")
        badges.addWidget(version)
        badges.addStretch(1)
        sidebar_layout.addLayout(badges)
        sidebar_layout.addSpacing(9)

        nav_group = QButtonGroup(self)
        nav_group.setExclusive(True)
        nav_sections = (
            ("overview", ("home",)),
            ("prepare", ("data",)),
            ("analyse", ("search", "transfer")),
            ("configure", ("weights", "tools")),
        )
        for section_key, page_keys in nav_sections:
            label = QLabel("")
            label.setObjectName("navSection")
            self._nav_sections[section_key] = label
            sidebar_layout.addWidget(label)
            for key in page_keys:
                button = QPushButton()
                button.setObjectName("nav")
                button.setCheckable(True)
                button.setIcon(
                    stateful_icon(
                        NAV_ICON_KEYS[key],
                        off_color=COLORS["muted"],
                        on_color=COLORS["on_accent"],
                        size=NAV_ICON_SIZE.width(),
                    )
                )
                button.setIconSize(NAV_ICON_SIZE)
                button.clicked.connect(lambda _checked=False, target=key: self.show_page(target))
                nav_group.addButton(button)
                self._nav_buttons[key] = button
                sidebar_layout.addWidget(button)
            sidebar_layout.addSpacing(2)
        sidebar_layout.addStretch(1)

        self.language_label = QLabel("")
        self.language_label.setObjectName("muted")
        self.language_combo = ThemedComboBox()
        for code, label in LANGUAGE_LABELS.items():
            self.language_combo.addItem(label, code)
        self.language_combo.setCurrentIndex(
            max(0, self.language_combo.findData(self.context.language))
        )
        self.language_combo.currentIndexChanged.connect(self._language_selected)
        sidebar_layout.addWidget(self.language_label)
        sidebar_layout.addWidget(self.language_combo)
        outer.addWidget(sidebar)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        self.stack = QStackedWidget()
        # Page and activity log share a splitter: the log opens at a modest
        # height and can be resized, instead of taking a fixed 280 px from
        # pages that need their height (Weights, Search results).
        self.content_splitter = QSplitter(Qt.Orientation.Vertical)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.setHandleWidth(6)
        self.content_splitter.addWidget(self.stack)
        right_layout.addWidget(self.content_splitter, 1)

        self.log_frame = QFrame()
        self.log_frame.setObjectName("panel")
        self.log_frame.setMinimumHeight(110)
        self.log_frame.setVisible(False)
        log_layout = QVBoxLayout(self.log_frame)
        log_layout.setContentsMargins(16, 9, 16, 12)
        log_head = QHBoxLayout()
        self.log_title = QLabel("")
        self.log_title.setObjectName("sectionTitle")
        self.clear_log_button = QPushButton("")
        self.clear_log_button.clicked.connect(lambda: self.log.clear())
        log_head.addWidget(self.log_title)
        log_head.addStretch(1)
        log_head.addWidget(self.clear_log_button)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        log_layout.addLayout(log_head)
        log_layout.addWidget(self.log)
        self.content_splitter.addWidget(self.log_frame)
        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setStretchFactor(1, 0)

        status = QFrame()
        status.setObjectName("sidebar")
        status_layout = QHBoxLayout(status)
        status_layout.setContentsMargins(14, 7, 14, 7)
        self.status_label = QLabel("")
        self.status_label.setObjectName("muted")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(180)
        self.progress.setVisible(False)
        self.log_button = QPushButton("")
        self.log_button.setCheckable(True)
        self.log_button.toggled.connect(self._set_log_visible)
        self.cancel_button = QPushButton("")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._request_cancel)
        status_layout.addWidget(self.status_label, 1)
        status_layout.addWidget(self.progress)
        status_layout.addWidget(self.cancel_button)
        status_layout.addWidget(self.log_button)
        right_layout.addWidget(status)
        outer.addWidget(right, 1)

        self._ensure_page("home")
        self._install_shortcuts()
        self.context.language_changed.connect(self._language_changed)
        self.retranslate()
        self.show_page("home")

    def _set_log_visible(self, visible: bool) -> None:
        self.log_frame.setVisible(visible)
        if visible:
            total = sum(self.content_splitter.sizes()) or self.content_splitter.height()
            log_height = min(180, max(110, total // 4))
            self.content_splitter.setSizes([max(0, total - log_height), log_height])

    def _language_changed(self, _language: str) -> None:
        self.retranslate()

    @Slot(str, str)
    def _appearance_changed(self, _mode: str, _accent: str) -> None:
        self._apply_appearance()

    @Slot(float)
    def _text_scale_changed(self, scale: float) -> None:
        application = QApplication.instance()
        if application is None:
            return
        set_text_scale(scale)
        application.setFont(application_font())
        from ui_qt.transfer_roster import refresh_text_scale

        refresh_text_scale()
        self._apply_appearance()

    @Slot(object)
    def _system_color_scheme_changed(self, _scheme: object) -> None:
        if self.context.ui_theme_mode == "system":
            self._apply_appearance()

    @profiling.profiled("ui")
    def _apply_appearance(self) -> None:
        application = QApplication.instance()
        if application is None:
            return
        set_text_scale(self.context.ui_text_scale)
        application.setFont(application_font())
        scheme = application.styleHints().colorScheme()
        mode, accent = self.context.appearance_preferences()
        apply_application_theme(application, mode, accent, scheme)
        refresh_theme_palette()
        for key, button in self._nav_buttons.items():
            button.setIcon(
                stateful_icon(
                    NAV_ICON_KEYS[key],
                    off_color=COLORS["muted"],
                    on_color=COLORS["on_accent"],
                    size=NAV_ICON_SIZE.width(),
                )
            )
        # Re-rendering every built page costs seconds once results are loaded;
        # hidden pages are refreshed when they are next shown.
        current = self.stack.currentWidget() if hasattr(self, "stack") else None
        self._pages_pending_refresh = {
            key for key, page in self._pages.items() if page is not current
        }
        if current is not None:
            self._refresh_page(current)
        self.update()

    @staticmethod
    def _refresh_page(page: QWidget) -> None:
        refresh = getattr(page, "retranslate", None)
        if callable(refresh):
            refresh()

    def _ensure_page(self, key: str) -> QWidget:
        existing = self._pages.get(key)
        if existing is not None:
            return existing
        started = profiling.now()
        with profiling.measure("page", f"{key} construct"):
            page = self._page_factories[key](self.context)
        profiling.after_idle("page", f"{key} first open until idle", started)
        self._pages[key] = page
        self.stack.addWidget(page)
        if key == "home":
            assert isinstance(page, HomePage)
            page.navigate_requested.connect(self.show_page)
        task_signal = getattr(page, "task_requested", None)
        if task_signal is not None:
            task_signal.connect(self.start_task)
        setter = getattr(page, "set_busy", None)
        if callable(setter):
            setter(self._busy)
        return page

    def _install_shortcuts(self) -> None:
        for index, key in enumerate(self._nav_order, start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.activated.connect(lambda target=key: self.show_page(target))
            self._shortcuts.append(shortcut)
        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(self._trigger_primary_action)
            self._shortcuts.append(shortcut)

    def _current_page_key(self) -> str | None:
        current = self.stack.currentWidget()
        return next(
            (key for key, page in self._pages.items() if page is current),
            None,
        )

    def _trigger_primary_action(self) -> None:
        if self._busy:
            return
        key = self._current_page_key()
        page = self._pages.get(key or "")
        if page is None:
            return
        actions = {
            "home": lambda: self.show_page("data"),
            "data": getattr(page, "start_extract", None),
            "search": getattr(page, "run_current_family", None),
            "transfer": getattr(page, "start_analysis", None),
            "weights": getattr(page, "save_profile", None),
            "tools": getattr(page, "save_integration", None),
        }
        action = actions.get(key or "")
        if callable(action):
            action()

    @profiling.profiled("ui")
    def retranslate(self) -> None:
        t = self.context.t
        self.cancel_button.setText(t("Annuler la tâche"))
        labels = {
            "home": "Accueil",
            "data": "Données locales",
            "search": "Recherche de lignées",
            "transfer": "Transfer Helper",
            "weights": "Pondérations",
            "tools": "Paramètres",
        }
        for key, source in labels.items():
            translated = t(source)
            self._nav_buttons[key].setText(translated)
            self._nav_buttons[key].setAccessibleName(translated)
        section_labels = {
            "overview": "VUE D’ENSEMBLE",
            "prepare": "PRÉPARER",
            "analyse": "ANALYSER",
            "configure": "CONFIGURER",
        }
        for key, source in section_labels.items():
            self._nav_sections[key].setText(t(source))
        self.language_label.setText(t("Langue"))
        self.log_title.setText(t("Journal d’exécution"))
        self.clear_log_button.setText(t("Effacer"))
        self.log_button.setText(t("Journal"))
        self.status_label.setText(t(self._status_source))
        label_control(self.language_label, self.language_combo)
        describe_control(self.clear_log_button, t("Effacer le journal"))
        describe_control(self.log, t("Journal d’exécution"))
        describe_control(self.log_button, t("Journal"), t("Journal d’exécution"))
        describe_control(self.cancel_button, t("Annuler la tâche"))
        describe_control(
            self.progress,
            t("Progression de la tâche"),
            t(self._status_source),
        )

    @Slot(int)
    def _language_selected(self, _index: int) -> None:
        code = str(self.language_combo.currentData() or "fr")
        self.context.set_language(code)

    @Slot(str)
    def show_page(self, key: str) -> None:
        # Compatibility for home shortcuts and integrations saved by v1.7.x.
        if key in {"optimizer", "online"}:
            key = "search"
        if key not in self._nav_order:
            return
        started = profiling.now()
        page = self._ensure_page(key)
        pending = getattr(self, "_pages_pending_refresh", set())
        if key in pending:
            pending.discard(key)
            self._refresh_page(page)
        self.stack.setCurrentWidget(page)
        profiling.after_idle("page", f"{key} show until idle", started)
        self._nav_buttons[key].setChecked(True)

    def append_log(self, message: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self.log.appendPlainText(f"[{timestamp}] {self.context.t(message)}")
        scrollbar = self.log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def set_status(self, source: str) -> None:
        self._status_source = source
        self.status_label.setText(self.context.t(source))
        self.progress.setAccessibleDescription(self.context.t(source))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for page in self._pages.values():
            setter = getattr(page, "set_busy", None)
            if callable(setter):
                setter(busy)
        self.language_combo.setEnabled(not busy)
        self.progress.setVisible(busy)
        if not busy:
            self.progress.setValue(0)

    @Slot(object, str, object)
    def start_task(
        self,
        operation: Callable[..., Any] | ProcessTask,
        title: str,
        on_success: Callable[[object], None],
    ) -> None:
        if self._busy:
            QMessageBox.information(
                self,
                self.context.t("Opération en cours"),
                self.context.t("Attends la fin du calcul actuel avant d’en lancer un autre."),
            )
            return
        self._set_busy(True)
        self._status_source = title
        self.status_label.setText(title)
        self.progress.setValue(1)
        self.progress.setAccessibleDescription(title)
        self.append_log(title)

        worker: TaskWorker
        if isinstance(operation, ProcessTask):
            worker = ProcessFunctionWorker(operation)
        else:
            worker = FunctionWorker(operation)
        self._workers.append(worker)
        self._active_worker = worker
        self.cancel_button.setEnabled(True)
        worker.signals.progress.connect(self._task_progress)
        worker.signals.log.connect(self.append_log)
        worker.signals.result.connect(
            lambda result, label=title: self._task_result(on_success, result, label)
        )
        worker.signals.error.connect(self._task_error)
        worker.signals.cancelled.connect(self._task_cancelled)
        worker.signals.finished.connect(lambda: self._task_finished(worker))
        self.thread_pool.start(worker)

    def _request_cancel(self) -> None:
        worker = self._active_worker
        if worker is None:
            return
        worker.request_cancel()
        self.cancel_button.setEnabled(False)
        self._status_source = "Annulation demandée — arrêt à la prochaine étape…"
        self.status_label.setText(self.context.t(self._status_source))
        self.append_log(self.context.t(self._status_source))

    @Slot()
    def _task_cancelled(self) -> None:
        self._status_source = "Tâche annulée."
        self.append_log(self.context.t(self._status_source))

    @Slot(int, str)
    def _task_progress(self, value: int, message: str) -> None:
        self.progress.setValue(max(0, min(100, value)))
        self._status_source = message
        self.status_label.setText(self.context.t(message))
        self.progress.setAccessibleDescription(self.context.t(message))

    def _task_result(
        self,
        callback: Callable[[object], None],
        result: object,
        label: str = "",
    ) -> None:
        try:
            with profiling.measure("ui", f"result callback: {label}"):
                callback(result)
        except Exception as exc:
            raw_message = f"Erreur d’affichage : {exc}"
            self.append_log(raw_message)
            QMessageBox.critical(
                self,
                self.context.t("Erreur"),
                actionable_error(raw_message, translate=self.context.t),
            )

    @Slot(str, str)
    def _task_error(self, message: str, trace: str) -> None:
        self.append_log(message)
        self.log.appendPlainText(trace)
        self.log_button.setChecked(True)
        QMessageBox.critical(
            self,
            self.context.t("L’opération a échoué"),
            actionable_error(message, translate=self.context.t),
        )

    def _task_finished(self, worker: TaskWorker) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        if worker is self._active_worker:
            self._active_worker = None
        self.cancel_button.setEnabled(False)
        self._set_busy(False)
        if not self._status_source.startswith(
            "Recherche partielle : la cohorte large a échoué"
        ):
            self.set_status("Prêt")
        for page in self._pages.values():
            refresher = getattr(page, "refresh", None)
            if callable(refresher) and page is self._pages.get("home"):
                refresher()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._busy:
            event.accept()
            return
        answer = QMessageBox.question(
            self,
            self.context.t("Calcul en cours"),
            self.context.t("Un calcul est encore en cours. Fermer l’application maintenant ?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            worker = self._active_worker
            if worker is not None:
                worker.request_cancel(force=True)
            event.accept()
        else:
            event.ignore()
