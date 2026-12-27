"""Non-activating compact recording pill supporting Light and Dark themes. All actions route to the controller."""
from PySide6.QtCore import Qt, QSize, Signal, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QWidget

from voice_assistant.ui.animations import fade_in, fade_out
from voice_assistant.ui.icons import vector_icon
from voice_assistant.ui.recorder_logo import RecorderLogo
from voice_assistant.ui.theme import colors
from voice_assistant.ui.waveform import WaveformWidget


class FloatingPopup(QWidget):
    cancel_requested = Signal()
    stop_requested = Signal()
    retry_requested = Signal()
    details_requested = Signal()

    def __init__(self, opacity=.95, width=260, height=52, theme='dark', parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
            Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(260, 52)
        self.setProperty("targetOpacity", opacity)
        self._anim = None
        self.placement = "bottom-center"
        self.reduced_motion = False
        self.state = "idle"
        self._theme_mode = theme
        self._elapsed_seconds = 0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 8)
        layout.setSpacing(6)
        self.indicator = RecorderLogo()
        layout.addWidget(self.indicator)
        self.waveform = WaveformWidget()
        self.waveform.theme_mode = theme
        layout.addWidget(self.waveform, 1)
        self.message = QPushButton()
        self.message.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.message.clicked.connect(lambda: self.details_requested.emit() if self.state == "error" else None)
        layout.addWidget(self.message, 1)
        self.timer_label = QLabel("0:00")
        self.timer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer_label.hide()
        layout.addWidget(self.timer_label)
        self.action = self._button("Stop recording and transcribe")
        self.action.clicked.connect(self._action)
        layout.addWidget(self.action)
        self.close_btn = self._button("Cancel recording or dismiss error")
        self.close_btn.clicked.connect(self.cancel_requested.emit)
        layout.addWidget(self.close_btn)
        self.message.hide()
        self._apply_theme_styles()

    def _button(self, name):
        b = QPushButton()
        b.setFixedSize(28, 28)
        b.setIconSize(QSize(15, 15))
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setAccessibleName(name)
        b.setToolTip(name)
        return b

    def set_theme(self, mode: str):
        self._theme_mode = mode
        self.waveform.theme_mode = mode
        self._apply_theme_styles()
        self.update()
        self.waveform.update()

    def _apply_theme_styles(self):
        tone = colors(self._theme_mode)
        if self.state == "error":
            self.message.setStyleSheet(
                f"color: {tone['error']}; background: transparent; border: none; "
                "font-size: 13px; font-weight: 500; text-decoration: underline; text-align: left; padding: 0 2px;"
            )
        elif self.state == "loading":
            self.message.setStyleSheet(
                f"color: {tone['muted']}; background: transparent; border: none; "
                "font-size: 13px; font-weight: 500; text-align: left; padding: 0 2px;"
            )
        else:
            self.message.setStyleSheet(
                f"color: {tone['pill_text']}; background: transparent; border: none; "
                "font-size: 13px; font-weight: 500; text-align: left; padding: 0 2px;"
            )
        self.timer_label.setStyleSheet(
            f"color: {tone['pill_text']}; font-size: 12px; font-weight: 600; background: transparent; padding-right: 2px;"
        )
        self.close_btn.setIcon(vector_icon('close', tone['pill_muted'], 15))
        self.close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 14px; }}"
            f"QPushButton:hover {{ background: {tone['pill_button_hover']}; }}"
        )
        if self.state == "recording":
            self.action.setIcon(vector_icon('stop', tone['pill_stop_fg'], 15))
            self.action.setStyleSheet(
                f"QPushButton {{ background: {tone['pill_stop_bg']}; border: none; border-radius: 14px; }}"
                f"QPushButton:hover {{ background: {tone['hover']}; }}"
            )
        elif self.state == "error":
            self.action.setIcon(vector_icon('refresh', tone['pill_text'], 15))
            self.action.setStyleSheet(
                f"QPushButton {{ background: {tone['pill_button_bg']}; border: 1px solid {tone['pill_border']}; border-radius: 14px; }}"
                f"QPushButton:hover {{ background: {tone['pill_button_hover']}; }}"
            )
        elif self.state == "loading":
            self.action.setIcon(vector_icon('more_horiz', tone['pill_muted'], 15))
            self.action.setStyleSheet(
                f"QPushButton {{ background: {tone['pill_button_bg']}; border: 1px solid {tone['pill_border']}; border-radius: 14px; opacity: 0.5; }}"
            )
        else:
            self.action.setIcon(vector_icon('stop', tone['pill_muted'], 15))
            self.action.setStyleSheet(
                f"QPushButton {{ background: {tone['pill_button_bg']}; border: 1px solid {tone['pill_border']}; border-radius: 14px; opacity: 0.5; }}"
            )

    def _tick_elapsed(self):
        self._elapsed_seconds += 1
        mins, secs = divmod(self._elapsed_seconds, 60)
        self.timer_label.setText(f"{mins}:{secs:02d}")

    def _action(self):
        if self.state == "error":
            self.retry_requested.emit()
        elif self.state == "recording":
            self.stop_requested.emit()

    def _stop_anim(self):
        if self._anim:
            self._anim.stop()
            self._anim.deleteLater()
            self._anim = None

    def _show(self):
        self._stop_anim()
        self._position_on_screen()
        self.waveform.reduced_motion = self.reduced_motion
        self.indicator.set_listening(self.state == "recording", self.reduced_motion)
        self.indicator.set_error(self.state == "error")
        self._apply_theme_styles()
        if self.reduced_motion:
            self.setWindowOpacity(self.property("targetOpacity"))
            self.show()
        else:
            self._anim = fade_in(self, 160)
        # Reapply after mapping: some window managers place newly shown tools.
        QTimer.singleShot(0, self, self._position_on_screen)

    def show_starting(self):
        self._elapsed_timer.stop()
        self.timer_label.hide()
        self.state = "starting"
        self.waveform.set_idle()
        self.waveform.hide()
        self.message.setText("Get ready…")
        self.message.show()
        self.action.setEnabled(False)
        self.setAccessibleName("Activation sound. Microphone opens when the sound ends.")
        self._show()

    def show_recording(self):
        self.state = "recording"
        self.setAccessibleName("Listening. Use the recording shortcut again to finish; cancel is available in the tray.")
        self.setToolTip("Listening")
        self.message.hide()
        self.waveform.show()
        self.waveform.set_idle()
        self._elapsed_seconds = 0
        self.timer_label.setText("0:00")
        self.timer_label.show()
        self._elapsed_timer.start()
        self.action.setEnabled(True)
        self.action.setAccessibleName("Stop recording and transcribe")
        self.action.setToolTip("Stop recording and transcribe")
        self._show()

    def show_transcribing(self):
        self._elapsed_timer.stop()
        self.timer_label.hide()
        self.state = "processing"
        self.setAccessibleName("Transcribing locally")
        self.setToolTip("Transcribing locally. Dismiss does not cancel inference.")
        self.action.setEnabled(False)
        self.indicator.set_listening(False)
        self.waveform.show()
        self.waveform.set_loading()
        self._apply_theme_styles()

    def show_error(self, message):
        self._elapsed_timer.stop()
        self.timer_label.hide()
        self.state = "error"
        self.waveform.set_idle()
        self.waveform.hide()
        self.message.setText("Error · details")
        self.message.setAccessibleName("Open error details in Control Center")
        self.message.setToolTip("Open Control Center to see what went wrong")
        self.message.show()
        self.indicator.set_listening(False)
        self.action.setEnabled(True)
        self.action.setAccessibleName("Retry recording or model loading")
        self.action.setToolTip("Retry recording or model loading")
        self.setToolTip(message + "\nOpen Control Center for details.")
        self.setAccessibleName(message)
        self._show()

    def show_success(self, text):
        self.hide_popup()

    def show_ready(self, hotkey):
        self.hide_popup()

    def show_loading(self, message="Loading speech model…"):
        """Hotkey feedback only; no microphone is opened until the model is ready."""
        self._elapsed_timer.stop()
        self.timer_label.hide()
        self.state = "loading"
        self.waveform.set_idle()
        self.waveform.hide()
        self.message.setText("Model loading…")
        self.message.setAccessibleName("Speech model is loading; recording has not started")
        self.message.show()
        self.action.setEnabled(False)
        self.action.setAccessibleName("Model loading; recording unavailable")
        self.indicator.set_listening(False)
        self.setAccessibleName("Speech model is loading; press the shortcut again when ready")
        self.setToolTip(f"{message}\nRecording has not started. Press the shortcut again when ready.")
        self._show()

    def hide_popup(self):
        self._elapsed_timer.stop()
        self.timer_label.hide()
        self.state = "idle"
        self.indicator.set_listening(False)
        self.indicator.set_error(False)
        self.waveform.set_idle()
        self._stop_anim()
        if self.reduced_motion:
            self.hide()
        elif self.isVisible():
            self._anim = fade_out(self, 160)

    def _position_on_screen(self):
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.geometry()
        usable = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        if self.placement == "bottom-right":
            x = geo.right() - self.width() - 23
        elif self.placement == "bottom-left":
            x = geo.left() + 24
        # Center the bar at 75% of the full screen height: halfway from
        # the screen center to its bottom, independent of resolution.
        y = geo.y() + round(geo.height() * 0.75) - self.height() // 2
        x = max(usable.left(), min(x, usable.x() + usable.width() - self.width()))
        y = max(usable.top(), min(y, usable.y() + usable.height() - self.height()))
        self.move(x, y)

    def paintEvent(self, event):
        tone = colors(self._theme_mode)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawRoundedRect(self.rect().adjusted(0, 2, 0, 0), 26, 26)
        border = tone['error_border'] if self.state == "error" else tone['pill_border']
        p.setPen(QPen(QColor(border), 1))
        p.setBrush(QColor(tone['pill_bg']))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -2), 25, 25)
        p.end()
