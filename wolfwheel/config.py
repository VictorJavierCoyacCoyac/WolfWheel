"""Preferencias de la persona y rutas de datos (XDG)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_ID = "io.github.wolfwheel.WolfWheel"


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / "wolfwheel"
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "wolfwheel"
BACKUP_DIR = DATA_DIR / "respaldos"
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache") / "wolfwheel"
LIBRARY_CACHE = CACHE_DIR / "biblioteca.json"
CONFIG_FILE = CONFIG_DIR / "config.json"


@dataclass
class Settings:
    folders: list[str] = field(default_factory=list)
    profile: str = "aac256"
    playlist_per_folder: bool = True
    import_m3u: bool = True
    remove_missing: bool = False
    compress_lossless: bool = False
    artwork: bool = True
    extra_mounts: list[str] = field(default_factory=list)
    on_connect: str = "off"     # off | notify | open  (al conectar el iPod)
    excluded: list[str] = field(default_factory=list)   # canciones desmarcadas en la tabla

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        s = cls()
        for k, v in data.items():
            if hasattr(s, k):
                setattr(s, k, v)
        if not s.folders:
            music = Path.home() / "Music"
            musica = Path.home() / "Música"
            for cand in (musica, music):
                if cand.is_dir():
                    s.folders = [str(cand)]
                    break
        return s

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CONFIG_FILE)
