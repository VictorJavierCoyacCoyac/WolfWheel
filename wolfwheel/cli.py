"""Modo de línea de órdenes (útil para pruebas o para usar sin ventana)."""
from __future__ import annotations

import argparse
import sys

from . import device, sync
from .config import Settings


def _pick_mount(path: str | None) -> device.IPodMount:
    mounts = device.mounted_ipods([path] if path else None)
    if path:
        mounts = [m for m in mounts if m.mountpoint == path] or mounts
    if not mounts:
        sys.exit("No encuentro ningún iPod montado. Conéctalo o indica --ipod /ruta.")
    return mounts[0]


def _progress(phase, frac, text):
    print(f"[{frac * 100:5.1f}%] {text}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wolfwheel --cli", description="Sincroniza música con un iPod.")
    ap.add_argument("--ipod", help="Punto de montaje del iPod")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="Muestra el modelo y el estado del iPod")
    sub.add_parser("list", help="Lista las canciones del iPod")
    sp = sub.add_parser("sync", help="Sincroniza las carpetas")
    sp.add_argument("folders", nargs="*", help="Carpetas (por defecto, las guardadas)")
    sp.add_argument("--formato", default=None, help="aac256, aac192, aac128, mp3_320, alac")
    sp.add_argument("--quitar", action="store_true", help="Quitar canciones que ya no están")
    sp.add_argument("--si", action="store_true", help="No pedir confirmación")
    a = ap.parse_args(argv)

    m = _pick_mount(a.ipod)
    s = sync.Session(m)
    try:
        if a.cmd == "info":
            for k, v in s.info.items():
                print(f"{k:15} {v}")
            used, total = m.usage()
            print(f"{'espacio':15} {device.format_bytes(used)} de {device.format_bytes(total)}")
            print(s.hash_status()[1])
        elif a.cmd == "list":
            for t in s.ipod_tracks():
                print(f"{t['artist']} – {t['album']} – {t['track_nr']:02d} {t['title']}")
        elif a.cmd == "sync":
            st = Settings.load()
            if a.folders:
                st.folders = a.folders
            if a.formato:
                st.profile = a.formato
            st.remove_missing = a.quitar
            ok, msg = s.hash_status()
            if not ok:
                print("Leyendo el identificador del iPod…")
                print("FirewireGuid:", s.prepare_hash())
            plan = s.plan(st, _progress)
            print("\n" + plan.summary())
            if plan.nothing_to_do:
                return
            if not a.si and input("¿Continuar? [s/N] ").strip().lower() not in ("s", "si", "sí"):
                return
            r = s.execute(plan, st, _progress)
            print(f"\nListo: {r.added} copiadas, {r.removed} quitadas. Respaldo en {r.backup}")
            for path, err in r.failed:
                print(f"  ✗ {path}: {err}")
    finally:
        s.close()
