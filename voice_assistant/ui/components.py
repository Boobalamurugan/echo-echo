"""Reusable, accessible Control Center components matching the Stitch design system."""
from math import sqrt
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QRectF, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from voice_assistant.ui.icons import icon_pixmap, vector_icon
from voice_assistant.ui.theme import colors, is_light_mode


def _theme_mode(widget) -> str:
    window = widget.window()
    return getattr(getattr(window, '_settings', None), 'theme', getattr(window, '_theme_mode', 'dark'))


class SettingRow(QFrame):
    """Full-width preference row with title, optional description, and trailing switch."""

    def __init__(self, parent=None, last=False):
        super().__init__(parent)
        self.setObjectName('settingRowLast' if last else 'settingRow')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch = None

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self.switch and self.switch.isEnabled():
                self.switch.click()
        super().mouseReleaseEvent(event)


class ToggleSwitch(QCheckBox):
    """Keyboard-accessible switch with animated, visibly interactive states."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self._position = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(150)
        self._animation.valueChanged.connect(self._move_thumb)
        self.toggled.connect(self._animate)

    def sizeHint(self):
        return QSize(48, 30)

    def _move_thumb(self, value):
        self._position = float(value)
        self.update()

    def _animate(self, checked):
        self._animation.stop()
        if not self.isVisible():
            self._position = float(checked)
            self.update()
            return
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def paintEvent(self, event):
        mode = _theme_mode(self)
        tone = colors(mode)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(3, 4, 42, 22)
        if self.hasFocus():
            painter.setPen(QPen(QColor(tone['accent']), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(1, 2, 46, 26), 13, 13)
        active = self.isEnabled()
        checked = self.isChecked()
        if not active:
            fill = QColor(tone['border'])
            border = QColor(tone['border'])
        elif checked:
            fill = QColor(tone['hover'] if self.underMouse() else tone['primary'])
            border = fill
        else:
            fill = QColor(tone['raised'] if self.underMouse() else tone['input_bg'])
            border = QColor(tone['border'])
        painter.setPen(QPen(border, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(track, 11, 11)
        position = self._position if self._animation.state() == QVariantAnimation.State.Running else float(checked)
        thumb_color = tone['on_primary'] if (active and checked) else tone['muted']
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(thumb_color))
        painter.drawEllipse(QRectF(6 + 20 * position, 7, 16, 16))


class SegmentedControl(QFrame):
    """Segmented pill control exposing a QComboBox-compatible data/index API."""

    currentIndexChanged = Signal(int)

    def __init__(self, options, initial_value=None, accessible_name='', parent=None):
        super().__init__(parent)
        self.setObjectName('segmentedContainer')
        if accessible_name:
            self.setAccessibleName(accessible_name)
        self._items = list(options)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        for index, (text, data) in enumerate(self._items):
            btn = QPushButton(text)
            btn.setObjectName('segmentBtn')
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleName(text)
            self._group.addButton(btn, index)
            layout.addWidget(btn)
        self._current_index = 0
        idx = self.findData(initial_value)
        self.setCurrentIndex(idx if idx >= 0 else 0)
        self._group.idClicked.connect(self._on_clicked)

    def _on_clicked(self, index):
        if index != self._current_index:
            self._current_index = index
            self.currentIndexChanged.emit(index)

    def count(self):
        return len(self._items)

    def findData(self, value):
        return next((i for i, (_, d) in enumerate(self._items) if d == value), -1)

    def currentIndex(self):
        return self._current_index

    def currentData(self):
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index][1]
        return None

    def setCurrentIndex(self, index):
        if not (0 <= index < len(self._items)):
            return
        changed = index != self._current_index
        self._current_index = index
        btn = self._group.button(index)
        if btn:
            btn.setChecked(True)
        if changed:
            self.currentIndexChanged.emit(index)


class _ScreenPreview(QWidget):
    """Mini desktop screen preview showing the floating pill position."""

    def __init__(self, placement: str, parent=None):
        super().__init__(parent)
        self._placement = placement
        self._checked = False
        self.setFixedHeight(48)
        self.setMinimumWidth(84)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_checked(self, checked: bool):
        self._checked = checked
        self.update()

    def paintEvent(self, event):
        mode = _theme_mode(self)
        tone = colors(mode)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self._checked:
            bg = QColor(tone['watch_black']) if is_light_mode(mode) else QColor(tone['sidebar'])
            border = QColor(tone['primary']) if is_light_mode(mode) else QColor(tone['border'])
            pill = QColor(tone['brand_lime'])
        else:
            bg = QColor(tone['sidebar'])
            border = QColor(tone['border'])
            pill = QColor(tone['muted'])
        p.setPen(QPen(border, 1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 5, 5)
        pill_w, pill_h = 26, 6
        y = self.height() - pill_h - 6
        if self._placement == 'bottom-left':
            x = 6
        elif self._placement == 'bottom-right':
            x = self.width() - pill_w - 6
        else:
            x = (self.width() - pill_w) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pill)
        p.drawRoundedRect(QRectF(x, y, pill_w, pill_h), 3, 3)


class _PosCard(QFrame):
    """Clickable card whose layout naturally sizes its preview and caption."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('posCard')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty('checked', False)

    def set_checked(self, checked: bool):
        self.setProperty('checked', bool(checked))
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class RecorderPositionPicker(QWidget):
    """Visual 3-card picker for floating recorder pill placement."""

    currentIndexChanged = Signal(int)

    def __init__(self, options, initial_value=None, accessible_name='', parent=None):
        super().__init__(parent)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        self._items = list(options)
        self._cards = []
        self._previews = []
        self._labels = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        for index, (text, data) in enumerate(self._items):
            card_w = _PosCard()
            card_w.setAccessibleName(text)
            inner = QVBoxLayout(card_w)
            inner.setContentsMargins(10, 10, 10, 10)
            inner.setSpacing(8)
            preview = _ScreenPreview(data)
            preview.setFixedHeight(44)
            self._previews.append(preview)
            inner.addWidget(preview)
            caption = QLabel(text)
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._labels.append(caption)
            inner.addWidget(caption)
            card_w.clicked.connect(lambda idx=index: self._on_clicked(idx))
            self._cards.append(card_w)
            layout.addWidget(card_w, 1)
        self._current_index = 0
        idx = self.findData(initial_value)
        self.setCurrentIndex(idx if idx >= 0 else 0)

    def _sync_previews(self):
        for i, preview in enumerate(self._previews):
            selected = i == self._current_index
            preview.set_checked(selected)
            self._cards[i].set_checked(selected)

    def _on_clicked(self, index):
        if index != self._current_index:
            self._current_index = index
            self._sync_previews()
            self.currentIndexChanged.emit(index)

    def count(self):
        return len(self._items)

    def findData(self, value):
        return next((i for i, (_, d) in enumerate(self._items) if d == value), -1)

    def currentIndex(self):
        return self._current_index

    def currentData(self):
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index][1]
        return None

    def setCurrentIndex(self, index):
        if not (0 <= index < len(self._items)):
            return
        changed = index != self._current_index
        self._current_index = index
        self._sync_previews()
        if changed:
            self.currentIndexChanged.emit(index)


class WatchHeroButton(QPushButton):
    """Circular watch-dial record/status hero badge matching the Stitch design."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('watchHero')
        self._state = 'IDLE'
        self._error = False
        self._compact = False
        self._target_size = 96
        self._level = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.sync_size()

    def sizeHint(self):
        return QSize(self._target_size, self._target_size)

    def minimumSizeHint(self):
        return QSize(self._target_size, self._target_size)

    def sync_size(self):
        self.setFixedSize(self._target_size, self._target_size)
        self.updateGeometry()

    def set_compact(self, compact: bool):
        self._compact = compact
        self._target_size = 80 if compact else 96
        self.sync_size()
        self.update()

    def set_visual_state(self, state: str, has_error: bool = False):
        self._state = state
        self._error = has_error
        if state != 'RECORDING':
            self._level = 0.0
        self.update()

    def set_audio_level(self, level: float):
        clamped = max(0.0, min(float(level), 1.0))
        # Smooth rise / decay so speech pulses feel responsive without flicker.
        self._level = max(clamped, self._level * 0.65)
        self.update()

    def paintEvent(self, event):
        mode = _theme_mode(self)
        tone = colors(mode)
        light = is_light_mode(mode)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, _ = self.width(), self.height()
        cx, cy = w / 2.0, w / 2.0

        # Single constant watch dial circle — no extra outer perimeter rings.
        dial_size = w - 12
        if not self.isEnabled():
            p.setOpacity(0.4)

        if self._error:
            border_color = tone['error_border']
        elif self._state == 'RECORDING':
            border_color = tone['brand_lime'] if not light else tone['primary']
        elif self._state == 'TRANSCRIBING':
            border_color = tone['primary']
        elif self._state == 'MODEL_UNLOADED':
            border_color = tone['border']
        elif light:
            border_color = tone['primary'] if self.underMouse() else tone['text']
        else:
            border_color = tone['brand_lime']

        dx = cx - dial_size / 2.0
        dy = cy - dial_size / 2.0
        p.setPen(QPen(QColor(border_color), 2.5))
        fill = QColor(tone['brand_lime_dim']) if (not light and self.underMouse() and self.isEnabled()) else QColor(tone['watch_black'])
        p.setBrush(fill)
        p.drawEllipse(QRectF(dx, dy, dial_size, dial_size))

        activity = min(1.0, sqrt(max(0.0, (self._level - 0.02) * 6))) if self._state == 'RECORDING' else 0.0
        if self._state == 'RECORDING' and activity > 0.01:
            ambient = QRadialGradient(cx, cy, dial_size * 0.48)
            halo = QColor('#94FF00')
            halo.setAlphaF(0.28 * activity)
            ambient.setColorAt(0.0, halo)
            ambient.setColorAt(1.0, Qt.GlobalColor.transparent)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ambient)
            p.drawEllipse(QRectF(dx + 2, dy + 2, dial_size - 4, dial_size - 4))

        # Inner hourglass mark whose green core glows with live sound when recording.
        p.save()
        inset = 5.0
        inner_size = dial_size - inset * 2
        p.translate(dx + inset, dy + inset)
        p.scale(inner_size / 160.0, inner_size / 160.0)
        mark = QPainterPath()
        mark.moveTo(31, 34)
        mark.quadTo(80, -2, 129, 34)
        mark.lineTo(97, 80)
        mark.lineTo(129, 126)
        mark.quadTo(80, 162, 31, 126)
        mark.lineTo(63, 80)
        mark.closeSubpath()

        if self._state == 'RECORDING':
            glow = QRadialGradient(80, 80, 92)
            glow.setColorAt(0.0, QColor(42 + round(106 * activity), 90 + round(165 * activity), 30))
            glow.setColorAt(0.7, QColor(28 + round(96 * activity), 68 + round(152 * activity), 22))
            glow.setColorAt(1.0, QColor(24 + round(56 * activity), 54 + round(106 * activity), 20))
            p.fillPath(mark, glow)
        else:
            p.fillPath(mark, QColor('#94FF00'))
        p.restore()

        # Light theme subtle lime dot accent or Error status dot
        p.setOpacity(1.0)
        if self._error:
            p.setPen(QPen(QColor(tone['surface']), 2))
            p.setBrush(QColor(tone['error']))
            p.drawEllipse(QRectF(dx + dial_size - 16, dy + dial_size - 16, 15, 15))
        elif light and self._state not in {'MODEL_UNLOADED'}:
            dot_x, dot_y = dx + dial_size - 15, dy + dial_size - 15
            p.setPen(QPen(QColor(tone['primary']), 1))
            p.setBrush(QColor(tone['watch_black']))
            p.drawEllipse(QRectF(dot_x, dot_y, 14, 14))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tone['brand_lime']))
            p.drawEllipse(QRectF(dot_x + 4, dot_y + 4, 6, 6))


class NavButton(QPushButton):
    """Sidebar navigation item with left lime/primary indicator pill and vector icon."""

    def __init__(self, icon_name: str, text: str, parent=None):
        super().__init__(text, parent)
        self._icon_name = icon_name
        self._label_text = text
        self._compact = False
        self.setObjectName('nav')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.setToolTip(text)
        self.setIconSize(QSize(18, 18))
        self.toggled.connect(self._refresh_icon)
        self._refresh_icon()

    def set_compact(self, compact: bool):
        self._compact = compact
        if compact:
            self.setText('')
            self.setFixedSize(40, 40)
            self.setIconSize(QSize(20, 20))
        else:
            self.setText(self._label_text)
            self.setMinimumSize(0, 36)
            self.setMaximumSize(16777215, 16777215)
            self.setIconSize(QSize(18, 18))
        self._refresh_icon()

    def refresh_theme(self):
        self._refresh_icon()
        self.update()

    def _refresh_icon(self, *_):
        tone = colors(_theme_mode(self))
        color = tone['accent'] if self.isChecked() else tone['muted']
        size = 20 if self._compact else 18
        self.setIcon(vector_icon(self._icon_name, color, size))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            tone = colors(_theme_mode(self))
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tone['accent']))
            bar_h = 16
            y = (self.height() - bar_h) / 2.0
            x = 0.0 if self._compact else 4.0
            p.drawRoundedRect(QRectF(x, y, 3.5, bar_h), 1.75, 1.75)


class DropZoneCard(QFrame):
    """Dashed audio file drop zone supporting drag-and-drop of local WAV files."""

    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('dropZone')
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if any(Path(f).suffix.lower() == '.wav' for f in urls):
                self.setProperty('dragActive', True)
                self.style().unpolish(self)
                self.style().polish(self)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty('dragActive', False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setProperty('dragActive', False)
        self.style().unpolish(self)
        self.style().polish(self)
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()


class ErrorDetailsDialog(QDialog):
    """Themed error details dialog with technical trace, Copy details, and Retry."""

    retry_clicked = Signal()

    def __init__(self, summary: str, details: str, mode: str = 'dark', parent=None):
        super().__init__(parent)
        from voice_assistant.ui.theme import stylesheet
        self.setWindowTitle('Error details')
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setStyleSheet(stylesheet(mode))
        tone = colors(mode)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 20)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        badge = QLabel()
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"background: {tone['error_surface']}; border: 1px solid {tone['error_border']}; border-radius: 8px;"
        )
        badge.setPixmap(icon_pixmap('error', tone['error'], 20))
        header.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        title = label('Something went wrong', 'heading')
        text_col.addWidget(title)
        desc = label(summary, 'muted')
        text_col.addWidget(desc)
        header.addLayout(text_col, 1)
        root.addLayout(header)

        box = QFrame()
        box.setObjectName('innerBox')
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(12, 10, 12, 10)
        box_layout.setSpacing(6)
        box_layout.addWidget(label('Technical details', 'captionMuted'))
        trace = QLabel(details or summary)
        trace.setTextFormat(Qt.TextFormat.PlainText)
        trace.setWordWrap(True)
        trace.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        trace.setStyleSheet(f"color: {tone['muted']}; font-family: 'Noto Sans Mono', monospace; font-size: 12px;")
        box_layout.addWidget(trace)
        root.addWidget(box)

        actions = QHBoxLayout()
        copy_btn = button('Copy details')
        copy_btn.setIcon(vector_icon('content_copy', tone['muted'], 16))
        def _copy():
            QApplication.clipboard().setText(details or summary)
            copy_btn.setText('Copied')
        copy_btn.clicked.connect(_copy)
        actions.addWidget(copy_btn)
        actions.addStretch()
        close_btn = button('Close', self.reject)
        actions.addWidget(close_btn)
        retry_btn = button('Retry', lambda: (self.retry_clicked.emit(), self.accept()), True)
        actions.addWidget(retry_btn)
        root.addLayout(actions)


def label(text, role=None):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    if role:
        item.setObjectName(role)
    return item


def button(text, callback=None, primary=False, icon_name=None, icon_color=None, icon_size=16):
    item = QPushButton(text)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.setAccessibleName(text)
    if primary:
        item.setObjectName('primary')
    if icon_name:
        item.setIcon(vector_icon(icon_name, icon_color or '#EDF3ED', icon_size))
        item.setIconSize(QSize(icon_size, icon_size))
    if callback:
        item.clicked.connect(callback)
    return item


def card(title, description=None):
    item = QFrame()
    item.setObjectName('card')
    layout = QVBoxLayout(item)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(10)
    layout.addWidget(label(title, 'heading'))
    if description:
        layout.addWidget(label(description, 'muted'))
    return item, layout


def unavailable(text, reason):
    item = button(text + ' — Coming soon')
    item.setEnabled(False)
    item.setToolTip(reason)
    return item


def format_hotkey(value):
    return ' + '.join(p.strip('<>').title() for p in value.split('+'))


def hotkey_parts(value):
    return [p.strip('<>').title() for p in value.split('+') if p.strip()]
