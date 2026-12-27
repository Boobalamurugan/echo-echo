"""Native Qt rendering of the SVG watch mark with an inner-only recording pulse."""
from math import sin, sqrt, tau
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget


class RecorderLogo(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName("Echo Echo voice indicator")
        self._listening = False
        self._reduced_motion = False
        self._error = False
        self._level = 0.0
        self._phase = -tau / 4
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(50)
        self._pulse_timer.timeout.connect(self._pulse)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self.update)

    def set_error(self, has_error: bool):
        self._error = bool(has_error)
        self.update()

    def set_listening(self, listening, reduced_motion=False):
        self._listening = listening
        self._reduced_motion = reduced_motion
        self._error = False
        self._level = 0.0
        self._phase = -tau / 4
        self._timer.stop()
        self._sync_pulse()
        self.update()

    def _sync_pulse(self):
        if self._listening and not self._reduced_motion and self.isVisible():
            self._pulse_timer.start()
        else:
            self._pulse_timer.stop()

    def _pulse(self):
        self._phase = (self._phase + tau / 24) % tau  # 1.2-second breathing cycle.
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_pulse()

    def update_level(self, level):
        if not self._listening or not self.isVisible():
            return
        self._level = max(0.0, min(float(level), 1.0))
        if not self._timer.isActive():
            self.update()
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        self._pulse_timer.stop()
        self._level = 0.0
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        listening = self._listening and self.isVisible()
        activity = min(1.0, sqrt(max(0.0, (self._level - .02) * 6))) if listening else 0.0
        if listening and not self._reduced_motion:
            activity = max(activity, .12 + .76 * (.5 + .5 * sin(self._phase)))
        # The SVG's green outer circle stays constant; only the inner mark pulses.
        painter.setPen(QPen(QColor('#A3FF12'), 1))
        painter.setBrush(QColor('#050805'))
        painter.drawEllipse(QRectF(1, 1, 24, 24))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.save()
        painter.translate(2, 2)
        painter.scale(22 / 160, 22 / 160)
        mark = QPainterPath()
        mark.moveTo(31, 34)
        mark.quadTo(80, -2, 129, 34)
        mark.lineTo(97, 80)
        mark.lineTo(129, 126)
        mark.quadTo(80, 162, 31, 126)
        mark.lineTo(63, 80)
        mark.closeSubpath()
        glow = QRadialGradient(80, 80, 95)
        # Peak voice uses the same #A3D977 as the active waveform bars.
        glow.setColorAt(0, QColor(32 + round(131 * activity),
                                  56 + round(161 * activity),
                                  35 + round(84 * activity)))
        glow.setColorAt(.7, QColor(20 + round(75 * activity),
                                   48 + round(111 * activity),
                                   24 + round(60 * activity)))
        glow.setColorAt(1, QColor('#203823'))
        painter.fillPath(mark, glow)
        painter.restore()
        if self._error:
            painter.setPen(QPen(QColor('#17191D'), 1.5))
            painter.setBrush(QColor('#F2A69B'))
            painter.drawEllipse(QRectF(17, 17, 8, 8))
