"""Ventana principal de WOLFWHEEL (dashboard)."""
from __future__ import annotations

import os
import threading
import traceback
from collections import Counter
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .. import __version__, convert, device, sync  # noqa: E402
from ..config import APP_ID, Settings  # noqa: E402
from . import dialogs  # noqa: E402
from .widgets import (STATUS_TEXT, ActivityLog, IpodArt, LibRow, MiniToggle, QueueItem,  # noqa: E402
                      QueueRow)

HERE = Path(__file__).resolve().parent
CATEGORIES = (("artist", "Artistas"), ("album", "Álbumes"), ("genre", "Géneros"),
             ("folder", "Carpetas"))


def _label(text="", *classes, **kw):
    lbl = Gtk.Label(label=text, xalign=kw.pop("xalign", 0), **kw)
    for c in classes:
        lbl.add_css_class(c)
    return lbl


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="WOLFWHEEL", default_width=940,
                         default_height=600)
        self.set_size_request(760, 500)
        self.add_css_class("wolfwheel")
        style_mgr = Adw.StyleManager.get_default()
        style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        if hasattr(style_mgr, "set_accent_color") and hasattr(Adw, "AccentColor"):
            style_mgr.set_accent_color(Adw.AccentColor.BLUE)
        # El tema GTK del propio sistema (p. ej. el que genera HyDE a partir
        # del fondo de pantalla) se carga a prioridad USER, por encima de
        # APPLICATION — gana siempre, sin importar la especificidad del
        # selector. WOLFWHEEL tiene su propio tema fijo "a propósito" (no
        # debe seguir los colores del escritorio), así que hay que cargarlo
        # por encima también, o reglas genéricas como "button { ... }" del
        # tema del sistema le ganan a button.ww-primary y se ve todo pálido.
        prov = Gtk.CssProvider()
        prov.load_from_path(str(HERE / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        if (Gtk.get_major_version(), Gtk.get_minor_version()) >= (4, 16):
            pv = Gtk.CssProvider()
            pv.load_from_path(str(HERE / "style-vars.css"))
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), pv,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)

        self.settings = Settings.load()
        self.excluded = set(self.settings.excluded)
        self.session: sync.Session | None = None
        self.mount: device.IPodMount | None = None
        self.scan = None
        self.statuses: dict[str, str] = {}
        self.busy = False
        self.mode = "library"            # o "ipod"
        self.filter_kind = None
        self.filter_value = None
        self.queue_map: dict[str, QueueItem] = {}
        self._mount_tried: set[str] = set()
        self._last_scan_key = None
        self._queue_timer = 0
        self._save_timer = 0
        self._bulk = False
        self._player = None
        self._playing_item = None

        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        frame = Gtk.Box(css_classes=["ww-frame"])
        self.toasts.set_child(frame)
        surface = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                          css_classes=["ww-surface"])
        frame.append(surface)
        surface.append(self._build_header())

        grid = Gtk.Grid(row_spacing=6, column_spacing=8, column_homogeneous=True,
                        css_classes=["ww-body"], vexpand=True)
        surface.append(grid)
        grid.attach(self._build_device(), 0, 0, 9, 1)
        grid.attach(self._build_queue(), 9, 0, 11, 1)
        grid.attach(self._build_library(), 0, 1, 20, 1)
        grid.attach(self._build_log(), 0, 2, 20, 1)

        self.connect("close-request", self._on_close)
        self._set_device_empty()
        self.log.add("I", f"WOLFWHEEL {__version__} listo. Conecta tu iPod por USB.")
        self.rescan_library()
        self.poll()
        GLib.timeout_add_seconds(2, self._poll_tick)

    # =====================================================================
    # Construcción
    # =====================================================================
    def _build_header(self):
        # Adw.HeaderBar trae su propio relleno interno que el CSS no logra
        # reducir más allá de cierto punto; con Gtk.WindowHandle controlamos
        # el alto por completo (sigue permitiendo arrastrar/mover la ventana)
        # y queda del mismo tamaño que el título de un panel normal.
        box = Gtk.Box(spacing=5, css_classes=["ww-header"])
        icon = Gtk.Image(icon_name="multimedia-player-symbolic", css_classes=["ww-title-icon"])
        icon.set_pixel_size(10)
        box.append(icon)
        self.title_label = _label("WOLFWHEEL - Sync Local Music to iPod 5G", "ww-title")
        box.append(self.title_label)
        box.append(Gtk.Box(hexpand=True))
        # Gtk.Button trae el mismo piso de ~38px de alto que ya vimos en los
        # botones de la biblioteca (no lo baja ningún CSS); por eso el logo
        # va en una caja con gesto de click, igual que el botón de refrescar.
        logo = Gtk.Box(css_classes=["ww-iconbtn"], valign=Gtk.Align.CENTER,
                       tooltip_text="Acerca de WOLFWHEEL")
        # Gtk.Picture pide llenar todo el espacio disponible porque el SVG no
        # trae tamaño intrínseco (set_size_request sólo pone un mínimo, no
        # un tope); con Gtk.Image y pixel_size sí queda fijo de verdad.
        pic = Gtk.Image.new_from_file(str(HERE / "assets" / "wolf.svg"))
        pic.set_pixel_size(14)
        logo.append(pic)
        logo_gc = Gtk.GestureClick()
        logo_gc.connect("released", lambda *_: self.get_application().activate_action("about"))
        logo.add_controller(logo_gc)
        box.append(logo)
        return Gtk.WindowHandle(child=box)

    def _panel(self, title):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ww-panel"])
        head = Gtk.Box(spacing=8)
        head.append(_label(title, "ww-panel-title"))
        panel.append(head)
        return panel, head

    def _build_device(self):
        panel, head = self._panel("DISPOSITIVO CONECTADO")
        # Sin vexpand: este panel solo necesita su tamaño natural. Si compite
        # por el espacio sobrante con la biblioteca (que sí lo necesita para
        # mostrar más de un par de canciones), se lo gana a la mitad.
        row = Gtk.Box(spacing=14)
        panel.append(row)
        self.art = IpodArt(70, 100)
        row.append(self.art)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True,
                       valign=Gtk.Align.CENTER)
        row.append(info)
        self.dev_name = _label("", "ww-device-name", ellipsize=Pango.EllipsizeMode.END)
        self.dev_gen = _label("", "ww-dim", "ww-small", ellipsize=Pango.EllipsizeMode.END)
        self.dev_batt = Gtk.Box(spacing=8, visible=False)
        self.dev_batt.append(Gtk.Image(icon_name="battery-good-symbolic"))
        self.dev_batt_lbl = _label("", "ww-device-line")
        self.dev_batt.append(self.dev_batt_lbl)
        self.dev_storage = _label("", "ww-device-line")
        self.dev_bar = Gtk.ProgressBar(css_classes=["ww-storage"], margin_top=2, margin_bottom=2)
        self.dev_fw = _label("", "ww-device-line")
        self.dev_msg = _label("", "ww-small", wrap=True, max_width_chars=38)
        for w in (self.dev_name, self.dev_gen, self.dev_batt, self.dev_storage, self.dev_bar,
                  self.dev_fw, self.dev_msg):
            info.append(w)
        acts = Gtk.Box(spacing=6, margin_top=4)
        self.btn_prepare = Gtk.Button(label="Preparar iPod", css_classes=["ww-tool"], visible=False,
                                      tooltip_text="Lee el identificador del iPod Classic (una vez)")
        self.btn_prepare.connect("clicked", lambda *_: self.prepare_hash())
        self.btn_find = Gtk.Button(label="Buscar iPod", css_classes=["ww-tool"])
        self.btn_find.connect("clicked", lambda *_: self.poll(force=True))
        self.btn_eject = Gtk.Button(css_classes=["ww-tool"], tooltip_text="Expulsar con seguridad")
        self.btn_eject.set_child(Adw.ButtonContent(icon_name="media-eject-symbolic", label="Expulsar"))
        self.btn_eject.connect("clicked", lambda *_: self.eject())
        self.btn_wipe = Gtk.Button(css_classes=["ww-tool"], visible=False,
                                   tooltip_text="Borra TODAS las canciones del iPod")
        self.btn_wipe.set_child(Adw.ButtonContent(icon_name="user-trash-symbolic", label="Vaciar iPod"))
        self.btn_wipe.connect("clicked", lambda *_: self.confirm_wipe())
        self.btn_identify = Gtk.Button(label="Identificar modelo", css_classes=["ww-tool"],
                                       visible=False,
                                       tooltip_text="El iPod no se reconoce; identifícalo a mano")
        self.btn_identify.connect("clicked", lambda *_: dialogs.identify_model_dialog(self))
        for b in (self.btn_prepare, self.btn_find, self.btn_eject, self.btn_wipe,
                  self.btn_identify):
            acts.append(b)
        info.append(acts)
        return panel

    def _build_queue(self):
        panel, head = self._panel("COLA DE SINCRONIZACIÓN")
        head.append(Gtk.Box(hexpand=True))
        self.q_count = _label("", "ww-dim", "ww-small")
        head.append(self.q_count)

        self.queue_store = Gio.ListStore(item_type=QueueItem)
        fac = Gtk.SignalListItemFactory()
        fac.connect("setup", lambda _f, li: li.set_child(QueueRow(self.toggle_preview)))
        fac.connect("bind", lambda _f, li: li.get_child().bind(li.get_item()))
        fac.connect("unbind", lambda _f, li: li.get_child().unbind())
        self.queue_view = Gtk.ListView(model=Gtk.NoSelection(model=self.queue_store), factory=fac,
                                       css_classes=["ww-queue"])
        self.q_stack = Gtk.Stack()  # sin vexpand: ver nota en _build_device
        self.q_stack.add_named(Gtk.ScrolledWindow(child=self.queue_view, min_content_height=60,
                                                  hscrollbar_policy=Gtk.PolicyType.NEVER), "list")
        self.q_empty = _label("", "ww-placeholder", xalign=0.5, wrap=True,
                              justify=Gtk.Justification.CENTER)
        self.q_stack.add_named(self.q_empty, "empty")
        panel.append(self.q_stack)
        self.q_summary = _label("", "ww-dim", "ww-small", ellipsize=Pango.EllipsizeMode.END)
        panel.append(self.q_summary)
        self.sync_btn = Gtk.Button(label="INICIAR SINCRONIZACIÓN", css_classes=["ww-primary"])
        self.sync_btn.connect("clicked", lambda *_: self.on_sync_clicked())
        panel.append(self.sync_btn)
        return panel

    def _build_library(self):
        panel, head = self._panel("BIBLIOTECA LOCAL / MÚSICA")
        panel.set_vexpand(True)
        self.lib_sub = _label("", "ww-dim", "ww-small")
        head.append(self.lib_sub)
        head.append(Gtk.Box(hexpand=True))
        search_wrap = Gtk.Box(spacing=4, css_classes=["ww-search2"], valign=Gtk.Align.CENTER)
        icon = Gtk.Image(icon_name="system-search-symbolic", css_classes=["ww-dim"])
        icon.set_pixel_size(10)
        search_wrap.append(icon)
        self.search = Gtk.Text(placeholder_text="Buscar…")
        self.search.set_size_request(150, -1)
        self.search.connect("changed", lambda *_: self._refilter())
        search_wrap.append(self.search)
        self.search_wrap = search_wrap
        head.append(search_wrap)
        self.sel_all = MiniToggle("Todas", css_classes=["ww-select-all"],
                                  tooltip_text="Marcar o desmarcar todas las de la vista")
        self.sel_all.connect("toggled", self._on_select_all)
        head.append(self.sel_all)
        self.btn_remove = Gtk.Button(label="Quitar del iPod", css_classes=["ww-tool"], visible=False,
                                     valign=Gtk.Align.CENTER)
        self.btn_remove.set_size_request(-1, 14)
        self.btn_remove.connect("clicked", lambda *_: self.confirm_remove())
        head.append(self.btn_remove)
        rb = Gtk.Box(css_classes=["ww-iconbtn"], valign=Gtk.Align.CENTER,
                     tooltip_text="Volver a leer las carpetas")
        rb.append(Gtk.Image(icon_name="view-refresh-symbolic"))
        rb_gc = Gtk.GestureClick()
        rb_gc.connect("released", lambda *_: self.rescan_library())
        rb.add_controller(rb_gc)
        head.append(rb)

        body = Gtk.Box(spacing=8, vexpand=True)
        panel.append(body)
        self.sidebar = Gtk.ListBox(css_classes=["ww-sidebar"],
                                   selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.connect("row-activated", self._on_sidebar)
        body.append(Gtk.ScrolledWindow(child=self.sidebar, width_request=160,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        body.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        self.lib_store = Gio.ListStore(item_type=LibRow)
        self.lib_filter = Gtk.CustomFilter.new(self._lib_match)
        filtered = Gtk.FilterListModel(model=self.lib_store, filter=self.lib_filter)
        sorted_model = Gtk.SortListModel(model=filtered)
        self.lib_view_model = sorted_model
        self.table = Gtk.ColumnView(model=Gtk.SingleSelection(model=sorted_model, autoselect=False,
                                                              can_unselect=True),
                                    css_classes=["ww-table"], reorderable=False,
                                    show_column_separators=False)
        sorted_model.set_sorter(self.table.get_sorter())
        self._add_check_column()
        self._add_text_column("Título", "title", expand=True)
        self._add_text_column("Artista", "artist", expand=True)
        self._add_text_column("Álbum", "album", expand=True)
        self._add_status_column()
        self._add_size_column()

        self.content_stack = Gtk.Stack(hexpand=True)
        self.content_stack.add_named(
            Gtk.ScrolledWindow(child=self.table, hexpand=True, vexpand=True,
                              min_content_height=170), "table")
        self.folder_list = Gtk.ListBox(css_classes=["ww-sidebar", "ww-folderlist"],
                                       selection_mode=Gtk.SelectionMode.NONE)
        self.content_stack.add_named(
            Gtk.ScrolledWindow(child=self.folder_list, min_content_height=120), "folders")
        body.append(self.content_stack)
        self._build_sidebar({})
        return panel

    def _build_log(self):
        panel, head = self._panel("REGISTRO DE ACTIVIDAD Y AJUSTES")
        self.log = ActivityLog()
        self.log.set_size_request(-1, 110)
        panel.append(self.log)
        bar = Gtk.Box(spacing=10, halign=Gtk.Align.FILL)
        for label, icon, tip, cb in (
                ("CONFIGURACIÓN", "emblem-system-symbolic", "Carpetas y opciones",
                 lambda: dialogs.settings_dialog(self)),
                ("FORMATOS", "audio-x-generic-symbolic",
                 "Reglas de transcodificación FLAC a ALAC / AAC", lambda: dialogs.formats_dialog(self)),
                ("GESTIÓN DE LISTAS", "view-list-symbolic", "Listas de reproducción",
                 lambda: dialogs.playlists_dialog(self))):
            b = Gtk.Button(css_classes=["ww-tool"], tooltip_text=tip)
            b.set_child(Adw.ButtonContent(icon_name=icon, label=label))
            b.connect("clicked", lambda _b, f=cb: f())
            bar.append(b)
        bar.append(Gtk.Box(hexpand=True))
        hb = Gtk.Button(icon_name="help-about-symbolic", css_classes=["ww-flat"], tooltip_text="Ayuda")
        hb.connect("clicked", lambda *_: self.show_help())
        bar.append(hb)
        panel.append(bar)
        return panel

    # ---------- columnas de la tabla ----------
    @staticmethod
    def _make_check(active=False):
        cb = Gtk.ToggleButton(css_classes=["ww-check2"], active=active, valign=Gtk.Align.CENTER,
                              halign=Gtk.Align.CENTER)
        cb.set_child(Gtk.Image(icon_name="object-select-symbolic"))
        return cb

    def _add_check_column(self):
        fac = Gtk.SignalListItemFactory()

        def setup(_f, li):
            cb = self._make_check()
            cb._hid = cb.connect("toggled", self._on_row_check)
            cb.item = None
            li.set_child(cb)

        def bind(_f, li):
            cb, item = li.get_child(), li.get_item()
            cb.item = item
            cb.handler_block(cb._hid)
            cb.set_active(item.selected)
            cb.handler_unblock(cb._hid)
            cb._nid = item.connect("notify::selected", lambda it, _p, c=cb: self._sync_check(c, it))

        def unbind(_f, li):
            cb = li.get_child()
            if cb.item is not None and getattr(cb, "_nid", 0):
                cb.item.disconnect(cb._nid)
            cb._nid = 0
            cb.item = None

        fac.connect("setup", setup)
        fac.connect("bind", bind)
        fac.connect("unbind", unbind)
        col = Gtk.ColumnViewColumn(title="", factory=fac, fixed_width=40)
        self.table.append_column(col)

    @staticmethod
    def _sync_check(cb, item):
        if cb.get_active() != item.selected:
            cb.handler_block(cb._hid)
            cb.set_active(item.selected)
            cb.handler_unblock(cb._hid)

    def _add_text_column(self, title, prop, expand=False):
        fac = Gtk.SignalListItemFactory()
        fac.connect("setup", lambda _f, li: li.set_child(
            _label("", ellipsize=Pango.EllipsizeMode.END)))
        fac.connect("bind", lambda _f, li: li.get_child().set_label(li.get_item().get_property(prop)))
        col = Gtk.ColumnViewColumn(title=title, factory=fac, expand=expand, resizable=True)
        col.set_sorter(Gtk.StringSorter(expression=Gtk.PropertyExpression.new(LibRow, None, prop),
                                        ignore_case=True))
        self.table.append_column(col)

    def _add_status_column(self):
        fac = Gtk.SignalListItemFactory()

        def paint(lbl, item):
            for k in STATUS_TEXT:
                lbl.remove_css_class(f"ww-status-{k}")
            lbl.add_css_class(f"ww-status-{item.status}")
            lbl.set_label(STATUS_TEXT.get(item.status, item.status))

        def bind(_f, li):
            lbl, item = li.get_child(), li.get_item()
            paint(lbl, item)
            lbl._nid = item.connect("notify::status", lambda it, _p, l=lbl: paint(l, it))
            lbl._item = item

        def unbind(_f, li):
            lbl = li.get_child()
            if getattr(lbl, "_item", None) is not None:
                lbl._item.disconnect(lbl._nid)
            lbl._item = None

        fac.connect("setup", lambda _f, li: li.set_child(_label("")))
        fac.connect("bind", bind)
        fac.connect("unbind", unbind)
        self.table.append_column(Gtk.ColumnViewColumn(title="Estado", factory=fac, fixed_width=120))

    def _add_size_column(self):
        fac = Gtk.SignalListItemFactory()
        fac.connect("setup", lambda _f, li: li.set_child(_label("", "ww-dim", xalign=1)))
        fac.connect("bind", lambda _f, li: li.get_child().set_label(f"{li.get_item().size_mb:.2f}"))
        col = Gtk.ColumnViewColumn(title="Tamaño (MB)", factory=fac, fixed_width=110)
        col.set_sorter(Gtk.NumericSorter(expression=Gtk.PropertyExpression.new(LibRow, None, "size_mb")))
        self.table.append_column(col)

    # =====================================================================
    # Barra lateral y filtros
    # =====================================================================
    def _side_row(self, text, icon=None, count=None, child=False, kind=None, value=None):
        row = Gtk.ListBoxRow()
        box = Gtk.Box(spacing=8)
        if icon:
            box.append(Gtk.Image(icon_name=icon, css_classes=["ww-folder"]))
        box.append(_label(text, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
        if count is not None:
            box.append(_label(str(count), "ww-count"))
        row.set_child(box)
        if child:
            row.add_css_class("ww-child")
            row.set_visible(False)
        row.kind, row.value, row.is_child = kind, value, child
        return row

    def _build_sidebar(self, groups: dict):
        while (r := self.sidebar.get_row_at_index(0)) is not None:
            self.sidebar.remove(r)
        self.side_children: dict[str, list] = {}
        self.folder_groups = groups.get("folder", {})
        for kind, title in CATEGORIES:
            head = self._side_row(title, "folder-symbolic", kind=kind)
            head.expanded = False
            self.sidebar.append(head)
            kids = []
            if kind != "folder":
                for value, n in sorted(groups.get(kind, {}).items(), key=lambda kv: kv[0].lower()):
                    r = self._side_row(value or "(desconocido)", count=n, child=True, kind=kind,
                                       value=value)
                    self.sidebar.append(r)
                    kids.append(r)
            self.side_children[kind] = kids
        self.side_ipod = self._side_row("En el iPod", "multimedia-player-symbolic", kind="ipod")
        self.sidebar.append(self.side_ipod)
        self.sidebar.select_row(self.sidebar.get_row_at_index(0))

    def _on_sidebar(self, _lb, row):
        if row.kind == "folder" and not row.is_child:
            self._set_mode("folders")
            self.filter_kind = self.filter_value = None
            self.search_wrap.set_visible(False)
            self.sel_all.set_visible(False)
            self.content_stack.set_visible_child_name("folders")
            self._refresh_folder_browser()
            return
        self.search_wrap.set_visible(True)
        self.sel_all.set_visible(True)
        self.content_stack.set_visible_child_name("table")
        if row.kind == "ipod":
            self._set_mode("ipod")
            self.filter_kind = self.filter_value = None
        elif not row.is_child:
            row.expanded = not getattr(row, "expanded", False)
            for kid in self.side_children.get(row.kind, []):
                kid.set_visible(row.expanded)
            self._set_mode("library")
            self.filter_kind, self.filter_value = None, None
        else:
            self._set_mode("library")
            self.filter_kind, self.filter_value = row.kind, row.value
        self._refilter()

    def _refresh_folder_browser(self):
        while (r := self.folder_list.get_row_at_index(0)) is not None:
            self.folder_list.remove(r)
        if not self.scan:
            return
        by_folder: dict[str, list] = {}
        for s in self.scan.songs:
            key = os.path.relpath(os.path.dirname(s.path), s.folder_root)
            by_folder.setdefault(key, []).append(s)
        for key in sorted(by_folder, key=str.lower):
            songs = by_folder[key]
            paths = [s.path for s in songs]
            included = sum(1 for p in paths if p not in self.excluded)
            row = Gtk.ListBoxRow(activatable=False, selectable=False, css_classes=["ww-child"])
            box = Gtk.Box(spacing=8)
            chk = self._make_check(included == len(paths))
            count_lbl = _label(f"{included}/{len(paths)}", "ww-count")

            def on_toggle(btn, paths=paths, count_lbl=count_lbl):
                on_ = btn.get_active()
                for p in paths:
                    if on_:
                        self.excluded.discard(p)
                    else:
                        self.excluded.add(p)
                count_lbl.set_label(f"{len(paths) if on_ else 0}/{len(paths)}")
                self._schedule_save()
                self._paint_statuses_for(paths)
                self.refresh_queue()
            chk.connect("toggled", on_toggle)
            box.append(chk)
            box.append(Gtk.Image(icon_name="folder-symbolic", css_classes=["ww-folder"]))
            box.append(_label(key, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            box.append(count_lbl)
            row.set_child(box)
            self.folder_list.append(row)

    def _paint_statuses_for(self, paths):
        wanted = set(paths)
        for r in self.lib_store:
            if r.path in wanted:
                self._paint_status(r)

    def _lib_match(self, item):
        if self.filter_kind and item.song is not None:
            s = item.song
            if self.filter_kind == "artist" and self.filter_value not in (s.albumartist or s.artist,
                                                                         s.artist):
                return False
            if self.filter_kind == "album" and s.album != self.filter_value:
                return False
            if self.filter_kind == "genre" and s.genre != self.filter_value:
                return False
            if self.filter_kind == "folder" and os.path.relpath(
                    os.path.dirname(s.path), s.folder_root) != self.filter_value:
                return False
        q = self.search.get_text().strip().lower()
        return not q or all(w in item.search for w in q.split())

    def _refilter(self):
        self.lib_filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_select_all()

    def _set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self.btn_remove.set_visible(mode == "ipod")
        if mode == "ipod":
            self._fill_ipod_rows()
        elif mode == "library":
            self._fill_library_rows()

    def _visible_rows(self):
        m = self.lib_view_model
        return [m.get_item(i) for i in range(m.get_n_items())]

    def _update_select_all(self):
        rows = self._visible_rows()
        self._bulk = True
        self.sel_all.set_active(bool(rows) and all(r.selected for r in rows))
        self._bulk = False
        if self.mode == "ipod":
            n = sum(1 for r in self.lib_store if r.selected) if hasattr(self.lib_store, "__iter__") else 0
            self.btn_remove.set_label(f"Quitar del iPod ({n})" if n else "Quitar del iPod")
            self.btn_remove.set_sensitive(n > 0)

    # =====================================================================
    # Casillas
    # =====================================================================
    def _on_row_check(self, cb):
        item = cb.item
        if item is None:
            return
        item.selected = cb.get_active()
        self._after_selection([item])

    def _on_select_all(self, cb):
        if self._bulk:
            return
        rows = self._visible_rows()
        on = cb.get_active()
        for r in rows:
            r.selected = on
        self._after_selection(rows)

    def _after_selection(self, rows):
        if self.mode == "library":
            for r in rows:
                if r.path is None:
                    continue
                if r.selected:
                    self.excluded.discard(r.path)
                else:
                    self.excluded.add(r.path)
                self._paint_status(r)
            self._schedule_save()
            self.refresh_queue()
        self._update_select_all()

    def _schedule_save(self):
        if self._save_timer:
            GLib.source_remove(self._save_timer)

        def save():
            self._save_timer = 0
            self.settings.excluded = sorted(self.excluded)
            self.settings.save()
            return False
        self._save_timer = GLib.timeout_add(800, save)

    # =====================================================================
    # Biblioteca local
    # =====================================================================
    def rescan_library(self):
        folders = [f for f in self.settings.folders if os.path.isdir(f)]
        if not folders:
            self.scan = None
            self.lib_sub.set_label("· sin carpetas")
            self.log.add("W", "No hay carpetas de música. Añádelas en CONFIGURACIÓN.")
            self._fill_library_rows()
            self.refresh_queue()
            return
        self.lib_sub.set_label("· leyendo…")
        self.log.add("I", f"Analizando {len(folders)} carpeta(s) de música…")

        def progress(_phase, frac, _text):
            GLib.idle_add(lambda: (self.lib_sub.set_label(f"· leyendo {frac * 100:.0f} %"), False)[1])

        def work():
            try:
                res = sync.scan_library(self.settings, progress)
                GLib.idle_add(self._library_ready, res)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self.log.add("E", f"No se pudo leer la biblioteca: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _library_ready(self, res):
        self.scan = res
        songs = res.songs
        self.log.add("I", f"Analizadas {len(songs)} pistas en {len(self.settings.folders)} carpeta(s).")
        if res.skipped:
            self.log.add("W", f"{len(res.skipped)} archivos no se pudieron leer y se omitirán.")
        conv = [s for s in songs if convert.needs_conversion(s, self.settings.compress_lossless)]
        if conv:
            kinds = ", ".join(sorted({s.ext for s in conv}))
            prof = convert.PROFILE_BY_ID.get(self.settings.profile, convert.PROFILES[0])
            self.log.add("W", f"{len(conv)} archivos no compatibles con el iPod ({kinds}) "
                              f"→ se convertirán a {prof.label}")
        groups = {"artist": Counter(s.albumartist or s.artist for s in songs),
                  "album": Counter(s.album for s in songs),
                  "genre": Counter(s.genre for s in songs if s.genre),
                  "folder": Counter(os.path.relpath(os.path.dirname(s.path), s.folder_root)
                                    for s in songs)}
        self._build_sidebar(groups)
        self.lib_sub.set_label(f"· {len(songs)} canciones")
        self._apply_statuses()
        if self.mode == "library":
            self._fill_library_rows()
        self.refresh_queue()
        return False

    def _apply_statuses(self):
        if self.session and self.scan:
            try:
                self.statuses = self.session.statuses(self.scan.songs)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                self.statuses = {}
        else:
            self.statuses = {}
        if self.mode == "library":
            for r in self.lib_store:
                self._paint_status(r)

    def _paint_status(self, r: LibRow):
        st = self.statuses.get(r.path, "none")
        if st in ("pending", "changed") and not r.selected:
            st = "skipped"
        if r.status != st:
            r.status = st

    def _fill_library_rows(self):
        rows = []
        for s in (self.scan.songs if self.scan else []):
            r = LibRow(s.title, s.artist, s.album, s.genre, s.size, path=s.path, song=s)
            r.selected = s.path not in self.excluded
            self._paint_status(r)
            rows.append(r)
        self.lib_store.splice(0, self.lib_store.get_n_items(), rows)
        self._update_select_all()

    def _fill_ipod_rows(self):
        rows = []
        if self.session:
            for d in self.session.ipod_tracks():
                r = LibRow(d["title"], d["artist"], d["album"], d["genre"], d["size"], dbid=d["dbid"])
                r.selected = False
                r.status = "ipod"
                rows.append(r)
        self.lib_store.splice(0, self.lib_store.get_n_items(), rows)
        self._update_select_all()

    # =====================================================================
    # Cola
    # =====================================================================
    def refresh_queue(self):
        if self.busy:
            return
        if self._queue_timer:
            GLib.source_remove(self._queue_timer)
        self._queue_timer = GLib.timeout_add(200, self._rebuild_queue)

    def _rebuild_queue(self):
        self._queue_timer = 0
        self.stop_preview()
        items = []
        if self.session and self.scan:
            prof_id = self.settings.profile
            for s in self.scan.songs:
                if s.path in self.excluded or self.statuses.get(s.path) not in ("pending", "changed"):
                    continue
                conv = convert.needs_conversion(s, self.settings.compress_lossless)
                if conv:
                    p = convert.effective_profile(s, prof_id)
                    badge = f"{s.ext}→{'ALAC' if p.codec == 'alac' else p.codec.upper()}"
                else:
                    badge = s.ext
                items.append(QueueItem(s, badge, conv))
        self.queue_store.splice(0, self.queue_store.get_n_items(), items)
        self.queue_map = {it.path: it for it in items}
        n = len(items)
        if not self.session:
            self.q_empty.set_label("Conecta tu iPod para ver qué se va a copiar.")
        elif self.scan is None:
            self.q_empty.set_label("Leyendo tu música…")
        else:
            self.q_empty.set_label("✓ Todo lo marcado ya está en el iPod.")
        if self.session and self.scan is not None:
            self.q_empty.add_css_class("ww-ok")
        else:
            self.q_empty.remove_css_class("ww-ok")
        self.q_stack.set_visible_child_name("list" if n else "empty")
        if n:
            prof = convert.PROFILE_BY_ID.get(self.settings.profile, convert.PROFILES[0])
            est = sum(convert.estimate_size(it.song, convert.effective_profile(it.song, prof.id))
                      if it.converting else it.song.size for it in items)
            nconv = sum(1 for it in items if it.converting)
            txt = f"{n} canciones · ~{device.format_bytes(est)}"
            if nconv:
                txt += f" · {nconv} se convertirán"
            self.q_summary.set_label(txt)
            self.q_count.set_label(f"{n} en cola")
        else:
            self.q_summary.set_label("")
            self.q_count.set_label("")
        self.sync_btn.set_sensitive(self.session is not None and self.scan is not None)
        return False

    # ---------- escuchar una canción ----------
    def toggle_preview(self, item: QueueItem):
        if self._playing_item is item:
            self.stop_preview()
            return
        self.stop_preview()
        try:
            media = Gtk.MediaFile.new_for_filename(item.path)
            media.connect("notify::ended", lambda m, _p: m.get_ended() and self.stop_preview())
            media.play()
        except Exception as e:  # noqa: BLE001
            self.log.add("W", f"No se pudo reproducir la vista previa: {e}")
            return
        self._player, self._playing_item = media, item
        item.playing = True

    def stop_preview(self):
        if self._player:
            self._player.pause()
            self._player = None
        if self._playing_item:
            self._playing_item.playing = False
            self._playing_item = None

    # =====================================================================
    # Dispositivo
    # =====================================================================
    def _poll_tick(self):
        if not self.busy:
            self.poll()
        return True

    def poll(self, force=False):
        scan = device.scan(self.settings.extra_mounts)
        key = (tuple(m.mountpoint for m in scan.mounted), tuple(u.device for u in scan.unmounted))
        if key == self._last_scan_key and not force:
            return
        self._last_scan_key = key
        if self.mount and not any(m.mountpoint == self.mount.mountpoint for m in scan.mounted):
            self.log.add("W", "El iPod se desconectó.")
            self._drop_session()
            self._set_device_empty()
        if self.session:
            return
        if scan.mounted:
            self.open_ipod(scan.mounted[0])
            return
        for u in scan.unmounted:
            if u.device not in self._mount_tried or force:
                self._mount_tried.add(u.device)
                self._auto_mount(u)
                return
        if scan.unmounted:
            self._set_device_problem("iPod sin montar",
                                     "Se detectó el iPod pero no se pudo montar. Instala udisks2 "
                                     "y un agente de polkit.")
        elif force:
            self.log.add("I", "No se encontró ningún iPod conectado.")

    def _auto_mount(self, u):
        self.log.add("I", f"iPod detectado en {u.device}; montando…")
        self.dev_msg.set_label("Abriendo el iPod…")

        def work():
            try:
                mp = device.mount(u.device)
                self.log.add("OK", f"iPod montado en {mp}")
                GLib.idle_add(lambda: (self.poll(force=True), False)[1])
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                self.log.add("E", f"No se pudo montar el iPod: {msg}")
                GLib.idle_add(lambda: (self._set_device_problem("No se pudo abrir el iPod", msg),
                                       False)[1])
        threading.Thread(target=work, daemon=True).start()

    def open_ipod(self, m: device.IPodMount):
        if m.readonly:
            self.mount = None
            msg = sync.readonly_message(m)
            self.log.add("E", msg)
            self._set_device_problem("Sólo lectura", msg)
            return
        self.dev_msg.set_label("Leyendo el iPod…")

        def work():
            try:
                s = sync.Session(m)
                GLib.idle_add(self._session_ready, m, s)
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                self.log.add("E", f"No pude leer el iPod: {msg}")
                GLib.idle_add(lambda: (self._set_device_problem("No pude leer el iPod", msg), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _session_ready(self, m, s):
        self.mount, self.session = m, s
        info = s.info
        self.log.add("I", f"Conexión exitosa: {info['family_name']} «{info['name']}» en {m.mountpoint}")
        if info["firmware"]:
            self.log.add("I", f"Firmware {info['firmware']} · {info['track_count']} canciones en el iPod")
        ok, msg = s.hash_status()
        if not ok:
            self.log.add("W", msg)
        self._refresh_device()
        self._apply_statuses()
        if self.mode == "ipod":
            self._fill_ipod_rows()
        self.refresh_queue()
        return False

    def _drop_session(self):
        self.stop_preview()
        if self.session:
            try:
                self.session.close()
            except Exception:  # noqa: BLE001
                pass
        self.session, self.mount = None, None
        self.statuses = {}
        self._apply_statuses()
        if self.mode == "ipod":
            self._fill_ipod_rows()
        self.refresh_queue()

    def _set_device_empty(self):
        self.art.set_color("ghost")
        self.dev_name.set_label("Sin iPod conectado")
        self.dev_gen.set_label("iPod Video 5G / iPod Classic con firmware de Apple")
        self.dev_storage.set_label("Conéctalo con su cable USB.")
        self.dev_bar.set_visible(False)
        self.dev_fw.set_label("WOLFWHEEL lo detectará solo.")
        self.dev_msg.set_label("")
        self.dev_batt.set_visible(False)
        self.btn_eject.set_visible(False)
        self.btn_wipe.set_visible(False)
        self.btn_prepare.set_visible(False)
        self.btn_identify.set_visible(False)
        self.btn_find.set_visible(True)
        self.title_label.set_label("WOLFWHEEL - Sync Local Music to iPod 5G")

    def _set_device_problem(self, title, msg):
        self._set_device_empty()
        self.dev_name.set_label(title)
        self.dev_storage.set_label("")
        self.dev_fw.set_label("")
        self.dev_msg.set_label(msg)
        self.dev_msg.add_css_class("ww-warn")

    def _refresh_device(self):
        if not self.session:
            return
        info = self.session.info
        self.art.set_color(info["color"])
        self.dev_name.set_label(info["name"])
        gen = info["family_name"]
        if info["dac"]:
            gen += f" · DAC {info['dac']}"
        self.dev_gen.set_label(gen)
        used, total = self.mount.usage()
        self.dev_storage.set_label(f"{device.format_bytes(total)} ({device.format_bytes(used)} usado)")
        self.dev_bar.set_visible(True)
        frac = used / total if total else 0
        self.dev_bar.set_fraction(frac)
        if frac > 0.95:
            self.dev_bar.add_css_class("ww-full")
        else:
            self.dev_bar.remove_css_class("ww-full")
        self.dev_fw.set_label(f"Firmware: {info['firmware'] or 'desconocido'}")
        ok, msg = self.session.hash_status()
        self.dev_msg.remove_css_class("ww-warn")
        self.dev_msg.set_label("" if ok else "Este iPod Classic necesita prepararse una vez.")
        if not ok:
            self.dev_msg.add_css_class("ww-warn")
        self.btn_prepare.set_visible(not ok)
        self.btn_identify.set_visible(info["family"] == "unknown")
        self.btn_eject.set_visible(True)
        self.btn_wipe.set_visible(True)
        self.btn_find.set_visible(False)
        short = "Classic" if info["family"].startswith("classic") else "5G"
        self.title_label.set_label(f"WOLFWHEEL - Sync Local Music to iPod {short}")

    def prepare_hash(self):
        try:
            guid = self.session.prepare_hash()
            self.log.add("OK", f"iPod preparado (FireWire GUID {guid}).")
        except sync.SyncError as e:
            self.log.add("E", str(e))
            self._alert("No se pudo preparar el iPod", str(e))
        self._refresh_device()

    def eject(self):
        if not self.mount or self.busy:
            return
        m = self.mount
        self._drop_session()
        self._set_device_empty()
        self.dev_msg.set_label("Expulsando…")
        self.log.add("I", "Expulsando el iPod…")

        def work():
            try:
                device.eject(m)
                self.log.add("OK", "iPod expulsado. Ya puedes desconectarlo.")
                GLib.idle_add(self._after_eject, None)
            except Exception as e:  # noqa: BLE001
                self.log.add("E", f"No se pudo expulsar: {e}")
                GLib.idle_add(self._after_eject, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _after_eject(self, err):
        self.dev_msg.set_label("")
        self._last_scan_key = None
        for u in device.unmounted_ipods():
            self._mount_tried.add(u.device)
        if err:
            self.poll(force=True)
        else:
            self.toast("Ya puedes desconectar el iPod")
        return False

    # =====================================================================
    # Sincronización
    # =====================================================================
    def on_sync_clicked(self):
        if self.busy:
            if self.session:
                self.session.cancel()
            self.sync_btn.set_sensitive(False)
            self.log.add("W", "Cancelando… se guardará lo que ya se copió.")
            return
        if not self.session:
            self.toast("Conecta tu iPod primero")
            return
        if self.scan is None:
            self.toast("Aún estoy leyendo tu música")
            return
        ok, msg = self.session.hash_status()
        if not ok:
            self._alert("Falta un paso", msg)
            return
        if not convert.ffmpeg_available():
            self.log.add("W", "Falta ffmpeg: sólo se copiarán MP3, AAC y ALAC.")
        self._set_busy(True)
        self.log.add("I", "Preparando la sincronización…")
        s, scan, excluded = self.session, self.scan, set(self.excluded)

        def work():
            try:
                plan = s.plan(self.settings, scan=scan, include=lambda song: song.path not in excluded)
                GLib.idle_add(self._after_plan, plan)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                GLib.idle_add(self._fail, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _after_plan(self, plan):
        if plan.nothing_to_do:
            self._set_busy(False)
            self.log.add("OK", "Tu iPod ya está al día.")
            self.toast("Tu iPod ya está al día")
            return False
        if not plan.fits:
            self._set_busy(False)
            need = plan.bytes_needed - plan.bytes_freed
            msg = (f"Hace falta {device.format_bytes(need)} y quedan "
                   f"{device.format_bytes(max(plan.bytes_free - sync.SAFETY_MARGIN, 0))} libres. "
                   "Desmarca algunas canciones o elige un formato que ocupe menos.")
            self.log.add("E", "No cabe todo en el iPod. " + msg)
            self._alert("No cabe todo en el iPod", msg)
            return False
        if plan.to_remove:
            self._dialog("¿Quitar canciones del iPod?",
                         plan.summary(),
                         (("cancel", "Cancelar", None),
                          ("go", "Sincronizar", Adw.ResponseAppearance.DESTRUCTIVE)),
                         on_response=lambda r: self._execute(plan) if r == "go" else self._set_busy(False))
            return False
        self._execute(plan)
        return False

    def _execute(self, plan):
        for line in plan.summary().splitlines():
            self.log.add("I", line)
        s = self.session

        def work():
            try:
                res = s.execute(plan, self.settings, progress=self._on_progress,
                                on_item=self._on_item, log=self.log.add)
                GLib.idle_add(self._finished, res)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                GLib.idle_add(self._fail, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _set_busy(self, on):
        self.busy = on
        self.sync_btn.set_sensitive(True)
        if on:
            self.sync_btn.add_css_class("ww-cancel")
            self.sync_btn.set_label("CANCELAR SINCRONIZACIÓN")
        else:
            self.sync_btn.remove_css_class("ww-cancel")
            self.sync_btn.set_label("INICIAR SINCRONIZACIÓN")

    def _on_progress(self, phase, frac, text):
        def ui():
            if self.busy:
                self.q_summary.set_label(f"{frac * 100:.0f} % · {text}")
            return False
        GLib.idle_add(ui)

    def _on_item(self, path, status, frac, detail):
        def ui():
            it = self.queue_map.get(path)
            if it is None:
                return False
            if detail:
                it.detail = detail
            it.progress = frac
            if it.status != status:
                it.status = status
                if status in ("converting", "copying") and hasattr(self.queue_view, "scroll_to"):
                    ok, pos = self.queue_store.find(it)
                    if ok:
                        self.queue_view.scroll_to(pos, Gtk.ListScrollFlags.NONE, None)
            return False
        GLib.idle_add(ui)

    def _finished(self, res):
        self._set_busy(False)
        parts = [f"{res.added} copiadas"]
        if res.removed:
            parts.append(f"{res.removed} quitadas")
        if res.failed:
            parts.append(f"{len(res.failed)} con error")
        summary = ", ".join(parts)
        if res.cancelled:
            self.log.add("W", f"Sincronización cancelada: {summary}.")
        else:
            self.log.add("OK", f"Sincronización terminada: {summary}. Ya puedes expulsar el iPod.")
        self.q_summary.set_label(("Cancelado: " if res.cancelled else "Listo: ") + summary)
        self.toast("Sincronización cancelada" if res.cancelled else "¡Listo! Ya puedes expulsar el iPod")
        self._refresh_device()
        self._apply_statuses()
        if self.mode == "ipod":
            self._fill_ipod_rows()
        return False

    def _fail(self, msg):
        self._set_busy(False)
        self.log.add("E", msg)
        self._alert("Algo salió mal", msg)
        return False

    # =====================================================================
    # Quitar canciones del iPod (vista «En el iPod»)
    # =====================================================================
    def confirm_remove(self):
        rows = [r for r in self.lib_store if r.selected and r.dbid is not None]
        if not rows or not self.session:
            return

        def resp(r):
            if r != "del":
                return
            try:
                self.session.delete_tracks([x.dbid for x in rows])
                self.log.add("OK", f"Se quitaron {len(rows)} canciones del iPod.")
            except Exception as e:  # noqa: BLE001
                self.log.add("E", f"No se pudieron quitar: {e}")
            self._fill_ipod_rows()
            self._refresh_device()
            self._apply_statuses()
            self.refresh_queue()
        self._dialog(f"¿Quitar {len(rows)} canciones del iPod?",
                     "Se borran del iPod. Los archivos de tu laptop no se tocan.",
                     (("cancel", "Cancelar", None),
                      ("del", "Quitar", Adw.ResponseAppearance.DESTRUCTIVE)), on_response=resp)

    def confirm_wipe(self):
        if not self.session or self.busy:
            return

        def resp(r):
            if r != "wipe":
                return
            s = self.session
            self.btn_wipe.set_sensitive(False)
            self.log.add("W", "Vaciando el iPod…")

            def work():
                try:
                    s.delete_all_tracks()
                    GLib.idle_add(self._after_wipe, None)
                except Exception as e:  # noqa: BLE001
                    GLib.idle_add(self._after_wipe, str(e))
            threading.Thread(target=work, daemon=True).start()
        self._dialog("¿Vaciar completamente el iPod?",
                     "Se borran TODAS las canciones del dispositivo. Los archivos de tu laptop "
                     "no se tocan. Esto no se puede deshacer.",
                     (("cancel", "Cancelar", None),
                      ("wipe", "Vaciar iPod", Adw.ResponseAppearance.DESTRUCTIVE)), on_response=resp)

    def _after_wipe(self, err):
        self.btn_wipe.set_sensitive(True)
        if err:
            self.log.add("E", f"No se pudo vaciar el iPod: {err}")
            self._alert("No se pudo vaciar el iPod", err)
        else:
            self.log.add("OK", "El iPod se vació por completo.")
            self.toast("El iPod se vació por completo")
        if self.mode == "ipod":
            self._fill_ipod_rows()
        self._refresh_device()
        self._apply_statuses()
        self.refresh_queue()
        return False

    def refresh_artwork(self):
        if not self.session or self.busy:
            self.toast("Conecta tu iPod primero")
            return
        if self.scan is None:
            self.toast("Aún estoy leyendo tu música")
            return
        s, scan = self.session, self.scan
        self.log.add("I", "Actualizando portadas de lo que ya está en el iPod…")

        def work():
            try:
                n = s.refresh_artwork(scan)
                GLib.idle_add(self._after_refresh_artwork, n, None)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(self._after_refresh_artwork, 0, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _after_refresh_artwork(self, n, err):
        if err:
            self.log.add("E", f"No se pudieron actualizar las portadas: {err}")
            self._alert("No se pudieron actualizar las portadas", err)
        else:
            self.log.add("OK", f"Portadas actualizadas: {n} canción(es).")
            self.toast(f"Portadas actualizadas: {n} canción(es)")
        return False

    # =====================================================================
    # Utilidades
    # =====================================================================
    def choose_manual_mount(self):
        fd = Gtk.FileDialog(title="Elige la carpeta donde está montado el iPod", modal=True)

        def done(d, res):
            try:
                p = d.select_folder_finish(res).get_path()
            except GLib.Error:
                return
            if not device.looks_like_ipod(p):
                self.toast("Esa carpeta no parece un iPod (no tiene iPod_Control)")
                return
            if p not in self.settings.extra_mounts:
                self.settings.extra_mounts.append(p)
                self.settings.save()
            self.poll(force=True)
        fd.select_folder(self, None, done)

    def open_folder(self, path):
        os.makedirs(path, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self, None, None)

    def show_help(self):
        self._dialog(
            "Cómo usar WOLFWHEEL",
            "1. Conecta el iPod por USB: se detecta y se monta solo.\n"
            "2. En CONFIGURACIÓN elige tus carpetas de música.\n"
            "3. En la tabla, desmarca lo que no quieras llevar.\n"
            "4. Pulsa INICIAR SINCRONIZACIÓN. La cola muestra cada canción.\n"
            "5. Al terminar, pulsa Expulsar y desconéctalo.\n\n"
            "FLAC, OGG, Opus y WMA se convierten solos (ver FORMATOS). Antes de escribir se "
            "guarda un respaldo de la base del iPod. «En el iPod» (barra lateral) muestra lo "
            "que ya tiene y permite quitar canciones.")

    def _dialog(self, heading, body="", responses=(("ok", "Aceptar", None),), default=None,
                on_response=None):
        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog(heading=heading, body=body)
        else:
            dlg = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
        for rid, label, look in responses:
            dlg.add_response(rid, label)
            if look:
                dlg.set_response_appearance(rid, look)
        if default:
            dlg.set_default_response(default)
        dlg.set_close_response(responses[0][0])
        if on_response:
            dlg.connect("response", lambda _d, r: on_response(r))
        if hasattr(Adw, "AlertDialog"):
            dlg.present(self)
        else:
            dlg.present()

    def _alert(self, heading, body):
        self._dialog(heading, body)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def _on_close(self, *_):
        if self.busy:
            self._alert("Hay una sincronización en curso",
                        "Espera a que termine o pulsa CANCELAR antes de cerrar.")
            return True
        self.stop_preview()
        if self._save_timer:
            self.settings.excluded = sorted(self.excluded)
            self.settings.save()
        if self.session:
            self.session.close()
        return False


__all__ = ["MainWindow", "APP_ID"]
