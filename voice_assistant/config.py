"""Configuration manager.

Loads settings from a JSON file, merging with defaults.
Creates a default config file if none exists.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

from voice_assistant.settings import Settings
from voice_assistant.utils import get_user_config_dir

logger = logging.getLogger(__name__)


class ConfigManager:
    """Manages application configuration backed by a JSON file.

    Attributes:
        config_path: Absolute path to the JSON configuration file.
    """

    def __init__(self, config_path: Optional[Path] = None) -> None:
        """Initialize the config manager.

        Args:
            config_path: Path to the JSON config file.  Defaults to
                ``~/.config/echo/config.json``.
        """
        if config_path is None:
            config_path = get_user_config_dir() / "config.json"
        self.config_path = Path(config_path)
        self._settings: Optional[Settings] = None

    # ── Public API ─────────────────────────────────────────────

    def get_settings(self) -> Settings:
        """Load and return the current settings.

        On first call the config file is read (or created with defaults).
        Subsequent calls return the cached instance.
        """
        if self._settings is None:
            self._settings = self._load()
        return self._settings

    def save_settings(self, settings: Settings) -> None:
        """Persist settings to the JSON config file.

        Args:
            settings: The Settings instance to save.
        """
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replacement preserves the previous configuration on write failure.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                    dir=self.config_path.parent, delete=False) as fh:
                temporary = Path(fh.name)
                json.dump(settings.to_dict(), fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temporary, self.config_path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._settings = settings
        logger.info("Configuration saved to %s", self.config_path)

    def reload(self) -> Settings:
        """Force-reload settings from disk."""
        self._settings = None
        return self.get_settings()

    # ── Internal ───────────────────────────────────────────────

    def _load(self) -> Settings:
        """Read the config file and merge with defaults."""
        if not self.config_path.exists():
            logger.info(
                "Config file not found at %s — creating defaults.",
                self.config_path,
            )
            defaults = self._load_bundled_defaults()
            try:
                self.save_settings(defaults)
            except OSError:
                logger.warning("Configuration directory is not writable; using defaults in memory.")
            return defaults

        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            settings = Settings.from_dict(data)
            logger.info("Configuration loaded from %s", self.config_path)
            return settings
        except (json.JSONDecodeError, TypeError, ValueError, OSError) as exc:
            logger.warning(
                "Invalid config file (%s) — using defaults: %s",
                self.config_path,
                exc,
            )
            return Settings()

    @staticmethod
    def _load_bundled_defaults() -> Settings:
        """Load bundled defaults, falling back to dataclass defaults."""
        bundled_path = Path(__file__).parent / "config" / "config.json"
        if not bundled_path.exists():
            return Settings()

        try:
            with open(bundled_path, "r", encoding="utf-8") as fh:
                return Settings.from_dict(json.load(fh))
        except (json.JSONDecodeError, TypeError, ValueError, OSError) as exc:
            logger.warning("Invalid bundled config (%s): %s", bundled_path, exc)
            return Settings()
