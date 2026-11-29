/*
 * wolfwheel_gpod.c - Puente mínimo y estable entre Python (ctypes) y libgpod.
 *
 * Python nunca toca las estructuras internas de libgpod: sólo usa
 * punteros opacos y funciones con tipos simples (char*, int, int64).
 * Así el programa no se rompe si cambia la disposición de las estructuras.
 */
#include <gpod/itdb.h>
#include <glib.h>
#include <glib/gstdio.h>
#include <string.h>
#include <time.h>

#define EXPORT __attribute__((visibility("default")))

static char *take_error(GError *e, const char *fallback)
{
    char *msg = g_strdup(e && e->message ? e->message : fallback);
    if (e) g_error_free(e);
    return msg;
}

EXPORT void rg_free(void *p) { g_free(p); }

EXPORT int rg_abi_version(void) { return 1; }

/* ---------- Base de datos ---------- */

EXPORT Itdb_iTunesDB *rg_open(const char *mountpoint, char **err)
{
    GError *e = NULL;
    Itdb_iTunesDB *db = itdb_parse(mountpoint, &e);
    if (!db) { if (err) *err = take_error(e, "No se pudo leer la base de datos del iPod"); return NULL; }
    if (e) g_error_free(e);
    return db;
}

EXPORT void rg_close(Itdb_iTunesDB *db) { if (db) itdb_free(db); }

EXPORT int rg_write(Itdb_iTunesDB *db, char **err)
{
    GError *e = NULL;
    if (!itdb_write(db, &e)) { if (err) *err = take_error(e, "No se pudo escribir la base de datos"); return 0; }
    if (e) g_error_free(e);
    return 1;
}

EXPORT int rg_init_ipod(const char *mountpoint, const char *model_number, const char *name, char **err)
{
    GError *e = NULL;
    if (!itdb_init_ipod(mountpoint, model_number, name, &e)) {
        if (err) *err = take_error(e, "No se pudo inicializar el iPod");
        return 0;
    }
    if (e) g_error_free(e);
    return 1;
}

/* ---------- Información del dispositivo ---------- */

/* Devuelve una cadena nueva (liberar con rg_free) o NULL. */
EXPORT char *rg_device_str(Itdb_iTunesDB *db, const char *field)
{
    if (!db || !db->device) return NULL;
    const Itdb_IpodInfo *info = itdb_device_get_ipod_info(db->device);
    if (!strcmp(field, "model_number"))
        return info && info->model_number ? g_strdup(info->model_number) : NULL;
    if (!strcmp(field, "model_name"))
        return info ? g_strdup(itdb_info_get_ipod_model_name_string(info->ipod_model)) : NULL;
    if (!strcmp(field, "family") && info) {
        switch (info->ipod_generation) {
        case ITDB_IPOD_GENERATION_VIDEO_1:   return g_strdup("video5");
        case ITDB_IPOD_GENERATION_VIDEO_2:   return g_strdup("video55");
        case ITDB_IPOD_GENERATION_CLASSIC_1: return g_strdup("classic6");
        case ITDB_IPOD_GENERATION_CLASSIC_2: return g_strdup("classic65");
        case ITDB_IPOD_GENERATION_CLASSIC_3: return g_strdup("classic7");
        case ITDB_IPOD_GENERATION_UNKNOWN:   return g_strdup("unknown");
        default:                             return g_strdup("other");
        }
    }
    if (!strcmp(field, "generation"))
        return info ? g_strdup(itdb_info_get_ipod_generation_string(info->ipod_generation)) : NULL;
    if (!strcmp(field, "capacity_gb"))
        return info ? g_strdup_printf("%.0f", info->capacity) : NULL;
    if (!strcmp(field, "uuid"))
        return itdb_device_get_uuid(db->device);
    if (!strcmp(field, "name")) {
        Itdb_Playlist *mpl = itdb_playlist_mpl(db);
        return mpl && mpl->name ? g_strdup(mpl->name) : NULL;
    }
    /* Cualquier otro campo se busca en SysInfo / SysInfoExtended (p.ej. FirewireGuid) */
    return itdb_device_get_sysinfo(db->device, field);
}

EXPORT int rg_device_int(Itdb_iTunesDB *db, const char *field)
{
    if (!db || !db->device) return -1;
    const Itdb_IpodInfo *info = itdb_device_get_ipod_info(db->device);
    if (!strcmp(field, "generation_id")) return info ? (int)info->ipod_generation : -1;
    if (!strcmp(field, "model_id"))      return info ? (int)info->ipod_model : -1;
    if (!strcmp(field, "artwork"))       return itdb_device_supports_artwork(db->device);
    if (!strcmp(field, "video"))         return itdb_device_supports_video(db->device);
    if (!strcmp(field, "needs_hash")) {
        if (!info) return 0;
        switch (info->ipod_generation) {
        case ITDB_IPOD_GENERATION_CLASSIC_1: case ITDB_IPOD_GENERATION_CLASSIC_2:
        case ITDB_IPOD_GENERATION_CLASSIC_3: case ITDB_IPOD_GENERATION_NANO_3:
        case ITDB_IPOD_GENERATION_NANO_4: return 1;
        default: return 0;
        }
    }
    if (!strcmp(field, "track_count"))   return (int)g_list_length(db->tracks);
    if (!strcmp(field, "playlist_count"))return (int)g_list_length(db->playlists);
    return -1;
}

/* Establece un valor en SysInfo (p.ej. ModelNumStr o FirewireGuid) y lo guarda. */
EXPORT int rg_device_set_sysinfo(Itdb_iTunesDB *db, const char *field, const char *value)
{
    if (!db || !db->device) return 0;
    itdb_device_set_sysinfo(db->device, field, value);
    return itdb_device_write_sysinfo(db->device, NULL);
}

/* ---------- Canciones ---------- */

EXPORT int rg_track_count(Itdb_iTunesDB *db) { return db ? (int)g_list_length(db->tracks) : 0; }

/* Copia hasta max punteros de pista en out. Devuelve cuántos copió. */
EXPORT int rg_tracks(Itdb_iTunesDB *db, Itdb_Track **out, int max)
{
    int n = 0;
    for (GList *l = db ? db->tracks : NULL; l && n < max; l = l->next) out[n++] = l->data;
    return n;
}

EXPORT Itdb_Track *rg_track_new(void)
{
    Itdb_Track *t = itdb_track_new();
    t->mediatype = ITDB_MEDIATYPE_AUDIO;
    t->time_added = time(NULL);
    t->time_modified = t->time_added;
    t->visible = 1;
    return t;
}

EXPORT void rg_track_discard(Itdb_Track *t) { if (t && !t->itdb) itdb_track_free(t); }

#define STR_FIELDS(X) X(title) X(album) X(artist) X(genre) X(filetype) X(comment) \
    X(composer) X(grouping) X(albumartist) X(sort_artist) X(sort_title) X(sort_album) \
    X(sort_albumartist) X(sort_composer) X(ipod_path)

#define INT_FIELDS(X) X(size) X(tracklen) X(cd_nr) X(cds) X(track_nr) X(tracks) \
    X(bitrate) X(samplerate) X(year) X(rating) X(playcount) X(compilation) X(BPM) \
    X(mediatype) X(id) X(soundcheck) X(time_added)

EXPORT int rg_track_set_str(Itdb_Track *t, const char *field, const char *value)
{
#define SET(f) if (!strcmp(field, #f)) { g_free(t->f); t->f = (value && *value) ? g_strdup(value) : NULL; return 1; }
    STR_FIELDS(SET)
#undef SET
    return 0;
}

EXPORT const char *rg_track_get_str(Itdb_Track *t, const char *field)
{
#define GET(f) if (!strcmp(field, #f)) return t->f;
    STR_FIELDS(GET)
#undef GET
    return NULL;
}

EXPORT int rg_track_set_int(Itdb_Track *t, const char *field, long long value)
{
#define SET(f) if (!strcmp(field, #f)) { t->f = value; return 1; }
    INT_FIELDS(SET)
#undef SET
    return 0;
}

EXPORT long long rg_track_get_int(Itdb_Track *t, const char *field)
{
#define GET(f) if (!strcmp(field, #f)) return (long long)t->f;
    INT_FIELDS(GET)
#undef GET
    if (!strcmp(field, "dbid")) return (long long)t->dbid;
    if (!strcmp(field, "has_artwork")) return t->has_artwork == 0x01;
    return -1;
}

EXPORT int rg_track_set_artwork(Itdb_Track *t, const unsigned char *data, int len)
{
    if (!data || len <= 0) return 0;
    return itdb_track_set_thumbnails_from_data(t, data, (gsize)len);
}

/* Ruta real del archivo en el iPod (liberar con rg_free). */
EXPORT char *rg_track_file(Itdb_Track *t) { return itdb_filename_on_ipod(t); }

/*
 * Añade la pista a la base y a la biblioteca principal, y copia el archivo.
 * Si la copia falla la pista se descarta y se devuelve 0.
 */
EXPORT int rg_track_add_and_copy(Itdb_iTunesDB *db, Itdb_Track *t, const char *src, char **err)
{
    GError *e = NULL;
    Itdb_Playlist *mpl = itdb_playlist_mpl(db);
    itdb_track_add(db, t, -1);
    if (mpl) itdb_playlist_add_track(mpl, t, -1);
    if (!itdb_cp_track_to_ipod(t, src, &e)) {
        if (err) *err = take_error(e, "No se pudo copiar el archivo al iPod");
        if (mpl) itdb_playlist_remove_track(mpl, t);
        itdb_track_remove(t);
        return 0;
    }
    if (e) g_error_free(e);
    return 1;
}

/* Borra la pista de todas las listas, de la base y (opcional) su archivo. */
EXPORT void rg_track_delete(Itdb_iTunesDB *db, Itdb_Track *t, int delete_file)
{
    if (delete_file) {
        gchar *path = itdb_filename_on_ipod(t);
        if (path) { g_unlink(path); g_free(path); }
    }
    for (GList *l = db->playlists; l; l = l->next) {
        Itdb_Playlist *pl = l->data;
        while (itdb_playlist_contains_track(pl, t)) itdb_playlist_remove_track(pl, t);
    }
    itdb_track_remove(t);
}

/* ---------- Listas de reproducción ---------- */

EXPORT int rg_playlists(Itdb_iTunesDB *db, Itdb_Playlist **out, int max)
{
    int n = 0;
    for (GList *l = db ? db->playlists : NULL; l && n < max; l = l->next) out[n++] = l->data;
    return n;
}

EXPORT const char *rg_playlist_name(Itdb_Playlist *pl) { return pl->name; }
EXPORT int rg_playlist_is_master(Itdb_Playlist *pl) { return itdb_playlist_is_mpl(pl); }
EXPORT int rg_playlist_is_special(Itdb_Playlist *pl)
{
    return itdb_playlist_is_mpl(pl) || itdb_playlist_is_podcasts(pl) || pl->is_spl;
}
EXPORT int rg_playlist_size(Itdb_Playlist *pl) { return (int)g_list_length(pl->members); }

EXPORT Itdb_Playlist *rg_playlist_get_or_create(Itdb_iTunesDB *db, const char *name)
{
    for (GList *l = db->playlists; l; l = l->next) {
        Itdb_Playlist *pl = l->data;
        if (!pl->is_spl && !itdb_playlist_is_mpl(pl) && pl->name && !strcmp(pl->name, name)) return pl;
    }
    Itdb_Playlist *pl = itdb_playlist_new(name, FALSE);
    itdb_playlist_add(db, pl, -1);
    return pl;
}

EXPORT void rg_playlist_clear(Itdb_Playlist *pl)
{
    while (pl->members) itdb_playlist_remove_track(pl, pl->members->data);
}

EXPORT void rg_playlist_add_track(Itdb_Playlist *pl, Itdb_Track *t)
{
    if (!itdb_playlist_contains_track(pl, t)) itdb_playlist_add_track(pl, t, -1);
}

EXPORT void rg_playlist_delete(Itdb_Playlist *pl)
{
    if (!itdb_playlist_is_mpl(pl)) itdb_playlist_remove(pl);
}
