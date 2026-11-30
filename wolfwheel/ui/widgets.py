"""Componentes del dashboard: ilustración del iPod, registro, cola y filas de la tabla."""
from __future__ import annotations

import math
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, GObject, Gtk, Pango  # noqa: E402


# ---------------------------------------------------------------------------
# Ilustración del iPod (dibujada con cairo, cambia de color según el modelo)
# ---------------------------------------------------------------------------
PALETTES = {
    "black": dict(body=(0.06, 0.06, 0.07), edge=(0.72, 0.74, 0.78), wheel=(0.16, 0.16, 0.18),
                  center=(0.07, 0.07, 0.08), label=(0.75, 0.75, 0.78)),
    "white": dict(body=(0.96, 0.96, 0.97), edge=(0.78, 0.80, 0.83), wheel=(0.99, 0.99, 0.99),
                  center=(0.93, 0.93, 0.94), label=(0.55, 0.56, 0.6)),
    "silver": dict(body=(0.80, 0.82, 0.85), edge=(0.62, 0.64, 0.68), wheel=(0.97, 0.97, 0.98),
                   center=(0.86, 0.87, 0.89), label=(0.45, 0.46, 0.5)),
    "ghost": dict(body=(0.58, 0.64, 0.72, 0.10), edge=(0.58, 0.64, 0.72, 0.45),
                  wheel=(0.58, 0.64, 0.72, 0.12), center=(0.58, 0.64, 0.72, 0.08),
                  label=(0.58, 0.64, 0.72, 0.5)),
}


def _rgba(cr, c):
    if len(c) == 4:
        cr.set_source_rgba(*c)
    else:
        cr.set_source_rgb(*c)


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


class IpodArt(Gtk.DrawingArea):
    def __init__(self, width=104, height=150):
        super().__init__(content_width=width, content_height=height)
        self.color = "ghost"
        self.set_draw_func(self._draw)

    def set_color(self, color: str):
        self.color = color if color in PALETTES else "black"
        self.queue_draw()

    def _draw(self, _a, cr, w, h):
        p = PALETTES[self.color]
        bw = min(w, h * 0.66)
        bh = bw / 0.66
        x0, y0 = (w - bw) / 2, (h - bh) / 2
        r = bw * 0.12
        # sombra
        if self.color != "ghost":
            cr.set_source_rgba(0, 0, 0, 0.35)
            _rounded(cr, x0 + 2, y0 + 4, bw, bh, r)
            cr.fill()
        # cuerpo
        _rounded(cr, x0, y0, bw, bh, r)
        _rgba(cr, p["body"])
        cr.fill_preserve()
        _rgba(cr, p["edge"])
        cr.set_line_width(1.6)
        if self.color == "ghost":
            cr.set_dash([4, 3])
        cr.stroke()
        cr.set_dash([])
        # pantalla
        sx, sy, sw, sh = x0 + bw * 0.1, y0 + bw * 0.1, bw * 0.8, bh * 0.38
        _rounded(cr, sx, sy, sw, sh, 3)
        if self.color == "ghost":
            cr.set_source_rgba(0.58, 0.64, 0.72, 0.10)
            cr.fill()
        else:
            cr.set_source_rgb(0.08, 0.09, 0.1)
            cr.fill()
            ix, iy, iw, ih = sx + 2, sy + 2, sw - 4, sh - 4
            _rounded(cr, ix, iy, iw, ih, 2)
            cr.set_source_rgb(0.93, 0.95, 0.98)
            cr.fill()
            # barra superior
            cr.set_source_rgb(0.62, 0.72, 0.85)
            cr.rectangle(ix, iy, iw, ih * 0.13)
            cr.fill()
            # menú lateral azul
            cr.set_source_rgb(0.23, 0.51, 0.96)
            cr.rectangle(ix, iy + ih * 0.13, iw * 0.42, ih * 0.87)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.85)
            for k in range(4):
                cr.rectangle(ix + 3, iy + ih * (0.24 + k * 0.17), iw * 0.42 - 8, ih * 0.06)
                cr.fill()
            # "portada"
            cr.set_source_rgb(0.15, 0.17, 0.2)
            cw = iw * 0.32
            cr.rectangle(ix + iw * 0.52, iy + ih * 0.3, cw, cw)
            cr.fill()
            cr.set_source_rgb(0.85, 0.87, 0.9)
            cr.rectangle(ix + iw * 0.52 + cw * 0.3, iy + ih * 0.3 + cw * 0.2, cw * 0.4, cw * 0.6)
            cr.fill()
        # rueda
        cx, cy = x0 + bw / 2, y0 + bh * 0.72
        rad = bw * 0.33
        cr.arc(cx, cy, rad, 0, 2 * math.pi)
        _rgba(cr, p["wheel"])
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.25) if self.color != "black" else cr.set_source_rgba(1, 1, 1, 0.08)
        cr.set_line_width(1)
        cr.stroke()
        cr.arc(cx, cy, rad * 0.36, 0, 2 * math.pi)
        _rgba(cr, p["center"])
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.2)
        cr.stroke()
        # rótulos de la rueda
        _rgba(cr, p["label"])
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(max(bw * 0.06, 5))
        ext = cr.text_extents("MENU")
        cr.move_to(cx - ext.width / 2, cy - rad * 0.62)
        cr.show_text("MENU")
        s = rad * 0.13
        # ▶❙❙
        cr.move_to(cx - s * 0.8, cy + rad * 0.62 - s)
        cr.line_to(cx + s * 0.2, cy + rad * 0.62 - s / 2)
        cr.line_to(cx - s * 0.8, cy + rad * 0.62)
        cr.close_path()
        cr.fill()
        cr.rectangle(cx + s * 0.4, cy + rad * 0.62 - s, s * 0.25, s)
        cr.rectangle(cx + s * 0.8, cy + rad * 0.62 - s, s * 0.25, s)
        cr.fill()
        for sign in (-1, 1):  # ◀◀ ▶▶
            bx = cx + sign * rad * 0.68
            for k in (0, 1):
                tip = bx + sign * (k * s * 0.7)
                cr.move_to(tip + sign * s * 0.7, cy)
                cr.line_to(tip, cy - s / 2)
                cr.line_to(tip, cy + s / 2)
                cr.close_path()
                cr.fill()


# ---------------------------------------------------------------------------
# Registro de actividad
# ---------------------------------------------------------------------------
class ActivityLog(Gtk.ScrolledWindow):
    COLORS = {"I": "#38bdf8", "W": "#f59e0b", "OK": "#22c55e", "E": "#ef4444"}

    def __init__(self):
        super().__init__(vexpand=False, min_content_height=78,
                         hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        self.add_css_class("ww-console-frame")
        self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                                 top_margin=8, bottom_margin=8)
        self.view.add_css_class("ww-console")
        self.set_child(self.view)
        self.buf = self.view.get_buffer()
        for lvl, color in self.COLORS.items():
            self.buf.create_tag(lvl, foreground=color)
        self.buf.create_tag("time", foreground="#64748b")
        self._lines = 0

    def add(self, level: str, msg: str):
        """Seguro desde cualquier hilo."""
        GLib.idle_add(self._add, level, msg)

    def _add(self, level, msg):
        end = self.buf.get_end_iter()
        if self._lines:
            self.buf.insert(end, "\n")
        self.buf.insert_with_tags_by_name(self.buf.get_end_iter(), time.strftime("%H:%M:%S "), "time")
        self.buf.insert_with_tags_by_name(self.buf.get_end_iter(), f"[{level}] ", level)
        self.buf.insert(self.buf.get_end_iter(), msg)
        self._lines += 1
        if self._lines > 2000:  # recorta el historial
            res = self.buf.get_iter_at_line(500)
            cut = res[1] if isinstance(res, tuple) else res
            self.buf.delete(self.buf.get_start_iter(), cut)
            self._lines -= 500
        mark = self.buf.create_mark(None, self.buf.get_end_iter(), False)
        self.view.scroll_mark_onscreen(mark)
        self.buf.delete_mark(mark)
        return False


# ---------------------------------------------------------------------------
# Toggle minimalista (sin usar Gtk.ToggleButton): GTK4/libadwaita le da a los
# botones nativos un alto mínimo de ~38px incrustado en el propio widget (no
# es un tema de CSS: se midió con widget.measure() y min-height/padding en 0
# no cambiaron nada), así que para bajar de eso hay que prescindir del botón
# real y armar el "click" a mano con un gesto.
# ---------------------------------------------------------------------------
class MiniToggle(Gtk.Box):
    __gsignals__ = {"toggled": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, label, css_classes=(), tooltip_text=None):
        super().__init__(css_classes=["ww-minitoggle", *css_classes], valign=Gtk.Align.CENTER)
        self._active = False
        self._label = Gtk.Label(label=label)
        self.append(self._label)
        if tooltip_text:
            self.set_tooltip_text(tooltip_text)
        gc = Gtk.GestureClick()
        gc.connect("released", lambda *_: self.set_active(not self._active))
        self.add_controller(gc)

    def get_active(self):
        return self._active

    def set_active(self, value):
        value = bool(value)
        if value == self._active:
            return
        self._active = value
        if value:
            self.add_css_class("checked")
        else:
            self.remove_css_class("checked")
        self.emit("toggled")

    def set_label(self, text):
        self._label.set_label(text)


# ---------------------------------------------------------------------------
# Modelos (GObject) para la cola y la tabla
# ---------------------------------------------------------------------------
class QueueItem(GObject.Object):
    __gtype_name__ = "WWQueueItem"
    status = GObject.Property(type=str, default="ready")
    progress = GObject.Property(type=float, default=0.0)
    playing = GObject.Property(type=bool, default=False)

    def __init__(self, song, badge: str, converting: bool):
        super().__init__()
        self.song = song
        self.path = song.path
        self.label = (f"{song.artist} - {song.title}" if song.artist else song.title) + \
            f".{song.ext.lower()}"
        self.badge = badge
        self.converting = converting
        self.detail = ""


STATE_ICONS = {
    "ready": "media-record-symbolic",
    "converting": "emblem-synchronizing-symbolic",
    "copying": "emblem-synchronizing-symbolic",
    "done": "emblem-ok-symbolic",
    "error": "dialog-error-symbolic",
    "cancelled": "process-stop-symbolic",
}
STATE_TIPS = {
    "ready": "Lista para copiar", "converting": "Convirtiendo", "copying": "Copiando al iPod",
    "done": "Copiada", "error": "Error", "cancelled": "Cancelada",
}


class QueueRow(Gtk.Box):
    def __init__(self, on_play):
        super().__init__(spacing=10, css_classes=["ww-qrow"])
        self.on_play = on_play
        self.item = None
        self._hids = []
        self.append(Gtk.Image(icon_name="audio-x-generic-symbolic", css_classes=["ww-dim"]))
        self.name = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE,
                              css_classes=["ww-qname"])
        self.append(self.name)
        self.badge = Gtk.Label(css_classes=["ww-badge"], valign=Gtk.Align.CENTER)
        self.append(self.badge)
        self.play = Gtk.Button(icon_name="media-playback-start-symbolic",
                               css_classes=["ww-flat"], tooltip_text="Escuchar")
        self.play.connect("clicked", lambda *_: self.item and self.on_play(self.item))
        self.append(self.play)
        self.state = Gtk.Image(css_classes=["ww-state"])
        self.append(self.state)
        self.bar = Gtk.ProgressBar(css_classes=["ww-mini"], valign=Gtk.Align.CENTER,
                                   width_request=52)
        self.append(self.bar)

    def bind(self, item: QueueItem):
        self.item = item
        self.name.set_label(item.label)
        self.name.set_tooltip_text(item.path)
        self.badge.set_label(item.badge)
        if item.converting:
            self.badge.add_css_class("ww-badge-conv")
        else:
            self.badge.remove_css_class("ww-badge-conv")
        self._hids = [item.connect("notify::status", self._refresh),
                      item.connect("notify::progress", self._refresh),
                      item.connect("notify::playing", self._refresh)]
        self._refresh()

    def unbind(self):
        if self.item:
            for h in self._hids:
                self.item.disconnect(h)
        self._hids = []
        self.item = None

    def _refresh(self, *_):
        it = self.item
        if not it:
            return
        for st in STATE_ICONS:
            self.state.remove_css_class(st)
            self.bar.remove_css_class(st)
        self.state.add_css_class(it.status)
        self.bar.add_css_class(it.status)
        self.state.set_from_icon_name(STATE_ICONS.get(it.status, "media-record-symbolic"))
        self.state.set_tooltip_text(it.detail or STATE_TIPS.get(it.status, ""))
        frac = it.progress if it.status != "ready" else 0.06
        self.bar.set_fraction(max(0.0, min(frac, 1.0)))
        self.play.set_icon_name("media-playback-stop-symbolic" if it.playing
                                else "media-playback-start-symbolic")


class LibRow(GObject.Object):
    __gtype_name__ = "WWLibRow"
    title = GObject.Property(type=str, default="")
    artist = GObject.Property(type=str, default="")
    album = GObject.Property(type=str, default="")
    genre = GObject.Property(type=str, default="")
    status = GObject.Property(type=str, default="none")
    size_mb = GObject.Property(type=float, default=0.0)
    selected = GObject.Property(type=bool, default=True)

    def __init__(self, title, artist, album, genre, size_bytes, path=None, dbid=None, song=None):
        super().__init__(title=title or "(sin título)", artist=artist or "", album=album or "",
                         genre=genre or "", size_mb=round(size_bytes / 1e6, 2))
        self.path = path
        self.dbid = dbid
        self.song = song
        self.search = f"{title} {artist} {album} {genre}".lower()


STATUS_TEXT = {
    "synced": "Sincronizada",
    "pending": "Pendiente",
    "changed": "Modificada",
    "skipped": "Omitida",
    "none": "—",
    "ipod": "En el iPod",
}
