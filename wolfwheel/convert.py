"""Conversión de audio con ffmpeg a formatos que el iPod reproduce."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

from .library import Song


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    description: str
    ext: str
    codec: str          # aac, mp3, alac
    bitrate: int = 0    # kbps (0 = sin pérdida)


PROFILES = [
    Profile("aac256", "AAC 256 kbps",
            "Recomendado: calidad excelente y ocupa poco (como iTunes).", ".m4a", "aac", 256),
    Profile("aac192", "AAC 192 kbps", "Buena calidad, ahorra más espacio.", ".m4a", "aac", 192),
    Profile("aac128", "AAC 128 kbps", "Para meter mucha música; calidad aceptable.", ".m4a", "aac", 128),
    Profile("mp3_320", "MP3 320 kbps", "Máxima compatibilidad.", ".mp3", "mp3", 320),
    Profile("alac", "Apple Lossless (sin pérdida)",
            "Calidad idéntica al FLAC, pero ocupa mucho más.", ".m4a", "alac", 0),
]
PROFILE_BY_ID = {p.id: p for p in PROFILES}
DEFAULT_PROFILE = "aac256"


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def needs_conversion(song: Song, compress_lossless: bool = False) -> bool:
    if not song.native:
        return True
    if compress_lossless and song.codec in ("alac", "wav", "aiff"):
        return True
    return False


def effective_profile(song: Song, profile_id: str) -> Profile:
    p = PROFILE_BY_ID.get(profile_id, PROFILE_BY_ID[DEFAULT_PROFILE])
    # Pasar algo con pérdida (OGG, Opus, WMA) a sin pérdida sólo gasta espacio
    if p.codec == "alac" and not song.lossless:
        return PROFILE_BY_ID["aac256"]
    return p


def estimate_size(song: Song, profile: Profile) -> int:
    secs = max(song.length_ms, 1000) / 1000
    if profile.bitrate:
        return int(secs * profile.bitrate * 1000 / 8 * 1.02)
    return int(secs * 44100 * 2 * 2 * 0.6)  # ALAC ~60% de PCM 16/44.1


def build_command(src: str, dst: str, song: Song, profile: Profile) -> list[str]:
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-i", src, "-map", "0:a:0", "-vn", "-map_metadata", "0"]
    if (song.samplerate or 44100) > 48000:
        cmd += ["-ar", "44100"]
    cmd += ["-ac", "2"]
    if profile.codec == "aac":
        cmd += ["-c:a", "aac", "-b:a", f"{profile.bitrate}k", "-movflags", "+faststart"]
    elif profile.codec == "mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", f"{profile.bitrate}k", "-id3v2_version", "3"]
    else:  # alac 16 bits
        cmd += ["-c:a", "alac", "-sample_fmt", "s16p"]
    cmd.append(dst)
    return cmd


class ConversionError(RuntimeError):
    pass


class Converter:
    """Convierte a una carpeta temporal; el archivo se borra tras copiarlo."""

    def __init__(self, tmpdir: str | None = None):
        self.tmpdir = tmpdir or tempfile.mkdtemp(prefix="wolfwheel-")
        self._proc: subprocess.Popen | None = None

    def convert(self, song: Song, profile: Profile, on_progress=None) -> str:
        if not ffmpeg_available():
            raise ConversionError("Falta ffmpeg. Instálalo con: sudo pacman -S ffmpeg")
        fd, dst = tempfile.mkstemp(suffix=profile.ext, dir=self.tmpdir)
        os.close(fd)
        cmd = build_command(song.path, dst, song, profile)
        cmd[1:1] = ["-progress", "pipe:1", "-nostats"]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        total_us = max(song.length_ms, 1) * 1000
        # ffmpeg escribe "out_time_us=123456" en stdout mientras convierte
        for raw in self._proc.stdout:
            line = raw.decode("ascii", "ignore").strip()
            if on_progress and line.startswith(("out_time_us=", "out_time_ms=")):
                try:
                    on_progress(min(int(line.split("=", 1)[1]) / total_us, 1.0))
                except ValueError:
                    pass
        err = self._proc.stderr.read()
        self._proc.wait()
        code = self._proc.returncode
        self._proc = None
        if code != 0:
            try:
                os.unlink(dst)
            except OSError:
                pass
            msg = (err or b"").decode("utf-8", "replace").strip().splitlines()
            raise ConversionError(msg[-1] if msg else f"ffmpeg terminó con código {code}")
        return dst

    def cancel(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def cleanup(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
