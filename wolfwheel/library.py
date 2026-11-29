"""Lectura de la música local: busca archivos, lee etiquetas y portadas."""
from __future__ import annotations

import base64
import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

try:
    import mutagen
    from mutagen.flac import Picture
except ImportError:  # pragma: no cover - se informa en la interfaz
    mutagen = None
    Picture = None

AUDIO_EXTS = {".mp3", ".m4a", ".m4b", ".mp4", ".aac", ".wav", ".aif", ".aiff",
              ".flac", ".ogg", ".oga", ".opus", ".wma", ".ape", ".wv", ".alac"}
PLAYLIST_EXTS = {".m3u", ".m3u8"}
COVER_NAMES = ("cover", "folder", "front", "album", "albumart", "albumartsmall", "artwork")
IMAGE_EXTS = (".jpg", ".jpeg", ".png")

# Tipos que el firmware original de Apple reproduce tal cual
FILETYPE_NAMES = {
    "mp3": "MPEG audio file",
    "aac": "AAC audio file",
    "alac": "Apple Lossless audio file",
    "wav": "WAV audio file",
    "aiff": "AIFF audio file",
}


@dataclass
class Song:
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    albumartist: str = ""
    genre: str = ""
    composer: str = ""
    year: int = 0
    track_nr: int = 0
    tracks: int = 0
    cd_nr: int = 0
    cds: int = 0
    compilation: bool = False
    length_ms: int = 0
    bitrate: int = 0          # kbps
    samplerate: int = 0
    bits: int = 0
    codec: str = ""           # mp3, aac, alac, wav, aiff, flac, vorbis, opus, ...
    size: int = 0
    mtime: float = 0.0
    folder_root: str = ""     # carpeta de origen elegida por la persona
    has_embedded_art: bool = False

    @property
    def ext(self) -> str:
        return Path(self.path).suffix.lstrip(".").upper()

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)

    @property
    def native(self) -> bool:
        """¿El iPod lo reproduce sin convertir?"""
        if self.codec == "mp3" or self.codec == "aac":
            return True
        if self.codec in ("alac", "wav", "aiff"):
            # El iPod no reproduce más de 48 kHz ni más de 16 bits
            return (self.samplerate or 44100) <= 48000 and (self.bits or 16) <= 16
        return False

    @property
    def lossless(self) -> bool:
        return self.codec in ("flac", "alac", "wav", "aiff", "ape", "wavpack")

    def key(self) -> str:
        return song_key(self.albumartist or self.artist, self.album, self.title,
                        self.cd_nr, self.track_nr)

    def gpod_meta(self) -> dict:
        return {
            "title": self.title or Path(self.path).stem,
            "artist": self.artist,
            "album": self.album,
            "albumartist": self.albumartist,
            "genre": self.genre,
            "composer": self.composer,
            "year": self.year,
            "track_nr": self.track_nr,
            "tracks": self.tracks,
            "cd_nr": self.cd_nr,
            "cds": self.cds,
            "compilation": 1 if self.compilation else 0,
            "tracklen": self.length_ms,
        }


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", s).strip()


def song_key(artist, album, title, cd_nr, track_nr) -> str:
    return "|".join([_norm(artist), _norm(album), _norm(title), str(int(cd_nr or 0)),
                     str(int(track_nr or 0))])


def _first(tags, *names) -> str:
    if not tags:
        return ""
    for n in names:
        try:
            v = tags.get(n)
        except (KeyError, ValueError, TypeError):
            v = None
        if v:
            if isinstance(v, list):
                v = v[0]
            return str(v).strip()
    return ""


def _num_pair(s: str) -> tuple[int, int]:
    m = re.match(r"\s*(\d+)\s*(?:/\s*(\d+))?", s or "")
    if not m:
        return 0, 0
    return int(m.group(1)), int(m.group(2) or 0)


def _codec_of(audio, ext: str) -> str:
    name = type(audio).__name__.lower()
    if name in ("mp3", "easymp3"):
        return "mp3"
    if name in ("mp4", "easymp4"):
        c = (getattr(audio.info, "codec", "") or "").lower()
        return "alac" if c == "alac" else ("aac" if c.startswith("mp4a") else c or "aac")
    if name == "flac":
        return "flac"
    if name in ("oggvorbis",):
        return "vorbis"
    if name in ("oggopus",):
        return "opus"
    if name in ("wave",):
        return "wav"
    if name in ("aiff",):
        return "aiff"
    if name in ("asf",):
        return "wma"
    if name in ("monkeysaudio",):
        return "ape"
    if name in ("wavpack",):
        return "wavpack"
    if name in ("aac",):
        return "aac-adts"
    return ext.lstrip(".")


def read_song(path: str, root: str = "") -> Song | None:
    st = os.stat(path)
    song = Song(path=path, size=st.st_size, mtime=st.st_mtime, folder_root=root)
    ext = Path(path).suffix.lower()
    if mutagen is None:
        song.title = Path(path).stem
        song.codec = ext.lstrip(".")
        return song
    try:
        raw = mutagen.File(path)
    except Exception:
        raw = None
    if raw is None:
        return None
    try:
        easy = mutagen.File(path, easy=True)
    except Exception:
        easy = None
    tags = easy.tags if easy is not None and easy.tags is not None else raw.tags

    song.codec = _codec_of(raw, ext)
    info = raw.info
    song.length_ms = int((getattr(info, "length", 0) or 0) * 1000)
    song.bitrate = int((getattr(info, "bitrate", 0) or 0) / 1000)
    song.samplerate = int(getattr(info, "sample_rate", 0) or 0)
    song.bits = int(getattr(info, "bits_per_sample", 0) or 0)

    song.title = _first(tags, "title", "Title", "TIT2", "\xa9nam") or Path(path).stem
    song.artist = _first(tags, "artist", "Author", "TPE1", "\xa9ART")
    song.album = _first(tags, "album", "WM/AlbumTitle", "TALB", "\xa9alb")
    song.albumartist = _first(tags, "albumartist", "album artist", "WM/AlbumArtist", "TPE2", "aART")
    song.genre = _first(tags, "genre", "WM/Genre", "TCON", "\xa9gen")
    song.composer = _first(tags, "composer", "WM/Composer", "TCOM", "\xa9wrt")
    y = _first(tags, "date", "originaldate", "year", "WM/Year", "TDRC", "\xa9day")
    m = re.search(r"(\d{4})", y)
    song.year = int(m.group(1)) if m else 0
    song.track_nr, song.tracks = _num_pair(_first(tags, "tracknumber", "WM/TrackNumber", "TRCK"))
    if not song.tracks:
        song.tracks = _num_pair(_first(tags, "tracktotal", "totaltracks"))[0]
    song.cd_nr, song.cds = _num_pair(_first(tags, "discnumber", "WM/PartOfSet", "TPOS"))
    if not song.cds:
        song.cds = _num_pair(_first(tags, "disctotal", "totaldiscs"))[0]
    comp = _first(tags, "compilation", "TCMP", "cpil")
    song.compilation = comp.lower() in ("1", "true", "yes")
    if not song.track_nr:
        # "03 - Canción.flac"
        mm = re.match(r"\s*(\d{1,3})[\s._-]", Path(path).stem)
        if mm:
            song.track_nr = int(mm.group(1))
    song.has_embedded_art = embedded_artwork(path, raw) is not None
    return song


def embedded_artwork(path: str, audio=None) -> bytes | None:
    if mutagen is None:
        return None
    try:
        audio = audio or mutagen.File(path)
    except Exception:
        return None
    if audio is None:
        return None
    try:
        pics = getattr(audio, "pictures", None)  # FLAC
        if pics:
            front = [p for p in pics if p.type == 3] or pics
            return bytes(front[0].data)
        tags = audio.tags
        if tags is None:
            return None
        if hasattr(tags, "getall"):  # ID3
            apics = tags.getall("APIC")
            if apics:
                front = [p for p in apics if p.type == 3] or apics
                return bytes(front[0].data)
        if "covr" in tags:  # MP4
            covr = tags["covr"]
            if covr:
                return bytes(covr[0])
        if "metadata_block_picture" in tags:  # Ogg
            for b64 in tags["metadata_block_picture"]:
                try:
                    return bytes(Picture(base64.b64decode(b64)).data)
                except Exception:
                    continue
        if "WM/Picture" in tags:  # WMA
            v = tags["WM/Picture"][0].value
            # cabecera ASF: tipo(1) + tamaño(4) + mime UTF-16 + desc UTF-16 + datos
            for sig in (b"\xff\xd8\xff", b"\x89PNG"):
                i = v.find(sig)
                if i >= 0:
                    return bytes(v[i:])
    except Exception:
        return None
    return None


_folder_cover_cache: dict[str, str | None] = {}


def folder_cover(folder: str) -> str | None:
    if folder in _folder_cover_cache:
        return _folder_cover_cache[folder]
    best = None
    try:
        entries = os.listdir(folder)
    except OSError:
        entries = []
    images = [e for e in entries if e.lower().endswith(IMAGE_EXTS)]
    for name in COVER_NAMES:
        for e in images:
            if Path(e).stem.lower() == name:
                best = os.path.join(folder, e)
                break
        if best:
            break
    if not best and len(images) == 1:
        best = os.path.join(folder, images[0])
    _folder_cover_cache[folder] = best
    return best


def artwork_for(song: Song) -> bytes | None:
    data = embedded_artwork(song.path) if song.has_embedded_art else None
    if data:
        return data
    cover = folder_cover(os.path.dirname(song.path))
    if cover:
        try:
            with open(cover, "rb") as fh:
                return fh.read()
        except OSError:
            return None
    return None


@dataclass
class ScanResult:
    songs: list[Song] = field(default_factory=list)
    playlists: dict[str, list[str]] = field(default_factory=dict)  # nombre -> rutas
    skipped: list[str] = field(default_factory=list)


def iter_audio_files(root: str):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            ext = Path(fn).suffix.lower()
            if ext in AUDIO_EXTS or ext in PLAYLIST_EXTS:
                yield os.path.join(dirpath, fn), ext


def read_m3u(path: str) -> list[str]:
    base = os.path.dirname(path)
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip().lstrip("﻿")
                if not line or line.startswith("#"):
                    continue
                if line.startswith("file://"):
                    from urllib.parse import unquote, urlparse
                    line = unquote(urlparse(line).path)
                line = line.replace("\\", "/")
                p = line if os.path.isabs(line) else os.path.join(base, line)
                out.append(os.path.normpath(p))
    except OSError:
        pass
    return out


_SONG_FIELDS = {f.name for f in fields(Song)}


def load_cache(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and data.get("v") == 1 else {}
    except (OSError, ValueError):
        return {}


def save_cache(path: str | None, songs: list[Song]) -> None:
    if not path:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"v": 1, "songs": {s.path: asdict(s) for s in songs}}, fh, ensure_ascii=False)
    os.replace(tmp, path)


def scan_folders(folders: list[str], progress=None, cancel=None,
                 cache_path: str | None = None) -> ScanResult:
    """Recorre las carpetas y lee todas las canciones (con caché por fecha y tamaño)."""
    res = ScanResult()
    cached = load_cache(cache_path).get("songs", {})
    files = []
    for root in folders:
        for path, ext in iter_audio_files(root):
            files.append((root, path, ext))
    total = len(files)
    seen = set()
    for i, (root, path, ext) in enumerate(files):
        if cancel and cancel():
            break
        if progress and (i % 25 == 0 or i == total - 1):
            progress(i + 1, total, path)
        if ext in PLAYLIST_EXTS:
            res.playlists[Path(path).stem] = read_m3u(path)
            continue
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        s = None
        c = cached.get(path)
        try:
            st = os.stat(path)
            if c and c.get("size") == st.st_size and abs(c.get("mtime", 0) - st.st_mtime) < 1:
                s = Song(**{k: v for k, v in c.items() if k in _SONG_FIELDS})
                s.folder_root = root
            else:
                s = read_song(path, root)
        except (OSError, TypeError):
            s = None
        if s is None:
            res.skipped.append(path)
        else:
            res.songs.append(s)
    if not (cancel and cancel()):
        try:
            save_cache(cache_path, res.songs)
        except OSError:
            pass
    return res
