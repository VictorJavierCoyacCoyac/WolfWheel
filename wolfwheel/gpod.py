"""Envoltura en Python del puente nativo con libgpod (libwolfwheel_gpod.so)."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

_HERE = Path(__file__).resolve().parent

_SEARCH = [
    os.environ.get("WOLFWHEEL_GPOD_LIB", ""),
    str(_HERE / "libwolfwheel_gpod.so"),
    str(_HERE.parent / "native" / "libwolfwheel_gpod.so"),
    "/usr/lib/wolfwheel/libwolfwheel_gpod.so",
    "/usr/local/lib/wolfwheel/libwolfwheel_gpod.so",
]

FAMILY_NAMES = {
    "video5": "iPod Video (5ª generación)",
    "video55": "iPod Video (5.5ª generación)",
    "classic6": "iPod Classic (6ª generación)",
    "classic65": "iPod Classic (6.5ª generación)",
    "classic7": "iPod Classic (7ª generación)",
    "unknown": "iPod (modelo sin identificar)",
    "other": "iPod",
}


DAC_BY_FAMILY = {
    "video5": "Wolfson WM8758",
    "video55": "Wolfson WM8758",
    "classic6": "Cirrus Logic CS42L55",
    "classic65": "Cirrus Logic CS42L55",
    "classic7": "Cirrus Logic CS42L55",
}

GEN_SHORT = {
    "video5": "5ª gen", "video55": "5.5ª gen", "classic6": "6ª gen",
    "classic65": "6.5ª gen", "classic7": "7ª gen",
}

# Identificadores de modelo (ModelNumStr, sin la letra inicial) para los iPod que
# WOLFWHEEL soporta, tomados de la tabla interna de libgpod (src/itdb_device.c).
# Sirven para corregir un iPod cuyo SysInfo viene vacío o incompleto y que por
# eso se muestra como "modelo sin identificar" (sin esto tampoco se graban bien
# las portadas, ya que libgpod necesita la generación exacta para saber en qué
# tamaño/formato de miniatura codificarlas).
IPOD_MODELS = [
    ("A002", "iPod Video (5ª gen.) · 30 GB · blanco"),
    ("A146", "iPod Video (5ª gen.) · 30 GB · negro"),
    ("A003", "iPod Video (5ª gen.) · 60 GB · blanco"),
    ("A147", "iPod Video (5ª gen.) · 60 GB · negro"),
    ("A452", "iPod Video (5ª gen.) · 30 GB · edición U2"),
    ("A444", "iPod Video (5.5ª gen.) · 30 GB · blanco"),
    ("A446", "iPod Video (5.5ª gen.) · 30 GB · negro"),
    ("A664", "iPod Video (5.5ª gen.) · 30 GB · edición U2"),
    ("A448", "iPod Video (5.5ª gen.) · 80 GB · blanco"),
    ("A450", "iPod Video (5.5ª gen.) · 80 GB · negro"),
    ("B029", "iPod Classic (1ª gen.) · 80 GB · plateado"),
    ("B147", "iPod Classic (1ª gen.) · 80 GB · negro"),
    ("B145", "iPod Classic (1ª gen.) · 160 GB · plateado"),
    ("B150", "iPod Classic (1ª gen.) · 160 GB · negro"),
    ("B562", "iPod Classic (2ª gen.) · 120 GB · plateado"),
    ("B565", "iPod Classic (2ª gen.) · 120 GB · negro"),
    ("C293", "iPod Classic (3ª gen.) · 160 GB · plateado"),
    ("C297", "iPod Classic (3ª gen.) · 160 GB · negro"),
]


def parse_firmware(raw: str | None) -> str:
    """'0x01308000 (1.3)' -> '1.3'; '0x01328000' -> '1.3.2'."""
    if not raw:
        return ""
    import re
    m = re.search(r"\(([\d.]+)\)", raw)
    if m:
        return m.group(1)
    m = re.match(r"\s*0x([0-9a-fA-F]{8})", raw)
    if m:
        h = m.group(1)
        major, minor, patch = int(h[0:2]), int(h[2], 16), int(h[3], 16)
        return f"{major}.{minor}" + (f".{patch}" if patch else "")
    return raw.strip()


class GpodError(RuntimeError):
    pass


def _load():
    for cand in _SEARCH:
        if cand and os.path.exists(cand):
            return ctypes.CDLL(cand)
    raise GpodError(
        "No se encontró libwolfwheel_gpod.so. Compílala con `make -C native` "
        "(necesitas el paquete libgpod instalado)."
    )


_lib = None


def lib():
    global _lib
    if _lib is None:
        L = _load()
        P, S, I, LL = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_longlong
        ERR = ctypes.POINTER(ctypes.c_void_p)
        sig = {
            "rg_free": (None, [P]),
            "rg_abi_version": (I, []),
            "rg_open": (P, [S, ERR]),
            "rg_close": (None, [P]),
            "rg_write": (I, [P, ERR]),
            "rg_init_ipod": (I, [S, S, S, ERR]),
            "rg_device_str": (P, [P, S]),
            "rg_device_int": (I, [P, S]),
            "rg_device_set_sysinfo": (I, [P, S, S]),
            "rg_track_count": (I, [P]),
            "rg_tracks": (I, [P, ctypes.POINTER(P), I]),
            "rg_track_new": (P, []),
            "rg_track_discard": (None, [P]),
            "rg_track_set_str": (I, [P, S, S]),
            "rg_track_get_str": (S, [P, S]),
            "rg_track_set_int": (I, [P, S, LL]),
            "rg_track_get_int": (LL, [P, S]),
            "rg_track_set_artwork": (I, [P, ctypes.c_char_p, I]),
            "rg_track_file": (P, [P]),
            "rg_track_add_and_copy": (I, [P, P, S, ERR]),
            "rg_track_delete": (None, [P, P, I]),
            "rg_playlists": (I, [P, ctypes.POINTER(P), I]),
            "rg_playlist_name": (S, [P]),
            "rg_playlist_is_master": (I, [P]),
            "rg_playlist_is_special": (I, [P]),
            "rg_playlist_size": (I, [P]),
            "rg_playlist_get_or_create": (P, [P, S]),
            "rg_playlist_clear": (None, [P]),
            "rg_playlist_add_track": (None, [P, P]),
            "rg_playlist_delete": (None, [P]),
        }
        for name, (res, args) in sig.items():
            fn = getattr(L, name)
            fn.restype = res
            fn.argtypes = args
        _lib = L
    return _lib


def _b(s) -> bytes | None:
    if s is None:
        return None
    return str(s).encode("utf-8", "replace")


def _owned_str(ptr) -> str | None:
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr).decode("utf-8", "replace")
    finally:
        lib().rg_free(ptr)


def _call_err(fn, *args):
    err = ctypes.c_void_p()
    res = fn(*args, ctypes.byref(err))
    msg = _owned_str(err.value) if err.value else None
    return res, msg


def init_ipod(mountpoint: str, model_number: str | None, name: str = "iPod") -> None:
    ok, msg = _call_err(lib().rg_init_ipod, _b(mountpoint), _b(model_number), _b(name))
    if not ok:
        raise GpodError(msg or "No se pudo inicializar el iPod")


class Track:
    """Una canción dentro de la base del iPod (puntero prestado)."""

    STR = ("title", "album", "artist", "genre", "filetype", "comment", "composer",
           "albumartist", "ipod_path")
    INT = ("size", "tracklen", "cd_nr", "cds", "track_nr", "tracks", "bitrate",
           "samplerate", "year", "rating", "playcount", "compilation", "id", "dbid",
           "has_artwork")

    def __init__(self, ptr: int):
        self.ptr = ptr

    def get(self, field: str):
        if field in self.STR:
            v = lib().rg_track_get_str(self.ptr, _b(field))
            return v.decode("utf-8", "replace") if v else ""
        val = lib().rg_track_get_int(self.ptr, _b(field))
        if field == "dbid" and val < 0:
            val &= (1 << 64) - 1
        return val

    def __getattr__(self, name):
        if name in Track.STR or name in Track.INT:
            return self.get(name)
        raise AttributeError(name)

    @property
    def file_path(self) -> str | None:
        return _owned_str(lib().rg_track_file(self.ptr))

    def set_artwork(self, data: bytes) -> bool:
        """Pone o reemplaza la portada de una pista ya existente en la base."""
        return bool(lib().rg_track_set_artwork(self.ptr, data, len(data)))

    def __eq__(self, other):
        return isinstance(other, Track) and other.ptr == self.ptr

    def __hash__(self):
        return hash(self.ptr)


class Playlist:
    def __init__(self, ptr: int):
        self.ptr = ptr

    @property
    def name(self) -> str:
        v = lib().rg_playlist_name(self.ptr)
        return v.decode("utf-8", "replace") if v else ""

    @property
    def is_master(self) -> bool:
        return bool(lib().rg_playlist_is_master(self.ptr))

    @property
    def is_special(self) -> bool:
        return bool(lib().rg_playlist_is_special(self.ptr))

    def __len__(self):
        return lib().rg_playlist_size(self.ptr)

    def clear(self):
        lib().rg_playlist_clear(self.ptr)

    def add(self, track: Track):
        lib().rg_playlist_add_track(self.ptr, track.ptr)


class Database:
    """Base de datos de un iPod montado (iTunesDB + ArtworkDB)."""

    def __init__(self, mountpoint: str):
        self.mountpoint = mountpoint
        ptr, msg = _call_err(lib().rg_open, _b(mountpoint))
        if not ptr:
            raise GpodError(msg or "No se pudo leer el iPod")
        self.ptr = ptr

    # -- contexto --
    def close(self):
        if self.ptr:
            lib().rg_close(self.ptr)
            self.ptr = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- información --
    def device_str(self, field: str) -> str | None:
        return _owned_str(lib().rg_device_str(self.ptr, _b(field)))

    def device_int(self, field: str) -> int:
        return lib().rg_device_int(self.ptr, _b(field))

    def set_sysinfo(self, field: str, value: str) -> bool:
        return bool(lib().rg_device_set_sysinfo(self.ptr, _b(field), _b(value)))

    def info(self) -> dict:
        gen = self.device_str("generation") or ""
        family = self.device_str("family") or "unknown"
        guid = self.device_str("FirewireGuid")
        return {
            "name": self.device_str("name") or "iPod",
            "model_number": self.device_str("model_number") or "",
            "model_name": self.device_str("model_name") or "",
            "generation": gen,
            "family": family,
            "family_name": FAMILY_NAMES.get(family, "iPod"),
            "capacity_gb": self.device_str("capacity_gb") or "",
            "artwork": self.device_int("artwork") == 1,
            "video": self.device_int("video") == 1,
            "needs_hash": self.device_int("needs_hash") == 1,
            "firewire_guid": guid or "",
            "track_count": self.device_int("track_count"),
            "firmware": parse_firmware(self.device_str("visibleBuildID")
                                       or self.device_str("VisibleBuildID")
                                       or self.device_str("buildID")),
            "dac": DAC_BY_FAMILY.get(family, ""),
            "gen_short": GEN_SHORT.get(family, ""),
            "color": ("black" if "Black" in (self.device_str("model_name") or "")
                      else "silver" if "Silver" in (self.device_str("model_name") or "")
                      else "white"),
        }

    # -- canciones --
    def tracks(self) -> list[Track]:
        n = lib().rg_track_count(self.ptr)
        arr = (ctypes.c_void_p * max(n, 1))()
        got = lib().rg_tracks(self.ptr, arr, n)
        return [Track(arr[i]) for i in range(got)]

    def add_track(self, src: str, meta: dict, artwork: bytes | None = None) -> Track:
        L = lib()
        t = L.rg_track_new()
        for k, v in meta.items():
            if v is None or v == "":
                continue
            if isinstance(v, str):
                L.rg_track_set_str(t, _b(k), _b(v))
            else:
                L.rg_track_set_int(t, _b(k), int(v))
        if artwork:
            L.rg_track_set_artwork(t, artwork, len(artwork))
        ok, msg = _call_err(L.rg_track_add_and_copy, self.ptr, t, _b(src))
        if not ok:
            raise GpodError(msg or f"No se pudo copiar {src}")
        return Track(t)

    def delete_track(self, track: Track, delete_file: bool = True):
        lib().rg_track_delete(self.ptr, track.ptr, 1 if delete_file else 0)

    # -- listas --
    def playlists(self) -> list[Playlist]:
        arr = (ctypes.c_void_p * 4096)()
        got = lib().rg_playlists(self.ptr, arr, 4096)
        return [Playlist(arr[i]) for i in range(got)]

    def playlist(self, name: str) -> Playlist:
        return Playlist(lib().rg_playlist_get_or_create(self.ptr, _b(name)))

    def delete_playlist(self, pl: Playlist):
        lib().rg_playlist_delete(pl.ptr)

    # -- guardar --
    def write(self):
        ok, msg = _call_err(lib().rg_write, self.ptr)
        if not ok:
            raise GpodError(msg or "No se pudo guardar la base del iPod")
