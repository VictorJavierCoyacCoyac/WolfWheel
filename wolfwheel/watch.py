"""Vigilante en segundo plano: abre WOLFWHEEL (o avisa) al conectar un iPod.

Se ejecuta como servicio de usuario de systemd (`wolfwheel --watch`). No necesita
root: escucha los eventos de udev con `udevadm monitor` y, si no existe, revisa
/sys/bus/usb/devices cada pocos segundos.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import CONFIG_DIR, Settings

APPLE = "05ac"
# Productos USB de iPod en modo disco: 12xx (Video 5G = 1209, Classic = 1261, ...)
DEBOUNCE_S = 15
SERVICE_NAME = "wolfwheel-watch.service"


def is_ipod(vendor: str, product: str, model: str = "") -> bool:
    vendor, product = (vendor or "").lower(), (product or "").lower()
    if vendor != APPLE:
        return False
    return product.startswith("12") or "ipod" in (model or "").lower()


# ---------------------------------------------------------------------------
# Detección
# ---------------------------------------------------------------------------
def parse_udev_events(lines):
    """Convierte la salida de `udevadm monitor --property` en diccionarios."""
    ev: dict[str, str] = {}
    for raw in lines:
        line = raw.rstrip("\n")
        if not line.strip():
            if ev:
                yield ev
            ev = {}
            continue
        if "=" in line and not line.startswith(("UDEV", "KERNEL")):
            k, v = line.split("=", 1)
            ev[k] = v
    if ev:
        yield ev


def ipod_added(ev: dict) -> bool:
    return (ev.get("ACTION") == "add" and ev.get("DEVTYPE") == "usb_device"
            and is_ipod(ev.get("ID_VENDOR_ID", ""), ev.get("ID_MODEL_ID", ""), ev.get("ID_MODEL", "")))


def connected_ipods(sysfs: str = "/sys/bus/usb/devices") -> set[str]:
    found = set()
    for d in glob.glob(os.path.join(sysfs, "*")):
        try:
            vendor = Path(d, "idVendor").read_text().strip()
            product = Path(d, "idProduct").read_text().strip()
        except OSError:
            continue
        model = ""
        try:
            model = Path(d, "product").read_text().strip()
        except OSError:
            pass
        if is_ipod(vendor, product, model):
            found.add(os.path.basename(d))
    return found


# ---------------------------------------------------------------------------
# Acciones
# ---------------------------------------------------------------------------
def _graphic_env() -> dict:
    """Completa WAYLAND_DISPLAY/HYPRLAND_INSTANCE_SIGNATURE si systemd no los tiene."""
    env = dict(os.environ)
    run = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env.setdefault("XDG_RUNTIME_DIR", run)
    if not env.get("WAYLAND_DISPLAY"):
        socks = sorted(p for p in glob.glob(os.path.join(run, "wayland-*")) if not p.endswith(".lock"))
        if socks:
            env["WAYLAND_DISPLAY"] = os.path.basename(socks[0])
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        sigs = sorted(glob.glob(os.path.join(run, "hypr", "*")), key=os.path.getmtime, reverse=True)
        if sigs:
            env["HYPRLAND_INSTANCE_SIGNATURE"] = os.path.basename(sigs[0])
    env.setdefault("XDG_SESSION_TYPE", "wayland")
    return env


def launch_command() -> list[str]:
    exe = shutil.which("wolfwheel")
    if exe:
        return [exe]
    return [sys.executable, "-m", "wolfwheel"]


def open_app():
    env = _graphic_env()
    pkg_root = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.Popen(launch_command(), env=env, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def notify_then_maybe_open():
    """Notificación con botón «Abrir» (dunst, swaync y mako lo soportan)."""
    if not shutil.which("notify-send"):
        open_app()
        return
    cmd = ["notify-send", "-a", "WOLFWHEEL", "-i", "io.github.wolfwheel.WolfWheel",
           "-A", "open=Abrir WOLFWHEEL", "-t", "15000",
           "iPod conectado", "¿Quieres sincronizar tu música ahora?"]
    try:
        r = subprocess.run(cmd, env=_graphic_env(), capture_output=True, text=True, timeout=60)
        if r.stdout.strip() == "open":
            open_app()
    except subprocess.TimeoutExpired:
        pass
    except OSError:
        open_app()


def on_ipod(mode: str | None = None):
    mode = mode or Settings.load().on_connect
    if mode == "open":
        open_app()
    elif mode == "notify":
        threading.Thread(target=notify_then_maybe_open, daemon=True).start()


# ---------------------------------------------------------------------------
# Bucle principal
# ---------------------------------------------------------------------------
class Watcher:
    def __init__(self, handler=on_ipod):
        self.handler = handler
        self._last = 0.0

    def fire(self):
        now = time.monotonic()
        if now - self._last < DEBOUNCE_S:
            return
        self._last = now
        print("iPod conectado", flush=True)
        self.handler()

    def run_udev(self):
        proc = subprocess.Popen(
            ["udevadm", "monitor", "--udev", "--subsystem-match=usb/usb_device", "--property"],
            stdout=subprocess.PIPE, text=True)
        for ev in parse_udev_events(proc.stdout):
            if ipod_added(ev):
                self.fire()
        return proc.wait()

    def run_poll(self, interval=3.0, sysfs="/sys/bus/usb/devices", rounds=None):
        known = connected_ipods(sysfs)
        n = 0
        while rounds is None or n < rounds:
            time.sleep(interval)
            now = connected_ipods(sysfs)
            if now - known:
                self.fire()
            known = now
            n += 1

    def run(self):
        if shutil.which("udevadm"):
            self.run_udev()
        self.run_poll()


def main():
    print("WOLFWHEEL: vigilando la conexión del iPod…", flush=True)
    Watcher().run()


# ---------------------------------------------------------------------------
# Activar / desactivar como servicio de usuario
# ---------------------------------------------------------------------------
def unit_text() -> str:
    cmd = launch_command()
    exec_start = " ".join(cmd + ["--watch"])
    pkg_root = str(Path(__file__).resolve().parent.parent)
    env_line = "" if shutil.which("wolfwheel") else f"Environment=PYTHONPATH={pkg_root}\n"
    return (
        "[Unit]\n"
        "Description=WOLFWHEEL: abrir al conectar el iPod\n"
        "After=graphical-session.target\n"
        "PartOf=graphical-session.target\n\n"
        "[Service]\n"
        f"{env_line}"
        f"ExecStart={exec_start}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=graphical-session.target default.target\n"
    )


def unit_path() -> Path:
    return CONFIG_DIR.parent / "systemd" / "user" / SERVICE_NAME


def set_enabled(on: bool) -> tuple[bool, str]:
    """Instala/activa (o desactiva) el servicio. Devuelve (ok, mensaje)."""
    if not shutil.which("systemctl"):
        return False, "No encontré systemctl; añade «exec-once = wolfwheel --watch» a hyprland.conf."

    def sc(*args):
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)

    if on:
        p = unit_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(unit_text(), encoding="utf-8")
        sc("import-environment", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DISPLAY",
           "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS")
        sc("daemon-reload")
        r = sc("enable", "--now", SERVICE_NAME)
        if r.returncode != 0:
            return False, r.stderr.strip() or "No se pudo activar el servicio."
        sc("restart", SERVICE_NAME)
        return True, "Vigilante activado."
    r = sc("disable", "--now", SERVICE_NAME)
    if r.returncode != 0 and "not loaded" not in r.stderr and "does not exist" not in r.stderr:
        return False, r.stderr.strip() or "No se pudo desactivar el servicio."
    return True, "Vigilante desactivado."


def is_enabled() -> bool:
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(["systemctl", "--user", "is-enabled", SERVICE_NAME],
                       capture_output=True, text=True)
    return r.stdout.strip() == "enabled"
