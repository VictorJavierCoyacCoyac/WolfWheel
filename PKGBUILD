# Paquete local para Arch Linux. Uso:  makepkg -si   (dentro de esta carpeta)
pkgname=wolfwheel
pkgver=0.3.0
pkgrel=5
pkgdesc="WOLFWHEEL: sincroniza tu música local con un iPod Video 5G / Classic con firmware original"
arch=('x86_64' 'aarch64')
license=('GPL-2.0-or-later')
depends=('python' 'python-gobject' 'python-cairo' 'gtk4' 'libadwaita' 'libgpod' 'python-mutagen'
         'ffmpeg' 'udisks2' 'glib2')
makedepends=('gcc' 'make' 'pkgconf')
optdepends=('xdg-desktop-portal-gtk: selector de carpetas nativo en Hyprland'
            'inter-font: fuente del diseño'
            'ttf-jetbrains-mono: fuente del registro'
            'gst-plugins-good: escuchar canciones desde la cola'
            'libnotify: aviso con botón al conectar el iPod')
source=()

build() {
  make -C "$startdir/native"
}

package() {
  install -d "$pkgdir/usr/lib/wolfwheel"
  cp -r "$startdir/wolfwheel" "$pkgdir/usr/lib/wolfwheel/"
  find "$pkgdir/usr/lib/wolfwheel" -name '__pycache__' -prune -exec rm -r {} +
  install -Dm755 "$startdir/native/libwolfwheel_gpod.so" "$pkgdir/usr/lib/wolfwheel/libwolfwheel_gpod.so"
  install -Dm755 "$startdir/packaging/wolfwheel" "$pkgdir/usr/bin/wolfwheel"
  install -Dm644 "$startdir/data/io.github.wolfwheel.WolfWheel.desktop" \
    "$pkgdir/usr/share/applications/io.github.wolfwheel.WolfWheel.desktop"
  install -Dm644 "$startdir/data/io.github.wolfwheel.WolfWheel.svg" \
    "$pkgdir/usr/share/icons/hicolor/scalable/apps/io.github.wolfwheel.WolfWheel.svg"
}
