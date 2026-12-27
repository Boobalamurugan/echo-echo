"""Dark and Light palettes and native Qt stylesheets for Echo Echo."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

DARK = dict(
    bg='#121914',
    sidebar='#0F1511',
    surface='#1C2720',
    input_bg='#121914',
    raised='#26342B',
    selection='#263C2B',
    border='#344439',
    text='#EDF3ED',
    muted='#ADBEAF',
    brand_lime='#A3FF12',
    on_brand_lime='#050805',
    brand_lime_dim='#102000',
    watch_black='#050805',
    brand='#A3FF12',
    accent='#A3FF12',
    primary='#8BBF86',
    on_primary='#102016',
    hover='#A6D39F',
    pressed='#78A974',
    error='#F2A69B',
    on_error='#370D08',
    error_surface='#370D08',
    error_border='#52211B',
    pill_bg='#17191D',
    pill_border='#30343B',
    pill_text='#F3F4F6',
    pill_muted='#ADBEAF',
    pill_button_bg='#1C2720',
    pill_button_hover='#26342B',
    pill_stop_bg='#A3FF12',
    pill_stop_fg='#050805',
    waveform_active='#A3FF12',
    waveform_idle='#48503F',
)

LIGHT = dict(
    bg='#F5F8F4',
    sidebar='#EAF0E9',
    surface='#FFFFFF',
    input_bg='#F5F8F4',
    raised='#E2ECE1',
    selection='#D7E7D6',
    border='#CEDBCF',
    text='#1C2B20',
    muted='#4E6352',
    brand_lime='#A3FF12',
    on_brand_lime='#050805',
    brand_lime_dim='#102000',
    watch_black='#050805',
    brand='#336B3E',
    accent='#336B3E',
    primary='#336B3E',
    on_primary='#FFFFFF',
    hover='#2B5A34',
    pressed='#214B2B',
    error='#AA3B2F',
    on_error='#FFFFFF',
    error_surface='#FDF1EF',
    error_border='#E5B8B2',
    pill_bg='#FFFFFF',
    pill_border='#CEDBCF',
    pill_text='#1C2B20',
    pill_muted='#4E6352',
    pill_button_bg='#EAF0E9',
    pill_button_hover='#D7E7D6',
    pill_stop_bg='#336B3E',
    pill_stop_fg='#FFFFFF',
    waveform_active='#336B3E',
    waveform_idle='#CEDBCF',
)


def is_light_mode(mode='dark'):
    return mode == 'light' or (
        mode == 'system' and QApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
    )


def colors(mode='dark'):
    return LIGHT if is_light_mode(mode) else DARK


def stylesheet(mode='dark'):
    t = colors(mode)
    arrow = (Path(__file__).resolve().parent.parent / 'assets' / 'icons' / 'chevron-down.svg').as_posix()
    return f"""
    QWidget {{
        color: {t['text']};
        font-size: 13px;
        font-family: 'Noto Sans', 'DejaVu Sans', sans-serif;
    }}
    QWidget#controlCenter, QWidget#page, QScrollArea, QWidget#scrollBody {{
        background: {t['bg']};
    }}
    QFrame#sidebar {{
        background: {t['sidebar']};
        border-right: 1px solid {t['border']};
    }}
    QFrame#sidebarDivider {{
        background: {t['border']};
        max-height: 1px;
        min-height: 1px;
    }}
    QFrame#card, QFrame#heroCard {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QFrame#cardActive {{
        background: {t['surface']};
        border: 1px solid {t['primary']};
        border-radius: 12px;
    }}
    QFrame#cardDownloading {{
        background: {t['surface']};
        border: 1px solid {'rgba(163, 255, 18, 0.45)' if not is_light_mode(mode) else t['primary']};
        border-radius: 12px;
    }}
    QFrame#heroCardRecording {{
        background: {t['surface']};
        border: 1px solid {t['accent']};
        border-radius: 12px;
    }}
    QFrame#dropZone {{
        background: {t['surface']};
        border: 2px dashed {t['border']};
        border-radius: 12px;
    }}
    QFrame#dropZone[dragActive="true"] {{
        border-color: {t['primary']};
        background: {t['selection']};
    }}
    QFrame#innerBox {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 8px;
    }}
    QFrame#errorDetailsBox {{
        background: {t['input_bg']};
        border: 1px solid {t['error_border']};
        border-radius: 8px;
    }}
    QFrame#cardGroup {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QFrame#groupedSingle {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QFrame#groupedFirst {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-top-left-radius: 12px;
        border-top-right-radius: 12px;
        border-bottom-left-radius: 0px;
        border-bottom-right-radius: 0px;
    }}
    QFrame#groupedMiddle {{
        background: {t['surface']};
        border-left: 1px solid {t['border']};
        border-right: 1px solid {t['border']};
        border-top: none;
        border-bottom: 1px solid {t['border']};
        border-radius: 0px;
    }}
    QFrame#groupedLast {{
        background: {t['surface']};
        border-left: 1px solid {t['border']};
        border-right: 1px solid {t['border']};
        border-top: none;
        border-bottom: 1px solid {t['border']};
        border-top-left-radius: 0px;
        border-top-right-radius: 0px;
        border-bottom-left-radius: 12px;
        border-bottom-right-radius: 12px;
    }}
    QFrame#groupedSingle:hover, QFrame#groupedFirst:hover, QFrame#groupedMiddle:hover, QFrame#groupedLast:hover {{
        background: {t['raised']};
    }}
    QFrame#settingRow {{
        border-bottom: 1px solid {t['border']};
        background: transparent;
    }}
    QFrame#settingRow:hover {{
        background: {t['raised']};
    }}
    QFrame#settingRowLast {{
        border-bottom: none;
        background: transparent;
    }}
    QFrame#settingRowLast:hover {{
        background: {t['raised']};
    }}
    QFrame#diagRow {{
        border-bottom: 1px solid {t['border']};
        background: transparent;
    }}
    QFrame#diagRowLast {{
        border-bottom: none;
        background: transparent;
    }}
    QFrame#divider {{
        background: {t['border']};
        max-height: 1px;
        min-height: 1px;
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel#brandTitle {{
        font-size: 18px;
        font-weight: 700;
        color: {t['text']};
    }}
    QLabel#title {{
        font-size: 24px;
        font-weight: 600;
        color: {t['text']};
    }}
    QLabel#titleCompact {{
        font-size: 16px;
        font-weight: 600;
        color: {t['text']};
    }}
    QLabel#heading {{
        font-size: 16px;
        font-weight: 600;
        color: {t['text']};
    }}
    QLabel#cardTitle {{
        font-size: 14px;
        font-weight: 600;
        color: {t['text']};
    }}
    QLabel#muted {{
        color: {t['muted']};
        font-size: 13px;
    }}
    QLabel#captionMuted {{
        color: {t['muted']};
        font-size: 12px;
        font-weight: 500;
    }}
    QLabel#accent {{
        color: {t['accent']};
        font-weight: 600;
    }}
    QLabel#primaryText {{
        color: {t['primary']};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#errorHeading {{
        color: {t['error']};
        font-size: 16px;
        font-weight: 600;
    }}
    QLabel#errorLabel {{
        color: {t['error']};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#timerText {{
        color: {t['accent']};
        font-size: 15px;
        font-weight: 600;
    }}
    QLabel#keycap {{
        background: {t['input_bg']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 6px;
        padding: 4px 10px;
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#keycapAccent {{
        background: {t['input_bg']};
        color: {t['accent']};
        border: 1px solid {t['border']};
        border-radius: 6px;
        padding: 4px 10px;
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#badgePill {{
        background: {t['input_bg']};
        color: {t['primary']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 2px 10px;
        font-size: 11px;
        font-weight: 500;
    }}
    QFrame#badgePillHero, QLabel#badgePillHero {{
        background: {t['input_bg']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 11px;
    }}
    QLabel#badgePillNeutral {{
        background: {t['input_bg']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 5px;
        padding: 1px 6px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#badgePillActive {{
        background: {t['brand_lime_dim'] if not is_light_mode(mode) else t['selection']};
        color: {t['accent']};
        border: 1px solid {t['accent']};
        border-radius: 10px;
        padding: 2px 10px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#badgePillError {{
        background: {t['error_surface']};
        color: {t['error']};
        border: 1px solid {t['error_border']};
        border-radius: 10px;
        padding: 2px 10px;
        font-size: 12px;
        font-weight: 500;
    }}
    QFrame#statusPill {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 13px;
    }}
    QFrame#statusPill[state="recording"] {{
        background: {t['brand_lime_dim'] if not is_light_mode(mode) else t['selection']};
        border: 1px solid {t['accent']};
    }}
    QFrame#statusPill[state="error"] {{
        background: {t['error_surface']};
        border: 1px solid {t['error_border']};
    }}
    QPushButton, QComboBox, QLineEdit {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 7px 12px;
        min-height: 20px;
        color: {t['text']};
    }}
    QPushButton#surfaceBtn {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 7px 12px;
    }}
    QPushButton#surfaceBtn:hover {{
        background: {t['raised']};
        border-color: {t['primary']};
    }}
    QLineEdit#searchField {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 8px 12px;
    }}
    QComboBox {{
        padding-right: 36px;
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center right;
        width: 30px;
        border: 0;
        border-left: 1px solid {t['border']};
    }}
    QComboBox::down-arrow {{
        image: url({arrow});
        width: 12px;
        height: 12px;
    }}
    QPushButton {{
        font-weight: 600;
    }}
    QPushButton:hover, QComboBox:hover, QLineEdit:hover {{
        background: {t['raised']};
        border-color: {t['primary']};
    }}
    QPushButton:pressed {{
        background: {t['selection']};
        border-color: {t['primary']};
    }}
    QPushButton:focus, QComboBox:focus, QLineEdit:focus, QCheckBox:focus, QListWidget:focus {{
        border: 2px solid {t['accent']};
    }}
    QPushButton#primary {{
        background: {t['primary']};
        color: {t['on_primary']};
        border: 1px solid {t['primary']};
        font-weight: 600;
    }}
    QPushButton#primary:hover {{
        background: {t['hover']};
        border-color: {t['hover']};
    }}
    QPushButton#primary:pressed {{
        background: {t['pressed']};
        border-color: {t['pressed']};
    }}
    QPushButton#brandAccent {{
        background: {t['brand_lime'] if not is_light_mode(mode) else t['primary']};
        color: {t['on_brand_lime'] if not is_light_mode(mode) else t['on_primary']};
        border: 1px solid {t['brand_lime'] if not is_light_mode(mode) else t['primary']};
        font-weight: 600;
    }}
    QPushButton#brandAccent:hover {{
        background: {t['hover']};
        border-color: {t['hover']};
    }}
    QPushButton#destructive {{
        background: {t['error_surface']};
        color: {t['error']};
        border: 1px solid {t['error_border']};
        font-weight: 600;
    }}
    QPushButton#destructive:hover {{
        background: {t['raised']};
        border-color: {t['error']};
    }}
    QPushButton#errorSecondary {{
        background: {t['input_bg']};
        color: {t['error']};
        border: 1px solid {t['error_border']};
        font-weight: 600;
    }}
    QPushButton#errorSecondary:hover {{
        background: {t['error_surface']};
    }}
    QPushButton#activeBadgeBtn, QPushButton#activeBadgeBtn:disabled {{
        background: {t['brand_lime_dim'] if not is_light_mode(mode) else t['selection']};
        color: {t['accent']};
        border: 1px solid {'rgba(163, 255, 18, 0.35)' if not is_light_mode(mode) else t['border']};
        border-radius: 8px;
        padding: 5px 12px;
        min-height: 16px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton#modelCardPrimary {{
        background: {t['primary']};
        color: {t['on_primary']};
        border: 1px solid {t['primary']};
        border-radius: 8px;
        padding: 5px 14px;
        min-height: 16px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton#modelCardPrimary:hover {{
        background: {t['hover']};
        border-color: {t['hover']};
    }}
    QPushButton#modelCardBtn {{
        background: {t['input_bg']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 5px 12px;
        min-height: 16px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton#modelCardBtn:hover {{
        background: {t['raised']};
        border-color: {t['primary']};
    }}
    QPushButton#modelCardBtn:disabled {{
        color: {t['muted']};
        background: {t['input_bg']};
        border-color: {t['border']};
    }}
    QPushButton#watchHero {{
        background: transparent;
        border: none;
        padding: 0px;
        min-height: 0px;
        min-width: 0px;
    }}
    QPushButton#modelMenuBtn {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 14px;
        padding: 4px;
        min-height: 0px;
        min-width: 0px;
    }}
    QPushButton#modelMenuBtn:hover {{
        background: {t['raised']};
        border-color: {t['border']};
    }}
    QPushButton#storageDisclosure {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 12px;
        padding: 12px 38px 12px 16px;
        min-height: 20px;
        text-align: left;
        font-size: 14px;
        font-weight: 600;
        color: {t['text']};
    }}
    QPushButton#storageDisclosure:hover {{
        background: {t['raised']};
        border-color: {t['primary']};
    }}
    QPushButton#nav {{
        text-align: left;
        border: 1px solid transparent;
        background: transparent;
        padding: 8px 12px;
        border-radius: 8px;
        color: {t['muted']};
        font-weight: 500;
    }}
    QPushButton#nav:hover {{
        background: {t['raised']};
        color: {t['text']};
    }}
    QPushButton#nav:checked {{
        background: {t['selection']};
        border-color: transparent;
        color: {t['text']};
        font-weight: 600;
    }}
    QPushButton#sectionNav {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        text-align: left;
        padding: 8px 12px;
        color: {t['muted']};
        font-weight: 400;
    }}
    QPushButton#sectionNav:hover {{
        background: {t['raised']};
        color: {t['text']};
    }}
    QPushButton#sectionNav:checked {{
        background: {t['selection']};
        border: 1px solid {t['border']};
        color: {t['text']};
        font-weight: 600;
    }}
    QPushButton#quiet {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        color: {t['text']};
    }}
    QPushButton#quiet:hover {{
        background: {t['raised']};
    }}
    QPushButton#segmentBtn {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 5px 12px;
        min-height: 16px;
        color: {t['muted']};
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#segmentBtn:hover {{
        color: {t['text']};
    }}
    QPushButton#segmentBtn:checked {{
        background: {t['primary']};
        color: {t['on_primary']};
        font-weight: 600;
    }}
    QFrame#segmentedContainer {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 8px;
    }}
    QFrame#posCard {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 8px;
    }}
    QFrame#posCard:hover {{
        background: {t['raised']};
    }}
    QFrame#posCard[checked="true"] {{
        background: {t['selection']};
        border: 1px solid {t['accent']};
    }}
    QPushButton:disabled, QPushButton#primary:disabled, QPushButton#destructive:disabled, QComboBox:disabled {{
        color: {t['muted']};
        background: {t['input_bg']};
        border-color: {t['border']};
    }}
    QTextEdit {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 12px;
        font-size: 14px;
        selection-background-color: {t['primary']};
        selection-color: {t['on_primary']};
    }}
    QListWidget {{
        background: transparent;
        border: none;
        outline: none;
    }}
    QDialog, QMessageBox {{
        background: {t['bg']};
    }}
    QFileDialog QTreeView, QFileDialog QListView {{
        background: {t['surface']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        selection-background-color: {t['selection']};
        selection-color: {t['text']};
    }}
    QFileDialog QTreeView::item:selected, QFileDialog QListView::item:selected {{
        background: {t['selection']};
        color: {t['text']};
    }}
    QFileDialog QHeaderView {{
        background: {t['raised']};
        border: none;
    }}
    QFileDialog QHeaderView::section {{
        background: {t['raised']};
        color: {t['text']};
        border: none;
        padding: 4px 6px;
    }}
    QFileDialog QToolButton {{
        background: {t['muted'] if not is_light_mode(mode) else t['raised']};
        border: 1px solid {t['border']};
        border-radius: 6px;
        padding: 4px;
    }}
    QFileDialog QToolButton:hover, QFileDialog QToolButton:checked {{
        background: {t['primary'] if not is_light_mode(mode) else t['selection']};
    }}
    QFileDialog QToolButton:disabled {{
        background: {t['raised']};
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 0;
    }}
    QScrollBar::handle:horizontal {{
        background: {t['border']};
        border-radius: 4px;
        min-width: 24px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0;
    }}
    QListWidget::item {{
        padding: 0px;
        border: none;
    }}
    QListWidget::item:selected {{
        background: transparent;
    }}
    QComboBox QAbstractItemView {{
        background: {t['surface']};
        color: {t['text']};
        border: 1px solid {t['border']};
        outline: none;
        padding: 4px;
        selection-background-color: {t['selection']};
        selection-color: {t['text']};
    }}
    QComboBox QAbstractItemView::item {{
        min-height: 28px;
        padding: 5px 8px;
    }}
    QScrollArea {{
        border: none;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {t['border']};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QProgressBar {{
        background: {t['input_bg']};
        border: 1px solid {t['border']};
        border-radius: 4px;
        min-height: 8px;
        max-height: 8px;
    }}
    QProgressBar::chunk {{
        background: {t['accent']};
        border-radius: 3px;
    }}
    QProgressBar#primaryBar {{
        background: {t['input_bg']};
        border: none;
        border-radius: 3px;
        min-height: 6px;
        max-height: 6px;
    }}
    QProgressBar#primaryBar::chunk {{
        background: {t['primary']};
        border-radius: 3px;
    }}
    QProgressBar#speedHeroBar {{
        background: {t['input_bg']};
        border: none;
        border-radius: 3px;
        min-height: 6px;
        max-height: 6px;
    }}
    QProgressBar#speedHeroBar::chunk {{
        background: {t['accent']};
        border-radius: 3px;
    }}
    QProgressBar#downloadBar {{
        background: {t['input_bg']};
        border: none;
        border-radius: 3px;
        min-height: 6px;
        max-height: 6px;
    }}
    QProgressBar#downloadBar::chunk {{
        background: {t['accent']};
        border-radius: 3px;
    }}
    QToolTip {{
        background: {t['surface']};
        color: {t['text']};
        border: 1px solid {t['border']};
        padding: 4px 8px;
    }}
    QMenu {{
        background: {t['surface']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 7px 20px 7px 12px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background: {t['raised']};
    }}
    QMenu::separator {{
        height: 1px;
        background: {t['border']};
        margin: 4px 8px;
    }}
    """
