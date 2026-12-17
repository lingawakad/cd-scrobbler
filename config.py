"""Configuration: read/write ~/.config/cd-scrobbler/config."""

import configparser
import os
from pathlib import Path

# Single source for the version: pyproject.toml reads it from here.
__version__ = "0.5.0"
# Contact for MusicBrainz/ListenBrainz: a URL rather than an email address
PROJECT_URL = "https://github.com/lingawakad/cd-scrobbler"
USER_AGENT = f"cd-scrobbler/{__version__} ( {PROJECT_URL} )"

CONFIG_DIR = Path.home() / ".config" / "cd-scrobbler"
CONFIG_FILE = CONFIG_DIR / "config"

DEFAULTS = {
    "device": "",
    "verbose": "false",
    "mpv_socket": "",
    "no_playing_now": "false",
    "listenbrainz_token": "",
    "listenbrainz_username": "",
    "lastfm_api_key": "",
    "lastfm_api_secret": "",
    "lastfm_session_key": "",
    "lastfm_username": "",
}


def _ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


def restrict_permissions(path: Path) -> None:
    """Make a file holding credentials readable by its owner only.

    Fixes files created earlier with the default 0644 mode.
    """
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(0o600)
    except OSError:
        pass  # missing, or not ours to change


def load_config() -> dict:
    """Load config file, returning a dict with defaults for missing keys."""
    _ensure_config_dir()
    restrict_permissions(CONFIG_FILE)
    config = configparser.ConfigParser()
    config.read(str(CONFIG_FILE))

    result = dict(DEFAULTS)
    if "general" in config:
        for key, value in config["general"].items():
            if key in result:
                result[key] = value
    return result


def save_config(updates: dict) -> None:
    """Update config file with the given key-value pairs."""
    _ensure_config_dir()
    config = configparser.ConfigParser()
    config.read(str(CONFIG_FILE))

    if "general" not in config:
        config["general"] = {}

    for key, value in updates.items():
        if key in DEFAULTS:
            config["general"][key] = str(value)

    # The config holds tokens and session keys: create it owner-only.
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        config.write(f)
    restrict_permissions(CONFIG_FILE)


class _Config:
    """Typed, lazily-loaded config wrapper."""

    _default: "_Config | None" = None

    def __init__(self, raw: dict | None = None):
        if raw is None:
            raw = load_config()
        self._raw = dict(DEFAULTS)
        self._raw.update(raw)
        self.device: str | None = self._raw.get("device", "").strip() or None
        self.verbose: bool = self._raw.get("verbose", "false").lower() == "true"
        self.mpv_socket: str | None = self._raw.get("mpv_socket", "").strip() or None
        self.no_playing_now: bool = self._raw.get("no_playing_now", "false").lower() == "true"
        self.listenbrainz_token: str | None = (
            self._raw.get("listenbrainz_token", "").strip() or None
        )
        self.listenbrainz_username: str | None = (
            self._raw.get("listenbrainz_username", "").strip() or None
        )
        self.lastfm_api_key: str | None = (
            self._raw.get("lastfm_api_key", "").strip() or None
        )
        self.lastfm_api_secret: str | None = (
            self._raw.get("lastfm_api_secret", "").strip() or None
        )
        self.lastfm_session_key: str | None = (
            self._raw.get("lastfm_session_key", "").strip() or None
        )
        self.lastfm_username: str | None = (
            self._raw.get("lastfm_username", "").strip() or None
        )

    @property
    def lastfm_enabled(self) -> bool:
        # Scrobbling calls are signed, so the API secret is required too.
        return bool(self.lastfm_api_key and self.lastfm_api_secret
                    and self.lastfm_session_key)

    @property
    def raw(self) -> dict:
        """Return the underlying dict (for save_config, etc.)."""
        return self._raw

    @classmethod
    def default(cls) -> "_Config":
        """Return the module-level default config (loaded once)."""
        if cls._default is None:
            cls._default = cls()
        return cls._default
