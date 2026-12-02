<p align="center">
  <img src="assets/logo.jpg" alt="WolfWheel" width="360">
</p>

# WOLFWHEEL · Sync Local Music to iPod 5G

WOLFWHEEL es un programa de escritorio (GTK4 + libadwaita, nativo en Wayland/Hyprland)
con un dashboard oscuro tipo cristal que copia tu música local a un iPod con el
**firmware original de Apple**:

- iPod Video 5ª y 5.5ª generación
- iPod Classic 6ª, 6.5ª y 7ª generación (firma la base de datos automáticamente)

## Novedades recientes

- Diálogo **«Acerca de»** propio, con el mismo estilo del resto de la app (antes
  era el genérico de GTK y se veía como un prototipo).
- La tabla de **Biblioteca** ya muestra todas las canciones, no solo 2: se liberó
  el espacio que antes competía con el panel del dispositivo.
- Buscador y botones de la Biblioteca mucho más compactos (38px → 19px de alto),
  sin perder acceso a los botones de abajo ni al registro de actividad.

## El dashboard

![Dashboard](docs/capturas/1-dashboard.png)

| Panel | Qué muestra |
|---|---|
| Dispositivo conectado | Ilustración del iPod (negro/blanco según el modelo), nombre, generación y DAC, espacio usado, firmware, botones Preparar (Classic) y Expulsar |
| Cola de sincronización | Cada canción que se va a copiar, con su formato (p. ej. FLAC→AAC), botón para escucharla, estado (lista, convirtiendo, copiada, error) y barra de progreso |
| Biblioteca local / Música | Barra lateral con Artistas, Álbumes, Géneros y «En el iPod»; tabla ordenable con casillas, Título, Artista, Álbum, Estado y Tamaño |
| Registro de actividad y ajustes | Consola con [I] información, [W] avisos, [OK] éxitos y [E] errores; botones Configuración, Formatos y Gestión de listas |

Las casillas deciden qué se lleva al iPod: desmarcar una canción la saca de la cola
(no la borra del iPod). En «En el iPod» las casillas sirven para quitar canciones.

La batería no se muestra: el firmware de Apple no la informa por USB en Linux.

## Qué hace

1. **Detecta el iPod** al conectarlo y lo monta solo (vía udisks2, sin root).
2. Eliges **tus carpetas de música** una vez en Configuración; WOLFWHEEL las recuerda.
3. Pulsas **INICIAR SINCRONIZACIÓN**: la cola muestra cada canción mientras se copia.
4. **Convierte** lo que el iPod no reproduce (FLAC, OGG, Opus, WMA, APE, audio de
   24 bits o más de 48 kHz) a AAC 256 kbps, MP3 320 o Apple Lossless.
5. Copia **etiquetas y portadas** (de la canción o de `cover.jpg`/`folder.jpg`).
6. Crea **listas de reproducción**: una por carpeta (si eliges varias) y una por cada `.m3u`.
7. Antes de escribir, **respalda la base del iPod** en `~/.local/share/wolfwheel/respaldos/`.
8. Pulsas **Expulsar** y lo desconectas con seguridad.

La pestaña **En el iPod** muestra lo que hay en el iPod, con buscador, y permite
quitar canciones.

Las segundas sincronizaciones sólo copian lo nuevo o lo que cambió. WOLFWHEEL sólo borra
canciones que él mismo copió (si activas «Quitar del iPod lo que borré de mis carpetas»);
nunca toca la música que pusiste con iTunes, salvo que la quites a mano.

## Instalar en Arch

```sh
sudo pacman -S --needed base-devel python-gobject gtk4 libadwaita libgpod \
    python-mutagen ffmpeg udisks2
cd wolfwheel
makepkg -si
```

Luego búscalo como **WOLFWHEEL** en tu lanzador (rofi/wofi en HyDE) o ejecuta `wolfwheel`.

Si `libgpod` no aparece en los repositorios oficiales, instálalo desde AUR
(`yay -S libgpod`).

### Probar sin instalar

```sh
make -C native
python -m wolfwheel            # ventana
python -m wolfwheel --cli info # línea de órdenes
```

## Abrir WOLFWHEEL al conectar el iPod

En **Configuración → Al conectar el iPod** eliges:

- **No hacer nada** (por defecto).
- **Avisar con una notificación**: aparece un aviso con el botón «Abrir WOLFWHEEL»
  (funciona con dunst, swaync o mako, los que usa HyDE).
- **Abrir WOLFWHEEL**: la ventana se abre sola y monta el iPod.

Por dentro instala un servicio de usuario de systemd (`wolfwheel-watch.service`, en
`~/.config/systemd/user/`) que escucha los eventos USB con `udevadm`. No usa root y
casi no gasta recursos. Para verlo: `systemctl --user status wolfwheel-watch`.
Si prefieres no usar systemd, añade a `hyprland.conf`: `exec-once = wolfwheel --watch`.

## La primera vez con un iPod Classic

Los Classic (6ª/7ª gen.) sólo aceptan la base de datos si va firmada con su
identificador (FireWire GUID). Si falta, la tarjeta del dispositivo muestra el botón
**«Preparar iPod»**: un clic lo lee del número de serie USB y lo guarda en el iPod.
Sólo hay que hacerlo una vez. El iPod Video de 5ª gen. no lo necesita.

## Si el iPod sale como «sólo lectura»

Pasa cuando el iPod se formateó en un Mac (HFS+ con *journaling*): Linux no puede
escribir en él. Soluciones:

- Restaurarlo con iTunes **en Windows** (queda en FAT32, la opción más sencilla), o
- desactivar el journaling desde un Mac (Utilidad de Discos o
  `diskutil disableJournal /Volumes/iPod`).

## Notas para Hyprland / HyDE

- La transparencia (78 %) la pone la app; el desenfoque lo hace Hyprland. HyDE ya
  desenfoca las ventanas translúcidas. Si tu tema aplica además su propia opacidad,
  puedes desactivarla sólo para WOLFWHEEL:

  ```
  windowrulev2 = opacity 1.0 override 1.0 override, class:^(io.github.wolfwheel.WolfWheel)$
  ```
- Las fuentes del diseño son Inter y JetBrains Mono:
  `sudo pacman -S inter-font ttf-jetbrains-mono`.

- Para montar sin contraseña hace falta un agente de polkit en marcha
  (HyDE ya trae `polkit-gnome` o `hyprpolkitagent`).
- Para que el selector de carpetas use el diálogo nativo instala
  `xdg-desktop-portal-gtk` (opcional; sin él GTK usa su propio diálogo).

## Línea de órdenes

```sh
wolfwheel --cli info                       # modelo, espacio y estado de la firma
wolfwheel --cli list                       # canciones en el iPod
wolfwheel --cli sync ~/Música --formato aac256 [--quitar] [--si]
wolfwheel --cli --ipod /run/media/$USER/IPOD sync ...
```

## Cómo está hecho

| Parte | Archivo |
|---|---|
| Puente C con libgpod (iTunesDB, ArtworkDB, firma hash58) | `native/wolfwheel_gpod.c` |
| Envoltura Python (ctypes) | `wolfwheel/gpod.py` |
| Detección, montaje, expulsión y GUID | `wolfwheel/device.py` |
| Etiquetas y portadas (mutagen) | `wolfwheel/library.py` |
| Conversión (ffmpeg) | `wolfwheel/convert.py` |
| Motor de sincronización y respaldos | `wolfwheel/sync.py` |
| Dashboard GTK4/libadwaita y tema | `wolfwheel/ui/dashboard.py`, `wolfwheel/ui/style.css` |

El estado de qué archivo corresponde a qué canción se guarda en el propio iPod
(`iPod_Control/wolfwheel-state.json`), así que funciona igual desde otra computadora.

### Restaurar un respaldo

Copia el contenido de la carpeta de respaldo sobre `iPod_Control/` del iPod
(por ejemplo `iTunes/iTunesDB` → `iPod_Control/iTunes/iTunesDB`).
