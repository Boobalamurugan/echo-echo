"""4-step Setup Guide / Onboarding dialog matching the Stitch onboarding screens."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from voice_assistant.ui.components import button, hotkey_parts, label
from voice_assistant.ui.icons import icon_pixmap, vector_icon
from voice_assistant.ui.theme import colors, stylesheet


class OnboardingDialog(QDialog):
    """Interactive 4-step setup guide: Welcome, Speech model, Microphone, Shortcut."""

    download_whistle_requested = Signal()
    mic_test_requested = Signal()
    try_pill_requested = Signal()
    microphone_selected = Signal(object)
    shortcut_help_requested = Signal()

    def __init__(self, theme='dark', shortcut='Ctrl + Alt + V', parent=None, needs_shortcut_setup=False):
        super().__init__(parent)
        self._theme_mode = theme
        self._shortcut = shortcut
        self._needs_shortcut_setup = needs_shortcut_setup
        self._step = 0
        self.setWindowTitle('Echo Echo — Setup Guide')
        self.resize(680, 560)
        self.setMinimumSize(540, 480)
        self.setStyleSheet(stylesheet(theme))

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(20)

        # Stepper header
        self._step_badges = []
        self._step_labels = []
        self._step_lines = []
        stepper = QHBoxLayout()
        stepper.setSpacing(8)
        steps = ('Welcome', 'Speech model', 'Microphone', 'Shortcut')
        for idx, title in enumerate(steps):
            badge = QLabel(str(idx + 1))
            badge.setFixedSize(28, 28)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl = label(title)
            self._step_badges.append(badge)
            self._step_labels.append(lbl)
            stepper.addWidget(badge)
            stepper.addWidget(lbl)
            if idx < len(steps) - 1:
                line = QFrame()
                line.setFixedHeight(1)
                self._step_lines.append(line)
                stepper.addWidget(line, 1)
        root.addLayout(stepper)

        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)

        self._build_welcome()
        self._build_model()
        self._build_microphone()
        self._build_shortcut()

        # Footer navigation
        divider = QFrame(objectName='divider')
        root.addWidget(divider)
        footer = QHBoxLayout()
        self.back_btn = button('Back', self._prev_step, icon_name='arrow_back')
        self.step_caption = label('Step 1 of 4', 'captionMuted')
        self.skip_btn = button('Skip for now', self._next_step)
        self.next_btn = button('Get started', self._next_step, True, 'arrow_forward')
        footer.addWidget(self.back_btn)
        footer.addWidget(self.step_caption)
        footer.addStretch()
        footer.addWidget(self.skip_btn)
        footer.addWidget(self.next_btn)
        root.addLayout(footer)

        self._sync_step()

    def _build_welcome(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(16)
        layout.addStretch()
        tone = colors(self._theme_mode)
        logo = QLabel()
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setPixmap(icon_pixmap('watch_logo', tone['brand_lime'], 72))
        layout.addWidget(logo)
        title = label('Speak naturally. Type anywhere. Run locally.', 'title')
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        desc = label(
            'Press one shortcut from any Linux app, speak at your normal pace, and paste clean text in seconds.',
            'muted',
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(desc)

        privacy = QFrame(objectName='card')
        p_layout = QHBoxLayout(privacy)
        p_layout.setContentsMargins(16, 14, 16, 14)
        p_layout.setSpacing(12)
        shield = QLabel()
        shield.setFixedSize(36, 36)
        shield.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shield.setStyleSheet(
            f"background: {tone['input_bg']}; border: 1px solid {tone['border']}; border-radius: 8px;"
        )
        shield.setPixmap(icon_pixmap('shield_lock', tone['primary'], 20))
        p_layout.addWidget(shield, 0, Qt.AlignmentFlag.AlignTop)
        p_text = QVBoxLayout()
        p_text.setSpacing(2)
        p_text.addWidget(label('Private by default', 'cardTitle'))
        p_text.addWidget(
            label(
                'Transcribed on this computer. Speech is not sent to a server, and recordings never leave your device.',
                'muted',
            )
        )
        p_layout.addLayout(p_text, 1)
        layout.addWidget(privacy)
        layout.addStretch()
        self.pages.addWidget(page)

    def _build_model(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(14)
        layout.addWidget(label('Download the speech model', 'title'))
        layout.addWidget(
            label(
                'Echo Echo uses one compact model so transcription runs offline on your computer. '
                'You can add larger GPU models anytime in Models.',
                'muted',
            )
        )

        card = QFrame(objectName='card')
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 16, 16, 16)
        c_layout.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(10)
        tone = colors(self._theme_mode)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(38, 38)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet(
            f"background: {tone['input_bg']}; border: 1px solid {tone['border']}; border-radius: 8px;"
        )
        icon_lbl.setPixmap(icon_pixmap('deployed_code', tone['accent'], 20))
        top.addWidget(icon_lbl)
        meta = QVBoxLayout()
        meta.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(label('Whistle', 'heading'))
        title_row.addWidget(label('Recommended', 'badgePill'))
        title_row.addWidget(label('CPU', 'badgePillNeutral'))
        title_row.addStretch()
        meta.addLayout(title_row)
        meta.addWidget(label('Fast, lightweight English model (~17 MB). Runs smoothly on any laptop without a GPU.', 'muted'))
        top.addLayout(meta, 1)
        c_layout.addLayout(top)

        self.model_progress_box = QFrame(objectName='innerBox')
        mp_layout = QVBoxLayout(self.model_progress_box)
        mp_layout.setContentsMargins(12, 10, 12, 10)
        mp_layout.setSpacing(8)
        self.model_status_lbl = label('Ready to download or verify Whistle', 'cardTitle')
        mp_layout.addWidget(self.model_status_lbl)
        self.model_bar = QProgressBar()
        self.model_bar.setRange(0, 100)
        self.model_bar.setValue(0)
        mp_layout.addWidget(self.model_bar)
        self.model_dl_btn = button('Download Whistle', self.download_whistle_requested.emit, True, 'download')
        mp_layout.addWidget(self.model_dl_btn, 0, Qt.AlignmentFlag.AlignLeft)
        c_layout.addWidget(self.model_progress_box)
        layout.addWidget(card)
        layout.addStretch()
        self.pages.addWidget(page)

    def _build_microphone(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(14)
        layout.addWidget(label('Test your microphone', 'title'))
        layout.addWidget(
            label('Choose the input device you want to dictate with and confirm Echo Echo hears you clearly.', 'muted')
        )
        card = QFrame(objectName='card')
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 16, 16, 16)
        c_layout.setSpacing(14)
        c_layout.addWidget(label('Microphone', 'captionMuted'))
        self.mic_combo = QComboBox()
        self.mic_combo.addItem('System default', None)
        self.mic_combo.currentIndexChanged.connect(
            lambda: self.microphone_selected.emit(self.mic_combo.currentData())
        )
        c_layout.addWidget(self.mic_combo)

        meter_box = QFrame(objectName='innerBox')
        mb_layout = QVBoxLayout(meter_box)
        mb_layout.setContentsMargins(12, 12, 12, 12)
        mb_layout.setSpacing(10)
        status_row = QHBoxLayout()
        self.mic_test_lbl = label('Click Test microphone and speak normally', 'cardTitle')
        status_row.addWidget(self.mic_test_lbl, 1)
        self.mic_test_btn = button('Test microphone', self.mic_test_requested.emit, False, 'graphic_eq')
        status_row.addWidget(self.mic_test_btn)
        mb_layout.addLayout(status_row)
        self.mic_bar = QProgressBar()
        self.mic_bar.setRange(0, 100)
        self.mic_bar.setValue(0)
        mb_layout.addWidget(self.mic_bar)
        mb_layout.addWidget(
            label('Speaking at a normal volume should move the bar into the middle range without clipping.', 'muted')
        )
        c_layout.addWidget(meter_box)
        layout.addWidget(card)
        layout.addStretch()
        self.pages.addWidget(page)

    def _build_shortcut(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(16)
        title = label('Learn the shortcut', 'title')
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        desc = label(
            "Your desktop uses Wayland, so add this shortcut once in your keyboard settings. "
            "Set its command to 'echo-echo toggle'."
            if self._needs_shortcut_setup
            else 'Press this shortcut from any window to summon the floating recorder pill and start dictating.',
            'muted',
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(desc)

        card = QFrame(objectName='card')
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 20, 20, 20)
        c_layout.setSpacing(16)
        keys_row = QHBoxLayout()
        keys_row.addStretch()
        parts = hotkey_parts(self._shortcut.replace('+', '+')) if '+' in self._shortcut else [self._shortcut]
        for idx, part in enumerate(parts):
            role = 'keycapAccent' if idx == len(parts) - 1 else 'keycap'
            keys_row.addWidget(label(part.strip(), role))
            if idx < len(parts) - 1:
                keys_row.addWidget(label('+', 'muted'))
        keys_row.addStretch()
        c_layout.addLayout(keys_row)
        if self._needs_shortcut_setup:
            c_layout.addWidget(
                button('Show me how', self.shortcut_help_requested.emit, True), 0, Qt.AlignmentFlag.AlignCenter
            )

        preview_box = QFrame(objectName='innerBox')
        pb_layout = QVBoxLayout(preview_box)
        pb_layout.setContentsMargins(16, 14, 16, 14)
        pb_layout.setSpacing(10)
        hint = label('Floating pill appears at the bottom of your screen', 'captionMuted')
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pb_layout.addWidget(hint)
        try_btn = button('Try it now', self.try_pill_requested.emit, False, 'play_arrow')
        pb_layout.addWidget(try_btn, 0, Qt.AlignmentFlag.AlignCenter)
        c_layout.addWidget(preview_box)
        layout.addWidget(card)
        layout.addStretch()
        self.pages.addWidget(page)

    def set_microphones(self, devices, selected):
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem('System default', None)
        for idx, name in devices:
            self.mic_combo.addItem(name, idx)
        pos = self.mic_combo.findData(selected)
        if pos >= 0:
            self.mic_combo.setCurrentIndex(pos)
        self.mic_combo.blockSignals(False)

    def set_whistle_installed(self, installed: bool):
        if installed:
            self.model_status_lbl.setText('Whistle is ready on this computer')
            self.model_bar.setValue(100)
            self.model_dl_btn.setText('Installed')
            self.model_dl_btn.setEnabled(False)
        else:
            self.model_status_lbl.setText('Whistle (~17 MB) is not downloaded yet')
            self.model_dl_btn.setText('Download Whistle')
            self.model_dl_btn.setEnabled(True)

    def set_download_progress(self, received: int, total: int):
        pct = min(100, round(received * 100 / total)) if total else 0
        self.model_bar.setValue(pct)
        self.model_status_lbl.setText(f'Downloading Whistle… {pct}%' if total else 'Downloading Whistle…')
        self.model_dl_btn.setEnabled(False)

    def _prev_step(self):
        if self._step > 0:
            self._step -= 1
            self._sync_step()

    def _next_step(self):
        if self._step < 3:
            self._step += 1
            self._sync_step()
        else:
            self.accept()

    def _sync_step(self):
        self.pages.setCurrentIndex(self._step)
        tone = colors(self._theme_mode)
        self.back_btn.setVisible(self._step > 0)
        self.skip_btn.setVisible(self._step == 1)
        self.step_caption.setVisible(self._step == 0)
        self.next_btn.setText(
            'Get started' if self._step == 0 else 'Finish' if self._step == 3 else 'Continue'
        )
        self.next_btn.setIcon(
            vector_icon('check' if self._step == 3 else 'arrow_forward', tone['on_primary'], 16)
        )
        for idx, badge in enumerate(self._step_badges):
            if idx < self._step:
                badge.setText('✓')
                badge.setStyleSheet(
                    f"background: {tone['primary']}; color: {tone['on_primary']}; border-radius: 14px; font-weight: 600;"
                )
            elif idx == self._step:
                badge.setText(str(idx + 1))
                badge.setStyleSheet(
                    f"background: {tone['watch_black']}; color: {tone['brand_lime']}; "
                    f"border: 2px solid {tone['brand_lime']}; border-radius: 14px; font-weight: 700;"
                )
            else:
                badge.setText(str(idx + 1))
                badge.setStyleSheet(
                    f"background: {tone['surface']}; color: {tone['muted']}; "
                    f"border: 1px solid {tone['border']}; border-radius: 14px;"
                )
        for idx, line in enumerate(self._step_lines):
            line.setStyleSheet(f"background: {tone['primary'] if idx < self._step else tone['border']};")
