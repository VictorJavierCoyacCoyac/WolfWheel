"""Detección, montaje y expulsión del iPod en Linux (sin root, vía udisks2)."""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

APPLE_VENDOR = "05ac"


@dataclass
class IPodMount:
    mountpoint: str
    device: str = ""          # p.ej. /dev/sdb2
    fstype: str = ""          # vfat, hfsplus...
    readonly: bool = False
    label: str = ""

    @property
    def is_hfs(self) -> bool:
        return self.fstype.lower() in ("hfsplus", "hfs")

    def usage(self) -> tuple[int, int]:
        """(usado, total) en bytes."""
        try:
            st = os.statvfs(self.mountpoint)
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
            return total - free, total
        except OSError:
            return 0, 0

    def free_bytes(self) -> int:
        used, total = self.usage()
        return total - used


@dataclass
class UnmountedIPod:
    device: str
    label: str = ""
    fstype: str = ""
    model: str = ""


@dataclass
class Scan:
    mounted: list[IPodMount] = field(default_factory=list)
    unmounted: list[UnmountedIPod] = field(default_factory=list)


def _unescape_mount(s: str) -> str:
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def looks_like_ipod(path: str) -> bool:
    return os.path.isdir(os.path.join(path, "iPod_Control")) or os.path.isdir(
        os.path.join(path, "iTunes_Control"))


def mounted_ipods(extra_paths: list[str] | None = None) -> list[IPodMount]:
    found: dict[str, IPodMount] = {}
    try:
        with open("/proc/self/mounts", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 4:
                    continue
                dev, mnt, fstype, opts = parts[0], _unescape_mount(parts[1]), parts[2], parts[3]
                if mnt in ("/", "/proc", "/sys") or mnt.startswith(("/proc/", "/sys/", "/dev/")):
                    continue
                if looks_like_ipod(mnt):
                    found[mnt] = IPodMount(mnt, dev, fstype, "ro" in opts.split(","),
                                           os.path.basename(mnt))
    except OSError:
        pass
    # Carpetas indicadas a mano (útil para pruebas o montajes raros)
    for p in extra_paths or []:
        if p and p not in found and looks_like_ipod(p):
            found[p] = IPodMount(p, "", "", not os.access(p, os.W_OK), os.path.basename(p))
    return list(found.values())


def unmounted_ipods() -> list[UnmountedIPod]:
    """Particiones de dispositivos Apple que aún no están montadas."""
    if not shutil.which("lsblk"):
        return []
    try:
        out = subprocess.run(
            ["lsblk", "-J", "-p", "-o", "NAME,LABEL,FSTYPE,MOUNTPOINT,VENDOR,MODEL,TYPE,SIZE"],
            capture_output=True, text=True, timeout=5).stdout
        data = json.loads(out or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    result = []

    def walk(node, parent=None):
        vendor = (node.get("vendor") or (parent or {}).get("vendor") or "").strip()
        model = (node.get("model") or (parent or {}).get("model") or "").strip()
        is_apple = "apple" in vendor.lower() or "ipod" in model.lower()
        if (is_apple and node.get("type") == "part" and not node.get("mountpoint")
                and (node.get("fstype") or "") in ("vfat", "hfsplus", "hfs")):
            result.append(UnmountedIPod(node["name"], node.get("label") or "",
                                        node.get("fstype") or "", model))
        for ch in node.get("children") or []:
            walk(ch, node)

    for dev in data.get("blockdevices", []):
        walk(dev)
    return result


def scan(extra_paths: list[str] | None = None) -> Scan:
    return Scan(mounted_ipods(extra_paths), unmounted_ipods())


def mount(device: str) -> str:
    """Monta con udisksctl (sin root). Devuelve el punto de montaje."""
    r = subprocess.run(["udisksctl", "mount", "-b", device, "--no-user-interaction"],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "No se pudo montar el iPod")
    # "Mounted /dev/sdb2 at /run/media/usuario/IPOD"
    out = r.stdout.strip()
    if " at " in out:
        return out.split(" at ", 1)[1].rstrip(".")
    for m in mounted_ipods():
        if m.device == device:
            return m.mountpoint
    raise RuntimeError("El iPod se montó pero no encuentro dónde")


def eject(m: IPodMount) -> None:
    """Desmonta y apaga el iPod para poder desconectarlo con seguridad."""
    os.sync()
    if not m.device or not shutil.which("udisksctl"):
        r = subprocess.run(["umount", m.mountpoint], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "No se pudo desmontar")
        return
    r = subprocess.run(["udisksctl", "unmount", "-b", m.device, "--no-user-interaction"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "No se pudo desmontar el iPod")
    disk = _parent_disk(m.device)
    if disk:
        subprocess.run(["udisksctl", "power-off", "-b", disk, "--no-user-interaction"],
                       capture_output=True, text=True, timeout=30)


def _parent_disk(part: str) -> str | None:
    name = os.path.basename(os.path.realpath(part))
    for sysdir in glob.glob("/sys/block/*"):
        if os.path.exists(os.path.join(sysdir, name)):
            return "/dev/" + os.path.basename(sysdir)
    return None


def usb_serials() -> list[str]:
    """Números de serie USB de los iPods conectados.

    En los iPod Classic el número de serie USB es el FireWire GUID que libgpod
    necesita para firmar la base de datos. Se lee de /sys sin permisos de root.
    """
    serials = []
    for d in glob.glob("/sys/bus/usb/devices/*"):
        try:
            vendor = Path(d, "idVendor").read_text().strip().lower()
            if vendor != APPLE_VENDOR:
                continue
            serial = Path(d, "serial").read_text().strip()
        except OSError:
            continue
        hexpart = serial[:16]
        if len(hexpart) == 16 and all(c in "0123456789abcdefABCDEF" for c in hexpart):
            serials.append(hexpart.upper())
    return serials


def format_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
