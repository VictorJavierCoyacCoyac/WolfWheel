"""Motor de sincronización: planifica y ejecuta la copia de música al iPod."""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import convert, gpod, library
from .config import BACKUP_DIR, LIBRARY_CACHE, Settings
from .device import IPodMount, format_bytes, usb_serials

STATE_NAME = "wolfwheel-state.json"     # vive en el propio iPod, en iPod_Control/
SAVE_EVERY = 50                     # guarda la base cada N canciones (por si se desconecta)
KEEP_BACKUPS = 10
SAFETY_MARGIN = 200 * 1024 * 1024   # deja 200 MB libres


class SyncError(RuntimeError):
    pass


@dataclass
class PlanItem:
    song: library.Song
    convert: bool
    profile: convert.Profile | None
    est_size: int
    replace_dbid: int = 0           # si es una actualización, la pista vieja


@dataclass
class Plan:
    to_add: list[PlanItem] = field(default_factory=list)
    to_remove: list[int] = field(default_factory=list)      # dbids
    unchanged: int = 0
    adopted: int = 0                # ya estaban en el iPod (puestas por otro programa)
    skipped: list[str] = field(default_factory=list)
    playlists: dict[str, list[str]] = field(default_factory=dict)  # nombre -> rutas
    bytes_needed: int = 0
    bytes_freed: int = 0
    bytes_free: int = 0
    scan: library.ScanResult | None = None
    cancelled: bool = False

    @property
    def n_convert(self) -> int:
        return sum(1 for i in self.to_add if i.convert)

    @property
    def n_updates(self) -> int:
        return sum(1 for i in self.to_add if i.replace_dbid)

    @property
    def fits(self) -> bool:
        return self.bytes_needed - self.bytes_freed <= self.bytes_free - SAFETY_MARGIN

    playlists_changed: bool = False

    @property
    def nothing_to_do(self) -> bool:
        return not self.to_add and not self.to_remove and not self.playlists_changed

    def summary(self) -> str:
        lines = []
        new = len(self.to_add) - self.n_updates
        if new:
            lines.append(f"Se copiarán {_n(new, 'canción nueva', 'canciones nuevas')} "
                         f"({format_bytes(self.bytes_needed)}).")
        if self.n_updates:
            lines.append(f"Se actualizarán {_n(self.n_updates, 'canción que cambió', 'canciones que cambiaron')}.")
        if self.n_convert:
            lines.append(f"{_n(self.n_convert, 'se convertirá', 'se convertirán')} antes a un formato compatible.")
        if self.to_remove:
            lines.append(f"Se quitarán {_n(len(self.to_remove), 'canción que ya no está', 'canciones que ya no están')} en tus carpetas.")
        same = self.unchanged + self.adopted
        if same:
            lines.append(f"{_n(same, 'canción ya está', 'canciones ya están')} en el iPod y no se tocan.")
        if self.playlists:
            lines.append(f"Listas de reproducción: {', '.join(sorted(self.playlists))}.")
        if not lines:
            lines.append("Tu iPod ya está al día.")
        return "\n".join(lines)


@dataclass
class Result:
    added: int = 0
    removed: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    cancelled: bool = False
    backup: str = ""


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _noop(*_a, **_k):
    pass


class Session:
    """Una sesión abierta con un iPod: info, plan y sincronización."""

    def __init__(self, mount: IPodMount):
        self.mount = mount
        if mount.readonly:
            raise SyncError(readonly_message(mount))
        self.db = gpod.Database(mount.mountpoint)
        self.info = self.db.info()
        self.state_path = Path(mount.mountpoint, "iPod_Control", STATE_NAME)
        self.state = self._load_state()
        self._cancel = False
        self._converter: convert.Converter | None = None

    # ---------- estado ----------
    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("tracks"), dict):
                data.setdefault("playlists", [])
                return data
        except (OSError, ValueError):
            pass
        return {"version": 1, "tracks": {}, "playlists": []}

    def _save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    def close(self):
        self.db.close()

    # ---------- firma de la base (Classic) ----------
    def hash_status(self) -> tuple[bool, str]:
        """(listo, mensaje). Los Classic necesitan el FireWire GUID para firmar."""
        if not self.info["needs_hash"]:
            return True, "Este modelo no necesita firmar la base de datos."
        if self.info["firewire_guid"]:
            return True, "Identificador del iPod encontrado; la base se firmará correctamente."
        return False, ("Tu iPod Classic necesita su identificador (FireWire GUID) para que "
                       "acepte la música. Pulsa «Preparar iPod» para leerlo.")

    def prepare_hash(self) -> str:
        """Lee el GUID del número de serie USB y lo guarda en SysInfo."""
        serials = usb_serials()
        if not serials:
            raise SyncError("No pude leer el número de serie USB del iPod. "
                            "Asegúrate de que está conectado por USB (no sólo montado).")
        if len(serials) > 1:
            raise SyncError("Hay más de un iPod conectado. Deja conectado sólo uno.")
        guid = "0x" + serials[0]
        if not self.db.set_sysinfo("FirewireGuid", guid):
            raise SyncError("No pude guardar el identificador en el iPod.")
        self.info = self.db.info()
        return guid

    def set_model(self, model_number: str):
        """Corrige el modelo cuando el iPod no se reconoce (SysInfo vacío o
        incompleto): sin esto no se sabe la generación exacta y las portadas
        no se graban bien aunque parezca que sí (ver gpod.IPOD_MODELS)."""
        backup(self.mount)
        if not self.db.set_sysinfo("ModelNumStr", f"M{model_number}"):
            raise SyncError("No pude guardar el identificador de modelo en el iPod.")
        # libgpod guarda en caché la info del modelo al abrir la base; hay que
        # reabrir para que se note el cambio (confirmado: self.db.info() solo,
        # sin reabrir, sigue mostrando "sin identificar").
        self.db.close()
        self.db = gpod.Database(self.mount.mountpoint)
        self.info = self.db.info()

    # ---------- canciones del iPod ----------
    def ipod_tracks(self) -> list[dict]:
        out = []
        for t in self.db.tracks():
            out.append({
                "dbid": t.dbid, "title": t.title, "artist": t.artist, "album": t.album,
                "genre": t.genre, "length_ms": t.tracklen, "size": t.size,
                "track_nr": t.track_nr, "cd_nr": t.cd_nr, "managed": False,
            })
        managed = {v.get("dbid") for v in self.state["tracks"].values()}
        for d in out:
            d["managed"] = d["dbid"] in managed
        return out

    def delete_tracks(self, dbids: list[int]):
        """Quita canciones a mano desde la pestaña «En el iPod»."""
        backup(self.mount)
        wanted = set(dbids)
        for t in self.db.tracks():
            if t.dbid in wanted:
                self.db.delete_track(t, True)
        self.state["tracks"] = {k: v for k, v in self.state["tracks"].items()
                                if v.get("dbid") not in wanted}
        self.db.write()
        self._save_state()

    def delete_all_tracks(self):
        """Vacía el iPod por completo (todas las canciones)."""
        self.delete_tracks([t.dbid for t in self.db.tracks()])

    def refresh_artwork(self, scan: library.ScanResult) -> int:
        """Pone o actualiza la portada de las canciones que YA están en el iPod,
        sin volver a copiar el audio. Útil si se activó «Copiar portadas»
        después de haber sincronizado, o si antes no se copiaban por el fallo
        de detección de "self.info['artwork']" en iPods de modelo desconocido.
        """
        backup(self.mount)
        by_dbid = {t.dbid: t for t in self.db.tracks()}
        state_tracks = self.state["tracks"]
        n = 0
        for s in scan.songs:
            entry = state_tracks.get(s.path)
            if not entry:
                continue
            t = by_dbid.get(entry.get("dbid"))
            if t is None:
                continue
            art = library.artwork_for(s)
            if art and t.set_artwork(art):
                n += 1
        if n:
            self.db.write()
        return n

    def delete_playlist(self, pl: gpod.Playlist):
        name = pl.name
        backup(self.mount)
        self.db.delete_playlist(pl)
        self.state["playlists"] = [n for n in self.state.get("playlists", []) if n != name]
        self.db.write()
        self._save_state()

    # ---------- planificación ----------
    def scan_library(self, settings: Settings, progress=_noop) -> library.ScanResult:
        return scan_library(settings, progress, cancel=lambda: self._cancel)

    def plan(self, settings: Settings, progress=_noop, scan: library.ScanResult | None = None,
             include=None) -> Plan:
        """Compara la biblioteca con el iPod.

        include(song) -> bool permite excluir canciones desmarcadas en la tabla: no se
        copian, pero tampoco se quitan del iPod si ya estaban.
        """
        folders = [f for f in settings.folders if os.path.isdir(f)]
        if not folders:
            raise SyncError("Elige al menos una carpeta con música.")
        self._cancel = False
        if scan is None:
            scan = self.scan_library(settings, progress)
        progress("plan", 1.0, "Comparando con el iPod…")

        by_dbid, by_key = self._indexes()

        plan = Plan(scan=scan, skipped=list(scan.skipped), cancelled=self._cancel)
        if plan.cancelled:
            return plan
        used, total = self.mount.usage()
        plan.bytes_free = total - used
        seen_paths = set()
        state_tracks = self.state["tracks"]

        for s in scan.songs:
            seen_paths.add(s.path)
            if include is not None and not include(s):
                continue
            entry = state_tracks.get(s.path)
            if entry and entry.get("dbid") in by_dbid:
                if abs(entry.get("mtime", 0) - s.mtime) < 1 and entry.get("size") == s.size:
                    plan.unchanged += 1
                    continue
                plan.to_add.append(self._item(s, settings, replace=entry["dbid"]))
                plan.bytes_freed += by_dbid[entry["dbid"]].size
                continue
            existing = self._match_key(by_key, s)
            if existing is not None:
                # Ya estaba (p.ej. puesta por iTunes): se adopta sin copiar de nuevo
                state_tracks[s.path] = {"dbid": existing.dbid, "mtime": s.mtime,
                                        "size": s.size, "adopted": True}
                plan.adopted += 1
                continue
            plan.to_add.append(self._item(s, settings))

        # Limpia entradas del estado que apuntan a canciones que ya no existen en el iPod
        for path in [p for p, e in state_tracks.items() if e.get("dbid") not in by_dbid]:
            del state_tracks[path]

        if settings.remove_missing:
            # Sólo se quitan canciones que copió WolfWheel y que ya no corresponden a ningún
            # archivo de las carpetas elegidas (borradas, o de carpetas quitadas de la lista).
            keep = {state_tracks[p]["dbid"] for p in seen_paths if p in state_tracks}
            keep |= {i.replace_dbid for i in plan.to_add if i.replace_dbid}
            gone = []
            for path, entry in state_tracks.items():
                dbid = entry.get("dbid")
                if path not in seen_paths and dbid not in keep and dbid not in gone:
                    gone.append(dbid)
            for dbid in gone:
                plan.to_remove.append(dbid)
                plan.bytes_freed += by_dbid[dbid].size

        plan.bytes_needed = sum(i.est_size for i in plan.to_add)
        plan.playlists = self._planned_playlists(settings, scan)
        plan.playlists_changed = self._playlists_differ(plan.playlists)
        return plan

    def _indexes(self):
        tracks = self.db.tracks()
        by_dbid = {t.dbid: t for t in tracks}
        by_key: dict[str, gpod.Track] = {}
        for t in tracks:
            by_key.setdefault(library.song_key(t.albumartist or t.artist, t.album, t.title,
                                               t.cd_nr, t.track_nr), t)
            by_key.setdefault(library.song_key(t.artist, t.album, t.title, t.cd_nr,
                                               t.track_nr), t)
        return by_dbid, by_key

    @staticmethod
    def _match_key(by_key, s: library.Song):
        if not s.title:
            return None
        return by_key.get(s.key()) or by_key.get(library.song_key(
            s.artist, s.album, s.title, s.cd_nr, s.track_nr))

    def statuses(self, songs: list[library.Song]) -> dict[str, str]:
        """Estado de cada canción local: synced, changed o pending."""
        by_dbid, by_key = self._indexes()
        st = self.state["tracks"]
        out = {}
        for s in songs:
            e = st.get(s.path)
            if e and e.get("dbid") in by_dbid:
                same = abs(e.get("mtime", 0) - s.mtime) < 1 and e.get("size") == s.size
                out[s.path] = "synced" if same else "changed"
            elif self._match_key(by_key, s) is not None:
                out[s.path] = "synced"
            else:
                out[s.path] = "pending"
        return out

    def _item(self, s: library.Song, settings: Settings, replace: int = 0) -> PlanItem:
        conv = convert.needs_conversion(s, settings.compress_lossless)
        prof = convert.effective_profile(s, settings.profile) if conv else None
        if conv and s.lossless and settings.compress_lossless and prof.codec == "alac":
            prof = convert.PROFILE_BY_ID["aac256"]
        size = convert.estimate_size(s, prof) if prof else s.size
        return PlanItem(s, conv, prof, size, replace)

    def _playlists_differ(self, wanted: dict[str, list[str]]) -> bool:
        if set(wanted) != set(self.state.get("playlists", [])):
            return True
        tracks = self.state["tracks"]
        current = {pl.name: len(pl) for pl in self.db.playlists() if not pl.is_special}
        for name, paths in wanted.items():
            n = len({tracks[p]["dbid"] for p in paths if p in tracks})
            if current.get(name) != n:
                return True
        return False

    def _planned_playlists(self, settings, scan) -> dict[str, list[str]]:
        pls: dict[str, list[str]] = {}
        if settings.playlist_per_folder:
            by_leaf: dict[str, list[str]] = {}
            for s in scan.songs:
                leaf = os.path.basename(os.path.normpath(os.path.dirname(s.path)))
                by_leaf.setdefault(leaf or "Música", []).append(s.path)
            # Si toda la música está suelta en una sola carpeta, la lista sería igual
            # a «Música» del iPod: no tiene caso crearla
            if len(by_leaf) > 1:
                pls.update(by_leaf)
        if settings.import_m3u:
            known = {s.path for s in scan.songs}
            real = {os.path.realpath(p): p for p in known}
            for name, paths in scan.playlists.items():
                resolved = []
                for p in paths:
                    if p in known:
                        resolved.append(p)
                    elif os.path.realpath(p) in real:
                        resolved.append(real[os.path.realpath(p)])
                if resolved:
                    pls[name] = resolved
        return {k: v for k, v in pls.items() if v}

    # ---------- ejecución ----------
    def cancel(self):
        self._cancel = True
        if self._converter:
            self._converter.cancel()

    def execute(self, plan: Plan, settings: Settings, progress=_noop, on_item=_noop,
                log=_noop) -> Result:
        """on_item(path, estado, fracción, detalle); estado: converting, copying, done, error.
        log(nivel, mensaje); nivel: I, W, OK, E."""
        ok, msg = self.hash_status()
        if not ok:
            raise SyncError(msg)
        if not plan.fits:
            raise SyncError(
                f"No cabe: hace falta {format_bytes(plan.bytes_needed - plan.bytes_freed)} y "
                f"quedan {format_bytes(max(plan.bytes_free - SAFETY_MARGIN, 0))} libres. "
                "Quita alguna carpeta o elige un formato que ocupe menos.")
        self._cancel = False
        res = Result()
        progress("backup", 0.0, "Haciendo una copia de seguridad de la base del iPod…")
        res.backup = backup(self.mount)
        log("I", f"Respaldo de la base del iPod: {res.backup}")

        state_tracks = self.state["tracks"]
        by_dbid = {t.dbid: t for t in self.db.tracks()}

        # 1) quitar
        for dbid in plan.to_remove:
            t = by_dbid.pop(dbid, None)
            if t is not None:
                log("I", f"Quitando del iPod: {t.artist} – {t.title}")
                self.db.delete_track(t, True)
                res.removed += 1
        removed = set(plan.to_remove)
        for path in [p for p, e in state_tracks.items() if e.get("dbid") in removed]:
            del state_tracks[path]

        # 2) añadir
        self._converter = convert.Converter()
        # No se usa self.info["artwork"] (itdb_device_supports_artwork): depende de que
        # libgpod reconozca el modelo exacto por su ModelNumStr, y en iPods que no
        # reconoce (ver "iPod (modelo sin identificar)") siempre da falso aunque el
        # dispositivo sí tenga pantalla a color. WOLFWHEEL es solo para iPod 5G /
        # Classic, que siempre soportan portadas, así que basta con la opción de la
        # persona.
        artwork_ok = settings.artwork
        total = len(plan.to_add)
        since_save = 0
        if total:
            log("OK", f"Transferencia iniciada: {total} canciones")
        t_start = time.monotonic()
        bytes_done = 0
        try:
            for i, item in enumerate(plan.to_add):
                if self._cancel:
                    res.cancelled = True
                    break
                s = item.song
                label = f"{s.artist} – {s.title}" if s.artist else s.title
                frac = i / max(total, 1)
                src = s.path
                tmp = None
                try:
                    if item.convert:
                        progress("copy", frac, f"Convirtiendo ({i + 1}/{total}): {label}")
                        on_item(s.path, "converting", 0.0, item.profile.label)
                        tmp = self._converter.convert(
                            s, item.profile,
                            on_progress=lambda f, p=s.path: on_item(p, "converting", f * 0.8, ""))
                        src = tmp
                    progress("copy", frac, f"Copiando ({i + 1}/{total}): {label}")
                    on_item(s.path, "copying", 0.85 if item.convert else 0.3, "")
                    t0 = time.monotonic()
                    meta = s.gpod_meta()
                    meta.update(self._tech_meta(s, src, item))
                    art = library.artwork_for(s) if artwork_ok else None
                    if item.replace_dbid and item.replace_dbid in by_dbid:
                        self.db.delete_track(by_dbid.pop(item.replace_dbid), True)
                    t = self.db.add_track(src, meta, art)
                    by_dbid[t.dbid] = t
                    state_tracks[s.path] = {"dbid": t.dbid, "mtime": s.mtime, "size": s.size}
                    res.added += 1
                    size = meta.get("size", 0)
                    bytes_done += size
                    speed = size / max(time.monotonic() - t0, 1e-3) / 1e6
                    on_item(s.path, "done", 1.0, "")
                    log("OK", f"{label} ({format_bytes(size)}, {speed:.1f} MB/s)")
                except (gpod.GpodError, convert.ConversionError, OSError) as e:
                    if self._cancel:
                        res.cancelled = True
                        on_item(s.path, "cancelled", 0.0, "")
                        break
                    res.failed.append((s.path, str(e)))
                    on_item(s.path, "error", 0.0, str(e))
                    log("E", f"{label}: {e}")
                finally:
                    if tmp:
                        try:
                            os.unlink(tmp)
                        except OSError:
                            pass
                since_save += 1
                if since_save >= SAVE_EVERY:
                    progress("save", frac, "Guardando avance en el iPod…")
                    self.db.write()
                    self._save_state()
                    since_save = 0
        finally:
            self._converter.cleanup()
            self._converter = None

        # 3) listas
        progress("save", 0.99, "Actualizando listas de reproducción…")
        self._apply_playlists(plan.playlists, by_dbid)

        # 4) guardar
        progress("save", 1.0, "Guardando la base de datos del iPod…")
        log("I", "Guardando la base de datos del iPod…")
        self.db.write()
        self._save_state()
        os.sync()
        secs = time.monotonic() - t_start
        if res.added:
            log("OK", f"{res.added} canciones copiadas ({format_bytes(bytes_done)}) en "
                      f"{secs:.0f} s · {bytes_done / max(secs, 1e-3) / 1e6:.1f} MB/s de media")
        return res

    def _tech_meta(self, s: library.Song, src: str, item: PlanItem) -> dict:
        p = item.profile
        size = os.path.getsize(src)
        if p is None:
            ft = library.FILETYPE_NAMES.get(s.codec, "")
            return {"size": size, "bitrate": s.bitrate, "samplerate": s.samplerate or 44100,
                    "filetype": ft}
        rate = 44100 if (s.samplerate or 44100) > 48000 else (s.samplerate or 44100)
        bitrate = p.bitrate or int(size * 8 / max(s.length_ms, 1))
        return {"size": size, "bitrate": bitrate, "samplerate": rate,
                "filetype": library.FILETYPE_NAMES[p.codec]}

    def _apply_playlists(self, wanted: dict[str, list[str]], by_dbid):
        state_tracks = self.state["tracks"]
        previous = set(self.state.get("playlists", []))
        for pl in self.db.playlists():
            if not pl.is_special and pl.name in previous and pl.name not in wanted:
                self.db.delete_playlist(pl)
        for name, paths in wanted.items():
            pl = self.db.playlist(name)
            pl.clear()
            for p in paths:
                entry = state_tracks.get(p)
                t = by_dbid.get(entry.get("dbid")) if entry else None
                if t is not None:
                    pl.add(t)
        self.state["playlists"] = sorted(wanted)


def scan_library(settings: Settings, progress=_noop, cancel=None) -> library.ScanResult:
    folders = [f for f in settings.folders if os.path.isdir(f)]
    return library.scan_folders(
        folders,
        progress=lambda i, n, p: progress("scan", i / max(n, 1),
                                          f"Leyendo {i} de {n}: {os.path.basename(p)}"),
        cancel=cancel, cache_path=str(LIBRARY_CACHE))


def readonly_message(m: IPodMount) -> str:
    if m.is_hfs:
        return ("Tu iPod tiene formato de Mac (HFS+) y Linux sólo puede leerlo, no escribir en él. "
                "La solución más sencilla es restaurarlo con iTunes en Windows (queda en FAT32) "
                "o desactivar el «journaling» desde un Mac. Consulta la ayuda del programa.")
    return "El iPod está montado en modo sólo lectura. Desconéctalo y vuelve a conectarlo."


def backup(mount: IPodMount) -> str:
    """Copia iTunesDB, SysInfo y ArtworkDB a ~/.local/share/wolfwheel/respaldos/."""
    ctrl = Path(mount.mountpoint, "iPod_Control")
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in (mount.label or "iPod"))
    dest = BACKUP_DIR / f"{name}_{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    itunes = ctrl / "iTunes"
    if itunes.is_dir():
        shutil.copytree(itunes, dest / "iTunes",
                        ignore=shutil.ignore_patterns("*.ithmb", "Podcasts*"), dirs_exist_ok=True)
    for rel in ("Artwork/ArtworkDB", "Device/SysInfo", "Device/SysInfoExtended", STATE_NAME):
        f = ctrl / rel
        if f.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest / rel)
    # conservar sólo los últimos KEEP_BACKUPS de este iPod
    mine = sorted(p for p in BACKUP_DIR.glob(f"{name}_*") if p.is_dir())
    for old in mine[:-KEEP_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)
    return str(dest)
