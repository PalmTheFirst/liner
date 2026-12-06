import random

from gi.repository import Adw, GLib, Gtk, Pango

from ..core import wiki
from ..i18n import _, join_and, ngettext
from . import look
from .mbview import MusicBrainzSection
from .utils import format_time, quality
from .wikicard import WikiCard, web_info_enabled


class AlbumPage(Adw.NavigationPage):
    def __init__(self, window, album):
        super().__init__(title=album["album"] or _("Onbekend album"))
        self.window = window
        self.album = album
        self.tracks = window.app.library.album_tracks(album["album_key"])

        header = Adw.HeaderBar()
        view = Adw.ToolbarView(css_classes=["blur-page"])
        view.add_top_bar(header)
        self._numbers = {}

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24,
                          margin_start=16, margin_end=16)
        content.append(self._build_header())

        tracks = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        multi_disc = len({t["disc_no"] or 1 for t in self.tracks}) > 1
        for index, track in enumerate(self.tracks):
            tracks.append(self._track_row(index, track, multi_disc))
        content.append(tracks)
        if web_info_enabled(window.app):
            card = WikiCard(_("Over dit album"), collapsed_lines=6)
            card.load(wiki.album_info, album["album"], album["artist"], album.get("mb_release_group"),
                      album.get("mb_album"))
            content.append(card)
        content.append(MusicBrainzSection(window, album))

        view.set_content(Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=860, child=content), vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        # Wazige hoes achter de kop; knoppen en balken in de kleur van de hoes.
        self.backdrop = look.BlurBin(child=view, height=520)
        self.set_child(self.backdrop)
        window.app.covers.get_look(album, self._apply_look)

        self._handler = window.player.connect("track-changed", lambda *_: self._mark_playing())
        self._mark_playing()

    def cleanup(self):
        """Weggehaald uit de navigatie (zie LinerWindow): niet meer naar de speler luisteren."""
        if self._handler:
            self.window.player.disconnect(self._handler)
            self._handler = None

    def _apply_look(self, result):
        texture, accent = result
        self.backdrop.set_texture(texture)
        look.set_accent(self, accent)

    def _mark_playing(self):
        current = self.window.player.current
        for track_id, stack in self._numbers.items():
            stack.set_visible_child_name("playing" if current and current["id"] == track_id else "number")

    def _build_header(self):
        box = Gtk.Box(spacing=24)
        cover = Gtk.Image(icon_name="media-optical-cd-audio-symbolic", pixel_size=220, valign=Gtk.Align.START,
                          css_classes=["cover", "cover-shadow"], overflow=Gtk.Overflow.HIDDEN)

        def show(texture):
            cover.set_from_paintable(texture)

        self.window.app.covers.get(self.album, show)
        box.append(cover)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
        info.append(Gtk.Label(label=self.album["album"] or _("Onbekend album"), xalign=0, wrap=True,
                              css_classes=["title-1"]))
        artist = Gtk.Button(child=Gtk.Label(label=self.album["artist"] or _("Onbekende artiest"), xalign=0, wrap=True,
                                            css_classes=["title-4"]),
                            halign=Gtk.Align.START, css_classes=["flat", "inline-link"], tooltip_text=_("Naar artiest"))
        artist.connect("clicked", lambda *_: self.window.open_artist(self.album["artist"]))
        info.append(artist)
        details = []
        if self.album.get("year"):
            details.append(str(self.album["year"]))
        details.append(ngettext("{n} nummer", "{n} nummers", len(self.tracks)).format(n=len(self.tracks)))
        total = sum(t["duration"] or 0 for t in self.tracks)
        if total:
            details.append(format_time(total))
        sources = {"folder": _("map"), "jellyfin": "Jellyfin"}
        details.append(join_and(sorted({str(sources.get(t["source"], t["source"])) for t in self.tracks})))
        info.append(Gtk.Label(label=" · ".join(details), xalign=0, css_classes=["dim-label"]))
        if self.tracks:
            info.append(Gtk.Label(label=quality(self.tracks[0]), xalign=0, css_classes=["dim-label", "caption"]))

        actions = Gtk.Box(spacing=12, margin_top=12)
        play = Gtk.Button(label=_("Afspelen"), css_classes=["pill", "suggested-action"])
        play.connect("clicked", lambda *_: self.window.player.play_tracks(self.tracks, 0))
        actions.append(play)
        shuffle = Gtk.Button(icon_name="media-playlist-shuffle-symbolic", tooltip_text=_("Willekeurig"),
                             css_classes=["circular"], valign=Gtk.Align.CENTER)
        shuffle.connect("clicked", self._shuffle)
        actions.append(shuffle)
        info.append(actions)
        box.append(info)
        return box

    def _track_row(self, index, track, multi_disc):
        row = Adw.ActionRow(title=GLib.markup_escape_text(track["title"] or ""), activatable=True)
        number = str(track["track_no"] or "")
        if multi_disc and track["track_no"]:
            number = f"{track['disc_no'] or 1}.{track['track_no']}"
        stack = Gtk.Stack(hhomogeneous=True)
        stack.add_named(Gtk.Label(label=number, width_chars=4, xalign=1, css_classes=["dim-label", "numeric"]),
                        "number")
        stack.add_named(Gtk.Image(icon_name="media-playback-start-symbolic", halign=Gtk.Align.END,
                                  css_classes=["accent"]), "playing")
        self._numbers[track["id"]] = stack
        row.add_prefix(stack)
        if track["artist"] and track["artist"] != self.album["artist"]:
            row.set_subtitle(GLib.markup_escape_text(track["artist"]))
        row.add_suffix(Gtk.Label(label=format_time(track["duration"]), css_classes=["dim-label", "numeric"],
                                 ellipsize=Pango.EllipsizeMode.NONE))
        row.connect("activated", lambda *_: self.window.player.play_tracks(self.tracks, index))
        return row

    def _shuffle(self, *_args):
        tracks = list(self.tracks)
        random.shuffle(tracks)
        self.window.player.play_tracks(tracks, 0)

