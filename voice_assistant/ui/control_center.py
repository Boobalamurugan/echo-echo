"""Redesigned Echo Echo Control Center supporting Light and Dark themes.

All long-running operations route through controller signals.
"""
from dataclasses import replace
from datetime import datetime, timedelta
import os
from pathlib import Path

from PySide6.QtCore import Qt, QRunnable, QSize, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from voice_assistant import __version__
from voice_assistant.history import HistoryRepository
from voice_assistant.library import LibraryRepository
from voice_assistant.speech.model_advisor import WHISPER_MODELS
from voice_assistant.platform.linux import is_wayland_session
from voice_assistant.ui.components import (
    DropZoneCard,
    ErrorDetailsDialog,
    NavButton,
    RecorderPositionPicker,
    SegmentedControl,
    SettingRow,
    ToggleSwitch,
    WatchHeroButton,
    button,
    format_hotkey,
    hotkey_parts,
    label,
)
from voice_assistant.ui.desktop_shortcut import desktop_recording_shortcut
from voice_assistant.ui.icons import icon_pixmap, vector_icon
from voice_assistant.ui.help_links import INSTALL_GUIDE_URL, ISSUES_URL, SHORTCUT_GUIDE_URL, TROUBLESHOOTING_URL
from voice_assistant.ui.onboarding import OnboardingDialog
from voice_assistant.ui.theme import colors, is_light_mode, stylesheet
from voice_assistant.utils import get_user_data_dir

_MODEL_SPECS = {
    'whistle': ('Whistle', 'CPU', '~17 MB', 92, 60, True),
    'tiny': ('Whisper tiny', 'GPU', '~75 MB', 84, 42, False),
    'base': ('Whisper base', 'GPU', '~142 MB', 74, 56, False),
    'small': ('Whisper small', 'GPU', '~466 MB', 60, 78, False),
    'medium': ('Whisper medium', 'GPU', '~1.5 GB', 42, 90, False),
    'large-v3': ('Whisper large-v3', 'GPU', '~3.1 GB', 25, 98, False),
    'turbo': ('Whisper turbo', 'GPU', '~1.6 GB', 80, 92, False),
}

_PAGE_META = (
    ('Home', 'Press the global shortcut or tap the badge below to dictate locally.'),
    ('History', 'Your recent dictations, stored on this computer.'),
    ('Library', 'Transcribe existing audio files from this computer.'),
    ('Models', 'Download, select, and manage local speech models on this computer.'),
    ('Settings', 'Configure startup, shortcuts, appearance, and local privacy.'),
)


class _HistoryScan(QRunnable):
    def __init__(self, repository, token, window):
        super().__init__()
        self.repository, self.token, self.window = repository, token, window

    def run(self):
        items = self.repository.list()
        try:
            self.window._history_scanned.emit(self.token, items)
        except (RuntimeError, TypeError):
            pass


class ControlCenter(QWidget):
    settings_changed = Signal(object)
    clear_vram_requested = Signal()
    reload_requested = Signal()
    recording_requested = Signal()
    retry_requested = Signal()
    cancel_requested = Signal()
    microphone_test_requested = Signal()
    error_reported = Signal(str)
    error_dismissed = Signal()
    copy_requested = Signal()
    download_requested = Signal(object)
    use_model_requested = Signal(str, str)
    delete_model_requested = Signal(str, str)
    cancel_download_requested = Signal()
    file_requested = Signal(str)
    file_cancel_requested = Signal()
    quit_requested = Signal()
    sound_preview_requested = Signal()
    device_requested = Signal(str)
    _history_scanned = Signal(int, object)

    def __init__(self, current_settings, parent=None):
        super().__init__(parent)
        self._settings = current_settings
        self._catalog_data = {}
        self._installed_catalog = {}
        self._all_installed = False
        self._hardware_info = None
        self._registered_shortcut = ''
        self._desktop_shortcut = desktop_recording_shortcut()
        self._busy = True
        self._applying_model = False
        self._syncing = True
        self._runtime_state = 'INITIALIZING'
        self._active_model_name = ''
        self._active_device = ''
        self._downloading_choice = None
        self._download_progress = (0, 0)
        self._error = ''
        self._recording_seconds = 0
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._tick_recording_timer)

        data = get_user_data_dir()
        self.history_store = HistoryRepository(data / current_settings.audio_output_dir)
        self._history_token = 0
        self._history_items = []
        self._history_scanned.connect(self._history_ready)
        self.library_store = LibraryRepository(data)
        self._library_entries = self.library_store.list()
        self._library_index = None
        self._file_in_progress = None

        self.setObjectName('controlCenter')
        self.setWindowTitle('Echo Echo')
        self.resize(920, 660)
        self.setMinimumSize(520, 420)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Left Sidebar (200 px) ────────────────────────────
        sidebar = QFrame(objectName='sidebar')
        self.sidebar = sidebar
        sidebar.setFixedWidth(200)
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(16, 20, 16, 16)
        nav.setSpacing(6)

        brand = QHBoxLayout()
        brand.setContentsMargins(4, 2, 4, 0)
        brand.setSpacing(10)
        self.brand_logo = QLabel()
        self.brand_logo.setFixedSize(36, 36)
        brand.addWidget(self.brand_logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        self.brand_name = label('Echo Echo', 'brandTitle')
        self.brand_tagline = label('Speak freely.', 'captionMuted')
        brand_text.addWidget(self.brand_name)
        brand_text.addWidget(self.brand_tagline)
        brand.addLayout(brand_text, 1)
        nav.addLayout(brand)
        nav.addSpacing(20)

        self.pages = QStackedWidget()
        self.navigation = QButtonGroup(self)
        self.nav_items = (
            ('home', 'Home'),
            ('history', 'History'),
            ('audio_file', 'Library'),
            ('deployed_code', 'Models'),
            ('settings', 'Settings'),
        )
        self._nav_buttons = []
        for index, (icon_name, name) in enumerate(self.nav_items):
            b = NavButton(icon_name, name)
            self.navigation.addButton(b, index)
            self._nav_buttons.append(b)
            if index == 4:
                nav.addStretch()
                self.sidebar_divider = QFrame(objectName='sidebarDivider')
                nav.addWidget(self.sidebar_divider)
                nav.addSpacing(8)
            nav.addWidget(b)

        nav.addSpacing(12)
        self.status_pill = QFrame(objectName='statusPill')
        self.status_pill.setProperty('state', 'ready')
        pill_layout = QHBoxLayout(self.status_pill)
        pill_layout.setContentsMargins(10, 4, 12, 4)
        pill_layout.setSpacing(7)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        pill_layout.addWidget(self.status_dot)
        self.sidebar_state = label('Ready', 'captionMuted')
        pill_layout.addWidget(self.sidebar_state)
        nav.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignLeft)
        self.sidebar_caption = label('On-device dictation', 'captionMuted')
        nav.addWidget(self.sidebar_caption)
        root.addWidget(sidebar)

        # ── Main Content Area ────────────────────────────────
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)

        self.header_bar = QWidget(objectName='page')
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(32, 22, 32, 8)
        header_layout.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.page_title = label('Home', 'title')
        self.page_subtitle = label(_PAGE_META[0][1], 'muted')
        title_col.addWidget(self.page_subtitle if False else self.page_title)
        title_col.addWidget(self.page_subtitle)
        header_layout.addLayout(title_col, 1)

        self.device_switch = button('Device · —', self._show_device_menu)
        self.device_switch.setObjectName('surfaceBtn')
        self.device_switch.setAccessibleName('Active inference device')
        self.device_switch.hide()
        header_layout.addWidget(self.device_switch, 0, Qt.AlignmentFlag.AlignTop)
        content.addWidget(self.header_bar)
        content.addWidget(self.pages, 1)
        root.addLayout(content, 1)

        self._home()
        self._history()
        self._library()
        self._models()
        self._preferences()
        self._update_configured_download()

        self.navigation.idClicked.connect(self._navigate)
        self.navigation.button(0).setChecked(True)
        self._apply_theme(current_settings.theme)
        QApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        self._syncing = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 820
        if getattr(self, '_compact_layout', None) == compact:
            return
        self._compact_layout = compact
        self.sidebar.setFixedWidth(68 if compact else 200)
        self.brand_name.setVisible(not compact)
        self.brand_tagline.setVisible(not compact)
        self.sidebar_state.setVisible(not compact)
        self.sidebar_caption.setVisible(not compact)
        self.status_pill.setFixedSize(32, 32) if compact else self.status_pill.setMaximumSize(16777215, 16777215)
        self.status_pill.layout().setContentsMargins(11 if compact else 10, 4, 11 if compact else 12, 4)
        for btn in self._nav_buttons:
            btn.set_compact(compact)
        self.watch_hero.set_compact(compact)
        self.page_title.setObjectName('titleCompact' if compact else 'title')
        self.page_title.style().unpolish(self.page_title)
        self.page_title.style().polish(self.page_title)
        self.header_bar.layout().setContentsMargins(16 if compact else 32, 16 if compact else 22, 16 if compact else 32, 8)
        self.settings_section_menu.setVisible(compact)
        self.settings_section_rail.setVisible(not compact)
        self._relayout_input_grid(compact)
        self._relayout_models_hero(compact)
        self._relayout_advanced_grid(compact)
        self._relayout_maintenance(compact)
        self._rebuild_model_cards()
        for actions, buttons, columns in (
            (self.history_actions, self.history_action_buttons, 2 if compact else 4),
            (self.library_actions, self.library_action_buttons, 3 if compact else 5),
        ):
            for index, item in enumerate(buttons):
                actions.removeWidget(item)
                actions.addWidget(item, index // columns, index % columns)
        for page_index in range(self.pages.count()):
            page = self.pages.widget(page_index)
            if isinstance(page, QScrollArea):
                page = page.widget()
            margins = (16, 8, 16, 16) if compact else (32, 12, 32, 24)
            page.layout().setContentsMargins(*margins)
        self._update_device_switch_label()

    def _relayout_input_grid(self, compact: bool):
        for w in (self._mic_col, self._lang_col):
            self._input_grid.removeWidget(w)
        if compact:
            self._input_grid.addWidget(self._mic_col, 0, 0)
            self._input_grid.addWidget(self._lang_col, 1, 0)
        else:
            self._input_grid.addWidget(self._mic_col, 0, 0)
            self._input_grid.addWidget(self._lang_col, 0, 1)

    def _relayout_models_hero(self, compact: bool):
        self._am_top_grid.removeWidget(self._am_left_box)
        self._am_top_grid.removeWidget(self._am_btns_box)
        self._am_top_grid.addWidget(self._am_left_box, 0, 0)
        if compact:
            self._am_top_grid.addWidget(self._am_btns_box, 1, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self._am_top_grid.addWidget(self._am_btns_box, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)

    def _relayout_advanced_grid(self, compact: bool):
        if not hasattr(self, '_adv_cols'):
            return
        for w in self._adv_cols:
            self._adv_grid.removeWidget(w)
        cols = 1 if compact else 2
        for idx, w in enumerate(self._adv_cols):
            self._adv_grid.addWidget(w, idx // cols, idx % cols)

    def _relayout_maintenance(self, compact: bool):
        cols = 1 if compact else 3
        for idx, btn in enumerate(self._maint_buttons):
            self._maint_grid.removeWidget(btn)
            self._maint_grid.addWidget(btn, idx // cols, idx % cols)

    def _show_device_menu(self):
        menu = QMenu(self)
        for title, device in (('CPU · Whistle', 'cpu'), ('GPU · OpenAI Whisper', 'cuda')):
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(self._active_device == device)
            action.triggered.connect(lambda checked=False, selected=device: self.device_requested.emit(selected))
        menu.exec(self.device_switch.mapToGlobal(self.device_switch.rect().bottomLeft()))

    def _system_theme_changed(self, *_):
        if self._settings.theme == 'system':
            self._apply_theme('system')

    def _apply_theme(self, mode: str):
        self.setStyleSheet(stylesheet(mode))
        tone = colors(mode)
        self.brand_logo.setPixmap(icon_pixmap('watch_logo', tone['brand_lime'], 36))
        for btn in self._nav_buttons:
            btn.refresh_theme()
        self.device_switch.setIcon(vector_icon('memory', tone['primary'], 16))
        self.copy_result.setIcon(vector_icon('content_copy', tone['on_primary'], 15))
        self.save_result.setIcon(vector_icon('save', tone['muted'], 15))
        self.test.setIcon(vector_icon('graphic_eq', tone['primary'], 16))
        self.retry.setIcon(vector_icon('refresh', tone['on_primary'], 16))
        self.details.setIcon(vector_icon('info', tone['error'], 16))
        self.setup.setIcon(vector_icon('download', tone['on_primary'], 16))
        self.cancel.setIcon(vector_icon('close', tone['muted'], 16))
        self._home_trust_icon.setPixmap(icon_pixmap('shield_lock', tone['primary'], 16))
        self._history_retention_icon.setPixmap(icon_pixmap('schedule', tone['primary'], 16))
        self._history_no_results_icon.setPixmap(icon_pixmap('search_off', tone['muted'], 24))
        self._history_start_icon_color(tone)
        self._drop_icon.setPixmap(icon_pixmap('upload_file', tone['primary'], 22))
        self.add_file.setIcon(vector_icon('add', tone['on_primary'], 16))
        self._library_empty_icon.setPixmap(icon_pixmap('library_music', tone['muted'], 26))
        self._library_note_icon.setPixmap(icon_pixmap('info', tone['primary'], 16))
        self._privacy_shield_icon.setPixmap(icon_pixmap('shield_lock', tone['primary'], 20))
        self._shortcuts_info_icon.setPixmap(icon_pixmap('info', tone['primary'], 18))
        self.save.setIcon(vector_icon('refresh', tone['on_primary'], 16))
        self.release.setIcon(vector_icon('memory', tone['muted'], 16))
        self.reload.setIcon(vector_icon('autorenew', tone['muted'], 16))
        self._use_cpu_btn.setIcon(vector_icon('developer_board', tone['muted'], 16))
        self.open_model_folder.setIcon(vector_icon('folder_open', tone['muted'], 16))
        self.release_for_delete.setIcon(vector_icon('memory', tone['muted'], 16))
        self.more_models.setIcon(vector_icon('storage', tone['muted'], 17))
        self._update_more_models_chevron(tone)
        self.empty_download.setIcon(vector_icon('download', tone['on_primary'], 16))
        self._empty_models_watch.setPixmap(icon_pixmap('watch_logo', tone['primary'], 64))
        self._empty_models_trust_icon.setPixmap(icon_pixmap('shield_lock', tone['primary'], 16))
        self._about_logo.setPixmap(icon_pixmap('watch_logo', tone['brand_lime'], 48))
        self._update_status_pill_style(tone)
        self._update_record_button_style(tone)
        self._refresh_history_detail_icons(tone)
        self._refresh_library_detail_icons(tone)
        self._rebuild_model_cards()
        self.watch_hero.sync_size()
        self.watch_hero.update()
        self.theme.update()
        self.placement.update()

    def _history_start_icon_color(self, tone):
        self.history_start.setIcon(vector_icon('mic', tone['on_primary'], 16))

    def _refresh_history_detail_icons(self, tone):
        self.history_back.setIcon(vector_icon('arrow_back', tone['muted'], 16))
        self.history_copy.setIcon(vector_icon('content_copy', tone['on_primary'], 16))
        self.history_export.setIcon(vector_icon('download', tone['muted'], 16))
        self.history_play.setIcon(vector_icon('play_arrow', tone['muted'], 16))
        self.history_delete.setIcon(vector_icon('delete', tone['error'], 16))

    def _refresh_library_detail_icons(self, tone):
        self.library_back.setIcon(vector_icon('arrow_back', tone['muted'], 16))
        self.library_transcribe.setIcon(vector_icon('graphic_eq', tone['on_primary'], 16))
        self.library_cancel.setIcon(vector_icon('close', tone['muted'], 16))
        self.library_copy.setIcon(vector_icon('content_copy', tone['muted'], 16))
        self.library_export.setIcon(vector_icon('download', tone['muted'], 16))
        self.library_delete.setIcon(vector_icon('delete', tone['error'], 16))

    def _update_status_pill_style(self, tone):
        has_err = bool(getattr(self, '_error', ''))
        state = self._runtime_state
        if has_err:
            pill_state, dot_color, text_color = 'error', tone['error'], tone['error']
        elif state == 'RECORDING':
            pill_state, dot_color, text_color = 'recording', tone['accent'], tone['accent']
        elif state == 'IDLE':
            pill_state, dot_color, text_color = 'ready', tone['accent'], tone['text']
        elif state == 'TRANSCRIBING':
            pill_state, dot_color, text_color = 'transcribing', tone['primary'], tone['text']
        else:
            pill_state, dot_color, text_color = 'idle', tone['muted'], tone['muted']
        self.status_pill.setProperty('state', pill_state)
        self.status_pill.style().unpolish(self.status_pill)
        self.status_pill.style().polish(self.status_pill)
        self.status_dot.setStyleSheet(f"background: {dot_color}; border-radius: 4px;")
        self.sidebar_state.setStyleSheet(f"color: {text_color}; font-size: 12px; font-weight: 600;")

    def _update_record_button_style(self, tone):
        state = self._runtime_state
        if state == 'RECORDING':
            self.record.setObjectName('brandAccent')
            fg = tone['on_brand_lime'] if not is_light_mode(self._settings.theme) else tone['on_primary']
            self.record.setIcon(vector_icon('stop', fg, 16))
        else:
            self.record.setObjectName('primary')
            self.record.setIcon(vector_icon('mic', tone['on_primary'], 16))
        self.record.style().unpolish(self.record)
        self.record.style().polish(self.record)

    def _navigate(self, index):
        btn = self.navigation.button(index)
        if btn and not btn.isChecked():
            btn.setChecked(True)
        self.pages.setCurrentIndex(index)
        title, subtitle = _PAGE_META[index]
        if index == 0 and self._runtime_state == 'MODEL_UNLOADED':
            subtitle = 'Download a local speech model to start dictating on this computer.'
        self.page_title.setText(title)
        self.page_subtitle.setText(subtitle)
        if index == 1:
            self.refresh_history()
        elif index == 2:
            self.refresh_library()

    def open_models(self):
        self.navigation.button(3).setChecked(True)
        self._navigate(3)

    def open_settings(self, section='Transcription'):
        self.navigation.button(4).setChecked(True)
        self._navigate(4)
        self.settings_nav.button(self.sections.index(section)).click()

    def _page(self, title, subtitle=''):
        page = QWidget(objectName='page')
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 12, 32, 24)
        layout.setSpacing(16)
        if title in {'Home', 'Models'}:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
            self.pages.addWidget(scroll)
        else:
            self.pages.addWidget(page)
        return layout

    def _combo(self, layout, title, options, value):
        row = QHBoxLayout()
        caption = label(title)
        row.addWidget(caption, 1)
        combo = QComboBox()
        combo.setAccessibleName(title)
        for text, data in options:
            combo.addItem(text, data)
        index = next((i for i in range(combo.count()) if combo.itemData(i) == value), -1)
        if index < 0:
            combo.addItem(str(value), value)
            index = combo.count() - 1
        combo.setCurrentIndex(index)
        combo.setMinimumWidth(190)
        row.addWidget(combo)
        layout.addLayout(row)
        return combo

    def _heading(self, layout, title):
        layout.addSpacing(8)
        layout.addWidget(label(title, 'heading'))

    # ── Home Page ────────────────────────────────────────────
    def _home(self):
        page = self._page('Home')

        # 1. Centered Hero Card
        self.hero_card = QFrame(objectName='heroCard')
        hero = QVBoxLayout(self.hero_card)
        hero.setContentsMargins(20, 16, 20, 16)
        hero.setSpacing(10)

        self.watch_hero = WatchHeroButton()
        self.watch_hero.setAccessibleName('Start or stop recording')
        self.watch_hero.clicked.connect(self.recording_requested.emit)
        hero.addWidget(self.watch_hero, 0, Qt.AlignmentFlag.AlignCenter)

        intro_row = QHBoxLayout()
        intro_row.addStretch()
        self.home_intro = label('Ready when you are', 'heading')
        self.home_intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        intro_row.addWidget(self.home_intro)
        self.home_timer = label('0:00', 'timerText')
        self.home_timer.hide()
        intro_row.addWidget(self.home_timer)
        intro_row.addStretch()
        hero.addLayout(intro_row)

        self.status = label('Initializing…', 'muted')
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero.addWidget(self.status)

        self.summary = label('', 'muted')
        self.summary.hide()
        hero.addWidget(self.summary)

        self.live_meter = QProgressBar()
        self.live_meter.setRange(0, 100)
        self.live_meter.setTextVisible(False)
        self.live_meter.setAccessibleName('Recording input level')
        self.live_meter.setMaximumWidth(280)
        self.live_meter.hide()
        hero.addWidget(self.live_meter, 0, Qt.AlignmentFlag.AlignCenter)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch()
        self.record = button('Start recording', self.recording_requested.emit, True)
        actions.addWidget(self.record)
        self.cancel = button('Cancel', self.cancel_requested.emit)
        self.cancel.hide()
        actions.addWidget(self.cancel)
        self.setup = button('Download speech model', self.open_models, True)
        self.setup.hide()
        actions.addWidget(self.setup)
        self.retry = button('Retry', self.retry_requested.emit, True)
        self.retry.hide()
        actions.addWidget(self.retry)
        self.details = button('Details', self._toggle_error_details)
        self.details.setObjectName('errorSecondary')
        self.details.hide()
        actions.addWidget(self.details)
        actions.addStretch()
        hero.addLayout(actions)

        self.error_details_panel = QFrame(objectName='errorDetailsBox')
        ed_layout = QVBoxLayout(self.error_details_panel)
        ed_layout.setContentsMargins(14, 10, 14, 10)
        ed_layout.setSpacing(6)
        ed_header = QHBoxLayout()
        ed_header.addWidget(label('Technical details', 'errorLabel'))
        ed_header.addStretch()
        ed_dialog_btn = button('Open dialog', self._show_error_details)
        ed_dialog_btn.setStyleSheet('padding: 3px 10px; font-size: 12px;')
        ed_header.addWidget(ed_dialog_btn)
        ed_layout.addLayout(ed_header)
        self.error_details_text = label('', 'muted')
        self.error_details_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ed_layout.addWidget(self.error_details_text)
        self.error_details_panel.hide()
        hero.addWidget(self.error_details_panel)

        self.keycap_container = QWidget()
        self._keycap_layout = QHBoxLayout(self.keycap_container)
        self._keycap_layout.setContentsMargins(0, 2, 0, 0)
        self._keycap_layout.setSpacing(6)
        hero.addWidget(self.keycap_container, 0, Qt.AlignmentFlag.AlignCenter)
        self.guidance = label('Ctrl + Alt + V', 'muted')
        self.guidance.hide()
        hero.addWidget(self.guidance)
        self._rebuild_keycaps('Ctrl + Alt + V')
        page.addWidget(self.hero_card)

        # 2. Latest Transcription Card
        tx_card = QFrame(objectName='card')
        tx_layout = QVBoxLayout(tx_card)
        tx_layout.setContentsMargins(16, 12, 16, 12)
        tx_layout.setSpacing(10)
        tx_header = QHBoxLayout()
        tx_header.addWidget(label('Latest transcription', 'heading'), 1)
        self.copy_result = button('Copy', self.copy_requested.emit, True)
        self.copy_result.setEnabled(False)
        tx_header.addWidget(self.copy_result)
        self.save_result = button('Save .txt', self._save_transcription)
        self.save_result.setEnabled(False)
        tx_header.addWidget(self.save_result)
        tx_layout.addLayout(tx_header)

        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText('Your latest transcription will appear here.')
        self.transcript.setMaximumHeight(82)
        self.transcript.setMinimumHeight(48)
        tx_layout.addWidget(self.transcript)
        page.addWidget(tx_card)

        # 3. Input Card
        input_card = QFrame(objectName='card')
        in_layout = QVBoxLayout(input_card)
        in_layout.setContentsMargins(16, 12, 16, 12)
        in_layout.setSpacing(10)
        in_layout.addWidget(label('Input', 'heading'))

        self._input_grid = QGridLayout()
        self._input_grid.setSpacing(14)
        self._mic_col = QWidget()
        mic_v = QVBoxLayout(self._mic_col)
        mic_v.setContentsMargins(0, 0, 0, 0)
        mic_v.setSpacing(4)
        mic_v.addWidget(label('Microphone', 'captionMuted'))
        self.microphone = QComboBox()
        self.microphone.setAccessibleName('Microphone')
        self.microphone.addItem('System default', None)
        mic_v.addWidget(self.microphone)

        self._lang_col = QWidget()
        lang_v = QVBoxLayout(self._lang_col)
        lang_v.setContentsMargins(0, 0, 0, 0)
        lang_v.setSpacing(4)
        lang_v.addWidget(label('Language', 'captionMuted'))
        self.language = QComboBox()
        self.language.setAccessibleName('Language')
        for text, data in self._languages():
            self.language.addItem(text, data)
        idx = self.language.findData(self._settings.language)
        if idx >= 0:
            self.language.setCurrentIndex(idx)
        lang_v.addWidget(self.language)
        self._input_grid.addWidget(self._mic_col, 0, 0)
        self._input_grid.addWidget(self._lang_col, 0, 1)
        in_layout.addLayout(self._input_grid)

        in_layout.addWidget(QFrame(objectName='divider'))
        test_row = QHBoxLayout()
        test_row.setSpacing(12)
        self.mic_status = label('Not tested', 'muted')
        test_row.addWidget(self.mic_status, 1)
        self.meter = QProgressBar(objectName='primaryBar')
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.meter.setAccessibleName('Microphone input level')
        test_row.addWidget(self.meter, 1)
        self.test = button('Test microphone', self.microphone_test_requested.emit)
        test_row.addWidget(self.test)
        in_layout.addLayout(test_row)
        page.addWidget(input_card)

        # 4. Footer Trust Badge
        trust_row = QHBoxLayout()
        trust_row.setSpacing(8)
        self._home_trust_icon = QLabel()
        trust_row.addWidget(self._home_trust_icon)
        trust_row.addWidget(label('Transcribed on this computer. Speech is not sent to a server.', 'muted'), 1)
        page.addLayout(trust_row)
        page.addStretch(1)

        self.microphone.currentIndexChanged.connect(lambda: self._save_fields(microphone_device=self.microphone.currentData()))
        self.language.currentIndexChanged.connect(lambda: self._save_fields(language=self.language.currentData()))

    def _rebuild_keycaps(self, text: str):
        while self._keycap_layout.count():
            item = self._keycap_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if '+' in text:
            parts = [p.strip() for p in text.split('+') if p.strip()]
            for idx, part in enumerate(parts):
                self._keycap_layout.addWidget(label(part, 'keycap'))
                if idx < len(parts) - 1:
                    self._keycap_layout.addWidget(label('+', 'muted'))
        else:
            self._keycap_layout.addWidget(label(text, 'muted'))

    def _tick_recording_timer(self):
        self._recording_seconds += 1
        mins, secs = divmod(self._recording_seconds, 60)
        self.home_timer.setText(f'{mins}:{secs:02d}')

    @staticmethod
    def _languages():
        return [
            ('Auto-detect', 'auto'), ('English', 'en'), ('Tamil', 'ta'), ('Hindi', 'hi'),
            ('Spanish', 'es'), ('French', 'fr'), ('German', 'de'), ('Chinese', 'zh'),
            ('Japanese', 'ja'), ('Arabic', 'ar'),
        ]

    def show_transcription(self, text):
        self.transcript.setPlainText(text)
        self.copy_result.setEnabled(bool(text))
        self.save_result.setEnabled(bool(text))
        if text:
            self.refresh_history()

    def _save_transcription(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save transcription', 'transcription.txt', 'Text files (*.txt)')
        if path:
            try:
                Path(path).write_text(self.transcript.toPlainText(), encoding='utf-8')
            except OSError as exc:
                self.show_error(str(exc))

    # ── History Page ─────────────────────────────────────────
    def _history(self):
        page = self._page('History', 'Your recent dictations, stored on this computer.')
        self.history_views = QStackedWidget()
        page.addWidget(self.history_views, 1)

        listing = QWidget()
        list_layout = QVBoxLayout(listing)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(12)
        self.history_search = QLineEdit(placeholderText='Search transcriptions…')
        self.history_search.setObjectName('searchField')
        self.history_search.setClearButtonEnabled(True)
        self.history_search.setAccessibleName('Search transcriptions')
        list_layout.addWidget(self.history_search)

        self.history_list = QListWidget()
        self.history_list.setSpacing(0)
        list_layout.addWidget(self.history_list, 1)

        # Empty History Card
        self.history_empty = QFrame(objectName='card')
        empty_l = QVBoxLayout(self.history_empty)
        empty_l.setContentsMargins(24, 32, 24, 32)
        empty_l.setSpacing(10)
        empty_title = label('No transcriptions yet', 'heading')
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_l.addWidget(empty_title)
        shortcut_txt = self._desktop_shortcut or 'Ctrl + Alt + V'
        empty_desc = label(
            f'Press {shortcut_txt} from any app or start a dictation on Home to see your local history here.',
            'muted',
        )
        empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_l.addWidget(empty_desc)
        self.history_start = button('Start dictating', lambda: self.navigation.button(0).click(), True)
        empty_l.addWidget(self.history_start, 0, Qt.AlignmentFlag.AlignCenter)
        list_layout.addWidget(self.history_empty)

        # No Search Results Card
        self.history_no_results = QFrame(objectName='card')
        nr_l = QVBoxLayout(self.history_no_results)
        nr_l.setContentsMargins(24, 28, 24, 28)
        nr_l.setSpacing(10)
        self._history_no_results_icon = QLabel()
        self._history_no_results_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nr_l.addWidget(self._history_no_results_icon)
        nr_title = label('No matching transcriptions', 'heading')
        nr_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nr_l.addWidget(nr_title)
        self.history_no_results_msg = label('Try another keyword or clear your search.', 'muted')
        self.history_no_results_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nr_l.addWidget(self.history_no_results_msg)
        nr_l.addWidget(button('Clear search', lambda: self.history_search.clear()), 0, Qt.AlignmentFlag.AlignCenter)
        self.history_no_results.hide()
        list_layout.addWidget(self.history_no_results)

        self.history_views.addWidget(listing)

        # Detail view
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(14)

        d_header = QHBoxLayout()
        self.history_back = button('Back', lambda: self.history_views.setCurrentIndex(0))
        d_header.addWidget(self.history_back)
        d_header.addStretch()
        self.history_meta = label('', 'muted')
        d_header.addWidget(self.history_meta)
        self.history_duration_pill = label('', 'badgePill')
        d_header.addWidget(self.history_duration_pill)
        detail_layout.addLayout(d_header)

        detail_card = QFrame(objectName='card')
        dc_layout = QVBoxLayout(detail_card)
        dc_layout.setContentsMargins(18, 18, 18, 16)
        dc_layout.setSpacing(14)
        self.history_detail = QTextEdit(readOnly=True)
        dc_layout.addWidget(self.history_detail, 1)
        dc_layout.addWidget(QFrame(objectName='divider'))
        self.history_actions = QGridLayout()
        self.history_actions.setSpacing(8)
        self.history_copy = button('Copy', lambda: QApplication.clipboard().setText(self.history_detail.toPlainText()), True)
        self.history_export = button('Export .txt', self._export_history)
        self.history_delete = button('Delete', self._delete_history)
        self.history_delete.setObjectName('destructive')
        self.history_play = button('Play audio', self._play_history)
        self.history_action_buttons = (self.history_copy, self.history_export, self.history_delete, self.history_play)
        for index, action in enumerate(self.history_action_buttons):
            self.history_actions.addWidget(action, 0, index)
        dc_layout.addLayout(self.history_actions)
        detail_layout.addWidget(detail_card, 1)
        self.history_views.addWidget(detail)

        # Retention note footer
        ret_row = QHBoxLayout()
        ret_row.setSpacing(8)
        self._history_retention_icon = QLabel()
        ret_row.addWidget(self._history_retention_icon)
        self.history_retention_note = label('', 'muted')
        self._update_retention_note()
        ret_row.addWidget(self.history_retention_note, 1)
        page.addLayout(ret_row)

        self.history_search.textChanged.connect(self.refresh_history)
        self.history_list.currentItemChanged.connect(self._show_history)
        self.refresh_history()

    def _update_retention_note(self):
        hours = self._settings.audio_retention_hours
        if hours == 0:
            msg = 'Recordings are kept until you delete them. Change in Settings → Privacy.'
        elif hours == 168:
            msg = 'Recordings auto-delete after 7 days. Change in Settings → Privacy.'
        else:
            msg = f'Recordings auto-delete after {hours} h. Change in Settings → Privacy.'
        if hasattr(self, 'history_retention_note'):
            self.history_retention_note.setText(msg)

    def refresh_history(self, *_):
        self._history_token += 1
        QThreadPool.globalInstance().start(_HistoryScan(self.history_store, self._history_token, self))

    def _history_ready(self, token, items):
        if token != self._history_token:
            return
        self._history_items = items
        raw_query = self.history_search.text().strip()
        query = raw_query.casefold()
        self.history_list.clear()
        entries = [e for e in items if query in e.text.casefold()]
        today = datetime.now().astimezone().date()
        yesterday = today - timedelta(days=1)
        tone = colors(self._settings.theme)
        groups: list[tuple[str, list]] = []
        for e in entries:
            local_dt = e.timestamp.astimezone()
            day = local_dt.date()
            group = 'Today' if day == today else 'Yesterday' if day == yesterday else local_dt.strftime('%b %d, %Y')
            if not groups or groups[-1][0] != group:
                groups.append((group, []))
            groups[-1][1].append((e, local_dt))

        for group, grouped_items in groups:
            hdr = QListWidgetItem(group)
            hdr.setFlags(Qt.ItemFlag.NoItemFlags)
            hdr.setSizeHint(QSize(0, 30))
            hdr.setForeground(self.palette().color(self.foregroundRole()))
            self.history_list.addItem(hdr)
            count = len(grouped_items)
            for idx, (e, local_dt) in enumerate(grouped_items):
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, e)
                shape = (
                    'groupedSingle' if count == 1
                    else 'groupedFirst' if idx == 0
                    else 'groupedLast' if idx == count - 1
                    else 'groupedMiddle'
                )
                row_widget = QFrame(objectName=shape)
                row_l = QHBoxLayout(row_widget)
                row_l.setContentsMargins(14, 10, 14, 10)
                row_l.setSpacing(12)
                text_col = QVBoxLayout()
                text_col.setSpacing(4)
                meta_row = QHBoxLayout()
                meta_row.setSpacing(8)
                meta_row.addWidget(label(local_dt.strftime('%I:%M %p'), 'captionMuted'))
                dur_pill = label(f'{int(e.duration)}s', 'badgePill')
                dur_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                meta_row.addWidget(dur_pill)
                meta_row.addStretch()
                text_col.addLayout(meta_row)
                preview = label(e.text[:140].replace('\n', ' '))
                text_col.addWidget(preview)
                row_l.addLayout(text_col, 1)

                copy_btn = button('', lambda _=False, txt=e.text: QApplication.clipboard().setText(txt))
                copy_btn.setFixedSize(30, 30)
                copy_btn.setObjectName('modelMenuBtn')
                copy_btn.setToolTip('Copy transcription')
                copy_btn.setIcon(vector_icon('content_copy', tone['muted'], 15))
                row_l.addWidget(copy_btn)
                play_btn = button('', lambda _=False, entry=e: self._play_entry(entry))
                play_btn.setFixedSize(30, 30)
                play_btn.setObjectName('modelMenuBtn')
                play_btn.setToolTip('Play audio' if e.audio_exists else 'Audio expired')
                play_btn.setEnabled(e.audio_exists)
                play_btn.setIcon(vector_icon('play_arrow', tone['muted'], 16))
                row_l.addWidget(play_btn)

                item.setSizeHint(QSize(0, max(64, row_widget.sizeHint().height())))
                self.history_list.addItem(item)
                self.history_list.setItemWidget(item, row_widget)

        self.history_list.setVisible(bool(entries))
        self.history_empty.setVisible(not items)
        self.history_start.setVisible(not items)
        no_matches = bool(items) and not entries
        self.history_no_results.setVisible(no_matches)
        if no_matches:
            self.history_no_results_msg.setText(
                f'Nothing in your local history matched "{raw_query}". Try another keyword or clear your search.'
            )
        self.history_views.setCurrentIndex(0)

    def _play_entry(self, entry):
        if entry and entry.audio_exists:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(entry.path.with_suffix('.wav'))))

    def _show_history(self, item, *_):
        entry = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.history_detail.setPlainText(entry.text if entry else '')
        if entry:
            self.history_meta.setText(entry.timestamp.astimezone().strftime('%b %d · %I:%M %p'))
            self.history_duration_pill.setText(f'{int(entry.duration)}s')
            self.history_views.setCurrentIndex(1)
        for b in (self.history_copy, self.history_export, self.history_delete):
            b.setEnabled(bool(entry))
        self.history_play.setEnabled(bool(entry and entry.audio_exists))

    def _selected_history(self):
        item = self.history_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _export_history(self):
        entry = self._selected_history()
        if entry:
            path, _ = QFileDialog.getSaveFileName(self, 'Export transcription', 'transcription.txt', 'Text files (*.txt)')
            if path:
                try:
                    self.history_store.export(entry, path)
                except OSError as exc:
                    self.show_error(str(exc))

    def _delete_history(self):
        entry = self._selected_history()
        if entry and QMessageBox.question(self, 'Delete dictation?', 'Permanently delete this transcription and its recording?') == QMessageBox.StandardButton.Yes:
            try:
                self.history_store.delete(entry)
                self.refresh_history()
            except OSError as exc:
                self.show_error(str(exc))

    def _play_history(self):
        self._play_entry(self._selected_history())

    # ── Library Page ─────────────────────────────────────────
    def _library(self):
        page = self._page('Library', 'Transcribe existing audio files from this computer.')

        self.drop_zone = DropZoneCard()
        self.drop_zone.files_dropped.connect(self._import_files)
        dz_l = QVBoxLayout(self.drop_zone)
        dz_l.setContentsMargins(20, 18, 20, 18)
        dz_l.setSpacing(8)
        self._drop_icon = QLabel()
        self._drop_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_l.addWidget(self._drop_icon)
        dz_title = label('Drop audio files here or browse', 'cardTitle')
        dz_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_l.addWidget(dz_title)
        dz_sub = label('Currently supports WAV files (mono, 16 kHz). More formats coming soon.', 'muted')
        dz_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_l.addWidget(dz_sub)
        self.add_file = button('Browse files', self._add_file, True)
        dz_l.addWidget(self.add_file, 0, Qt.AlignmentFlag.AlignCenter)
        page.addWidget(self.drop_zone)

        self.library_views = QStackedWidget()
        page.addWidget(self.library_views, 1)

        listing = QWidget()
        list_layout = QVBoxLayout(listing)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(10)
        self.library_search = QLineEdit(placeholderText='Search files…')
        self.library_search.setObjectName('searchField')
        self.library_search.setClearButtonEnabled(True)
        list_layout.addWidget(self.library_search)
        self.library_list = QListWidget()
        self.library_list.setSpacing(0)
        list_layout.addWidget(self.library_list, 1)

        self.library_empty = QFrame(objectName='card')
        le_layout = QVBoxLayout(self.library_empty)
        le_layout.setContentsMargins(24, 28, 24, 28)
        le_layout.setSpacing(8)
        self._library_empty_icon = QLabel()
        self._library_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        le_layout.addWidget(self._library_empty_icon)
        le_t = label('No audio files in Library', 'heading')
        le_t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        le_layout.addWidget(le_t)
        le_d = label('Add a WAV recording above to transcribe it offline with your active local speech model.', 'muted')
        le_d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        le_layout.addWidget(le_d)
        list_layout.addWidget(self.library_empty)
        self.library_views.addWidget(listing)

        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(12)
        d_top = QHBoxLayout()
        self.library_back = button('Back', lambda: self.library_views.setCurrentIndex(0))
        d_top.addWidget(self.library_back)
        d_top.addStretch()
        self.library_status_badge = label('Ready', 'badgePill')
        d_top.addWidget(self.library_status_badge)
        detail_layout.addLayout(d_top)

        detail_card = QFrame(objectName='card')
        dc_layout = QVBoxLayout(detail_card)
        dc_layout.setContentsMargins(18, 16, 18, 16)
        dc_layout.setSpacing(12)
        self.library_meta = label('', 'heading')
        dc_layout.addWidget(self.library_meta)
        dc_layout.addWidget(QFrame(objectName='divider'))
        self.library_detail = QTextEdit(readOnly=True)
        self.library_detail.setPlaceholderText('Transcription will appear here.')
        dc_layout.addWidget(self.library_detail, 1)
        dc_layout.addWidget(QFrame(objectName='divider'))
        self.library_actions = QGridLayout()
        self.library_actions.setSpacing(8)
        self.library_transcribe = button('Transcribe', self._transcribe_file, True)
        self.library_cancel = button('Cancel', self.file_cancel_requested.emit)
        self.library_copy = button('Copy', lambda: QApplication.clipboard().setText(self.library_detail.toPlainText()))
        self.library_export = button('Export', self._export_library)
        self.library_delete = button('Remove from library', self._delete_library)
        self.library_delete.setObjectName('destructive')
        self.library_action_buttons = (
            self.library_transcribe, self.library_cancel, self.library_copy,
            self.library_export, self.library_delete,
        )
        for index, action in enumerate(self.library_action_buttons):
            self.library_actions.addWidget(action, 0, index)
        dc_layout.addLayout(self.library_actions)
        detail_layout.addWidget(detail_card, 1)

        note_row = QHBoxLayout()
        note_row.setSpacing(8)
        self._library_note_icon = QLabel()
        note_row.addWidget(self._library_note_icon)
        note_row.addWidget(
            label('Removing from library only clears the entry here — the original file on your computer is not deleted.', 'muted'),
            1,
        )
        detail_layout.addLayout(note_row)
        self.library_views.addWidget(detail)

        self.library_search.textChanged.connect(self.refresh_library)
        self.library_list.currentItemChanged.connect(self._show_library)
        self.refresh_library()

    def _add_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Add audio file', '', 'WAV audio (*.wav)')
        if path:
            self._import_files([path])

    def _import_files(self, paths):
        import soundfile as sf
        added = False
        for path in paths:
            try:
                info = sf.info(path)
                if info.format != 'WAV' or info.channels != 1 or info.samplerate != 16000:
                    raise ValueError('Only mono 16 kHz WAV recordings are supported.')
                if not any(e['path'] == path for e in self._library_entries):
                    self._library_entries.insert(
                        0,
                        dict(
                            path=path,
                            duration=info.duration,
                            date=datetime.now().isoformat(),
                            status='Ready',
                            text='',
                        ),
                    )
                    added = True
            except (OSError, ValueError, RuntimeError) as exc:
                self.show_error(str(exc))
                break
        if added:
            self.library_store.save(self._library_entries)
        self.refresh_library()

    def refresh_library(self, *_):
        selected = self._library_index
        self.library_list.clear()
        tone = colors(self._settings.theme)
        visible_entries = [
            (index, e) for index, e in enumerate(self._library_entries)
            if self.library_search.text().casefold() in Path(e['path']).name.casefold()
        ]
        count = len(visible_entries)
        for pos, (index, e) in enumerate(visible_entries):
            name = Path(e['path']).name
            status = e.get('status', 'Ready')
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, index)

            shape = (
                'groupedSingle' if count == 1
                else 'groupedFirst' if pos == 0
                else 'groupedLast' if pos == count - 1
                else 'groupedMiddle'
            )
            row_w = QFrame(objectName=shape)
            row_l = QHBoxLayout(row_w)
            row_l.setContentsMargins(14, 11, 14, 11)
            row_l.setSpacing(12)
            icon_lbl = QLabel()
            icon_name = 'error' if status == 'Failed' else 'audio_file'
            icon_col = tone['error'] if status == 'Failed' else tone['accent'] if status == 'Transcribing' else tone['primary'] if status in {'Completed', 'Transcribed'} else tone['muted']
            icon_lbl.setPixmap(icon_pixmap(icon_name, icon_col, 20))
            row_l.addWidget(icon_lbl)
            meta_col = QVBoxLayout()
            meta_col.setSpacing(3)
            meta_col.addWidget(label(name, 'cardTitle'))
            meta_col.addWidget(label(f"{int(e.get('duration', 0))}s · {e.get('date', '')[:10]}", 'captionMuted'))
            if status == 'Transcribing':
                prog_bar = QProgressBar(objectName='downloadBar')
                prog_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                prog_bar.setRange(0, 100)
                prog_bar.setValue(int(e.get('progress', 60)))
                prog_bar.setTextVisible(False)
                meta_col.addWidget(prog_bar)
            row_l.addLayout(meta_col, 1)
            badge_role = 'badgePillError' if status == 'Failed' else 'badgePillActive' if status == 'Transcribing' else 'badgePill' if status in {'Completed', 'Transcribed'} else 'badgePillNeutral'
            badge_text = 'Transcribed' if status == 'Completed' else status
            st_pill = label(badge_text, badge_role)
            st_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            row_l.addWidget(st_pill)

            item.setSizeHint(QSize(0, max(58, row_w.sizeHint().height())))
            self.library_list.addItem(item)
            self.library_list.setItemWidget(item, row_w)
            if index == selected:
                self.library_list.setCurrentItem(item)
        has_rows = self.library_list.count() > 0
        self.library_list.setVisible(has_rows)
        self.library_search.setVisible(bool(self._library_entries))
        self.library_empty.setVisible(not has_rows)
        self._show_library(self.library_list.currentItem())

    def _show_library(self, item, *_):
        self._library_index = item.data(Qt.ItemDataRole.UserRole) if item else None
        entry = self._library_entries[self._library_index] if self._library_index is not None else None
        self.library_detail.setPlainText(entry.get('text', '') if entry else '')
        if entry:
            status = entry.get('status', 'Ready')
            self.library_meta.setText(
                f"{Path(entry['path']).name} · {int(entry.get('duration', 0))}s · {entry.get('date', '')[:10]} · {status}"
            )
            self.library_status_badge.setText('Transcribed' if status == 'Completed' else status)
            self.library_views.setCurrentIndex(1)
        else:
            self.library_views.setCurrentIndex(0)
        self.library_transcribe.setEnabled(bool(entry) and not self._busy)
        self.library_cancel.setEnabled(bool(entry and entry['path'] == self._file_in_progress))
        self.library_copy.setEnabled(bool(entry and entry.get('text')))
        self.library_export.setEnabled(bool(entry and entry.get('text')))
        self.library_delete.setEnabled(bool(entry and entry.get('status') != 'Transcribing'))

    def _transcribe_file(self):
        if self._library_index is not None:
            self.file_requested.emit(self._library_entries[self._library_index]['path'])

    def library_status(self, path, status, text=''):
        for entry in self._library_entries:
            if entry['path'] == path:
                entry['status'] = status
                if text:
                    entry['text'] = text
                try:
                    self.library_store.save(self._library_entries)
                except OSError as exc:
                    self.show_error(str(exc))
                self.refresh_library()
                break

    def _export_library(self):
        if self._library_index is not None:
            path, _ = QFileDialog.getSaveFileName(self, 'Export transcription', 'transcription.txt', 'Text files (*.txt)')
            if path:
                try:
                    Path(path).write_text(self._library_entries[self._library_index]['text'], encoding='utf-8')
                except OSError as exc:
                    self.show_error(str(exc))

    def _delete_library(self):
        if self._library_index is not None and QMessageBox.question(
            self,
            'Remove file?',
            'Remove this file and its transcription from Library? The original audio file will not be deleted.',
        ) == QMessageBox.StandardButton.Yes:
            self._library_entries.pop(self._library_index)
            self._library_index = None
            try:
                self.library_store.save(self._library_entries)
                self.refresh_library()
            except OSError as exc:
                self.show_error(str(exc))

    # ── Models Page ──────────────────────────────────────────
    def _models(self):
        layout = self._page('Models', 'Download, select, and manage local speech models on this computer.')
        self._models_page = layout.parentWidget()
        self._models_layout = layout
        self._models_page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self._models_sync_timer = QTimer(self)
        self._models_sync_timer.setSingleShot(True)
        self._models_sync_timer.timeout.connect(self._sync_models_page_height)

        # 1. Active Model Hero Card
        self.active_model_card = QFrame(objectName='cardActive')
        am_l = QVBoxLayout(self.active_model_card)
        am_l.setContentsMargins(18, 16, 18, 16)
        am_l.setSpacing(12)
        self._am_top_grid = QGridLayout()
        self._am_top_grid.setSpacing(10)
        self._am_left_box = QWidget()
        am_left = QVBoxLayout(self._am_left_box)
        am_left.setContentsMargins(0, 0, 0, 0)
        am_left.setSpacing(6)
        am_badge_row = QHBoxLayout()
        am_badge_row.setSpacing(8)
        am_badge_row.addWidget(label('Active model', 'primaryText'))
        self._active_hero_pill = QFrame(objectName='badgePillHero')
        self._active_hero_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        ahp_l = QHBoxLayout(self._active_hero_pill)
        ahp_l.setContentsMargins(8, 2, 10, 2)
        ahp_l.setSpacing(6)
        self._active_hero_dot = QLabel()
        self._active_hero_dot.setFixedSize(8, 8)
        ahp_l.addWidget(self._active_hero_dot)
        self.model_status = QLabel('Checking model…')
        self.model_status.setStyleSheet('background: transparent; font-size: 12px; font-weight: 500;')
        ahp_l.addWidget(self.model_status)
        self.active_state_pill = self.model_status
        am_badge_row.addWidget(self._active_hero_pill)
        am_badge_row.addStretch()
        am_left.addLayout(am_badge_row)

        am_name_row = QHBoxLayout()
        am_name_row.setSpacing(8)
        self.active_model_title = label('Speech model', 'heading')
        am_name_row.addWidget(self.active_model_title)
        self.active_model_badge = label('CPU', 'badgePillNeutral')
        self.active_model_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        am_name_row.addWidget(self.active_model_badge)
        self.active_model_size = label('~17 MB', 'muted')
        am_name_row.addWidget(self.active_model_size)
        am_name_row.addStretch()
        am_left.addLayout(am_name_row)

        self._am_btns_box = QWidget()
        am_btns = QHBoxLayout(self._am_btns_box)
        am_btns.setContentsMargins(0, 0, 0, 0)
        am_btns.setSpacing(8)
        self.open_model_folder = button('Open model folder', self._open_model_folder)
        self.open_model_folder.setObjectName('modelCardBtn')
        self.release_for_delete = button('Release memory', self.clear_vram_requested.emit)
        self.release_for_delete.setObjectName('modelCardBtn')
        am_btns.addWidget(self.open_model_folder)
        am_btns.addWidget(self.release_for_delete)
        self._am_top_grid.addWidget(self._am_left_box, 0, 0)
        self._am_top_grid.addWidget(self._am_btns_box, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self._am_top_grid.setColumnStretch(0, 1)
        am_l.addLayout(self._am_top_grid)

        am_l.addWidget(QFrame(objectName='divider'))
        bars = QHBoxLayout()
        bars.setSpacing(20)
        self.active_speed_bar = self._metric_bar(bars, 'Speed', 92, bar_name='speedHeroBar')
        self.active_acc_bar = self._metric_bar(bars, 'Accuracy', 60, bar_name='primaryBar')
        am_l.addLayout(bars)
        layout.addWidget(self.active_model_card)

        # 2. First-run Empty Card
        self.empty_models_card = QFrame(objectName='cardActive')
        em_l = QVBoxLayout(self.empty_models_card)
        em_l.setContentsMargins(24, 28, 24, 28)
        em_l.setSpacing(12)
        self._empty_models_watch = QLabel()
        self._empty_models_watch.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_l.addWidget(self._empty_models_watch)
        em_l.addWidget(label('Recommended · CPU · ~17 MB', 'badgePill'), 0, Qt.AlignmentFlag.AlignCenter)
        em_h = label('Download Whistle to start dictating', 'heading')
        em_h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_l.addWidget(em_h)
        em_d = label(
            'Whistle runs fully offline on your computer. Once downloaded, your speech is transcribed locally with no internet connection or cloud servers.',
            'muted',
        )
        em_d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_l.addWidget(em_d)
        self.empty_download = button('Download Whistle to start dictating', self._recommended_model, True)
        em_l.addWidget(self.empty_download, 0, Qt.AlignmentFlag.AlignCenter)
        em_trust = QHBoxLayout()
        em_trust.addStretch()
        self._empty_models_trust_icon = QLabel()
        em_trust.addWidget(self._empty_models_trust_icon)
        em_trust.addWidget(label('100% offline inference. Audio never leaves this machine.', 'muted'))
        em_trust.addStretch()
        em_l.addLayout(em_trust)
        self.empty_models_card.hide()
        layout.addWidget(self.empty_models_card)

        # Download banner
        self.download_card = QFrame(objectName='card')
        dl_l = QVBoxLayout(self.download_card)
        dl_l.setContentsMargins(16, 12, 16, 12)
        dl_l.setSpacing(8)
        dl_top = QHBoxLayout()
        self.download_status = label('', 'cardTitle')
        dl_top.addWidget(self.download_status, 1)
        self.download_cancel = button('Cancel download', self.cancel_download_requested.emit)
        self.download_cancel.setEnabled(False)
        dl_top.addWidget(self.download_cancel)
        dl_l.addLayout(dl_top)
        self.download_bar = QProgressBar(objectName='downloadBar')
        self.download_bar.setTextVisible(False)
        self.download_bar.setValue(0)
        dl_l.addWidget(self.download_bar)
        self.download_card.hide()
        layout.addWidget(self.download_card)

        # 3. Available Models Grid
        self.available_models_heading = label('Available models', 'heading')
        layout.addWidget(self.available_models_heading)
        self.models_grid = QGridLayout()
        self.models_grid.setSpacing(12)
        self._model_cards = []
        layout.addLayout(self.models_grid)

        # 4. Collapsible "Storage & advanced" Section
        self.more_models = button('Storage & advanced')
        self.more_models.setObjectName('storageDisclosure')
        self.more_models.setCheckable(True)
        mm_overlay = QHBoxLayout(self.more_models)
        mm_overlay.setContentsMargins(16, 0, 16, 0)
        mm_overlay.addStretch()
        self._more_models_chevron = QLabel()
        self._more_models_chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        mm_overlay.addWidget(self._more_models_chevron)
        self.more_models.toggled.connect(lambda _=False: self._update_more_models_chevron(colors(self._settings.theme)))
        layout.addWidget(self.more_models)

        self.advanced_options = QFrame(objectName='card')
        advanced_layout = QVBoxLayout(self.advanced_options)
        advanced_layout.setContentsMargins(18, 16, 18, 16)
        advanced_layout.setSpacing(12)
        self.catalog = label('Checking downloaded models…', 'muted')
        advanced_layout.addWidget(self.catalog)
        self.installed_choice = self._combo(
            advanced_layout, 'Use or remove', [('Checking downloaded models…', None)], None
        )
        self.installed_choice.setEnabled(False)
        row = QHBoxLayout()
        self.use_installed = button('Use model', self._use_installed, True)
        self.delete_installed = button('Remove model…', self._delete_installed)
        self.delete_installed.setObjectName('destructive')
        row.addWidget(self.use_installed)
        row.addWidget(self.delete_installed)
        advanced_layout.addLayout(row)

        self.download_button = button('Download recommended model', self._recommended_model, True)
        advanced_layout.addWidget(self.download_button)
        self.configured_download = button('Download selected model', self._download_configured)
        advanced_layout.addWidget(self.configured_download)
        self.advanced_download = self._combo(
            advanced_layout,
            'Choose another model to download',
            [('Whistle · ~17 MB', ('whistle', 'whistle'))],
            ('whistle', 'whistle'),
        )
        self.advanced_download_button = button(
            'Download or repair chosen model',
            lambda: self.download_requested.emit(self.advanced_download.currentData()),
        )
        advanced_layout.addWidget(self.advanced_download_button)

        cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')).expanduser()
        try:
            from voice_assistant.core.whistle_backend import WhistleBackend
            whistle_cache = str(WhistleBackend().cache_dir)
        except ImportError:
            whistle_cache = 'Shared Needle SDK cache (available when Whistle is installed)'
        from voice_assistant.core.gpu_runtime import GpuRuntime
        self.cache_locations = label(
            f'OpenAI Whisper: {cache / "whisper"}\nWhistle (shared): {whistle_cache}\nOptional GPU runtime: {GpuRuntime().root}',
            'muted',
        )
        self.cache_locations.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        advanced_layout.addWidget(self.cache_locations)
        self.model_path = label('Select a downloaded model to see its location.', 'muted')
        self.model_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        advanced_layout.addWidget(self.model_path)
        advanced_layout.addWidget(button('Advanced model settings →', lambda: self.open_settings('Advanced')))

        self.installed_choice.currentIndexChanged.connect(self._installed_selection_changed)
        self._installed_selection_changed()
        self.advanced_options.hide()
        self.more_models.toggled.connect(self._toggle_advanced_models)
        layout.addWidget(self.advanced_options)
        layout.addStretch()
        self._rebuild_model_cards()

    def _toggle_advanced_models(self, checked: bool):
        self.advanced_options.setVisible(checked)
        self._update_more_models_chevron(colors(self._settings.theme))
        self._sync_models_page_height()
        self._models_sync_timer.start(0)

    def _sync_models_page_height(self):
        if hasattr(self, '_models_page') and hasattr(self, '_models_layout'):
            try:
                self.models_grid.invalidate()
                self._models_layout.invalidate()
                self._models_layout.activate()
                self._models_page.setMinimumHeight(self._models_layout.minimumSize().height())
                self._models_page.updateGeometry()
            except RuntimeError:
                return

    def _update_more_models_chevron(self, tone):
        if hasattr(self, '_more_models_chevron'):
            name = 'expand_less' if self.more_models.isChecked() else 'expand_more'
            self._more_models_chevron.setPixmap(icon_pixmap(name, tone['muted'], 16))

    def _metric_bar(self, parent_layout, caption, value, bar_name='primaryBar'):
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = label(caption, 'captionMuted')
        lbl.setFixedWidth(56)
        row.addWidget(lbl)
        bar = QProgressBar()
        bar.setObjectName(bar_name)
        bar.setRange(0, 100)
        bar.setValue(value)
        bar.setTextVisible(False)
        row.addWidget(bar, 1)
        parent_layout.addLayout(row, 1)
        return bar

    def _rebuild_model_cards(self):
        if not hasattr(self, 'models_grid'):
            return
        while self.models_grid.count():
            item = self.models_grid.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._model_cards.clear()

        installed = self._installed_catalog or {}
        hardware = self._hardware_info
        gpu_supported = bool(hardware and (hardware.cuda or hardware.gpu_supported))

        choices = [('whistle', 'whistle')] + [('whisper', m.name) for m in WHISPER_MODELS]

        columns = 1 if getattr(self, '_compact_layout', False) else 2
        self.models_grid.setColumnStretch(0, 1)
        self.models_grid.setColumnStretch(1, 1 if columns == 2 else 0)
        tone = colors(self._settings.theme)
        for idx, (engine, name) in enumerate(choices):
            title, dev_badge, size_txt, speed, acc, recommended = _MODEL_SPECS.get(
                name, (f'Whisper {name}', 'GPU', '', 60, 75, False)
            )
            is_installed = name in installed.get(engine, {})
            is_active = (
                self._runtime_state == 'IDLE'
                and (
                    (engine == 'whistle' and self._active_model_name == 'whistle')
                    or (engine == 'whisper' and self._active_model_name == name)
                )
            )
            is_downloading = self._downloading_choice == (engine, name)

            card_objName = 'cardActive' if is_active else 'cardDownloading' if is_downloading else 'card'
            card_w = QFrame(objectName=card_objName)
            card_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            cl = QVBoxLayout(card_w)
            cl.setContentsMargins(16, 14, 16, 14)
            cl.setSpacing(10)

            top = QHBoxLayout()
            top.setSpacing(8)
            left = QVBoxLayout()
            left.setSpacing(3)
            t_row = QHBoxLayout()
            t_row.setSpacing(6)
            t_row.addWidget(label(title, 'cardTitle'))
            dev_chip = label(dev_badge, 'badgePillNeutral')
            dev_chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            t_row.addWidget(dev_chip)
            t_row.addStretch()
            left.addLayout(t_row)
            sub_txt = f'{size_txt} · Recommended' if recommended else size_txt
            left.addWidget(label(sub_txt, 'captionMuted'))
            top.addLayout(left, 1)
            if is_downloading:
                st_pill = label('Downloading', 'badgePillActive')
                st_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                top.addWidget(st_pill, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
            elif is_installed:
                st_pill = label('Installed', 'badgePill')
                st_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                top.addWidget(st_pill, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
            cl.addLayout(top)

            if is_downloading:
                rec, tot = self._download_progress
                pct = min(100, round(rec * 100 / tot)) if tot else 0
                dl_meta = QHBoxLayout()
                if tot:
                    mb_rec = rec / (1024 * 1024)
                    mb_tot = tot / (1024 * 1024)
                    dl_txt = f'{mb_rec:.0f} MB of {mb_tot:.0f} MB' if tot >= 1024 * 1024 else f'{pct}% downloaded'
                else:
                    dl_txt = 'Downloading…'
                dl_meta.addWidget(label(dl_txt, 'accent'))
                dl_meta.addStretch()
                dl_meta.addWidget(label(f'{pct}%' if tot else '', 'captionMuted'))
                cl.addLayout(dl_meta)
                dl_bar = QProgressBar(objectName='downloadBar')
                dl_bar.setTextVisible(False)
                dl_bar.setRange(0, 100 if tot else 0)
                if tot:
                    dl_bar.setValue(pct)
                cl.addWidget(dl_bar)
            else:
                self._metric_bar(cl, 'Speed', speed, bar_name='primaryBar')
                self._metric_bar(cl, 'Accuracy', acc, bar_name='primaryBar')

            cl.addWidget(QFrame(objectName='divider'))
            foot = QHBoxLayout()
            foot.setSpacing(8)
            if is_downloading:
                c_btn = button('Cancel', self.cancel_download_requested.emit)
                c_btn.setObjectName('modelCardBtn')
                c_btn.setIcon(vector_icon('close', tone['muted'], 15))
                foot.addWidget(c_btn)
            elif is_active:
                act_btn = button('Active')
                act_btn.setObjectName('activeBadgeBtn')
                act_btn.setEnabled(False)
                act_btn.setIcon(vector_icon('check', tone['accent'], 15))
                foot.addWidget(act_btn)
            elif is_installed:
                use_btn = button('Use', lambda _=False, e=engine, n=name: self.use_model_requested.emit(e, n))
                use_btn.setObjectName('modelCardPrimary')
                use_btn.setEnabled(not self._busy)
                foot.addWidget(use_btn)
            elif engine == 'whisper' and not gpu_supported:
                dl_btn = button('GPU required')
                dl_btn.setObjectName('modelCardBtn')
                dl_btn.setEnabled(False)
                dl_btn.setToolTip('Requires a compatible NVIDIA GPU. Whistle is recommended for CPU.')
                foot.addWidget(dl_btn)
            else:
                dl_btn = button('Download', lambda _=False, e=engine, n=name: self.download_requested.emit((e, n)))
                dl_btn.setObjectName('modelCardBtn')
                dl_btn.setIcon(vector_icon('download', tone['primary'], 15))
                dl_btn.setEnabled(not self._busy)
                foot.addWidget(dl_btn)

            foot.addStretch()
            if is_installed and not is_downloading:
                more_btn = button('')
                more_btn.setObjectName('modelMenuBtn')
                more_btn.setFixedSize(28, 28)
                more_btn.setAccessibleName(f'More options for {title}')
                more_btn.setIcon(vector_icon('more_vert', tone['muted'], 16))
                more_btn.clicked.connect(
                    lambda _=False, b=more_btn, e=engine, n=name: self._show_model_card_menu(b, e, n)
                )
                foot.addWidget(more_btn)
            cl.addLayout(foot)

            card_w.setMinimumHeight(max(166, card_w.sizeHint().height()))
            self.models_grid.addWidget(card_w, idx // columns, idx % columns)
            self._model_cards.append(card_w)
        self._sync_models_page_height()
        self._models_sync_timer.start(0)

    def _show_model_card_menu(self, anchor, engine, name):
        from voice_assistant.core.whistle_backend import BUNDLED_MODEL
        path = self._installed_catalog.get(engine, {}).get(name)
        menu = QMenu(self)
        use_act = menu.addAction('Use model')
        use_act.setEnabled(not self._busy)
        use_act.triggered.connect(lambda: self.use_model_requested.emit(engine, name))
        folder_act = menu.addAction('Open model folder')
        folder_act.setEnabled(bool(path))
        folder_act.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))) if path else None
        )
        menu.addSeparator()
        del_act = menu.addAction('Remove model…')
        del_act.setEnabled(not self._busy and path != BUNDLED_MODEL)
        del_act.triggered.connect(lambda: self._confirm_delete_model(engine, name))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _confirm_delete_model(self, engine, name):
        warning = 'This Whistle cache is shared with other Needle apps. ' if engine == 'whistle' else ''
        if QMessageBox.question(
            self, 'Delete downloaded model', f'{warning}Delete {engine} · {name} from this computer?'
        ) == QMessageBox.StandardButton.Yes:
            self.delete_model_requested.emit(engine, name)

    def _open_model_folder(self):
        choice = self.installed_choice.currentData()
        if not choice:
            return
        path = self._installed_catalog.get(choice[0], {}).get(choice[1])
        if path and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))):
            self.show_error('Could not open the model folder.')

    # ── Settings Page ────────────────────────────────────────
    def _preferences(self):
        page = self._page('Settings')
        self.settings_nav = QButtonGroup(self)
        self.sections = ('General', 'Audio', 'Transcription', 'Shortcuts', 'Appearance', 'Privacy', 'Advanced', 'Help', 'About')
        self.settings_section_menu = QComboBox()
        self.settings_section_menu.setAccessibleName('Settings section')
        for section in self.sections:
            self.settings_section_menu.addItem(section)
        self.settings_section_menu.hide()
        page.addWidget(self.settings_section_menu)

        content = QHBoxLayout()
        content.setSpacing(16)
        self.settings_section_rail = QWidget()
        self.settings_section_rail.setFixedWidth(144)
        tabs = QGridLayout(self.settings_section_rail)
        self.settings_tabs = tabs
        tabs.setContentsMargins(0, 4, 0, 0)
        tabs.setVerticalSpacing(4)
        for index, section in enumerate(self.sections):
            b = button(section)
            b.setCheckable(True)
            b.setObjectName('sectionNav')
            self.settings_nav.addButton(b, index)
            tabs.addWidget(b, index, 0)
        tabs.setRowStretch(len(self.sections), 1)
        content.addWidget(self.settings_section_rail)

        self.settings_pages = QStackedWidget()
        content.addWidget(self.settings_pages, 1)
        page.addLayout(content, 1)

        self.settings_nav.idClicked.connect(self._select_settings_section)
        self.settings_section_menu.currentIndexChanged.connect(self._select_settings_section)
        for title in self.sections:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            body = QWidget(objectName='scrollBody')
            layout = QVBoxLayout(body)
            layout.setContentsMargins(0, 4, 10, 12)
            layout.setSpacing(14)
            layout.addWidget(label(title, 'heading'))
            getattr(self, '_section_' + title.lower())(layout)
            layout.addStretch()
            scroll.setWidget(body)
            self.settings_pages.addWidget(scroll)
        self.settings_nav.button(0).setChecked(True)

    def _select_settings_section(self, index):
        self.settings_pages.setCurrentIndex(index)
        self.settings_nav.button(index).setChecked(True)
        if self.settings_section_menu.currentIndex() != index:
            self.settings_section_menu.setCurrentIndex(index)

    def _checkbox(self, layout, title, key, description='', last=False):
        row = SettingRow(last=last)
        contents = QHBoxLayout(row)
        contents.setContentsMargins(16, 12, 16, 12)
        contents.setSpacing(16)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        caption = label(title, 'cardTitle')
        caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        text_col.addWidget(caption)
        if description:
            desc = label(description, 'muted')
            desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            text_col.addWidget(desc)
        contents.addLayout(text_col, 1)
        control = ToggleSwitch()
        control.setAccessibleName(title)
        control.setChecked(getattr(self._settings, key))
        contents.addWidget(control)
        row.switch = control
        layout.addWidget(row)
        control.toggled.connect(lambda value: self._save_fields(**{key: value}))
        return control

    def _instant_combo(self, layout, title, options, key):
        control = self._combo(layout, title, options, getattr(self._settings, key))
        control.currentIndexChanged.connect(lambda: self._save_fields(**{key: control.currentData()}))
        return control

    def _section_general(self, layout):
        group = QFrame(objectName='cardGroup')
        gl = QVBoxLayout(group)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(0)
        self.launch_on_startup = self._checkbox(
            gl, 'Launch Echo Echo when I log in', 'launch_on_startup',
            'Start Echo Echo automatically with your desktop session.',
        )
        self.minimized = self._checkbox(
            gl, 'Start minimized', 'start_minimized',
            'Open directly to the system tray without showing Control Center.',
        )
        self.close_to_tray = self._checkbox(
            gl, 'Keep running in background', 'close_to_tray',
            'Closing this window hides it to the tray so the shortcut stays ready.',
        )
        self.activation_sound = self._checkbox(
            gl, 'Play sound before recording', 'activation_sound',
            'Plays a short sound just before the microphone opens.',
        )
        self._sound_row(gl)
        self.notifications = self._checkbox(
            gl, 'Show completion notifications', 'notifications',
            'Desktop toast when text is ready (never includes spoken words).',
        )
        self.automatic_clipboard = self._checkbox(
            gl, 'Automatically copy transcription', 'automatic_clipboard',
            'On X11, also attempts to paste into the app you were typing in.',
            last=True,
        )
        layout.addWidget(group)
        self.feedback = label('', 'muted')
        layout.addWidget(self.feedback)

    def _sound_row(self, layout):
        row = SettingRow()
        row.setCursor(Qt.CursorShape.ArrowCursor)
        contents = QHBoxLayout(row)
        contents.setContentsMargins(16, 12, 16, 12)
        contents.setSpacing(8)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.addWidget(label('Recording sound', 'cardTitle'))
        self.sound_name = label('', 'muted')
        text_col.addWidget(self.sound_name)
        contents.addLayout(text_col, 1)
        self.sound_reset = button('Use default', lambda: self._save_fields(activation_sound_path=''))
        self.sound_play = button('Play', self.sound_preview_requested.emit)
        self.sound_choose = button('Choose file', self._choose_sound)
        for control in (self.sound_reset, self.sound_play, self.sound_choose):
            contents.addWidget(control)
        layout.addWidget(row)
        self._update_sound_row()

    def _update_sound_row(self):
        path = self._settings.activation_sound_path
        missing = bool(path) and not Path(path).is_file()
        if not path:
            text = 'Default sound. Choose an MP3, WAV, OGG or FLAC file to use your own.'
        elif missing:
            text = f'{Path(path).name} was not found, so the default sound plays.'
        else:
            text = f'{Path(path).name} (up to 2.5 seconds is played)'
        self.sound_name.setText(text)
        self.sound_reset.setVisible(bool(path))

    def _choose_sound(self):
        current = self._settings.activation_sound_path
        path, _ = QFileDialog.getOpenFileName(
            self, 'Choose recording sound', str(Path(current).parent) if current else '',
            'Audio files (*.mp3 *.wav *.ogg *.flac)')
        if path:
            self._save_fields(activation_sound_path=path)
            self.sound_preview_requested.emit()

    def sound_unplayable(self):
        name = Path(self._settings.activation_sound_path).name
        self.sound_name.setText(f'{name} could not be played, so the default sound plays.')

    def _section_audio(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(12)
        self.audio_microphone = self._combo(cl, 'Microphone', [('System default', None)], self._settings.microphone_device)
        self.audio_microphone.currentIndexChanged.connect(
            lambda: self._save_fields(microphone_device=self.audio_microphone.currentData())
        )
        cl.addWidget(label('Input level and microphone test are available on Home.', 'muted'))
        cl.addWidget(button('Test microphone on Home', lambda: self.navigation.button(0).click()), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

    def _section_transcription(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(12)
        self.settings_language = self._combo(cl, 'Language', self._languages(), self._settings.language)
        self.settings_language.currentIndexChanged.connect(
            lambda: self._save_fields(language=self.settings_language.currentData())
        )
        cl.addWidget(label('Manage downloads and select a model on the Models page.', 'muted'))
        cl.addWidget(button('Open Models', self.open_models), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

    def _section_shortcuts(self, layout):
        card = QFrame(objectName='cardGroup')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        row1 = QFrame(objectName='settingRow')
        r1 = QHBoxLayout(row1)
        r1.setContentsMargins(16, 12, 16, 12)
        r1.addWidget(label('Start / stop dictation', 'cardTitle'), 1)
        self._shortcut_caps_layout = QHBoxLayout()
        self._shortcut_caps_layout.setSpacing(6)
        r1.addLayout(self._shortcut_caps_layout)
        cl.addWidget(row1)

        row2 = QFrame(objectName='settingRowLast')
        r2 = QHBoxLayout(row2)
        r2.setContentsMargins(16, 12, 16, 12)
        r2.addWidget(label('Cancel recording', 'cardTitle'), 1)
        r2.addWidget(label('Esc', 'keycap'))
        cl.addWidget(row2)
        layout.addWidget(card)

        self.shortcut_status = label('Ctrl + Alt + V · Start / stop dictation', 'muted')
        self.shortcut_status.hide()
        layout.addWidget(self.shortcut_status)

        info_card = QFrame(objectName='card')
        il = QHBoxLayout(info_card)
        il.setContentsMargins(16, 12, 16, 12)
        il.setSpacing(10)
        self._shortcuts_info_icon = QLabel()
        il.addWidget(self._shortcuts_info_icon)
        il.addWidget(label("On Wayland, add a shortcut for 'echo-echo toggle' in your desktop keyboard settings.", 'muted'), 1)
        il.addWidget(button('Show me how', lambda: self._open_link(SHORTCUT_GUIDE_URL)))
        layout.addWidget(info_card)

        self.hotkey = QLineEdit(self._settings.hotkey)
        self.hotkey.setEnabled(False)
        self.hotkey.hide()
        self._rebuild_settings_shortcut_caps('Ctrl + Alt + V')

    def _rebuild_settings_shortcut_caps(self, text: str):
        while self._shortcut_caps_layout.count():
            item = self._shortcut_caps_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if '+' in text:
            for part in [p.strip() for p in text.split('+') if p.strip()]:
                self._shortcut_caps_layout.addWidget(label(part, 'keycap'))
        else:
            self._shortcut_caps_layout.addWidget(label(text, 'muted'))

    def _section_appearance(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(14)

        theme_row = QHBoxLayout()
        theme_row.addWidget(label('Theme', 'cardTitle'), 1)
        self.theme = SegmentedControl(
            [('System', 'system'), ('Light', 'light'), ('Dark', 'dark')],
            self._settings.theme,
            accessible_name='Theme',
        )
        self.theme.currentIndexChanged.connect(lambda: self._save_fields(theme=self.theme.currentData()))
        theme_row.addWidget(self.theme)
        cl.addLayout(theme_row)

        cl.addWidget(QFrame(objectName='divider'))
        cl.addWidget(label('Recorder position', 'cardTitle'))
        self.placement = RecorderPositionPicker(
            [('Bottom left', 'bottom-left'), ('Bottom center', 'bottom-center'), ('Bottom right', 'bottom-right')],
            self._settings.recorder_placement,
            accessible_name='Recorder position',
        )
        self.placement.currentIndexChanged.connect(
            lambda: self._save_fields(recorder_placement=self.placement.currentData())
        )
        cl.addWidget(self.placement)

        cl.addWidget(QFrame(objectName='divider'))
        motion_holder = QVBoxLayout()
        motion_holder.setContentsMargins(0, 0, 0, 0)
        self.motion = self._checkbox(
            motion_holder,
            'Reduce motion',
            'reduced_motion',
            'Disables fade and pulse animations across the pill and Control Center.',
            last=True,
        )
        cl.addLayout(motion_holder)
        layout.addWidget(card)

    def _section_privacy(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(14)

        callout = QFrame(objectName='innerBox')
        col = QHBoxLayout(callout)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(10)
        self._privacy_shield_icon = QLabel()
        col.addWidget(self._privacy_shield_icon, 0, Qt.AlignmentFlag.AlignTop)
        ct = QVBoxLayout()
        ct.setSpacing(2)
        ct.addWidget(label('Private by default', 'cardTitle'))
        ct.addWidget(label('All speech recognition runs locally on your computer. No audio or transcripts are ever uploaded.', 'muted'))
        col.addLayout(ct, 1)
        cl.addWidget(callout)

        self.retention = self._instant_combo(
            cl, 'Keep recordings', [('24 hours', 24), ('7 days', 168), ('Until I delete them', 0)], 'audio_retention_hours'
        )
        cl.addWidget(button('Open recordings folder', self._open_recordings, icon_name='folder_open'), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

    def _open_recordings(self):
        try:
            self.history_store.directory.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.history_store.directory))):
                raise OSError('No file manager is available')
        except OSError as exc:
            self.show_error(f'Could not open the recordings folder: {exc}')

    def _section_advanced(self, layout):
        # Engine & Runtime Overrides Card
        eng_card = QFrame(objectName='card')
        el = QVBoxLayout(eng_card)
        el.setContentsMargins(16, 16, 16, 16)
        el.setSpacing(12)
        el.addWidget(label('Changing these settings can affect speed, memory use and compatibility.', 'muted'))

        self._adv_grid = QGridLayout()
        self._adv_grid.setHorizontalSpacing(14)
        self._adv_grid.setVerticalSpacing(12)

        def _grid_combo(title, options, value):
            col = QWidget()
            v = QVBoxLayout(col)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            v.addWidget(label(title, 'captionMuted'))
            box = QComboBox()
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(6)
            box.setAccessibleName(title)
            for lbl_txt, data in options:
                box.addItem(lbl_txt, data)
            idx = box.findData(value)
            if idx >= 0:
                box.setCurrentIndex(idx)
            v.addWidget(box)
            return col, box

        c0, self.backend = _grid_combo(
            'Engine',
            [('Automatic', 'auto'), ('Whistle · CPU', 'whistle'), ('OpenAI Whisper · optional GPU', 'whisper')],
            self._settings.backend,
        )
        c1, self.device = _grid_combo(
            'Device',
            [('Automatic', 'auto'), ('CPU', 'cpu'), ('NVIDIA GPU', 'cuda')],
            self._settings.device,
        )
        c2, self.precision = _grid_combo(
            'Precision',
            [('FP32', 'fp32'), ('FP16', 'fp16')],
            self._settings.dtype,
        )
        c3, self.model = _grid_combo(
            'Model',
            [('Automatic', 'auto'), ('Whistle', 'whistle')] + [(m.name, m.name) for m in WHISPER_MODELS],
            self._settings.model_name,
        )
        self._adv_cols = (c0, c1, c2, c3)
        self._adv_grid.setColumnStretch(0, 1)
        self._adv_grid.setColumnStretch(1, 1)
        for idx, col_w in enumerate(self._adv_cols):
            self._adv_grid.addWidget(col_w, idx // 2, idx % 2)
        el.addLayout(self._adv_grid)
        el.addWidget(QFrame(objectName='divider'))
        self.save = button('Apply & reload', self._save_model, True)
        el.addWidget(self.save, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(eng_card)

        # Diagnostics Card
        diag_card = QFrame(objectName='card')
        dl = QVBoxLayout(diag_card)
        dl.setContentsMargins(16, 16, 16, 16)
        dl.setSpacing(10)
        dl.addWidget(label('Diagnostics', 'cardTitle'))
        diag_box = QFrame(objectName='innerBox')
        db = QVBoxLayout(diag_box)
        db.setContentsMargins(0, 0, 0, 0)
        db.setSpacing(0)

        def _diag_row(key_text, val_label, last=False):
            row = QFrame(objectName='diagRowLast' if last else 'diagRow')
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 10, 14, 10)
            rl.setSpacing(12)
            rl.addWidget(label(key_text, 'muted'))
            val_label.setWordWrap(True)
            val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(val_label, 1)
            db.addWidget(row)

        self.hardware_details = label('Detecting CPU…', 'cardTitle')
        self._diag_gpu = label('Checking…', 'muted')
        self._diag_vram = label('—', 'muted')
        self.compute_status = label('No active model', 'primaryText')
        _diag_row('CPU', self.hardware_details)
        _diag_row('GPU', self._diag_gpu)
        _diag_row('VRAM', self._diag_vram)
        _diag_row('Active model', self.compute_status, last=True)
        dl.addWidget(diag_box)
        layout.addWidget(diag_card)

        # Maintenance Card
        maint_card = QFrame(objectName='card')
        ml = QVBoxLayout(maint_card)
        ml.setContentsMargins(16, 16, 16, 16)
        ml.setSpacing(10)
        ml.addWidget(label('Maintenance', 'cardTitle'))
        self._maint_grid = QGridLayout()
        self._maint_grid.setSpacing(8)
        self.release = button('Release memory', self.clear_vram_requested.emit)
        self.reload = button('Reload model', self.reload_requested.emit)
        self._use_cpu_btn = button('Use CPU', self._select_cpu)
        self._maint_buttons = (self.release, self.reload, self._use_cpu_btn)
        for index, btn in enumerate(self._maint_buttons):
            btn.setObjectName('modelCardBtn')
            self._maint_grid.addWidget(btn, 0, index)
        ml.addLayout(self._maint_grid)
        layout.addWidget(maint_card)

        for control in (self.backend, self.device, self.precision, self.model):
            control.currentIndexChanged.connect(self._model_edited)

    def _open_link(self, url):
        if not QDesktopServices.openUrl(QUrl(url)):
            self.show_error(f'Could not open a browser. Visit {url}')

    def _section_help(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(12)
        cl.addWidget(label('These pages open in your browser.', 'muted'))
        for title, description, action, url in (
            ('Set up the shortcut', 'Wayland needs this once. The guide has screenshots.', 'Show me how', SHORTCUT_GUIDE_URL),
            ('Install guide', 'Installing, updating and removing Echo Echo.', 'Open guide', INSTALL_GUIDE_URL),
            ('Fix common problems', 'Microphone, shortcut and startup problems.', 'Open fixes', TROUBLESHOOTING_URL),
            ('Report a problem', 'Leave out private recordings and transcripts.', 'Open issues', ISSUES_URL),
        ):
            row = QHBoxLayout()
            row.setSpacing(16)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(label(title, 'cardTitle'))
            text.addWidget(label(description, 'muted'))
            row.addLayout(text, 1)
            link = button(action, lambda _=False, target=url: self._open_link(target))
            link.setAccessibleName(f'{title}: {action}')
            row.addWidget(link)
            cl.addLayout(row)
        layout.addWidget(card)

    def _section_about(self, layout):
        card = QFrame(objectName='card')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 20, 20, 20)
        cl.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(14)
        self._about_logo = QLabel()
        self._about_logo.setFixedSize(48, 48)
        top.addWidget(self._about_logo)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(label('Echo Echo · Your voice, locally.', 'heading'))
        info.addWidget(label(f'Version {__version__}', 'muted'))
        top.addLayout(info, 1)
        cl.addLayout(top)
        cl.addWidget(
            label(
                'Open-source, local voice-to-clipboard assistant. Speech stays on your machine.',
                'muted',
            )
        )
        cl.addWidget(button('Open setup guide', self._open_onboarding), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

    def _open_onboarding(self):
        shortcut = self._desktop_shortcut or (format_hotkey(self._registered_shortcut) if self._registered_shortcut else 'Ctrl + Alt + V')
        needs_setup = is_wayland_session() and not self._desktop_shortcut
        dlg = OnboardingDialog(self._settings.theme, shortcut, self, needs_shortcut_setup=needs_setup)
        dlg.shortcut_help_requested.connect(lambda: self._open_link(SHORTCUT_GUIDE_URL))
        dlg.download_whistle_requested.connect(lambda: self.download_requested.emit(('whistle', 'whistle')))
        dlg.mic_test_requested.connect(self.microphone_test_requested.emit)
        dlg.try_pill_requested.connect(self.recording_requested.emit)
        dlg.microphone_selected.connect(lambda dev: self._save_fields(microphone_device=dev))
        devices = [(self.microphone.itemData(i), self.microphone.itemText(i)) for i in range(1, self.microphone.count())]
        dlg.set_microphones(devices, self._settings.microphone_device)
        dlg.set_whistle_installed('whistle' in self._installed_catalog.get('whistle', {}))
        self._onboarding_dialog = dlg
        dlg.exec()
        self._onboarding_dialog = None

    # ── Settings & State Updates ─────────────────────────────
    def _save_fields(self, **changes):
        if self._syncing or not changes or all(getattr(self._settings, key) == value for key, value in changes.items()):
            return
        self.settings_changed.emit(replace(self._settings, **changes))

    def _model_edited(self, *_):
        if not self._syncing:
            self.save.setText('Apply & reload')

    def _save_model(self):
        if self.backend.currentData() == 'whisper' and self.device.currentData() == 'cpu' and self.precision.currentData() == 'fp16':
            self.apply_failed('Select FP32 for CPU processing.')
            return
        self._save_fields(
            backend=self.backend.currentData(),
            device=self.device.currentData(),
            dtype=self.precision.currentData(),
            model_name=self.model.currentData(),
        )

    def _select_cpu(self):
        self.backend.setCurrentIndex(self.backend.findData('whistle'))
        self.model.setCurrentIndex(self.model.findData('whistle'))
        self.device.setCurrentIndex(self.device.findData('cpu'))
        self.precision.setCurrentIndex(self.precision.findData('fp32'))
        self._save_model()

    def settings_saved(self, settings, reloading=False):
        self._settings = settings
        self._update_configured_download()
        self._update_retention_note()
        self._syncing = True
        for control, value in (
            (self.microphone, settings.microphone_device),
            (self.audio_microphone, settings.microphone_device),
            (self.language, settings.language),
            (self.settings_language, settings.language),
            (self.backend, settings.backend),
            (self.device, settings.device),
            (self.precision, settings.dtype),
            (self.model, settings.model_name),
            (self.theme, settings.theme),
            (self.placement, settings.recorder_placement),
            (self.retention, settings.audio_retention_hours),
        ):
            index = control.findData(value)
            if index >= 0:
                control.setCurrentIndex(index)
        for control, value in (
            (self.launch_on_startup, settings.launch_on_startup),
            (self.minimized, settings.start_minimized),
            (self.close_to_tray, settings.close_to_tray),
            (self.activation_sound, settings.activation_sound),
            (self.notifications, settings.notifications),
            (self.automatic_clipboard, settings.automatic_clipboard),
            (self.motion, settings.reduced_motion),
        ):
            control.setChecked(value)
        self._syncing = False
        self._update_sound_row()
        self._applying_model = reloading
        self._apply_theme(settings.theme)
        self.feedback.setText('Saved' if not reloading else 'Loading speech model…')
        self.save.setText('Loading…' if reloading else 'Apply & reload')

    def apply_failed(self, message):
        self._applying_model = False
        self.feedback.setText(message)
        self.save.setText('Apply & reload')
        self._syncing = True
        for control, value in (
            (self.theme, self._settings.theme),
            (self.microphone, self._settings.microphone_device),
            (self.audio_microphone, self._settings.microphone_device),
            (self.language, self._settings.language),
            (self.settings_language, self._settings.language),
            (self.retention, self._settings.audio_retention_hours),
        ):
            index = control.findData(value)
            if index >= 0:
                control.setCurrentIndex(index)
        for control, value in (
            (self.backend, self._settings.backend),
            (self.device, self._settings.device),
            (self.precision, self._settings.dtype),
            (self.model, self._settings.model_name),
            (self.placement, self._settings.recorder_placement),
        ):
            index = control.findData(value)
            if index >= 0:
                control.setCurrentIndex(index)
        for control, value in (
            (self.launch_on_startup, self._settings.launch_on_startup),
            (self.minimized, self._settings.start_minimized),
            (self.close_to_tray, self._settings.close_to_tray),
            (self.activation_sound, self._settings.activation_sound),
            (self.notifications, self._settings.notifications),
            (self.automatic_clipboard, self._settings.automatic_clipboard),
            (self.motion, self._settings.reduced_motion),
        ):
            control.setChecked(value)
        self._syncing = False
        self.show_error(message)

    def show_error(self, message, title='Something went wrong', hint='Something went wrong. Retry or open Details.'):
        self._error = message
        self._error_title = title
        self._error_hint = hint
        self.home_intro.setText(title)
        self.home_intro.setObjectName('errorHeading')
        self.home_intro.style().unpolish(self.home_intro)
        self.home_intro.style().polish(self.home_intro)
        self.status.setText(self._error_hint)
        self.error_details_text.setText(message)
        self.details.setVisible(True)
        self.retry.setVisible(True)
        self.watch_hero.set_visual_state(self._runtime_state, True)
        self._update_status_pill_style(colors(self._settings.theme))

    def clear_error(self):
        self._error = ''
        self.home_intro.setObjectName('heading')
        self.home_intro.style().unpolish(self.home_intro)
        self.home_intro.style().polish(self.home_intro)
        self.details.hide()
        self.retry.hide()
        self.error_details_panel.hide()
        self.watch_hero.set_visual_state(self._runtime_state, False)
        self._update_status_pill_style(colors(self._settings.theme))

    def _toggle_error_details(self):
        self.error_details_panel.setVisible(not self.error_details_panel.isVisible())

    def _show_error_details(self):
        details = getattr(self, '_error', '') or 'No details available.'
        dlg = ErrorDetailsDialog(
            'Could not complete the operation.',
            details,
            mode=self._settings.theme,
            parent=self,
        )
        dlg.retry_clicked.connect(self.retry_requested.emit)
        dlg.exec()

    def update_microphones(self, devices):
        self._syncing = True
        selected = self._settings.microphone_device
        for control in (self.microphone, self.audio_microphone):
            control.clear()
            control.addItem('System default', None)
            for index, name in devices:
                control.addItem(name, index)
            position = control.findData(selected)
            if position < 0 and selected is not None:
                control.addItem(f'Unavailable input {selected}', selected)
                position = control.count() - 1
            control.setCurrentIndex(max(position, 0))
        self._syncing = False
        self.mic_status.setText('Ready to test' if devices else 'No microphone detected')

    def update_platform(self, capabilities, registered, error):
        self._desktop_shortcut = desktop_recording_shortcut()
        self._registered_shortcut = registered
        shortcut_txt = self._desktop_shortcut or (format_hotkey(registered) if registered else 'Use the tray to start recording')
        self.guidance.setText(shortcut_txt)
        self._rebuild_keycaps(shortcut_txt)
        self._rebuild_settings_shortcut_caps(shortcut_txt)
        self.launch_on_startup.setEnabled(capabilities.autostart)
        self.shortcut_status.setText(
            f'{shortcut_txt} · Start / stop dictation'
            if registered or self._desktop_shortcut
            else error or 'No global shortcut registered'
        )

    def _configured_choice(self):
        engine, name = self._settings.backend, self._settings.model_name
        if engine == 'auto' and name == 'auto':
            return None
        if name == 'whistle' or engine == 'whistle':
            return ('whistle', 'whistle')
        if name == 'auto':
            return None
        if engine == 'auto':
            engine = 'whisper'
        return (engine, name) if engine == 'whisper' else None

    def _update_configured_download(self):
        choice = self._configured_choice()
        hardware = getattr(self, '_hardware_info', None)
        supported = bool(hardware and (hardware.cuda or hardware.gpu_supported))
        self.configured_download.setVisible(choice is not None and supported)
        if choice and supported:
            engine, name = choice
            installed = getattr(self, '_installed_catalog', {}).get(engine, {})
            self.configured_download.setText(
                f"{'Repair' if name in installed else 'Download'} selected model · {engine} · {name}"
            )

    def _download_configured(self):
        choice = self._configured_choice()
        if choice:
            self.download_requested.emit(choice)

    def _recommended_model(self):
        if getattr(self, '_recommended_installed', False):
            self.use_model_requested.emit('whistle', 'whistle')
        else:
            self._downloading_choice = ('whistle', 'whistle')
            self.download_requested.emit(('whistle', 'whistle'))

    def _installed_selection_changed(self, *_):
        choice = self.installed_choice.currentData()
        available = choice is not None
        path = self._installed_catalog.get(choice[0], {}).get(choice[1]) if available else None
        from voice_assistant.core.whistle_backend import BUNDLED_MODEL
        self.model_path.setText(
            f"{'Included with Echo Echo' if path == BUNDLED_MODEL else 'Local file'}: {path}"
            if path
            else 'No model available to use or remove. Download one below to get started.'
            if self._all_installed
            else 'Checking downloaded models…'
        )
        self.open_model_folder.setEnabled(available)
        self.use_installed.setEnabled(available and not self._busy)
        self.delete_installed.setEnabled(available and not self._busy and path != BUNDLED_MODEL)

    def _use_installed(self):
        choice = self.installed_choice.currentData()
        if choice:
            self.use_model_requested.emit(*choice)

    def _delete_installed(self):
        choice = self.installed_choice.currentData()
        if choice:
            self._confirm_delete_model(*choice)

    def update_installed_models(self, installed):
        self._all_installed = True
        self._installed_catalog = installed
        self._update_configured_download()
        self._recommended_installed = 'whistle' in installed.get('whistle', {})
        self.download_button.setText('Use Whistle' if self._recommended_installed else 'Download recommended model')
        selected = self.installed_choice.currentData()
        self.installed_choice.clear()
        for engine, models in installed.items():
            for name in models:
                self.installed_choice.addItem(f'{engine} · {name}', (engine, name))
        has_models = self.installed_choice.count() > 0
        if not has_models:
            self.installed_choice.addItem('No models downloaded', None)
        self.installed_choice.setEnabled(has_models)
        self.active_model_card.setVisible(has_models)
        self.empty_models_card.setVisible(not has_models)
        self.empty_download.setVisible(not has_models)
        self.model_path.setVisible(has_models)
        for action in (self.open_model_folder, self.use_installed, self.delete_installed, self.release_for_delete):
            action.setVisible(has_models)
        self.download_button.setVisible(has_models)
        if has_models:
            position = self.installed_choice.findData(selected)
            if position >= 0:
                self.installed_choice.setCurrentIndex(position)
        self._installed_selection_changed()
        self.catalog.setText(
            f'{self.installed_choice.count()} local model'
            + ('s' if self.installed_choice.count() != 1 else '')
            + ' available on this computer.'
            if has_models
            else 'No speech models available yet. Download Whistle below to start dictating.'
        )
        self._rebuild_model_cards()
        if getattr(self, '_onboarding_dialog', None):
            self._onboarding_dialog.set_whistle_installed(self._recommended_installed)

    def refresh_catalog(self):
        self.catalog.setText(
            '\n'.join(f"{m.name} · {'Installed' if m.name in self._catalog_data else 'Not installed'}" for m in WHISPER_MODELS)
            + ('\nWhistle · Installed' if 'whistle' in self._catalog_data else '')
        )

    def update_inventory(self, hardware, catalog):
        self._catalog_data = catalog
        if not self._all_installed:
            self.refresh_catalog()
        self._hardware_info = hardware
        self._update_configured_download()
        if hardware:
            self.hardware_details.setText(f'{hardware.cpu} · {hardware.cores} cores')
            self._diag_gpu.setText(', '.join(hardware.gpus) if hardware.gpus else 'None detected')
            self._diag_vram.setText(
                f'{hardware.vram_free_gb:.1f} GB free' if hardware.vram_free_gb is not None else '—'
            )
            self.device.model().item(2).setEnabled(hardware.cuda or hardware.gpu_supported)
            supported = hardware.cuda or hardware.gpu_supported
            self.device_switch.setVisible(supported)
            current = self.advanced_download.currentData()
            self.advanced_download.clear()
            self.advanced_download.addItem('Whistle · ~17 MB', ('whistle', 'whistle'))
            if supported:
                for model in WHISPER_MODELS:
                    self.advanced_download.addItem(f'OpenAI Whisper GPU · {model.name}', ('whisper', model.name))
                position = self.advanced_download.findData(current)
                if position >= 0:
                    self.advanced_download.setCurrentIndex(position)
        self._rebuild_model_cards()

    def set_download_progress(self, received, total):
        self._download_progress = (received, total)
        self.download_button.setEnabled(False)
        self.empty_download.setEnabled(False)
        self.download_card.setVisible(self._downloading_choice is None)
        self.download_bar.show()
        self.download_status.show()
        self.download_cancel.show()
        self.download_cancel.setEnabled(True)
        self.download_bar.setRange(0, 100 if total else 0)
        if total:
            self.download_bar.setValue(min(100, round(received * 100 / total)))
        self.download_status.setText(
            'Downloading / verifying speech runtime and model…' + (f' {round(received * 100 / total)}%' if total else '')
        )
        if getattr(self, '_onboarding_dialog', None):
            self._onboarding_dialog.set_download_progress(received, total)
        self._rebuild_model_cards()

    def download_complete(self, ok, message):
        self._downloading_choice = None
        self.download_cancel.setEnabled(False)
        self.download_cancel.hide()
        self.download_button.setEnabled(True)
        self.empty_download.setEnabled(True)
        self.download_card.show()
        self.download_bar.setRange(0, 100)
        self.download_bar.setValue(100 if ok else 0)
        self.download_status.show()
        self.download_status.setText('Download verified. Loading model…' if ok else message)
        self._rebuild_model_cards()

    def _update_device_switch_label(self):
        dev = self._active_device.upper() if self._active_device else 'Not loaded'
        if getattr(self, '_compact_layout', False):
            self.device_switch.setText(f'{dev} ▾')
        else:
            self.device_switch.setText(f'Device · {dev}  ▾')

    def update_runtime(self, state, model, device, message='', testing=False):
        self._runtime_state = state
        self._active_model_name = model
        self._active_device = device if state == 'IDLE' else ''
        self._update_device_switch_label()
        self._busy = testing or state in {
            'INITIALIZING', 'LOADING_MODEL', 'STARTING_RECORDING', 'RECORDING',
            'TRANSCRIBING', 'INSERTING_TEXT', 'SHUTTING_DOWN',
        }
        shortcut_txt = self._desktop_shortcut or (
            format_hotkey(self._registered_shortcut) if self._registered_shortcut else 'Use the tray to start recording'
        )
        self.guidance.setText(shortcut_txt)

        if state == 'RECORDING':
            if not self._rec_timer.isActive():
                self._recording_seconds = 0
                self.home_timer.setText('0:00')
                self._rec_timer.start()
            self.home_timer.show()
        else:
            self._rec_timer.stop()
            self.home_timer.hide()

        self.sidebar_state.setText(
            {'IDLE': 'Ready', 'RECORDING': 'Recording', 'TRANSCRIBING': 'Transcribing', 'MODEL_UNLOADED': 'No model'}.get(
                state, 'Getting ready'
            )
        )
        if getattr(self, '_error', ''):
            self.home_intro.setText(self._error_title)
            self.status.setText(self._error_hint)
        else:
            self.home_intro.setText(
                {
                    'RECORDING': 'Listening…',
                    'TRANSCRIBING': 'Transcribing…',
                    'STARTING_RECORDING': 'Get ready…',
                    'MODEL_UNLOADED': 'Speech model required',
                }.get(state, 'Ready when you are')
            )
            self.status.setText(
                {
                    'IDLE': 'Click the badge to start recording, or press your global shortcut from any app.',
                    'RECORDING': 'Speak naturally. Press Stop or the shortcut when you are finished.',
                    'TRANSCRIBING': 'Processing audio locally… Your text will appear here shortly.',
                    'MODEL_UNLOADED': 'Whistle (~17 MB) runs fast on CPU and keeps all audio on this machine.',
                }.get(state, 'Getting ready…')
            )

        if self.pages.currentIndex() == 0:
            self.page_subtitle.setText(
                'Download a local speech model to start dictating on this computer.'
                if state == 'MODEL_UNLOADED'
                else _PAGE_META[0][1]
            )

        self.hero_card.setObjectName('heroCardRecording' if state == 'RECORDING' else 'heroCard')
        self.hero_card.style().unpolish(self.hero_card)
        self.hero_card.style().polish(self.hero_card)
        self.watch_hero.setEnabled(not testing and state in {'IDLE', 'STARTING_RECORDING', 'RECORDING'})
        self.watch_hero.set_visual_state(state, bool(getattr(self, '_error', '')))
        self.keycap_container.setVisible(state == 'IDLE' and not getattr(self, '_error', ''))

        self.setup.setVisible(state == 'MODEL_UNLOADED')
        self.record.setText(
            'Cancel activation' if state == 'STARTING_RECORDING'
            else 'Stop recording' if state == 'RECORDING'
            else 'Start recording'
        )
        self.record.setEnabled(not testing and state in {'IDLE', 'STARTING_RECORDING', 'RECORDING'})
        self.record.setVisible(state in {'STARTING_RECORDING', 'RECORDING'})
        self.cancel.setVisible(testing or state in {'RECORDING', 'TRANSCRIBING'})
        self.live_meter.setVisible(state == 'RECORDING')
        self.test.setEnabled(state not in {'STARTING_RECORDING', 'RECORDING'})
        self.test.setText('Stop microphone test' if testing else 'Test microphone')
        if state == 'RECORDING':
            self.mic_status.setText('Microphone in use · stop recording to test')
        elif self.mic_status.text().startswith('Microphone in use'):
            self.mic_status.setText('Ready to test')

        self.release.setEnabled(not self._busy and state == 'IDLE')
        self.release_for_delete.setEnabled(not self._busy and state == 'IDLE')
        self.reload.setEnabled(not self._busy)
        self.device_switch.setEnabled(not self._busy)
        self.download_button.setEnabled(not self._busy)
        self.empty_download.setEnabled(not self._busy)
        self.advanced_download_button.setEnabled(not self._busy)
        self.configured_download.setEnabled(not self._busy)
        self._installed_selection_changed()
        self.library_transcribe.setEnabled(not self._busy and self._library_index is not None)

        tone = colors(self._settings.theme)
        self.compute_status.setText(f'Active · {model} · {device}' if state == 'IDLE' else 'No active model')
        self.model_status.setText(
            'Ready to use' if state == 'IDLE'
            else message if state == 'LOADING_MODEL' and message
            else 'Loading model…' if state == 'LOADING_MODEL'
            else 'No model loaded' if state == 'MODEL_UNLOADED'
            else state.replace('_', ' ').title()
        )
        dot_color = (
            tone['accent'] if state == 'IDLE'
            else tone['primary'] if state in {'LOADING_MODEL', 'TRANSCRIBING', 'RECORDING'}
            else tone['muted']
        )
        self._active_hero_dot.setStyleSheet(f'background: {dot_color}; border-radius: 4px;')
        spec = _MODEL_SPECS.get(model)
        if spec:
            self.active_model_title.setText(spec[0])
            self.active_model_badge.setText(spec[1])
            self.active_model_badge.show()
            self.active_model_size.setText(spec[2])
            self.active_speed_bar.setValue(spec[3])
            self.active_acc_bar.setValue(spec[4])
        else:
            self.active_model_title.setText(model or 'Speech model')
            self.active_model_badge.setText(device.upper() if device else 'CPU')
            self.active_model_size.setText('')

        if state == 'IDLE' and self.download_status.text() == 'Download verified. Loading model…':
            self.download_status.setText('Model loaded · Ready to use')
        if self._applying_model and state in {'IDLE', 'MODEL_UNLOADED'}:
            self._applying_model = False
            self.save.setText('Apply & reload')
            self.feedback.setText(
                'Model ready.' if state == 'IDLE'
                else 'Model could not load. Open Details or repair it in Models.'
            )

        self._update_status_pill_style(tone)
        self._update_record_button_style(tone)
        self._rebuild_model_cards()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        from PySide6.QtWidgets import QSystemTrayIcon
        if self._settings.close_to_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
        else:
            self.quit_requested.emit()
        event.ignore()
