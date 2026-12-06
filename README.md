# Liner

A music player for GNOME that plays your own music library and enriches it with information from
the web. The name comes from *liner notes*, the booklet with background information inside an
album sleeve.

Built with GTK 4, libadwaita and GStreamer. For now it targets Fedora GNOME as a Flatpak; a Windows
version and an Android app are planned (see *Architecture*).

Available in English and Dutch.

## Features

- **Sources** (Preferences → Library), separately or combined:
  - **Folders**: choose one or more folders, on this computer or on a network drive (SMB, NFS, SFTP …).
    Network drives that are already connected in GNOME Files are listed in Preferences with a
    *Choose Folder…* button; connect another one in Files via *Other Locations*. Only new or changed
    files are read again. If the drive is briefly unmounted, your library stays intact and is updated on the
    next scan.
  - **Jellyfin**: sign in to your server (10.9 or newer); the original file is streamed, without
    transcoding. Your password is never stored, only the access token.
  - If an album is in both sources, you see it once and the local file takes precedence.
- **Home page** (*Home* tab):
  - *Continue listening* with the album you played last (or *Try this* if you have not played
    anything yet)
  - *Most played*, *Recently played*, *Recently added*, *Not heard in a while* (albums you played a
    lot but not in the last 45 days) and *Never played* (a different selection every day)
  - *Discover*: artists similar to what you listen to most (Deezer and ListenBrainz), with their
    albums and links to Deezer and Bandcamp; can be turned off in Preferences
  - listening data: for Jellyfin it comes from the server (and what you play in Liner counts there
    too); for folders Liner keeps track itself. A track counts as played after half its length or
    after 4 minutes
- A look that comes from the cover: a blurred cover behind the header of the home page and album
  pages and in the player bar, with buttons and bars in the colour of the cover
- Album overview with covers and search (Ctrl+F); album page with tracks and quality
  (e.g. *FLAC · 24-bit · 96 kHz*) and a marker on the track that is playing
- Covers: embedded in the file → `cover.jpg`/`folder.jpg` → Jellyfin → online
  (Cover Art Archive, Deezer, iTunes; can be turned off)
- **Now Playing panel** on the right (Ctrl+P): large cover, artist and album (clickable), controls
  with shuffle and repeat, volume and the queue. While the panel is open in a wide window, the
  player bar at the bottom is hidden; Liner remembers whether the panel was open
- **Player bar**: on the left the cover, title, artist, album and quality (*Hi-Res*, *Lossless*);
  in the middle the controls with the timeline; on the right volume, the panel and stop. In narrow
  windows the bar is always shown and the panel slides over the content
- **Background stories from Wikipedia** about the track, the album and the artist: in the Now
  Playing panel, on album pages and on artist pages. A short summary, with *Read more* for the
  background, writing and recording sections. Albums and artists are found via their MusicBrainz
  ID on Wikidata, so you get the right article; with a Dutch interface the Dutch article is used
  when it has enough to tell. Can be turned off in Preferences
- **Synced lyrics** (Ctrl+L): the current line lights up and scrolls along; click a line to jump to
  it. Sources: an `.lrc` file next to the track, the lyrics in the file itself, your Jellyfin
  server, or online via [LRCLIB](https://lrclib.net)
- **Artist pages** (*Artists* tab, or click an artist name): photo (from Jellyfin or Deezer) as a
  blurred background, popular tracks, albums and *Similar artists* (artists from your own library
  first, then new suggestions)
- **Organise files** (main menu): puts the music in your folders into one structure,
  `Artist/(Year) Album [24bit-96kHz] FLAC/01. Title.flac` (`1-01. Title.flac` for multi-disc
  albums). Liner first reads the folders again (and waits if the library is still being updated), and
  by default looks every album up on MusicBrainz: with a reliable match (85% or more, or a version
  you chose in Check) the tags are fixed first and the names come from MusicBrainz; otherwise your
  own tags are used. You first see exactly what moves where, and which names come from MusicBrainz; covers, scans, `.lrc` lyrics, `.cue` and other
  files in an album folder move along, folders left empty are removed, and everything can be undone,
  files and tags (also later: every change is logged first). Albums without album or artist tags stay where they are.
  Names are made safe for SMB/Windows drives. Note that Jellyfin sees moved files as new tracks
- Playback with a queue, gapless, shuffle and repeat; space = play/pause
- Update the library: Ctrl+R or F5 (also happens at startup)
- **Compare with MusicBrainz** and fix your tags:
  - on every album page: which release it is (with a link to musicbrainz.org), how certain Liner
    is, and where your tags differ: titles, track numbers, artist, album title, year of first release
  - missing tracks, and tracks that are not on the release (bonus tracks, another version)
  - differences that are only spelling (capitalisation, ’ or ', “feat.” in the title instead of the
    artist) are listed separately, so the real differences stand out
  - wrong version picked? Choose another release via ⋮; Liner remembers it
  - the **Check** page (button at the top left): all albums with their status, and *Check everything*.
    Click an album for an overview of the whole album next to the MusicBrainz release: every track,
    with the exact characters that differ highlighted
  - **Fix**: tick the differences you want to take over and press *Fix*. You choose where the
    changes are saved (Preferences → Changes, or at the top of the album overview):
    - *The music files*: the tags are written into the files themselves (FLAC, MP3, Ogg, MP4, WAV,
      AIFF …), on this computer or on your network drive. This is permanent; Jellyfin and other
      players see it after their next scan
    - *Jellyfin*: only the Jellyfin database is changed, the files stay as they are (requires an
      administrator account; a full rescan may bring back the tags from the files)
    - *Automatic* (default): the files when Liner can reach them through your music folders,
      otherwise Jellyfin

    The confirmation shows what changes and where. Liner can also add the MusicBrainz IDs and fill in
    missing tags (e.g. titles that are only in the file name). Afterwards you can still *Undo*
  - albums without a MusicBrainz ID are looked up by title and artist, also with differing names
    ("ACDC" ↔ "AC/DC", "[Disc 1]", "(50th Anniversary)", "b/w"), and the release whose titles,
    order and track lengths fit best is chosen

## Plans

1. Recognise tracks with messy tags via an audio fingerprint (Chromaprint/AcoustID).
2. Playlists, MPRIS (media keys and the GNOME media controls).
3. Windows version.
4. Android app.

## Architecture

```
liner/
  core/        sources, database, online metadata – plain Python, no GTK
    sources/   folder.py (folders), jellyfin.py
  player.py    playback with GStreamer (also works on Windows)
  ui/          GNOME interface (GTK 4 + libadwaita)
po/            translations (the source strings are Dutch)
```

- `core/` does not depend on GTK or Linux; paths for settings and cache come from
  `core/paths.py` (XDG on Linux, `%APPDATA%` on Windows). That way the same core can later run in a
  Windows version or on a server for the Android app.
- The library is an SQLite database (`~/.local/share/liner/library.db`); settings are stored in
  `~/.config/liner/config.json` (readable only by you), covers in `~/.cache/liner/covers`.

## Installing

Build and install the Flatpak yourself:

```sh
flatpak install flathub org.gnome.Sdk//51
flatpak-builder --user --install --force-clean build-dir io.github.PalmTheFirst.Liner.json
flatpak run io.github.PalmTheFirst.Liner
```

Or open the folder in GNOME Builder and choose the `io.github.PalmTheFirst.Liner.json`
configuration.

To create a single installable file (for example for another computer):

```sh
flatpak-builder --repo=repo --force-clean build-dir io.github.PalmTheFirst.Liner.json
flatpak build-bundle repo Liner.flatpak io.github.PalmTheFirst.Liner \
    --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo
flatpak install Liner.flatpak
```

## Development

Running straight from the source folder works too:

```sh
sudo dnf install python3-gobject gtk4 libadwaita python3-mutagen gstreamer1-plugins-good
python3 -m liner
```

Tests for the core: `python3 -m unittest discover tests`.

### Folders and the Flatpak

Liner does not get access to your whole disk. You choose folders with the system file chooser; the
document portal then gives the app lasting access to exactly those folders. A network drive works
when it is mounted, via *Files → Other Locations* (GVfs) or via `/etc/fstab`.

## Translations

The strings in the code are Dutch; `po/en.po` contains the English translation. The language
follows the system (falling back to English for languages without a translation) and can be
changed in Preferences → General.

To add a language: copy `po/liner.pot` to `po/<code>.po`, translate it, add the code to
`po/LINGUAS` and to `LANGUAGES` in `liner/i18n.py`. After changing strings in the code, update the
template:

```sh
xgettext --from-code=UTF-8 --language=Python --keyword=_ --keyword=ngettext:1,2 --keyword=N_ \
    --add-comments=Translators -f po/POTFILES.in -o po/liner.pot
msgmerge --update po/en.po po/liner.pot
```

## Privacy

Only titles, names and MusicBrainz IDs are sent online (to MusicBrainz, Wikipedia/Wikidata, LRCLIB,
Deezer, ListenBrainz and cover art services), never file paths. MusicBrainz gets
at most one request per second, as the site asks. Responses are cached for 30 days in
`~/.cache/liner/web`.

## License

GPL-3.0-or-later, see `LICENSE`.
