"""Amplitude history and pulsing loading indicator with no synthetic speech motion."""
from collections import deque
from math import sqrt
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from voice_assistant.ui.theme import colors


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(112, 28)
        self.setFixedHeight(28)
        self.setAccessibleName("Microphone amplitude")
        self._levels = deque([0.0] * 16, maxlen=16)
        self._loading = False
        self.reduced_motion = False
        self.theme_mode = "dark"
        self._phase = 0
        self._smoothed_level = 0.0
        self._last_sample = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._tick)

    def update_level(self, rms):
        self._loading = False
        self._timer.stop()
        # The recorder reports RMS * 5: ordinary speech is often only .03–.1.
        # Apply a noise floor and perceptual gain so quiet speech is visible,
        # without inventing movement when the microphone is silent.
        level = min(1.0, sqrt(max(0.0, (float(rms) - .02) * 6)))
        # Smooth incoming 25ms audio updates, then scroll at a calmer 10 Hz.
        blend = .35 if level > self._smoothed_level else .18
        self._smoothed_level += blend * (level - self._smoothed_level)
        now = time.monotonic()
        if now - self._last_sample >= .1:
            self._levels.append(self._smoothed_level)
            self._last_sample = now
            self.update()

    def set_idle(self):
        self._timer.stop()
        self._loading = False
        self._smoothed_level = 0.0
        self._last_sample = 0.0
        self._levels = deque([0.0] * 16, maxlen=16)
        self.update()

    def set_loading(self):
        self._loading = True
        if self.isVisible() and not self.reduced_motion:
            self._timer.start()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 1) % 16
        self.update()

    def showEvent(self, event):
        if self._loading and not self.reduced_motion:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        tone = colors(self.theme_mode)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._loading:
            # 3 pulsing dots + "Transcribing…" matching the Stitch pill design
            p.setPen(Qt.PenStyle.NoPen)
            dot_base = QColor(tone['primary'])
            active_dot = self._phase % 3
            for idx in range(3):
                c = QColor(dot_base)
                if not self.reduced_motion:
                    c.setAlphaF(1.0 if idx == active_dot else 0.35)
                p.setBrush(c)
                p.drawEllipse(2 + idx * 9, 11, 5, 5)
            p.setPen(QColor(tone['pill_text']))
            font = QFont('Noto Sans', 10)
            font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            p.drawText(32, 0, max(60, self.width() - 32), self.height(),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Transcribing…")
            p.end()
            return
        p.setPen(Qt.PenStyle.NoPen)
        count = len(self._levels)
        step = max(5, min(7, self.width() // max(1, count)))
        start_x = max(0, (self.width() - (count - 1) * step - 3) // 2)
        for i, level in enumerate(self._levels):
            height = max(3, round(level * 24))
            active = level > .08
            p.setBrush(QColor(tone['waveform_active'] if active else tone['waveform_idle']))
            p.drawRoundedRect(start_x + i * step, (28 - height) // 2, 3, height, 1.5, 1.5)
        p.end()
