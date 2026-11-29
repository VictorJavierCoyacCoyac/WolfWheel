"""Aplicación GTK4 / libadwaita."""
from __future__ import annotations

import os
import sys

# WOLFWHEEL dibuja su propio tema (ver style.css) y ya fuerza modo oscuro,
# asi que no depende del tema GTK del sistema para su aspecto. Algunos temas
# con nombre (p.ej. generados dinamicamente por herramientas de wallpaper)
# pueden tener un gtk.css roto que cuelga gtk_settings_get_for_display() al
# cargar la primera ventana. Fijamos un tema base conocido-bueno antes de
# inicializar GTK; setdefault() respeta un GTK_THEME que la persona ya haya
# puesto a mano.
os.environ.setdefault("GTK_THEME", "Adwaita")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from .. import __version__  # noqa: E402
from ..config import APP_ID  # noqa: E402


class WolfWheelApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window = None
        for name, cb, accel in (("quit", lambda *_: self.quit(), "<Ctrl>q"),
                                ("about", self._about, None),
                                ("help", self._help, "F1")):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
            if accel:
                self.set_accels_for_action(f"app.{name}", [accel])

    def do_activate(self):
        from .dashboard import MainWindow
        if not self.window:
            self.window = MainWindow(self)
        else:
            self.window.poll(force=True)   # p.ej. lo abrió el vigilante al conectar el iPod
        self.window.present()

    def _about(self, *_):
        kind = getattr(Adw, "AboutDialog", None) or Adw.AboutWindow
        about = kind(
            application_name="WOLFWHEEL",
            application_icon=APP_ID, version=__version__,
            comments="Sync Local Music to iPod 5G.\n"
                     "Lleva tu música a un iPod Video o Classic con el firmware original de Apple.\n"
                     "Usa libgpod, ffmpeg y mutagen.",
            license_type=Gtk.License.GPL_2_0, developer_name="WOLFWHEEL")
        if kind is Adw.AboutWindow:
            about.set_transient_for(self.window)
            about.present()
        else:
            about.present(self.window)

    def _help(self, *_):
        if self.window:
            self.window.show_help()


def main(argv=None):
    app = WolfWheelApp()
    return app.run(argv or sys.argv)
