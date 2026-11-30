"""Ventanas de Configuración, Formatos, Gestión de listas y Acerca de."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .. import __version__, convert, gpod  # noqa: E402
from ..config import BACKUP_DIR  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO_URL = "https://github.com/VictorJavierCoyacCoyac/WolfWheel"


def _new_dialog(parent, title):
    if hasattr(Adw, "PreferencesDialog"):
        dlg = Adw.PreferencesDialog(title=title)
        dlg.present_to = lambda: dlg.present(parent)
    else:  # libadwaita < 1.5
        dlg = Adw.PreferencesWindow(title=title, transient_for=parent, modal=True)
        dlg.present_to = dlg.present
    dlg.add_css_class("ww-dialog")
    return dlg


def _switch(group, settings, attr, title, subtitle, on_change=None):
    row = Adw.SwitchRow(title=title, subtitle=subtitle, active=getattr(settings, attr))

    def changed(r, _p):
        setattr(settings, attr, r.get_active())
        settings.save()
        if on_change:
            on_change()
    row.connect("notify::active", changed)
    group.add(row)
    return row


# ---------------------------------------------------------------------------
def settings_dialog(win):
    """Carpetas de música y opciones de sincronización."""
    st = win.settings
    dlg = _new_dialog(win, "Configuración")
    page = Adw.PreferencesPage(title="General", icon_name="emblem-system-symbolic")
    dlg.add(page)

    g = Adw.PreferencesGroup(title="Carpetas de música",
                             description="WOLFWHEEL lee la música de estas carpetas.")
    add = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["ww-flat"])
    add.set_child(Adw.ButtonContent(icon_name="folder-new-symbolic", label="Añadir"))
    g.set_header_suffix(add)
    page.add(g)
    rows = []

    def refresh():
        for r in rows:
            g.remove(r)
        rows.clear()
        if not st.folders:
            r = Adw.ActionRow(title="Aún no hay carpetas", subtitle="Pulsa «Añadir»")
            g.add(r)
            rows.append(r)
        for f in st.folders:
            r = Adw.ActionRow(title=GLib.markup_escape_text(os.path.basename(f) or f),
                              subtitle=GLib.markup_escape_text(f))
            r.add_prefix(Gtk.Image(icon_name="folder-music-symbolic"))
            b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                           css_classes=["ww-flat"], tooltip_text="Quitar carpeta")
            b.connect("clicked", lambda _b, path=f: remove(path))
            r.add_suffix(b)
            g.add(r)
            rows.append(r)

    def remove(path):
        st.folders = [x for x in st.folders if x != path]
        st.save()
        refresh()
        win.rescan_library()

    def pick(*_):
        fd = Gtk.FileDialog(title="Elige carpetas con música", modal=True)
        for cand in ("~/Música", "~/Music"):
            p = os.path.expanduser(cand)
            if os.path.isdir(p):
                fd.set_initial_folder(Gio.File.new_for_path(p))
                break

        def done(d, res):
            try:
                files = d.select_multiple_folders_finish(res)
            except GLib.Error:
                return
            changed = False
            for i in range(files.get_n_items()):
                p = files.get_item(i).get_path()
                if p and p not in st.folders:
                    st.folders.append(p)
                    changed = True
            if changed:
                st.save()
                refresh()
                win.rescan_library()
        fd.select_multiple_folders(win, None, done)

    add.connect("clicked", pick)
    refresh()

    g2 = Adw.PreferencesGroup(title="Sincronización")
    _switch(g2, st, "artwork", "Copiar portadas", "Usa la portada de la canción o cover.jpg")
    _switch(g2, st, "remove_missing", "Quitar del iPod lo que borré de mis carpetas",
            "Sólo afecta a canciones que copió WOLFWHEEL", win.refresh_queue)
    r_art = Adw.ActionRow(
        title="Actualizar portadas de lo que ya está en el iPod",
        subtitle="Pone la portada sin volver a copiar el audio (por si sincronizaste antes "
                 "de activar «Copiar portadas»)", activatable=True)
    r_art.add_suffix(Gtk.Image(icon_name="view-refresh-symbolic"))
    r_art.connect("activated", lambda *_: win.refresh_artwork())
    g2.add(r_art)
    page.add(g2)

    g_auto = Adw.PreferencesGroup(
        title="Al conectar el iPod",
        description="Un vigilante muy ligero queda en segundo plano (servicio de usuario de "
                    "systemd, sin permisos de administrador).")
    modes = [("off", "No hacer nada"), ("notify", "Avisar con una notificación"),
             ("open", "Abrir WOLFWHEEL")]
    auto = Adw.ComboRow(title="Qué hacer", model=Gtk.StringList.new([m[1] for m in modes]))
    ids = [m[0] for m in modes]
    auto.set_selected(ids.index(st.on_connect) if st.on_connect in ids else 0)
    subtitles = {"off": "Tendrás que abrir WOLFWHEEL tú", "notify":
                 "Aparece un aviso con el botón «Abrir WOLFWHEEL»",
                 "open": "La ventana se abre sola y monta el iPod"}
    auto.set_subtitle(subtitles[ids[auto.get_selected()]])

    def on_auto(*_):
        from .. import watch
        mode = ids[auto.get_selected()]
        auto.set_subtitle(subtitles[mode])
        if mode == st.on_connect:
            return
        st.on_connect = mode
        st.save()
        ok, msg = watch.set_enabled(mode != "off")
        win.log.add("OK" if ok else "E", f"Al conectar el iPod: {modes[auto.get_selected()][1]}. {msg}")
    auto.connect("notify::selected", on_auto)
    g_auto.add(auto)
    page.add(g_auto)

    g3 = Adw.PreferencesGroup(title="Seguridad")
    r = Adw.ActionRow(title="Respaldos de la base del iPod",
                      subtitle=GLib.markup_escape_text(str(BACKUP_DIR)), activatable=True)
    r.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
    r.connect("activated", lambda *_: win.open_folder(str(BACKUP_DIR)))
    g3.add(r)
    r2 = Adw.ActionRow(title="Elegir a mano dónde está montado el iPod",
                       subtitle="Por si no se detecta solo", activatable=True)
    r2.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
    r2.connect("activated", lambda *_: win.choose_manual_mount())
    g3.add(r2)
    page.add(g3)
    dlg.present_to()


# ---------------------------------------------------------------------------
def formats_dialog(win):
    """Reglas de transcodificación."""
    st = win.settings
    dlg = _new_dialog(win, "Formatos")
    page = Adw.PreferencesPage(title="Formatos", icon_name="audio-x-generic-symbolic")
    dlg.add(page)

    g = Adw.PreferencesGroup(
        title="Conversión",
        description="Lo que el iPod no reproduce (FLAC, OGG, Opus, WMA, APE, audio de más de "
                    "48 kHz o 24 bits) se convierte antes de copiarlo.")
    ids = [p.id for p in convert.PROFILES]
    combo = Adw.ComboRow(title="Convertir a",
                         model=Gtk.StringList.new([p.label for p in convert.PROFILES]))
    combo.set_selected(ids.index(st.profile) if st.profile in ids else 0)

    def on_sel(*_):
        p = convert.PROFILES[combo.get_selected()]
        combo.set_subtitle(p.description)
        st.profile = p.id
        st.save()
        win.refresh_queue()
    combo.connect("notify::selected", on_sel)
    on_sel()
    g.add(combo)
    _switch(g, st, "compress_lossless", "Comprimir también ALAC y WAV",
            "Ahorra espacio a cambio de perder la calidad sin pérdida", win.refresh_queue)
    page.add(g)

    g2 = Adw.PreferencesGroup(title="Reglas")
    rules = [
        ("MP3, AAC (.m4a)", "Se copian tal cual", "emblem-ok-symbolic"),
        ("Apple Lossless, WAV, AIFF (16 bits, ≤ 48 kHz)", "Se copian tal cual", "emblem-ok-symbolic"),
        ("FLAC, APE, WavPack", "Se convierten al formato elegido (ALAC si eliges sin pérdida)",
         "emblem-synchronizing-symbolic"),
        ("OGG, Opus, WMA", "Se convierten a AAC (no tiene sentido pasarlos a sin pérdida)",
         "emblem-synchronizing-symbolic"),
        ("Audio de 24 bits o más de 48 kHz", "Se baja a 16 bits / 44,1 kHz, lo máximo del iPod",
         "emblem-synchronizing-symbolic"),
    ]
    for title, sub, icon in rules:
        r = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=sub)
        r.add_prefix(Gtk.Image(icon_name=icon))
        g2.add(r)
    page.add(g2)
    if not convert.ffmpeg_available():
        g3 = Adw.PreferencesGroup()
        g3.add(Adw.ActionRow(title="Falta ffmpeg",
                             subtitle="Instálalo con: sudo pacman -S ffmpeg"))
        page.add(g3)
    dlg.present_to()


# ---------------------------------------------------------------------------
def identify_model_dialog(win):
    """Corrige el modelo cuando el iPod se muestra como «sin identificar»."""
    dlg = _new_dialog(win, "Identificar modelo")
    page = Adw.PreferencesPage(title="Modelo", icon_name="dialog-question-symbolic")
    dlg.add(page)

    g = Adw.PreferencesGroup(
        title="¿Qué modelo de iPod es?",
        description="WOLFWHEEL no pudo leer el modelo de tu iPod (su archivo SysInfo viene "
                    "vacío o incompleto). Sin esto se muestra «modelo sin identificar» y las "
                    "portadas no se graban bien, aunque parezca que sí. Elige el modelo que "
                    "coincida con la capacidad que ves en «DISPOSITIVO CONECTADO».")
    combo = Adw.ComboRow(title="Modelo",
                         model=Gtk.StringList.new([d for _, d in gpod.IPOD_MODELS]))
    g.add(combo)
    btn = Gtk.Button(label="Aplicar", css_classes=["ww-primary", "suggested-action"],
                     valign=Gtk.Align.CENTER)
    g.set_header_suffix(btn)
    page.add(g)

    def apply(*_):
        model_number = gpod.IPOD_MODELS[combo.get_selected()][0]
        btn.set_sensitive(False)

        def work():
            try:
                win.session.set_model(model_number)
                GLib.idle_add(after, None)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(after, str(e))

        def after(err):
            btn.set_sensitive(True)
            if err:
                win.log.add("E", f"No se pudo identificar el modelo: {err}")
                win._alert("No se pudo identificar el modelo", err)
                return False
            win._refresh_device()
            win.log.add("OK", f"Modelo identificado: {win.session.info['family_name']}.")
            win.toast("Modelo identificado correctamente")
            had_tracks = bool(win.session.ipod_tracks())
            dlg.close()
            if had_tracks:
                win._alert("Un paso más",
                          "Si ya tenías canciones en el iPod, sus portadas no se grabaron "
                          "bien antes de esta corrección. Ve a CONFIGURACIÓN → "
                          "Sincronización → «Actualizar portadas de lo que ya está en el "
                          "iPod» para corregirlas sin volver a copiar el audio.")
            return False
        threading.Thread(target=work, daemon=True).start()

    btn.connect("clicked", apply)
    dlg.present_to()


# ---------------------------------------------------------------------------
def playlists_dialog(win):
    """Opciones de listas y listas que hay en el iPod."""
    st = win.settings
    dlg = _new_dialog(win, "Gestión de listas")
    page = Adw.PreferencesPage(title="Listas", icon_name="view-list-symbolic")
    dlg.add(page)

    g = Adw.PreferencesGroup(title="Crear listas al sincronizar")
    _switch(g, st, "playlist_per_folder", "Una lista por cada carpeta de música",
            "Si eliges varias carpetas en Configuración, cada una será una lista")
    _switch(g, st, "import_m3u", "Copiar listas .m3u / .m3u8",
            "Las listas que tengas guardadas dentro de tus carpetas")
    page.add(g)

    g2 = Adw.PreferencesGroup(title="Listas en el iPod")
    page.add(g2)
    rows = []

    def refresh():
        for r in rows:
            g2.remove(r)
        rows.clear()
        if not win.session:
            r = Adw.ActionRow(title="Conecta el iPod para ver sus listas")
            g2.add(r)
            rows.append(r)
            return
        for pl in win.session.db.playlists():
            if pl.is_master:
                continue
            r = Adw.ActionRow(title=GLib.markup_escape_text(pl.name or "(sin nombre)"),
                              subtitle=f"{len(pl)} canciones" + (" · especial" if pl.is_special else ""))
            r.add_prefix(Gtk.Image(icon_name="view-list-symbolic"))
            if not pl.is_special:
                b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                               css_classes=["ww-flat"], tooltip_text="Borrar lista (no borra canciones)")
                b.connect("clicked", lambda _b, p=pl: delete(p))
                r.add_suffix(b)
            g2.add(r)
            rows.append(r)

    def delete(pl):
        name = pl.name
        try:
            win.session.delete_playlist(pl)
            win.log.add("OK", f"Lista «{name}» borrada del iPod")
        except Exception as e:  # noqa: BLE001
            win.log.add("E", f"No se pudo borrar la lista: {e}")
        refresh()

    refresh()
    dlg.present_to()


# ---------------------------------------------------------------------------
def about_dialog(win):
    """'Acerca de' propio de WOLFWHEEL (reemplaza el Adw.AboutDialog genérico,
    que no comparte el tema oscuro/CSS del resto de la app)."""
    dlg = _new_dialog(win, "Acerca de")

    page = Adw.PreferencesPage()
    dlg.add(page)

    header = Adw.PreferencesGroup()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER,
                  margin_top=8, margin_bottom=4)
    pic = Gtk.Picture.new_for_filename(str(HERE / "assets" / "wolf.svg"))
    pic.set_size_request(72, 72)
    pic.set_can_shrink(True)
    box.append(pic)
    name = Gtk.Label(label="WOLFWHEEL", css_classes=["ww-device-name"])
    box.append(name)
    ver = Gtk.Label(label=f"v{__version__}", css_classes=["ww-badge"])
    box.append(ver)
    desc = Gtk.Label(label="Lleva tu música a un iPod Video 5G o Classic con el firmware "
                           "original de Apple.", css_classes=["ww-dim", "ww-small"],
                     wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=42)
    box.append(desc)
    header.add(box)
    page.add(header)

    details = Adw.PreferencesGroup(title="Detalles")
    details.add(Adw.ActionRow(title="Versión", subtitle=__version__))
    details.add(Adw.ActionRow(title="Librerías", subtitle="libgpod, ffmpeg, mutagen"))
    src = Adw.ActionRow(title="Código fuente", subtitle=REPO_URL.removeprefix("https://"),
                        activatable=True)
    src.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
    src.connect("activated", lambda *_: Gtk.UriLauncher.new(REPO_URL).launch(win, None, None, None))
    details.add(src)
    page.add(details)

    legal = Adw.PreferencesGroup(title="Legal")
    lic = Adw.ExpanderRow(title="Licencia", subtitle="GNU General Public License v2.0")
    note = Gtk.Label(
        label="WOLFWHEEL es software libre: puedes redistribuirlo y/o modificarlo bajo los "
              "términos de la GPL v2 publicada por la Free Software Foundation.\n\nSe distribuye "
              "con la esperanza de que sea útil, pero SIN GARANTÍA DE NINGÚN TIPO, ni siquiera la "
              "garantía implícita de COMERCIALIZACIÓN o IDONEIDAD PARA UN PROPÓSITO PARTICULAR.",
        wrap=True, margin_start=12, margin_end=12, margin_top=6, margin_bottom=10, xalign=0)
    lic.add_row(note)
    legal.add(lic)
    page.add(legal)

    dlg.present_to()
