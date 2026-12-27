"""Shared utility functions.

Logging setup, path helpers, and formatting utilities used across modules.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


APP_ID = "echo"


def get_project_root() -> Path:
    """Return the ``voice_assistant/`` package directory."""
    return Path(__file__).parent


def get_user_config_dir() -> Path:
    """Return the per-user config directory for Echo."""
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_ID


def get_user_state_dir() -> Path:
    """Return the per-user state directory for Echo."""
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / APP_ID


def get_user_data_dir() -> Path:
    """Return the per-user data directory for Echo."""
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_ID


def ensure_directory(path: Path) -> Path:
    """Create *path* (and parents) if it does not exist, then return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def format_duration(seconds: float) -> str:
    """Format *seconds* as ``MM:SS``.

    >>> format_duration(65.3)
    '01:05'
    """
    minutes = int(seconds) // 60
    secs = int(seconds) % 60
    return f"{minutes:02d}:{secs:02d}"


def setup_logging(log_level: str = "INFO", log_dir: Path | None = None) -> None:
    """Configure root logger with console and rotating file handlers.

    Args:
        log_level: Logging level name (DEBUG, INFO, WARNING, …).
        log_dir: Directory for log files.  Defaults to
            ``~/.local/state/echo/logs/``.
    """
    if log_dir is None:
        log_dir = get_user_state_dir() / "logs"
    ensure_directory(log_dir)

    log_file = log_dir / "voice_assistant.log"
    level = getattr(logging, log_level.upper(), logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # ── Console handler ───────────────────────────────────────
    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(fmt)

    # ── File handler (5 MB × 3 backups) ───────────────────────
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(fmt)

    # ── Root logger ───────────────────────────────────────────
    root = logging.getLogger()
    root.setLevel(level)
    # Avoid duplicate handlers on repeated calls
    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)

    logging.getLogger(__name__).info(
        "Logging initialised — level=%s, file=%s", log_level, log_file
    )
