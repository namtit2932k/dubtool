"""Interactive subtitle style editor with live vector preview (PySide6).

Renders a WYSIWYG preview matching Stage 7 (libass) output:
- Size percentage (50..200%, presets 75/85/100/115/125/150%)
- Vertical position from bottom edge (0..40%, presets 2/5/8/10/15/20/25%)
- Text color (#RRGGBB)
- Background color (#RRGGBB) + opacity (0% transparent / 45% / 78% / 100%)
- Outline color (#RRGGBB)
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from dubtool.app import i18n
from dubtool.app.ui.theme import (
    BG_CARD,
    BG_INPUT,
    BORDER_HOVER,
    BORDER_INPUT,
    BORDER_SUBTLE,
    EMERALD,
    TEXT_MUTED,
    TEXT_PRIMARY,
    set_button_variant,
)
from dubtool.stages.s7_subtitles import normalize_hex_color

SIZE_PRESETS = (75, 85, 100, 115, 125, 150)
VPOS_PRESETS = (2, 5, 8, 10, 15, 20, 25)
BG_OPACITY_PRESETS = (
    (0, "sub.bg_transparent"),
    (45, "sub.bg_light"),
    (78, "sub.bg_dark_default"),
    (100, "sub.bg_solid"),
)

DEFAULT_SUBTITLE_STYLE = {
    "sub_size_pct": 100,
    "sub_vertical_pos_pct": 5,
    "sub_text_color": "#FFFFFF",
    "sub_bg_color": "#000000",
    "sub_bg_opacity": 78,
    "sub_outline_color": "#000000",
}


class SubtitlePreviewWidget(QWidget):
    """Live vector video frame preview showing how burned subtitles will look."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._size_pct: int = 100
        self._vpos_pct: int = 5
        self._text_color: str = "#FFFFFF"
        self._bg_color: str = "#000000"
        self._bg_opacity: int = 78
        self._outline_color: str = "#000000"
        self._portrait: bool = False
        self._dark_scene: bool = False
        self.setMinimumHeight(164)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize

        return QSize(460, 180)

    def set_style(
        self,
        *,
        size_pct: int,
        vertical_pos_pct: int,
        text_color: str,
        bg_color: str,
        bg_opacity: int,
        outline_color: str,
    ) -> None:
        self._size_pct = max(50, min(200, int(size_pct)))
        self._vpos_pct = max(0, min(40, int(vertical_pos_pct)))
        self._text_color = normalize_hex_color(text_color, "#FFFFFF")
        self._bg_color = normalize_hex_color(bg_color, "#000000")
        self._bg_opacity = max(0, min(100, int(bg_opacity)))
        self._outline_color = normalize_hex_color(outline_color, "#000000")
        self.update()

    def set_portrait(self, portrait: bool) -> None:
        self._portrait = bool(portrait)
        self.update()

    def set_dark_scene(self, dark: bool) -> None:
        self._dark_scene = bool(dark)
        self.update()

    def _draw_bright_scene(self, p: QPainter, r: QRectF) -> None:
        # Sky gradient
        sky = QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
        sky.setColorAt(0.0, QColor("#74B9FF"))
        sky.setColorAt(0.55, QColor("#C7ECEE"))
        sky.setColorAt(0.68, QColor("#DFF9FB"))
        p.fillRect(r, sky)

        # Soft clouds
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 210))
        p.drawEllipse(QPointF(r.left() + r.width() * 0.20, r.top() + r.height() * 0.22), r.width() * 0.14, r.height() * 0.13)
        p.drawEllipse(QPointF(r.left() + r.width() * 0.30, r.top() + r.height() * 0.18), r.width() * 0.11, r.height() * 0.12)
        p.drawEllipse(QPointF(r.left() + r.width() * 0.78, r.top() + r.height() * 0.25), r.width() * 0.16, r.height() * 0.14)

        # Distant hills
        far_hill = QPainterPath()
        far_hill.moveTo(r.left(), r.bottom())
        far_hill.lineTo(r.left(), r.top() + r.height() * 0.64)
        far_hill.cubicTo(
            r.left() + r.width() * 0.30, r.top() + r.height() * 0.50,
            r.left() + r.width() * 0.68, r.top() + r.height() * 0.52,
            r.right(), r.top() + r.height() * 0.62,
        )
        far_hill.lineTo(r.right(), r.bottom())
        far_hill.closeSubpath()
        p.setBrush(QColor("#78A55A"))
        p.drawPath(far_hill)

        # Foreground sunlit meadow
        fg_grad = QLinearGradient(r.left(), r.top() + r.height() * 0.60, r.left(), r.bottom())
        fg_grad.setColorAt(0.0, QColor("#589A3F"))
        fg_grad.setColorAt(1.0, QColor("#2D5E22"))
        meadow = QPainterPath()
        meadow.moveTo(r.left(), r.bottom())
        meadow.lineTo(r.left(), r.top() + r.height() * 0.70)
        meadow.cubicTo(
            r.left() + r.width() * 0.35, r.top() + r.height() * 0.60,
            r.left() + r.width() * 0.72, r.top() + r.height() * 0.72,
            r.right(), r.top() + r.height() * 0.65,
        )
        meadow.lineTo(r.right(), r.bottom())
        meadow.closeSubpath()
        p.setBrush(fg_grad)
        p.drawPath(meadow)

        # Warm sun glow
        sun = QRadialGradient(r.left() + r.width() * 0.52, r.top() + r.height() * 0.36, r.width() * 0.32)
        sun.setColorAt(0.0, QColor(255, 250, 220, 120))
        sun.setColorAt(1.0, QColor(255, 250, 220, 0))
        p.setBrush(sun)
        p.drawRect(r)

        # Subtle stylized subject silhouette centered in meadow
        cx = r.left() + r.width() * 0.44
        cy = r.top() + r.height() * 0.56
        body_r = min(r.width(), r.height()) * 0.16
        p.setBrush(QColor(246, 244, 238, 225))
        p.drawEllipse(QPointF(cx, cy), body_r * 0.92, body_r * 1.15)
        p.drawEllipse(QPointF(cx, cy - body_r * 1.15), body_r * 0.56, body_r * 0.52)

    def _draw_dark_scene(self, p: QPainter, r: QRectF) -> None:
        bg = QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
        bg.setColorAt(0.0, QColor("#0C1322"))
        bg.setColorAt(0.55, QColor("#152238"))
        bg.setColorAt(1.0, QColor("#0B1620"))
        p.fillRect(r, bg)

        glow = QRadialGradient(r.left() + r.width() * 0.35, r.top() + r.height() * 0.35, r.width() * 0.45)
        glow.setColorAt(0.0, QColor(52, 211, 153, 55))
        glow.setColorAt(1.0, QColor(52, 211, 153, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRect(r)

        glow2 = QRadialGradient(r.left() + r.width() * 0.78, r.top() + r.height() * 0.72, r.width() * 0.38)
        glow2.setColorAt(0.0, QColor(56, 189, 248, 45))
        glow2.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.setBrush(glow2)
        p.drawRect(r)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outer = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        # Outer matte container
        p.setPen(QPen(QColor(BORDER_SUBTLE), 1.0))
        p.setBrush(QColor("#080C13"))
        p.drawRoundedRect(outer, 12.0, 12.0)

        # Compute video frame rect (16:9 full or centered 9:16 portrait preview)
        if self._portrait:
            fh = outer.height() - 12.0
            fw = min(outer.width() - 24.0, fh * 9.0 / 16.0)
            frame = QRectF(
                outer.center().x() - fw / 2.0,
                outer.center().y() - fh / 2.0,
                fw,
                fh,
            )
            radius = 8.0
        else:
            frame = outer.adjusted(1.0, 1.0, -1.0, -1.0)
            radius = 11.0

        clip = QPainterPath()
        clip.addRoundedRect(frame, radius, radius)
        p.save()
        p.setClipPath(clip)

        if self._dark_scene:
            self._draw_dark_scene(p, frame)
        else:
            self._draw_bright_scene(p, frame)

        # Compute WYSIWYG font size matching S7 formula
        scale = self._size_pct / 100.0
        font_px = (frame.height() / 24.0) * scale * 2.15
        if self._portrait:
            font_px = min(font_px, (frame.width() / 20.0) * scale * 2.0, frame.width() / 9.5)
        font_px = max(10.0, min(font_px, frame.height() * 0.24))

        font = QFont("Arial")
        font.setPixelSize(int(round(font_px)))
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)

        sample_text = i18n.tr("sub.preview_sample")
        fm = QFontMetricsF(font)
        max_w = frame.width() * 0.88
        lines = self._wrap_lines(sample_text, fm, max_w)

        line_h = fm.height()
        total_h = line_h * len(lines)
        max_line_w = max((fm.horizontalAdvance(ln) for ln in lines), default=0.0)

        margin_bottom = frame.height() * (self._vpos_pct / 100.0)
        bottom_y = frame.bottom() - margin_bottom
        top_y = max(frame.top() + 8.0, bottom_y - total_h)

        # Draw backing box when bg_opacity > 0 (BorderStyle=3 equivalent)
        if self._bg_opacity > 0:
            pad_x = max(8.0, font_px * 0.38)
            pad_y = max(4.0, font_px * 0.18)
            box_rect = QRectF(
                frame.center().x() - max_line_w / 2.0 - pad_x,
                top_y - pad_y,
                max_line_w + 2.0 * pad_x,
                total_h + 2.0 * pad_y,
            )
            bg_c = QColor(self._bg_color)
            bg_c.setAlpha(int(round(self._bg_opacity * 255 / 100)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg_c)
            p.drawRoundedRect(box_rect, 4.0, 4.0)

        # Draw each line centered with crisp outline (BorderStyle=1) or clean text over box
        text_c = QColor(self._text_color)
        outline_c = QColor(self._outline_color)
        outline_w = max(2.2, font_px * 0.13)

        for idx, line in enumerate(lines):
            lw = fm.horizontalAdvance(line)
            x = frame.center().x() - lw / 2.0
            baseline = top_y + idx * line_h + fm.ascent()
            if self._bg_opacity == 0:
                path = QPainterPath()
                path.addText(QPointF(x, baseline), font, line)
                pen = QPen(outline_c, outline_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(text_c)
                p.drawPath(path)
            else:
                p.setPen(text_c)
                p.drawText(QPointF(x, baseline), line)

        p.restore()
        # Subtle frame border on portrait insert
        if self._portrait:
            p.setPen(QPen(QColor(BORDER_HOVER), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(frame, radius, radius)
        p.end()

    @staticmethod
    def _wrap_lines(text: str, fm: QFontMetricsF, max_w: float) -> list[str]:
        words = text.split()
        if not words:
            return [text]
        lines: list[str] = []
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if fm.horizontalAdvance(cand) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines[:3]


class _ColorPillButton(QPushButton):
    """Pill-shaped color swatch button matching the visual style reference."""

    color_changed = Signal(str)

    def __init__(self, initial_hex: str = "#FFFFFF", parent=None):
        super().__init__(parent)
        self._hex = normalize_hex_color(initial_hex, "#FFFFFF")
        self._transparent_mode = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(32)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.clicked.connect(self._pick_color)
        self._refresh_style()

    def hex_color(self) -> str:
        return self._hex

    def set_hex_color(self, value: str) -> None:
        self._hex = normalize_hex_color(value, self._hex)
        self._refresh_style()

    def set_transparent_mode(self, transparent: bool) -> None:
        self._transparent_mode = bool(transparent)
        self._refresh_style()

    def _refresh_style(self) -> None:
        if self._transparent_mode:
            self.setText(i18n.tr("sub.bg_transparent_short"))
            self.setToolTip(i18n.tr("sub.bg_transparent_tip"))
            self.setStyleSheet(
                f"QPushButton {{ background: {BG_INPUT}; color: {TEXT_MUTED}; "
                f"border: 1px dashed {BORDER_INPUT}; border-radius: 15px; "
                f"padding: 3px 8px; font-weight: 500; }}"
                f"QPushButton:hover {{ border-color: {EMERALD}; color: {TEXT_PRIMARY}; }}"
            )
            return
        self.setText("")
        self.setToolTip(self._hex)
        c = QColor(self._hex)
        # Subtle border that stays visible on dark UI for black swatches too
        lum = 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
        border = BORDER_HOVER if lum < 45 else "rgba(255,255,255,0.22)"
        self.setStyleSheet(
            f"QPushButton {{ background: {self._hex}; border: 1.5px solid {border}; "
            f"border-radius: 16px; padding: 4px 14px; }}"
            f"QPushButton:hover {{ border: 2px solid {EMERALD}; }}"
        )

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._hex), self, i18n.tr("sub.pick_color"))
        if chosen.isValid():
            self._hex = chosen.name(QColor.NameFormat.HexRgb).upper()
            self._refresh_style()
            self.color_changed.emit(self._hex)


class SubtitleStyleWidget(QWidget):
    """Complete subtitle style tab panel with live preview + style rows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 14, 8)
        root.setSpacing(8)

        # Preview header + quick toggles (16:9 / 9:16 and Light / Dark scene)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        title = QLabel(i18n.tr("sub.preview_title"))
        title.setStyleSheet(f"font-weight: 600; color: {TEXT_PRIMARY};")
        hdr.addWidget(title)
        hdr.addStretch(1)

        self.aspect_btn = QPushButton(i18n.tr("sub.preview_landscape"))
        self.aspect_btn.setObjectName("sub_preview_aspect_btn")
        self.aspect_btn.setCheckable(True)
        self.aspect_btn.setMinimumHeight(26)
        self.aspect_btn.toggled.connect(self._on_aspect_toggled)
        hdr.addWidget(self.aspect_btn)

        self.scene_btn = QPushButton(i18n.tr("sub.preview_bright"))
        self.scene_btn.setObjectName("sub_preview_scene_btn")
        self.scene_btn.setCheckable(True)
        self.scene_btn.setMinimumHeight(26)
        self.scene_btn.toggled.connect(self._on_scene_toggled)
        hdr.addWidget(self.scene_btn)
        root.addLayout(hdr)

        self.preview = SubtitlePreviewWidget(self)
        root.addWidget(self.preview)

        # Controls card matching the clean row-by-row layout
        card = QFrame(self)
        card.setStyleSheet(
            f"QFrame#sub_style_card {{ background: {BG_CARD}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}"
        )
        card.setObjectName("sub_style_card")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 5)

        def _make_label(key: str) -> QLabel:
            lbl = QLabel(i18n.tr(key), card)
            lbl.setWordWrap(True)
            lbl.setMinimumWidth(0)
            return lbl

        def _make_shrinkable_combo(parent_widget) -> QComboBox:
            cb = QComboBox(parent_widget)
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
            cb.setMinimumWidth(0)
            cb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            return cb

        # Row 0: Subtitle size (%)
        self.size_combo = _make_shrinkable_combo(card)
        self.size_combo.setObjectName("sub_size_combo")
        self.size_combo.setAccessibleName(i18n.tr("sub.size_label"))
        for pct in SIZE_PRESETS:
            self.size_combo.addItem(f"{pct}%", pct)
        self.size_combo.currentIndexChanged.connect(self._sync_preview)
        grid.addWidget(_make_label("sub.size_label"), 0, 0)
        grid.addWidget(self.size_combo, 0, 1)

        # Row 1: Vertical position (%)
        self.vpos_combo = _make_shrinkable_combo(card)
        self.vpos_combo.setObjectName("sub_vpos_combo")
        self.vpos_combo.setAccessibleName(i18n.tr("sub.vpos_label"))
        for pct in VPOS_PRESETS:
            self.vpos_combo.addItem(f"{pct}%", pct)
        self.vpos_combo.currentIndexChanged.connect(self._sync_preview)
        grid.addWidget(_make_label("sub.vpos_label"), 1, 0)
        grid.addWidget(self.vpos_combo, 1, 1)

        # Row 2: Text color
        self.text_color_btn = _ColorPillButton("#FFFFFF", card)
        self.text_color_btn.setObjectName("sub_text_color_btn")
        self.text_color_btn.setAccessibleName(i18n.tr("sub.text_color_label"))
        self.text_color_btn.color_changed.connect(lambda _: self._sync_preview())
        grid.addWidget(_make_label("sub.text_color_label"), 2, 0)
        grid.addWidget(self.text_color_btn, 2, 1)

        # Row 3: Background color + opacity preset
        bg_row = QHBoxLayout()
        bg_row.setContentsMargins(0, 0, 0, 0)
        bg_row.setSpacing(8)
        self.bg_opacity_combo = _make_shrinkable_combo(card)
        self.bg_opacity_combo.setObjectName("sub_bg_opacity_combo")
        self.bg_opacity_combo.setAccessibleName(i18n.tr("sub.bg_color_label"))
        for op, i18n_key in BG_OPACITY_PRESETS:
            self.bg_opacity_combo.addItem(i18n.tr(i18n_key), op)
        self.bg_opacity_combo.currentIndexChanged.connect(self._on_bg_opacity_changed)
        self.bg_color_btn = _ColorPillButton("#000000", card)
        self.bg_color_btn.setObjectName("sub_bg_color_btn")
        self.bg_color_btn.setAccessibleName(i18n.tr("sub.bg_color_label"))
        self.bg_color_btn.setMinimumWidth(56)
        self.bg_color_btn.color_changed.connect(self._on_bg_color_picked)
        bg_row.addWidget(self.bg_opacity_combo, 3)
        bg_row.addWidget(self.bg_color_btn, 2)
        grid.addWidget(_make_label("sub.bg_color_label"), 3, 0)
        grid.addLayout(bg_row, 3, 1)

        # Row 4: Outline color
        self.outline_color_btn = _ColorPillButton("#000000", card)
        self.outline_color_btn.setObjectName("sub_outline_color_btn")
        self.outline_color_btn.setAccessibleName(i18n.tr("sub.outline_color_label"))
        self.outline_color_btn.color_changed.connect(lambda _: self._sync_preview())
        grid.addWidget(_make_label("sub.outline_color_label"), 4, 0)
        grid.addWidget(self.outline_color_btn, 4, 1)

        root.addWidget(card)

        # Footer note + reset button
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.hint_label = QLabel(i18n.tr("sub.style_hint"))
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 9pt;")
        foot.addWidget(self.hint_label, 1)
        self.reset_btn = QPushButton(i18n.tr("sub.reset_defaults"))
        self.reset_btn.setObjectName("sub_reset_btn")
        set_button_variant(self.reset_btn, "ghost")
        self.reset_btn.clicked.connect(self.reset_to_defaults)
        foot.addWidget(self.reset_btn, 0)
        root.addLayout(foot)
        root.addStretch(1)

        self.load_from_settings(DEFAULT_SUBTITLE_STYLE)

    def _on_aspect_toggled(self, checked: bool) -> None:
        self.aspect_btn.setText(
            i18n.tr("sub.preview_portrait") if checked else i18n.tr("sub.preview_landscape")
        )
        self.preview.set_portrait(checked)

    def _on_scene_toggled(self, checked: bool) -> None:
        self.scene_btn.setText(
            i18n.tr("sub.preview_dark") if checked else i18n.tr("sub.preview_bright")
        )
        self.preview.set_dark_scene(checked)

    def _on_bg_opacity_changed(self) -> None:
        op = int(self.bg_opacity_combo.currentData() or 0)
        self.bg_color_btn.set_transparent_mode(op == 0)
        self._sync_preview()

    def _on_bg_color_picked(self, _hex: str) -> None:
        # If user explicitly picks a background color while Transparent, switch to 78% box.
        if int(self.bg_opacity_combo.currentData() or 0) == 0:
            idx = self.bg_opacity_combo.findData(78)
            if idx >= 0:
                self.bg_opacity_combo.setCurrentIndex(idx)
        self._sync_preview()

    def _select_nearest(self, combo: QComboBox, target: int) -> None:
        idx = combo.findData(target)
        if idx >= 0:
            combo.setCurrentIndex(idx)
            return
        best_i, best_d = 0, 10**9
        for i in range(combo.count()):
            val = int(combo.itemData(i) or 0)
            if abs(val - target) < best_d:
                best_i, best_d = i, abs(val - target)
        combo.setCurrentIndex(best_i)

    def _sync_preview(self) -> None:
        self.preview.set_style(
            size_pct=int(self.size_combo.currentData() or 100),
            vertical_pos_pct=int(self.vpos_combo.currentData() if self.vpos_combo.currentData() is not None else 5),
            text_color=self.text_color_btn.hex_color(),
            bg_color=self.bg_color_btn.hex_color(),
            bg_opacity=int(self.bg_opacity_combo.currentData() or 0),
            outline_color=self.outline_color_btn.hex_color(),
        )

    def load_from_settings(self, s: dict) -> None:
        self._select_nearest(self.size_combo, int(s.get("sub_size_pct", 100) or 100))
        vpos = s.get("sub_vertical_pos_pct", 5)
        self._select_nearest(self.vpos_combo, int(vpos if vpos is not None else 5))
        self.text_color_btn.set_hex_color(str(s.get("sub_text_color", "#FFFFFF") or "#FFFFFF"))
        self.bg_color_btn.set_hex_color(str(s.get("sub_bg_color", "#000000") or "#000000"))
        op = s.get("sub_bg_opacity", 78)
        self._select_nearest(self.bg_opacity_combo, int(op if op is not None else 78))
        self.bg_color_btn.set_transparent_mode(int(self.bg_opacity_combo.currentData() or 0) == 0)
        self.outline_color_btn.set_hex_color(str(s.get("sub_outline_color", "#000000") or "#000000"))
        self._sync_preview()

    def write_to_settings(self, s: dict) -> None:
        s["sub_size_pct"] = int(self.size_combo.currentData() or 100)
        vpos = self.vpos_combo.currentData()
        s["sub_vertical_pos_pct"] = int(vpos if vpos is not None else 5)
        s["sub_text_color"] = self.text_color_btn.hex_color()
        s["sub_bg_color"] = self.bg_color_btn.hex_color()
        s["sub_bg_opacity"] = int(self.bg_opacity_combo.currentData() or 0)
        s["sub_outline_color"] = self.outline_color_btn.hex_color()

    def reset_to_defaults(self) -> None:
        self.load_from_settings(DEFAULT_SUBTITLE_STYLE)
