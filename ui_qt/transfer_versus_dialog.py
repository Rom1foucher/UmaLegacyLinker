"""Transfer decision dialog built from the application's typography and materials."""
from __future__ import annotations

from html import escape
import re

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QFrame, QGridLayout, QGraphicsOpacityEffect, QHBoxLayout,
    QLabel, QPushButton, QScrollArea, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget,
)

from ui_qt.components import run_modal
from ui_qt.avatar import AsyncAvatarProvider
from ui_qt.image_assets import image_repository
from ui_qt.theme import COLORS, SPARK_COLORS
from ui_qt.transfer_comparison_dialog import TransferComparisonDialog
from ui_qt.transfer_versus import versus_model, role_summary
from ui_qt.transfer_versus_grouped import ContextColumn, GroupedVersus, VersusCard, versus_for
from ui_qt.typography import FONT_FAMILY_MONO, css_point_size
from uma_legacy_linker.i18n import profile_label
from uma_legacy_linker.veteran_identity import (
    canonical_veteran_label, format_rank_score, game_rank_label,
)


def _label(text, name="", parent=None):
    label = QLabel(parent)
    label.setAccessibleName(text)
    symbols = "★☆○⟳"
    if any(symbol in text for symbol in symbols):
        family = next((name for name in ("Segoe UI Symbol", "DejaVu Sans", "Arial Unicode MS")
                       if QFontDatabase.hasFamily(name)), "sans-serif")
        markup = escape(text)
        for symbol in symbols:
            markup = markup.replace(symbol, f'<span style="font-family: {family};">{symbol}</span>')
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(markup)
    else:
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


class ElidedLabel(QLabel):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.full_text = str(text)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(self.full_text)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight, max(0, self.width() - 8)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange,
                            event.Type.ApplicationFontChange):
            QTimer.singleShot(0, self._elide)


def _mono(label, multiplier=1.0, bold=False):
    font = QFont(label.font())
    font.setFamily(FONT_FAMILY_MONO)
    font.setPointSizeF(max(8, font.pointSizeF()) * multiplier)
    font.setBold(bold)
    label.setFont(font)


def _short_course_context(role, context_key, contexts):
    context = (contexts or {}).get(str(context_key or "")) or {}
    key = str(context.get("course_key") or context_key or "").casefold()
    match = re.search(r"(cm|loh)(\d+)[_:-]+([a-z]+)[_:-]+(\d{3,4})", key)
    if not match:
        return ""
    family, edition, venue, distance = match.groups()
    venue_names = {"nakayama": "Nakayama", "tokyo": "Tokyo", "kyoto": "Kyoto",
                   "hanshin": "Hanshin", "chukyo": "Chukyo", "sapporo": "Sapporo",
                   "kokura": "Kokura", "niigata": "Niigata", "fukushima": "Fukushima"}
    venue = venue_names.get(venue, venue.title())
    label = "LoH" if family == "loh" else "CM"
    return f"{label}{edition} {venue} {distance} m"


class PipStrip(QWidget):
    """Only circles are painted. Labels, totals and provenance are real widgets."""

    def __init__(self, context, row, values, emphasized, parent=None):
        super().__init__(parent)
        self.values = values
        self.color = SPARK_COLORS.get(row.kind, SPARK_COLORS["other"])[2]
        self.emphasized = emphasized
        self.slots = 1 if row.presence else 3
        self.dot = max(6, round(self.fontMetrics().height() * .36))
        self.gap = max(3, self.dot // 2)
        self.group_gap = self.dot + self.gap
        sources = [context.t("Soi"), context.t("GP A"), context.t("GP B")]
        details = ", ".join(f"{sources[index]} {value}" for index, value in enumerate(values))
        unit = context.t("porteurs") if row.presence else context.t("étoiles")
        description = f"{row.name} : {sum(values)} {unit}, {details}"
        self.setAccessibleName(description)
        self.setToolTip(description)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        width = sum(max(self.slots, value) * (self.dot + self.gap) - self.gap
                    for value in self.values) + self.group_gap * (len(self.values)-1)
        return QSize(width + 4, max(28, self.fontMetrics().height()+8))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y = 2, (self.height()-self.dot)/2
        color = QColor(self.color if self.emphasized else COLORS["muted"])
        for value in self.values:
            for index in range(max(self.slots, value)):
                painter.setPen(QPen(color if index < value else QColor(COLORS["border"]), 1))
                painter.setBrush(color if index < value else Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QRectF(x, y, self.dot, self.dot))
                x += self.dot+self.gap
            x += self.group_gap-self.gap


class TransferVersusDialog(QDialog):
    """A non-modal comparison following the selected roster entry."""

    def __init__(self, context, records, comparison_model, settings, parent=None):
        super().__init__(parent)
        self.context, self.records = context, records
        self.comparison_model, self.settings = comparison_model or {}, settings or {}
        self.candidate = {}
        self.model_data = None
        self.opponent_index = 0
        self.show_grandparent_details = False
        self.pip_strips = []
        self.row_widgets = []
        self.opponent_buttons = []
        self.avatars = AsyncAvatarProvider(image_repository(context), 76, self)
        self.avatars.changed.connect(self._refresh_portraits)
        self.portrait_labels = []
        self.setWindowTitle(context.t("Pourquoi cette copie ?"))
        self.resize(900, 600)
        self.setMinimumSize(760, 420)
        self.setMaximumSize(2000, 1400)
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.activated.connect(self.close)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(8)
        self.header = QWidget()
        self.header_layout = QVBoxLayout(self.header)
        self.header_layout.setContentsMargins(8, 4, 8, 0)
        self.header_layout.setSpacing(6)
        root.addWidget(self.header)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setAccessibleName(context.t("Comparaison des copies"))
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        root.addWidget(self.scroll, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.model_details_button = QPushButton(context.t("Arbre et détails"))
        self.model_details_button.setObjectName("nav")
        self.model_details_button.clicked.connect(self._open_audit)
        actions.addWidget(self.model_details_button)
        root.addLayout(actions)

    def set_candidate(self, candidate):
        if not candidate:
            return
        self.candidate = candidate
        self.show_grandparent_details = False
        self.model_data = versus_model(candidate, self.records, self.comparison_model,
                                       self.settings, self.context.t, self.context.language)
        self.opponent_index = 0
        self.setWindowTitle(self.context.t("Pourquoi cette copie ?") + " — " + canonical_veteran_label(candidate))
        self._render()
        self.scroll.verticalScrollBar().setValue(0)
        if not self.isVisible():
            self.layout().activate()
            content = self.scroll.widget()
            if content is not None:
                content.adjustSize()
            screen = self.screen().availableGeometry() if self.screen() else None
            if screen:
                content_height = content.sizeHint().height() if content is not None else 0
                header_height = self.header.sizeHint().height()
                action_height = self.model_details_button.sizeHint().height()
                margins = self.layout().contentsMargins()
                fixed_height = (margins.top() + margins.bottom() + header_height
                                + action_height + 2 * self.layout().spacing() + 8)
                width = min(max(self.width(), 820), screen.width() - 48)
                height = min(max(fixed_height + content_height, 460), screen.height() - 72)
                self.resize(width, height)
                self.move(screen.center().x() - width // 2, screen.center().y() - height // 2)
            else:
                self.adjustSize()

    def _select_opponent(self, index):
        self.opponent_index = index
        self._render()

    def _render(self):
        data, t = self.model_data, self.context.t
        if data is None:
            return
        old = self.scroll.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.pip_strips, self.portrait_labels = [], []
        self.row_widgets = []
        self.opponent_buttons = []
        while self.header_layout.count():
            item = self.header_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget():
                        child.widget().hide()
                        child.widget().deleteLater()
        content = QWidget()
        content.setMaximumWidth(900)
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(8, 0, 8, 8)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.headline = _label(data.title or t("Pourquoi cette copie ?"), "lineageTitle")
        self.headline.setStyleSheet(
            f"font-size:{css_point_size('heading')}; font-weight:700;"
        )
        self.header_layout.addWidget(self.headline)
        opponent = data.opponents[self.opponent_index] if data.opponents else None
        self.subtitle = _label(opponent.subtitle if opponent else data.subtitle, "muted")
        self.subtitle.setStyleSheet(f"font-size:{css_point_size('body_large')};")
        if self.subtitle.text():
            self.header_layout.addWidget(self.subtitle)
        if opponent and opponent.boundary:
            self.header_layout.addWidget(_label(t("Limite de tolérance"), "pillWarning"))
        if len(data.opponents) > 1:
            selectors = QHBoxLayout()
            self.opponent_group = QButtonGroup(self.header)
            for index, item in enumerate(data.opponents):
                button = QPushButton(format_rank_score(item.record.get("rank_score")))
                button.setObjectName("nav")
                button.setCheckable(True)
                button.setChecked(index == self.opponent_index)
                button.setToolTip(canonical_veteran_label(item.record))
                button.clicked.connect(lambda _checked=False, selected=index: self._select_opponent(selected))
                self.opponent_group.addButton(button)
                self.opponent_buttons.append(button)
                selectors.addWidget(button)
            if data.extra_opponents:
                selectors.addWidget(_label(t("+{count} dans l’audit").format(count=data.extra_opponents), "muted"))
            selectors.addStretch(1)
            self.header_layout.addLayout(selectors)

        if opponent:
            layout.addWidget(self._lineage_panel(opponent))

        footer = []
        if opponent:
            distinct = {role_summary(role, t, self.context.language) for role in opponent.roles}
            if len(distinct) > 1:
                footer.append(t("et {count} autres rôles").format(count=len(distinct)-1))
        self.footer = _label("\n".join(footer), "muted")
        if footer:
            layout.addWidget(self.footer)
        self.scroll.setWidget(content)
        self._refresh_portraits()

    def _set_grandparent_details(self, enabled):
        if self.show_grandparent_details == enabled:
            return
        scroll_position = self.scroll.verticalScrollBar().value()
        self.show_grandparent_details = enabled
        self._render()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(scroll_position))

    def _grandparent_segmented(self, t):
        control = QFrame()
        control.setObjectName("versusSegmented")
        layout = QHBoxLayout(control)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        group = QButtonGroup(control)
        group.setExclusive(True)
        for label, separated in ((t("GP groupés"), False), (t("GP séparés"), True)):
            button = QPushButton(label)
            button.setObjectName("versusSegmentedOption")
            button.setCheckable(True)
            button.setChecked(self.show_grandparent_details == separated)
            button.clicked.connect(
                lambda _checked=False, selected=separated: self._set_grandparent_details(selected)
            )
            group.addButton(button)
            layout.addWidget(button)
        control.setToolTip(t("Afficher les facteurs des GP ensemble ou séparément"))
        return control

    def _lineage_panel(self, opponent):
        """Compare both pedigrees in aligned columns, as requested by the user."""
        t = self.context.t
        panel = QFrame()
        panel.setObjectName("versusRows")
        panel.setMaximumWidth(860)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        group = self.candidate.get("comparison_group")
        same_costume = [row for row in self.records
                        if group and row.get("comparison_group") == group]
        competitive = any(item.get("kind") == "performance"
                          for row in same_costume
                          for item in row.get("portfolio_required_for") or [])
        course = ""
        if opponent.roles:
            role_data = opponent.roles[0]
            axes = [profile_label(axis, str(role_data[axis]), self.context.language)
                    for axis in ("surface", "distance", "style") if role_data.get(axis)]
            prefix = t("Futur GP") if opponent.mode == "grandparent" else t("Parent")
            course = _short_course_context(role_data, role_data.get("context_key"),
                                           self.comparison_model.get("contexts"))
            axes_text = " · ".join(axes)
        else:
            prefix = t("Inventaire de lignée")
            axes_text = t("Aucun rôle ciblé")
        context_bar = QFrame()
        context_bar.setObjectName("lineageRoleBar")
        context_layout = QVBoxLayout(context_bar)
        context_layout.setContentsMargins(10, 7, 10, 7)
        context_layout.setSpacing(5)
        role_row = QHBoxLayout()
        role_row.setContentsMargins(0, 0, 0, 0)
        role_row.setSpacing(8)
        role_row.addWidget(_label(prefix, "lineageRoleBadge"))
        axes_label = _label(axes_text, "lineageRoleAxes")
        axes_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        role_row.addWidget(axes_label, 1)
        context_layout.addLayout(role_row)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)
        def context_chip(text):
            chip = ElidedLabel(text)
            chip.setObjectName("lineageContextChip")
            chip.setWordWrap(False)
            chip.setToolTip(text)
            chip.setMaximumWidth(250)
            return chip
        if course:
            meta_row.addWidget(context_chip(course))
        if opponent.roles and opponent.mode == "grandparent":
            meta_row.addWidget(context_chip(t("Seuls ses sparks comptent")))
        if not competitive:
            meta_row.addWidget(_label(t("Costume conservé pour son identité"), "pillWarning"))
        if opponent.mode != "grandparent":
            self.grandparent_toggle = self._grandparent_segmented(t)
            meta_row.addWidget(self.grandparent_toggle)
        if meta_row.count():
            meta_row.addStretch(1)
            context_layout.addLayout(meta_row)
        if not self.show_grandparent_details:
            loop_settings = (self.comparison_model.get("metadata", {}).get("loop_protection")
                             or self.settings.get("loop_protection") or {})
            loop_names = set(loop_settings.get("skills") or [])
            for values in (loop_settings.get("preset_skills") or {}).values():
                loop_names.update(values or [])
            loop_names = self._loop_display_names(loop_names, (self.candidate, opponent.record))
            reason_data = self.candidate.get("transfer_reason") or {}
            asset = str(reason_data.get("subject") or "") if reason_data.get("code") == "carries_asset" else None
            if asset:
                asset = re.sub(r"^\d+\s*[★☆]\s*", "", asset).strip()
            pinned = loop_names if reason_data.get("code") == "loop_carrier" else set()
            selected_context = None
            if opponent.roles:
                selected_role = opponent.roles[0]
                selected_context = (
                    selected_role["role"], selected_role["context_key"],
                    selected_role["ace_index"], "shown",
                )
            grouped_data = versus_for(self.candidate, opponent.record, self.comparison_model,
                                      asset=asset, pinned=pinned, context=selected_context,
                                      use_candidate_context=False)
            if not grouped_data["context"].get("course") and grouped_data["context"].get("key"):
                grouped_data["context"]["course"] = _short_course_context(
                    (self.comparison_model.get("contexts") or {}).get(grouped_data["context"]["key"]) or {},
                    grouped_data["context"]["key"], self.comparison_model.get("contexts"),
                )
            self.row_widgets = grouped_data["top"] + grouped_data["more"]
            kept_record = opponent.record if self.model_data.transferred else self.candidate
            leaving_record = self.candidate if self.model_data.transferred else opponent.record
            def card(record, label, leaving, kept):
                identity = self._lineage_members(record)
                root = identity[0]
                card_name = str(root.get("card_name") or "")
                match = re.match(r"\[([^\]]+)\]", card_name)
                costume = match.group(1) if match else ""
                name = str(root.get("uma_name") or card_name)
                portrait = self.avatars.avatar(root.get("card_id"))
                grandparents = [(self.avatars.avatar(gp.get("card_id")),
                                 str(gp.get("uma_name") or gp.get("card_name") or ""))
                                for gp in identity[1:3] if gp]
                reason = self._kept_summary(record, t, opponent.roles, self.context.language) if kept else ""
                card_widget = VersusCard(label, format_rank_score(record.get("rank_score")),
                                         game_rank_label(record.get("rank")), name, costume,
                                         portrait, grandparents, reason, leaving)
                card_widget.main_card_id = root.get("card_id")
                card_widget.gp_card_ids = [gp.get("card_id") for gp in identity[1:3] if gp]
                return card_widget
            left_card = card(self.candidate,
                             t("À transférer") if self.model_data.transferred else t("Gardée"),
                             self.model_data.transferred, kept_record is self.candidate)
            right_card = card(opponent.record,
                              t("Gardée") if self.model_data.transferred else t("Copie comparée"),
                              False, kept_record is opponent.record)
            extra_toggle = None
            if opponent.mode != "grandparent":
                extra_toggle = self._grandparent_segmented(t)
                self.grandparent_toggle = extra_toggle
            grouped = GroupedVersus(
                grouped_data, "", "", loop_names, t,
                left_card=left_card, right_card=right_card,
                center=ContextColumn(grouped_data, t, extra=extra_toggle),
            )
            outer.addWidget(grouped)
            return panel

        outer.addWidget(context_bar)
        records = [self.candidate, opponent.record]
        members = [self._lineage_members(record) for record in records]
        parent_signatures = [
            tuple((str(member.get("card_id") or ""),
                   str(member.get("card_name") or member.get("uma_name") or "").casefold())
                  for member in lineage[1:])
            for lineage in members
        ]
        same_parents = (all(card_id or name for signature in parent_signatures for card_id, name in signature)
                        and parent_signatures[0] == parent_signatures[1])
        if same_parents:
            badge = _label(t("Mêmes parents · seules leurs propres sparks diffèrent"), "lineageContextChip")
            badge.setObjectName("lineageSameParentsBadge")
            badge.setWordWrap(False)
            role_row.addWidget(badge)
        disabled_ancestors = opponent.mode == "grandparent" or same_parents
        separate_gp_details = self.show_grandparent_details and not disabled_ancestors
        column_count = 3 if disabled_ancestors else 7 if separate_gp_details else 5
        center_column = 1 if disabled_ancestors else 3 if separate_gp_details else 2
        lineage_orders = ((0,), (0,)) if disabled_ancestors else (
            ((2, 1, 0), (0, 1, 2)) if separate_gp_details else ((0,), (0,)))
        table = QGridLayout()
        table.setContentsMargins(0, 0, 0, 0)
        table.setObjectName("lineageGrid")
        table.setHorizontalSpacing(6)
        table.setVerticalSpacing(4)
        for index in range(column_count):
            table.setColumnStretch(index, 3 if disabled_ancestors and index != center_column
                                   else 1 if disabled_ancestors else
                                   2 if index in (0, 1, 2, 4, 5, 6) else 4)
        def member_column(side, member_index=0):
            if disabled_ancestors:
                return side * 2
            if separate_gp_details and side == 0:
                return 2 - member_index
            if separate_gp_details:
                return 4 + member_index
            return (0 if side == 0 else 3) + (0 if member_index == 0 else 1)
        def side_start(side):
            if disabled_ancestors:
                return side * 2
            if separate_gp_details:
                return 0 if side == 0 else 4
            return 0 if side == 0 else 3

        def member_tile(member, member_index):
            tile = QWidget()
            tile.setObjectName("lineageMember")
            tile.setMinimumHeight(46)
            tile_layout = QHBoxLayout(tile)
            tile_layout.setContentsMargins(4, 4, 4, 4)
            tile_layout.setSpacing(6)
            portrait = QLabel()
            portrait.setFixedSize(34, 38)
            portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
            portrait.setObjectName("versusPortrait")
            portrait.setAccessibleName(str(member.get("card_name") or member.get("uma_name") or ""))
            self.portrait_labels.append((portrait, member))
            tile_layout.addWidget(portrait)
            member_details = QVBoxLayout()
            member_details.setContentsMargins(0, 0, 0, 0)
            member_details.setSpacing(1)
            position = _label((t("Soi"), t("GP A"), t("GP B"))[member_index], "lineagePosition")
            member_details.addWidget(position)
            display_name = str(member.get("uma_name") or member.get("card_name") or t("Inconnu"))
            label = ElidedLabel(display_name)
            label.setObjectName("lineageName")
            label.setMaximumHeight(30)
            label.setWordWrap(False)
            label.setToolTip(str(member.get("card_name") or display_name))
            member_details.addWidget(label)
            tile_layout.addLayout(member_details, 1)
            inactive = disabled_ancestors and member_index > 0
            tile.setProperty("inactive", inactive)
            if inactive:
                opacity = QGraphicsOpacityEffect(tile)
                opacity.setOpacity(.48)
                tile.setGraphicsEffect(opacity)
            return tile
        side_names = (t("À transférer") if self.model_data.transferred else t("Cette copie"),
                      t("Gardée") if self.model_data.transferred or self.model_data.code == "protected"
                      else t("Copie comparée"))
        accent_kind = ("versusStudied" if self.model_data.transferred else "versusKept")
        for side, lineage in enumerate(members):
            side_header = QWidget()
            side_header.setObjectName(accent_kind if side == (0 if self.model_data.transferred else 1) else "mutedPanel")
            side_layout = QVBoxLayout(side_header)
            side_layout.setContentsMargins(0, 2, 0, 4)
            side_layout.setSpacing(0)
            title = _label(side_names[side], "lineageSideTitle")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rank = _label(f"{format_rank_score(records[side].get('rank_score'))} {game_rank_label(records[side].get('rank'))}", "muted")
            rank.setAlignment(Qt.AlignmentFlag.AlignCenter)
            side_layout.addWidget(title)
            side_layout.addWidget(rank)
            if side == 1 and self.model_data.transferred:
                summary = self._kept_summary(records[side], t, opponent.roles, self.context.language)
                if summary:
                    reason_label = _label(summary, "muted")
                    reason_label.setObjectName("lineageKeptReason")
                    reason_label.setMaximumHeight(34)
                    side_layout.addWidget(reason_label)
            member_indices = lineage_orders[side]
            table.addWidget(side_header, 0, side_start(side), 1,
                            1 if disabled_ancestors else 3 if separate_gp_details else 2)
            if disabled_ancestors or separate_gp_details:
                for member_index in member_indices:
                    tile = member_tile(lineage[member_index], member_index)
                    table.addWidget(tile, 1, member_column(side, member_index))
            else:
                table.addWidget(member_tile(lineage[0], 0), 1, member_column(side, 0))
                gp_group = QFrame()
                gp_group.setObjectName("lineageGrandparentGroup")
                gp_layout = QHBoxLayout(gp_group)
                gp_layout.setContentsMargins(8, 6, 8, 6)
                gp_layout.setSpacing(10)
                for member_index in (1, 2):
                    member = lineage[member_index]
                    portrait = QLabel()
                    portrait.setFixedSize(38, 42)
                    portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    portrait.setObjectName("lineageGrandparentPortrait")
                    card_name = str(member.get("card_name") or member.get("uma_name") or t("Inconnu"))
                    portrait.setAccessibleName(f"{t(('GP A', 'GP B')[member_index-1])}: {card_name}")
                    portrait.setToolTip(portrait.accessibleName())
                    self.portrait_labels.append((portrait, member))
                    gp_layout.addWidget(portrait)
                table.addWidget(gp_group, 1, member_column(side, 1))

            # Future-GP mode only compares the selected copy's own Sparks.

        categories = (
            ("blue_stat", t("Bleu")),
            ("red_aptitude", t("Rose")),
            ("unique", t("Vert")),
        )

        def spark_factor_cell(member, kind, source_name=""):
            text = self._factor_cell(member, kind)
            relevant = self._factor_relevant(member, kind, opponent.roles[0] if opponent.roles else None)
            if source_name:
                text = f"{source_name} · {text}"
            cell = _label(text, "lineageSpark" if relevant else "lineageInactive")
            cell.setMaximumHeight(48)
            if relevant:
                cell.setStyleSheet(f"color: {SPARK_COLORS.get(kind, SPARK_COLORS['other'])[2]};")
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            return cell

        category_start = 3 if disabled_ancestors else 2
        for row_index, (kind, caption) in enumerate(categories, start=category_start):
            name = _label(caption, "lineageCategory")
            name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            table.addWidget(name, row_index, center_column)
            for side, lineage in enumerate(members):
                if disabled_ancestors or separate_gp_details:
                    for member_index in lineage_orders[side]:
                        table.addWidget(spark_factor_cell(lineage[member_index], kind), row_index,
                                        member_column(side, member_index))
                else:
                    table.addWidget(spark_factor_cell(lineage[0], kind), row_index,
                                    member_column(side, 0), Qt.AlignmentFlag.AlignVCenter)
                    gp_factors = QFrame()
                    gp_factors.setObjectName("lineageSparkGroup")
                    gp_factor_layout = QVBoxLayout(gp_factors)
                    gp_factor_layout.setContentsMargins(3, 3, 3, 3)
                    gp_factor_layout.setSpacing(2)
                    for member_index in (1, 2):
                        member = lineage[member_index]
                        factor_row = QWidget()
                        factor_row_layout = QHBoxLayout(factor_row)
                        factor_row_layout.setContentsMargins(2, 1, 2, 1)
                        factor_row_layout.setSpacing(4)
                        portrait = QLabel()
                        portrait.setFixedSize(20, 22)
                        portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        portrait.setObjectName("lineageGrandparentPortrait")
                        card_name = str(member.get("card_name") or member.get("uma_name") or t("Inconnu"))
                        gp_label = t(("GP A", "GP B")[member_index-1])
                        portrait.setAccessibleName(f"{gp_label}: {card_name}")
                        portrait.setToolTip(portrait.accessibleName())
                        self.portrait_labels.append((portrait, member))
                        factor_row_layout.addWidget(portrait)
                        factor_row_layout.addWidget(spark_factor_cell(member, kind), 1)
                        gp_factor_layout.addWidget(factor_row)
                    table.addWidget(gp_factors, row_index, member_column(side, 1))

        white_kinds = {"white_skill", "white_race", "white_useful", "white_priority", "scenario"}
        white_rows = [row for row in (*opponent.rows, *opponent.omitted) if row.kind in white_kinds]
        if not opponent.roles:
            white_rows = [row for row in white_rows if row.delta != 0]
        keeper_delta = 1 if self.model_data.transferred else -1
        favorable = sorted((row for row in white_rows if row.delta * keeper_delta > 0),
                           key=lambda row: (-row.importance, row.name.casefold()))
        concessions = sorted((row for row in white_rows if row.delta * keeper_delta < 0),
                             key=lambda row: (-row.importance, row.name.casefold()))
        priority_order = sorted((row for row in white_rows if row.importance > 0),
                                key=lambda row: (-row.importance, -abs(row.delta), row.name.casefold()))
        priority_level = {}
        for index, row in enumerate(priority_order):
            priority_level[row.key] = "high" if index < 3 else "medium" if index < 6 else "normal"
        keeper_index = 1 if self.model_data.transferred else 0
        keeper_score = format_rank_score(records[keeper_index].get("rank_score"))
        row_index = category_start + len(categories)
        displayed = favorable + concessions
        remaining = [row for row in white_rows if row not in displayed]
        sections = (
            (t("Skills blancs en faveur de {name}").format(name=keeper_score), favorable),
            (t("Ce que l’on perd"), concessions),
        )
        loop_settings = self.settings.get("loop_protection") or {}
        loop_names = list(loop_settings.get("skills") or [])
        for values in (loop_settings.get("preset_skills") or {}).values():
            loop_names.extend(values or [])
        normalize = lambda value: "".join(char for char in str(value).casefold() if char.isalnum())
        loop_keys = {normalize(value) for value in loop_names}
        for heading, rows in sections:
            if not rows:
                continue
            title = _label(heading, "lineageSection")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            table.addWidget(title, row_index, 0, 1, column_count)
            row_index += 1
            for row in rows:
                self.row_widgets.append(row)
                line = QWidget()
                line.setObjectName("lineageWhiteRow")
                line_layout = QHBoxLayout(line)
                line_layout.setContentsMargins(8, 3, 8, 3)
                line_layout.setSpacing(8)

                source_groups = []
                source_names = ((t("Soi"),) if disabled_ancestors else
                                (t("Parent"), t("GP A"), t("GP B")))
                for side, values in enumerate((row.left, row.right)):
                    source_group = QWidget()
                    source_layout = QHBoxLayout(source_group)
                    source_layout.setContentsMargins(0, 0, 0, 0)
                    source_layout.setSpacing(3)
                    member_order = list(range(len(values)))
                    if side == 0:
                        member_order.reverse()
                    source_cells = {}
                    for member_index in member_order:
                        if not separate_gp_details and not disabled_ancestors and member_index > 0:
                            continue
                        value = values[member_index]
                        source_name = source_names[min(member_index, len(source_names)-1)]
                        source_cell = QWidget()
                        source_cell_layout = QHBoxLayout(source_cell)
                        source_cell_layout.setContentsMargins(0, 0, 0, 0)
                        source_cell_layout.setSpacing(3)
                        source_tag = _label(source_name, "lineageSourceTag")
                        source_tag.setProperty("lineageParent", not disabled_ancestors and member_index == 0)
                        source_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        source_cell_layout.addWidget(source_tag)
                        strip = PipStrip(self.context, row, (value,), value > 0)
                        strip.setObjectName("lineagePips")
                        detail = f"{row.name} · {source_name}: {value}★"
                        strip.setAccessibleName(detail)
                        strip.setToolTip(detail)
                        self.pip_strips.append(strip)
                        source_cell_layout.addWidget(strip)
                        source_cells[member_index] = source_cell
                    if not separate_gp_details and not disabled_ancestors and len(values) >= 3:
                        gp_pips = QFrame()
                        gp_pips.setObjectName("lineageGrandparentPips")
                        gp_pips_layout = QHBoxLayout(gp_pips)
                        gp_pips_layout.setContentsMargins(4, 2, 4, 2)
                        gp_pips_layout.setSpacing(5)
                        gp_indices = (2, 1) if side == 0 else (1, 2)
                        gp_identity = QWidget()
                        gp_identity_layout = QHBoxLayout(gp_identity)
                        gp_identity_layout.setContentsMargins(0, 0, 0, 0)
                        gp_identity_layout.setSpacing(1)
                        gp_details = []
                        for member_index in gp_indices:
                            member = members[side][member_index]
                            portrait = QLabel()
                            portrait.setFixedSize(17, 19)
                            portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
                            portrait.setObjectName("lineageGrandparentPortrait")
                            card_name = str(member.get("card_name") or member.get("uma_name") or t("Inconnu"))
                            gp_label = t(("GP A", "GP B")[member_index-1])
                            portrait.setAccessibleName(f"{gp_label}: {card_name}")
                            portrait.setToolTip(portrait.accessibleName())
                            self.portrait_labels.append((portrait, member))
                            gp_identity_layout.addWidget(portrait)
                            gp_details.append(f"{gp_label} · {card_name}: {values[member_index]}★")
                        gp_pips_layout.addWidget(gp_identity)
                        total_value = sum(values)
                        own_value = values[0]
                        value_text = f"{total_value}★" if total_value else "—"
                        if own_value and own_value != total_value:
                            value_text += f"  ({own_value}★)"
                        combined_value = _label(value_text, "lineageGroupedValue")
                        combined_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        combined_value.setToolTip("\n".join(gp_details) + f"\n{t('Soi')}: {own_value}★")
                        gp_pips_layout.addWidget(combined_value)
                        gp_pips.setToolTip("\n".join(gp_details))
                        source_layout.addWidget(gp_pips if side == 0 else source_cells[0])
                        source_layout.addWidget(source_cells[0] if side == 0 else gp_pips)
                    else:
                        for member_index in member_order:
                            source_layout.addWidget(source_cells[member_index])
                    source_groups.append(source_group)

                left_total = _label(f"{sum(row.left)}★", "muted")
                right_total = _label(f"{sum(row.right)}★", "muted")
                left_total.setObjectName("lineageSparkTotal")
                right_total.setObjectName("lineageSparkTotal")
                _mono(left_total, 1.0, True)
                _mono(right_total, 1.0, True)
                label_name = row.name
                if row.kind == "white_race":
                    label_name = t("Course · {name}").format(name=label_name)
                elif row.kind == "scenario":
                    label_name = t("Scénario · {name}").format(name=label_name)
                is_loop = row.kind == "white_skill" and normalize(row.name) in loop_keys
                if is_loop:
                    label_name = "⟳ " + label_name
                name = ElidedLabel(label_name)
                name.setObjectName("lineageSparkName")
                level = priority_level.get(row.key, "normal")
                if level == "high":
                    name.setObjectName("lineageSparkNameHigh")
                elif level == "medium":
                    name.setObjectName("lineageSparkNameMedium")
                name.setAlignment(Qt.AlignmentFlag.AlignCenter)
                name.setMinimumWidth(200)
                name.setMaximumWidth(360)
                name.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
                tooltip_details = [row.name]
                if row.kind == "white_race":
                    tooltip_details.append(t("Spark de course"))
                elif row.kind == "scenario":
                    tooltip_details.append(t("Spark de scénario"))
                if is_loop:
                    tooltip_details.append(t("Skill protégé pour la boucle"))
                    if row.remaining_sources:
                        tooltip_details.append(t("Encore porté par {ids}").format(ids=", ".join(row.remaining_sources[:4])))
                    else:
                        tooltip_details.append(t("Dernière source connue dans la collection"))
                name.setToolTip("\n".join(tooltip_details))
                line_layout.addStretch(1)
                line_layout.addWidget(source_groups[0])
                line_layout.addWidget(left_total)
                line_layout.addWidget(name)
                line_layout.addWidget(right_total)
                line_layout.addWidget(source_groups[1])
                line_layout.addStretch(1)
                table.addWidget(line, row_index, 0, 1, column_count)
                row_index += 1
        omitted_white_count = len(remaining)
        if omitted_white_count > 0:
            totals = _label(t("Autres écarts ({count} sparks)").format(count=omitted_white_count), "muted")
            totals.setAlignment(Qt.AlignmentFlag.AlignCenter)
            left_total = sum(sum(row.left) for row in remaining)
            right_total = sum(sum(row.right) for row in remaining)
            left_summary = _label(f"{left_total}★", "muted")
            right_summary = _label(f"{right_total}★", "muted")
            _mono(left_summary, .9, True)
            _mono(right_summary, .9, True)
            summary = QWidget()
            summary_layout = QHBoxLayout(summary)
            summary_layout.setContentsMargins(8, 0, 8, 0)
            summary_layout.addWidget(left_summary)
            summary_layout.addStretch(1)
            summary_layout.addWidget(totals)
            summary_layout.addStretch(1)
            summary_layout.addWidget(right_summary)
            table.addWidget(summary, row_index, 0, 1, column_count)
        outer.addLayout(table)
        return panel

    @staticmethod
    def _lineage_members(record):
        source = record.get("comparison_veteran") or record
        lineage = source.get("when_used_as_parent") or {}
        return [source, lineage.get("grandparent_1") or {}, lineage.get("grandparent_2") or {}]

    @staticmethod
    def _loop_display_names(keys, records):
        wanted = {str(key).casefold(): str(key) for key in keys}
        names = set(wanted.values())
        for record in records:
            root = record.get("comparison_veteran") or record
            lineage = root.get("when_used_as_parent") or {}
            for member in (root, lineage.get("grandparent_1") or {}, lineage.get("grandparent_2") or {}):
                factors = ((member.get("factors") or {}).get("by_type") or {}).get("white_skill") or []
                for factor in factors:
                    identifiers = (factor.get("catalog_key"), factor.get("skill_id"), factor.get("factor_id"))
                    if any(str(identifier).casefold() in wanted for identifier in identifiers if identifier is not None):
                        names.add(str(factor.get("name") or ""))
        return {name for name in names if name}

    @staticmethod
    def _factor_cell(member, kind):
        factors = ((member.get("factors") or {}).get("by_type") or {}).get(kind) or []
        if not factors:
            return "—"
        factor = factors[0]
        return f"{factor.get('stars', 0)}★ {factor.get('name') or ''}".strip()

    @staticmethod
    def _factor_relevant(member, kind, role):
        if kind != "red_aptitude" or not role:
            return True
        factors = ((member.get("factors") or {}).get("by_type") or {}).get(kind) or []
        if not factors:
            return True
        factor_name = "".join(char for char in str(factors[0].get("name") or "").casefold()
                              if char.isalnum())
        axes = ("surface", "distance", "style")
        wanted = {"".join(char for char in str(role.get(axis) or "").casefold()
                          if char.isalnum()) for axis in axes}
        aliases = {
            "front_runner": "frontrunner", "pace_chaser": "pacechaser",
            "late_surger": "latesurger", "end_closer": "endcloser",
        }
        wanted.update(aliases.get(str(role.get(axis) or "").casefold(), "")
                      for axis in axes)
        return bool(factor_name) and factor_name in wanted

    @staticmethod
    def _kept_summary(record, t, roles=(), language="fr"):
        reason = record.get("transfer_reason") or {}
        if record.get("is_locked"):
            return t("Gardée car verrouillée en jeu.")
        held = [row for row in (reason.get("roles") or roles or ()) if row.get("held", True)]
        role_count = len(held)
        subject = str(reason.get("subject") or "")
        if reason.get("code") == "carries_asset" and subject and role_count:
            return t("{score} reste : elle porte aussi {asset} et tient {count} rôles.").format(
                score=format_rank_score(record.get("rank_score")), asset=subject, count=role_count)
        if held:
            first = role_summary(held[0], t, language)
            more = t(" · +{count} rôles").format(count=max(0, role_count - 1)) if role_count > 1 else ""
            template = "Gardée : tient {role}{more}." if role_count != 1 else "Gardée : tient {role}."
            return t(template).format(role=first, more=more)
        if subject and reason.get("code") in {"carries_asset", "holds_role"}:
            return t("Gardée pour {reason}.").format(reason=subject)
        return t("Gardée pour le costume.")

    def _refresh_portraits(self):
        for label, record in self.portrait_labels:
            portrait = self.avatars.avatar(record.get("card_id"))
            if portrait is not None:
                if portrait.size() != label.size():
                    portrait = portrait.scaled(
                        label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                label.setPixmap(portrait)
            else:
                label.setText(str(record.get("uma_name") or "?")[:1])
        for card in self.scroll.findChildren(VersusCard):
            main = self.avatars.avatar(getattr(card, "main_card_id", None))
            if main is not None:
                card.main_portrait_label.setPixmap(main.scaled(
                    card.main_portrait_label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
            for label, card_id in zip(card.gp_portrait_labels, getattr(card, "gp_card_ids", ())):
                portrait = self.avatars.avatar(card_id)
                if portrait is not None:
                    label.setPixmap(portrait.scaled(
                        label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation))

    def _open_audit(self):
        alternatives = [item.record for item in self.model_data.opponents] if self.model_data else []
        ids = {str(row.get("trained_chara_id")) for row in alternatives}
        for reference in (self.candidate.get("transfer_reason") or {}).get("refs") or []:
            identifier = str(reference.get("trained_chara_id"))
            if identifier in ids:
                continue
            record = next((row for row in self.records
                           if str(row.get("trained_chara_id")) == identifier), None)
            if record:
                alternatives.append(record)
                ids.add(identifier)
        if alternatives and self.comparison_model.get("contexts"):
            run_modal(TransferComparisonDialog(self.context, self.candidate, alternatives,
                                     self.comparison_model, self))
            return
        from ui_qt.presentation import transfer_detail_html
        dialog = QDialog(self)
        dialog.setWindowTitle(self.context.t("Audit…"))
        dialog.resize(1000, 760)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setHtml(transfer_detail_html(self.candidate, self.context.language))
        layout.addWidget(browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
