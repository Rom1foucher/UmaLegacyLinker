"""Grouped face-to-face body (uma.moe style), ranked by impact.

Pure builder (`grouped_versus`) + passive widget (`GroupedVersus`).
Each Spark row shows the lineage total and, in brackets, the copy's own stars.
Rows are ranked by impact (role weight x star gap); a diverging bar shows which
copy the gap favours and how much it weighs. Nothing is computed in the widget.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from uma_legacy_linker.transfer_comparison import factor_inventory
from ui_qt.rank_badges import rank_pixmap
from ui_qt.theme import COLORS, SPARK_COLORS
from ui_qt.transfer_explanation import spark_duel
from ui_qt.typography import css_point_size

KINDS = ("blue_stat", "red_aptitude", "unique", "white_skill", "white_race", "scenario")
# Without a targeted role there is no model weight: race Sparks count half, as a player would rate them.
NO_ROLE_WEIGHT = {"white_race": 0.5, "unique": 0.5}
BAR_W, VALUE_W, LABEL_W = 90, 74, 250


def pick_context(candidate: dict, model: dict) -> tuple[str, str, int, str] | None:
    """(role, context_key, ace_index, origin) to compare on; origin is 'shown' or 'best'.

    Never compare without a role when one exists: without model weights the ranking
    falls back to raw star gaps and looks arbitrary.
    """
    reason = candidate.get("transfer_reason") or {}
    for role in reason.get("roles") or []:
        if role.get("context_key") and role.get("ace_index") is not None:
            return role["role"], role["context_key"], int(role["ace_index"]), "shown"
    gap = reason.get("gap_role") or {}
    scores = ((candidate.get("comparison_profiles") or {}).get(gap.get("role")) or {}).get(gap.get("context_key")) or []
    if scores:
        best_ace = max((i for i, v in enumerate(scores) if v is not None), key=lambda i: scores[i], default=None)
        if best_ace is not None:
            return gap["role"], gap["context_key"], best_ace, "shown"
    worst = (candidate.get("dominated_by") or {}).get("worst_context") or {}
    if worst.get("context_key") and worst.get("ace_index") is not None:
        return worst["role"], worst["context_key"], int(worst["ace_index"]), "shown"
    for role, field in (("parent", "best_parent_context"), ("grandparent", "best_grandparent_context")):
        best = candidate.get(field) or {}
        key = best.get("context_key")
        aces = ((model.get("contexts") or {}).get(key) or {}).get("aces") or []
        index = next((i for i, ace in enumerate(aces) if ace.get("card_id") == best.get("ace_card_id")), None)
        if key and index is not None:
            return role, key, index, "best"
    return None


def versus_for(candidate: dict, opponent: dict, model: dict, asset: str | None = None,
               pinned: Iterable[str] = (), *,
               context: tuple[str, str, int, str] | None = None,
               use_candidate_context: bool = True) -> dict[str, Any]:
    """Single entry point: picks the context and builds rows with the SAME role.

    Use this instead of calling pick_context and grouped_versus separately, so the
    role shown in the header can never disagree with the numbers. Pass the
    selected duel context and disable candidate inference for a roleless duel.
    """
    if context is None and use_candidate_context:
        context = pick_context(candidate, model)
    role, key, ace, origin = context if context else ("parent", None, None, "none")
    data = grouped_versus(candidate, opponent, model, key, ace, role, pinned=pinned, asset=asset)
    data["context"] = {"role": role, "key": key, "ace": ace, "origin": origin,
                       **context_labels(model, key)}
    return data


def context_labels(model: dict, key: str | None) -> dict[str, str]:
    """Human labels for a context key: profile ('Turf · Long · End Closer') and course ('CM24 Kyoto Turf 3200 m')."""
    context = (model.get("contexts") or {}).get(key) or {}
    words = lambda value: " ".join(part.capitalize() for part in str(value or "").split("_"))
    profile = " · ".join(words(context.get(axis)) for axis in ("surface", "distance", "style") if context.get(axis))
    course = ""
    if context.get("course_key"):
        head = str(context.get("label") or "").split(" · ")[0]
        parts = [part.strip() for part in head.replace("—", "|").split("|") if part.strip()]
        course = f"{parts[0]} {parts[-1]}" if len(parts) > 1 else head
    return {"profile": profile, "course": course}


def grouped_versus(candidate: dict, opponent: dict, model: dict, context_key: str | None,
                   ace_index: int | None, role: str = "parent", pinned: Iterable[str] = (),
                   asset: str | None = None, top: int = 4, more: int = 6) -> dict[str, Any]:
    """Rows ranked by impact. `pinned` names (loop skills) come first; `asset` (a 3★ or a
    protected skill) comes before them and compares own stars only, as the asset is defined."""
    left, right = factor_inventory(candidate, role), factor_inventory(opponent, role)
    relevance = None
    if context_key is not None and ace_index is not None:
        duel = spark_duel(candidate, opponent, model, context_key, ace_index, role, limit=999)
        if duel.get("available"):
            relevance = {}
            for item in duel.get("all_factors") or []:
                stars = max(1, int(item["left_stars"]), int(item["right_stars"]))
                weight = 0.0 if item.get("is_inactive") else float(item["priority"]) / stars
                relevance[tuple(item["key"])] = weight

    def value(entry):
        if not entry:
            return 0, 0
        own = int(entry.get("direct_stars") or 0)
        return (int(entry["stars"]) if role == "parent" else own), own

    pinned_names = {name.casefold() for name in pinned}
    asset_name = asset.casefold() if asset else None
    rows, ignored, identical = [], [], 0
    for key in left.keys() | right.keys():
        if key[0] not in KINDS:
            continue
        l_entry, r_entry = left.get(key), right.get(key)
        (lt, lo), (rt, ro) = value(l_entry), value(r_entry)
        if lt == rt == 0:
            continue
        name = (l_entry or r_entry)["name"]
        weight = NO_ROLE_WEIGHT.get(key[0], 1.0) if relevance is None else relevance.get(key, 0.0)
        is_asset = name.casefold() == asset_name
        if is_asset:
            (lt, lo), (rt, ro) = (lo, lo), (ro, ro)
        is_pinned = is_asset or name.casefold() in pinned_names
        if weight <= 0 and not is_pinned:
            ignored.append(name)
            continue
        if lt == rt and not is_pinned:
            identical += 1
            continue
        rows.append({"key": key, "kind": key[0], "name": name, "left": (lt, lo), "right": (rt, ro),
                     "impact": 0.0 if is_asset else weight * abs(rt - lt), "pinned": is_pinned,
                     "asset": is_asset})
    rows.sort(key=lambda r: (not r["asset"], not r["pinned"], -r["impact"], r["name"].casefold()))
    rest = rows[top + more:]
    peak = max((r["impact"] for r in rows), default=0.0) or 1.0
    for r in rows:
        r["bar"] = r["impact"] / peak
    return {"role": role, "top": rows[:top], "more": rows[top:top + more],
            "rest": {"count": len(rest), "left": sum(r["left"][0] for r in rest),
                     "right": sum(r["right"][0] for r in rest)},
            "ignored": sorted(set(ignored), key=str.casefold), "identical": identical}


class ImpactBar(QWidget):
    """Shape only: a bar growing from the centre side toward the favoured copy."""

    def __init__(self, fraction: float, toward_left: bool, color: str, parent=None):
        super().__init__(parent)
        self.fraction, self.toward_left, self.color = max(0.0, min(1.0, fraction)), toward_left, QColor(color)
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event):
        if not self.fraction:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        lit = max(1, min(5, round(self.fraction * 5)))
        gap = 3
        segment_width = max(1.0, (self.width() - gap * 4) / 5)
        for index in range(5):
            offset = 4 - index if self.toward_left else index
            painter.setBrush(self.color if index < lit else QColor(COLORS["line"]))
            painter.drawRect(QRectF(offset * (segment_width + gap), 0, segment_width, self.height()))


def value_html(total: int, win: bool) -> str:
    muted = COLORS["muted"]
    if not total:
        return f"<span style='color:{muted}'>—</span>"
    return f"<b>{total}★</b>" if win else f"<span style='color:{muted}'>{total}★</span>"


class ParentMarker(QWidget):
    """Compact person glyph marking stars carried directly by the parent."""

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(12, 14)
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.color = QColor(COLORS["muted"])

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawEllipse(QRectF(4, 0, 4, 4))
        shoulders = QPainterPath()
        shoulders.moveTo(1, 13)
        shoulders.cubicTo(1, 8, 3, 6, 6, 6)
        shoulders.cubicTo(9, 6, 11, 8, 11, 13)
        shoulders.closeSubpath()
        painter.drawPath(shoulders)


class GroupedVersus(QWidget):
    def __init__(self, data: dict[str, Any], left_label: str, right_label: str,
                 loop_names: Iterable[str] = (), t: Callable[[str], str] = lambda s: s,
                 left_card: QWidget | None = None, right_card: QWidget | None = None,
                 center: QWidget | None = None, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(6)
        for column, width in enumerate((BAR_W, VALUE_W, LABEL_W, VALUE_W, BAR_W)):
            self.grid.setColumnMinimumWidth(column, width)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(4, 1)
        outer.addLayout(self.grid)
        outer.setAlignment(self.grid, Qt.AlignmentFlag.AlignTop)
        self.row, self.role, self.t = 0, data["role"], t
        self.loops = {name.casefold() for name in loop_names}

        for card, column in ((left_card, 0), (right_card, 3)):
            if card is not None:
                # Ignored: a card's text must never widen its side of the grid.
                card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                self.grid.addWidget(card, 0, column, 1, 2)
        if center is not None:
            center.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self.grid.addWidget(center, 0, 2, Qt.AlignmentFlag.AlignCenter)
        if left_card is not None or right_card is not None or center is not None:
            self.row = 1

        if data["top"]:
            self._section(t("Ce qui pèse le plus"))
            for row in data["top"]:
                self._spark(row, strong=True)
        if data["more"]:
            self._section(t("Autres écarts"))
            for row in data["more"]:
                self._spark(row, strong=False)
        rest = data["rest"]
        if rest["count"]:
            label = self._name(
                t("{n} petits écarts").format(n=rest["count"]), COLORS["muted"], "body", False
            )
            self._cells(None, value_html(rest["left"], False), label,
                        value_html(rest["right"], False))

        notes = []
        if data["identical"]:
            notes.append((t("1 spark identique") if data["identical"] == 1 else t("{n} sparks identiques").format(n=data["identical"])))
        if data["ignored"]:
            notes.append(t("Ne comptent pas pour ce rôle : {names}").format(names=", ".join(data["ignored"][:6])
                         + (" …" if len(data["ignored"]) > 6 else "")))
        for note in notes:
            line = QLabel(note)
            line.setWordWrap(True)
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.setStyleSheet(f"color:{COLORS['muted']}; font-size:{css_point_size('caption')};")
            outer.addWidget(line)
        # The scroll area can be much taller than the natural comparison. Keep
        # the rows at the top instead of distributing spare height between them.
        outer.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _section(self, text: str) -> None:
        label = QLabel(text.upper(), objectName="versusSection")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet(f"color:{COLORS['muted']}; font-size:{css_point_size('caption')}; font-weight:700; "
                            "letter-spacing:1px; padding-top:10px;")
        self.grid.addWidget(label, self.row, 0, 1, 5)
        self.row += 1

    def _name(self, text: str, color: str, role: str, bold: bool) -> QLabel:
        label = QLabel(objectName="sparkName")
        label.setWordWrap(False)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet(
            f"color:{color}; font-size:{css_point_size(role)}; font-weight:{700 if bold else 400};"
        )
        label.setToolTip(text)
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, LABEL_W - 8))
        return label

    def _spark(self, row: dict[str, Any], strong: bool) -> None:
        kind = row["kind"]
        name_box = QWidget()
        name_box.setObjectName("sparkNameBox")
        name_layout = QHBoxLayout(name_box)
        name_layout.setContentsMargins(2, 0, 2, 0)
        name_layout.setSpacing(5)
        name_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if kind in {"blue_stat", "red_aptitude", "unique"}:
            marker = QFrame()
            marker.setFixedSize(8, 8)
            marker.setStyleSheet(
                f"background:{SPARK_COLORS[kind][2]}; border:0; border-radius:0;"
            )
            marker.setAccessibleName(self.t({
                "blue_stat": "Bleu", "red_aptitude": "Rose", "unique": "Vert"
            }[kind]))
            name_layout.addWidget(marker)
        tags = []
        if kind == "white_race":
            tags.append(self.t("Course").upper())
        elif kind == "scenario":
            tags.append(self.t("Scénario").upper())
        if row["name"].casefold() in self.loops:
            tags.append(self.t("Boucle").upper())
        for text in tags:
            tag = QLabel(text, objectName="sparkTag")
            tag.setStyleSheet(
                f"color:{COLORS['muted']}; font-size:{css_point_size('micro')}; "
                "font-weight:700; letter-spacing:0.06em;"
            )
            tag.setWordWrap(False)
            name_layout.addWidget(tag)
        (lt, lo), (rt, ro) = row["left"], row["right"]
        role = "body_large" if strong else "body"
        bar = (row["bar"], lt > rt) if lt != rt and not row.get("asset") and row["bar"] >= 0.1 else None
        name_layout.addWidget(self._name(row["name"], COLORS["text"], role, strong), 1)
        self._cells(bar, value_html(lt, lt > rt),
                    name_box,
                    value_html(rt, rt > lt), role,
                    left_own=lo if self.role == "parent" and 0 < lo < lt else 0,
                    right_own=ro if self.role == "parent" and 0 < ro < rt else 0)

    def _cells(self, bar, left_html: str, label: QWidget, right_html: str,
               role: str = "body", left_own: int = 0, right_own: int = 0) -> None:
        if bar is not None:
            fraction, toward_left = bar
            widget = ImpactBar(fraction, toward_left, COLORS["muted"])
            self.grid.addWidget(widget, self.row, 0 if toward_left else 4, Qt.AlignmentFlag.AlignVCenter)
        for column, html, align, own in (
            (1, left_html, Qt.AlignmentFlag.AlignRight, left_own),
            (3, right_html, Qt.AlignmentFlag.AlignLeft, right_own),
        ):
            value_cell = QWidget()
            value_cell.setObjectName("sparkValueCell")
            cell_layout = QHBoxLayout(value_cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(3)
            cell_layout.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            value = QLabel(html, objectName="sparkValue")
            value.setTextFormat(Qt.TextFormat.RichText)
            value.setWordWrap(False)
            value.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            value.setStyleSheet(f"font-size:{css_point_size(role)};")
            cell_layout.addWidget(value)
            if own:
                cell_layout.addWidget(ParentMarker(self.t("Parent")))
                own_stars = QLabel(f"({own}★)", objectName="sparkOwnStars")
                own_stars.setWordWrap(False)
                own_stars.setStyleSheet(
                    f"color:{COLORS['muted']}; font-size:{css_point_size('caption')};"
                )
                cell_layout.addWidget(own_stars)
            self.grid.addWidget(value_cell, self.row, column)
        self.grid.addWidget(label, self.row, 2)
        self.row += 1


class VersusCard(QFrame):
    """Identity card: full uma name, costume, score and rank; GPs as portraits only."""

    def __init__(self, tag: str, score: str, rank: str, uma_name: str, costume: str,
                 portrait: QPixmap | None = None, gp_portraits: Iterable[tuple[QPixmap | None, str]] = (),
                 reason: str = "", leaving: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("versusCardLeaving" if leaving else "versusCard")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)
        picture = QLabel()
        picture.setFixedSize(48, 48)
        self.main_portrait_label = picture
        if portrait is not None:
            picture.setPixmap(portrait.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        row.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        tag_label = QLabel(tag.upper())
        self._tag_label = tag_label
        tag_label.setObjectName("liveryTag" if leaving else "etiquette")
        tag_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        text.addWidget(tag_label, 0, Qt.AlignmentFlag.AlignLeft)
        score_row = QHBoxLayout()
        score_row.setSpacing(5)
        score_label = QLabel(score, objectName="versusScore")
        self._score_label = score_label
        score_label.setToolTip(score)
        score_row.addWidget(score_label)
        rank_label = QLabel()
        rank_label.setFixedSize(24, 24)
        rank_label.setToolTip(rank)
        rank_value = str(rank or "").strip()[:1].upper()
        if rank_value in "SABCDEFG" and rank_value:
            rank_label.setPixmap(rank_pixmap(rank_value, 24))
        score_row.addWidget(rank_label, 0, Qt.AlignmentFlag.AlignVCenter)
        score_row.addStretch(1)
        text.addLayout(score_row)
        name_label = QLabel(f"<b>{uma_name}</b>")
        name_label.setStyleSheet(f"font-size:{css_point_size('body_large')};")
        name_label.setWordWrap(True)
        name_label.setMinimumWidth(0)
        text.addWidget(name_label)
        costume_label = QLabel(costume)
        costume_label.setStyleSheet(
            f"color:{COLORS['muted']}; font-size:{css_point_size('caption')};"
        )
        costume_label.setWordWrap(True)
        costume_label.setMinimumWidth(0)
        text.addWidget(costume_label)
        portraits = QHBoxLayout()
        portraits.setSpacing(4)
        self.gp_portrait_labels = []
        for pixmap, name in gp_portraits:
            gp = QLabel()
            gp.setFixedSize(24, 24)
            gp.setToolTip(name)  # GP names on hover only
            if pixmap is not None:
                gp.setPixmap(pixmap.scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            portraits.addWidget(gp)
            self.gp_portrait_labels.append(gp)
        portraits.addStretch(1)
        text.addLayout(portraits)
        if reason:
            why = QLabel(reason)
            why.setWordWrap(True)
            why.setMinimumWidth(0)
            why.setStyleSheet(f"font-size:{css_point_size('caption')};")
            text.addWidget(why)
        text.addStretch(1)
        row.addLayout(text, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not hasattr(self, "_score_label"):
            return
        # Preserve full scores at large text scales; the portrait is optional
        # when the card is too narrow to display both portrait and identity.
        layout = self.layout()
        margins = layout.contentsMargins()
        identity_width = max(
            self._tag_label.sizeHint().width(),
            self._score_label.sizeHint().width() + 24 + 5,
        )
        required = margins.left() + margins.right() + identity_width + 48 + 10
        compact = self.width() < required
        self.main_portrait_label.setFixedWidth(0 if compact else 48)
        layout.setSpacing(0 if compact else 10)


class ContextColumn(QWidget):
    """Centre of the header: what the two copies are compared on."""

    def __init__(self, data: dict[str, Any], t: Callable[[str], str] = lambda s: s,
                 extra: QWidget | None = None, parent=None):
        super().__init__(parent)
        context = data.get("context") or {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        role = t("Parent") if context.get("role") == "parent" else t("Futur GP")
        if context.get("origin") == "best":
            role = t("Son meilleur rôle : {role}").format(role=role)
        elif context.get("origin") == "none":
            role = t("Lignée complète")
        lines = [(role, f"color:{COLORS.get('blue', COLORS['accent'])}; font-weight:700; font-size:{css_point_size('body')};")]
        if context.get("profile"):
            lines.append((context["profile"].replace(" · ", ", "), f"font-size:{css_point_size('body')};"))
        if context.get("course"):
            lines.append((context["course"], f"color:{COLORS['muted']}; font-size:{css_point_size('caption')};"))
        if context.get("role") == "grandparent":
            lines.append((t("seuls ses propres sparks comptent"), f"color:{COLORS['muted']}; font-size:{css_point_size('caption')};"))
        column.addWidget(QLabel("VS", styleSheet=f"color:{COLORS['muted']}; font-size:{css_point_size('caption')}; font-weight:700; letter-spacing:2px;"),
                         0, Qt.AlignmentFlag.AlignHCenter)
        for text, style in lines:
            label = QLabel(text)
            label.setStyleSheet(style)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setMaximumWidth(LABEL_W)
            label.setWordWrap(True)
            column.addWidget(label)
        if extra is not None:
            column.addWidget(extra, 0, Qt.AlignmentFlag.AlignHCenter)
