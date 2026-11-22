import random

from gi.repository import Adw, GLib, Gtk, Pango

from ..i18n import _, join_and, ngettext
from .mbview import MusicBrainzSection
from .utils import format_time, quality


class AlbumPage(Adw.NavigationPage):
    def __init__(self, window, album):
        super().__init__(title=album["album"] or _("Onbekend album"))
        self.window = window
        self.album = album
        self.tracks = window.app.library.album_tracks(album["album_key"])

        header = Adw.HeaderBar()
        view = Adw.ToolbarView()
        view.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24,
                          margin_start=16, margin_end=16)
        content.append(self._build_header())

        tracks = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        multi_disc = len({t["disc_no"] or 1 for t in self.tracks}) > 1
        for index, track in enumerate(self.tracks):
            tracks.append(self._track_row(index, track, multi_disc))
        content.append(tracks)
        content.append(MusicBrainzSection(window, album))

        view.set_content(Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=860, child=content), vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.set_child(view)

    def _build_header(self):
        box = Gtk.Box(spacing=24)
        cover = Gtk.Image(icon_name="media-optical-cd-audio-symbolic", pixel_size=200, valign=Gtk.Align.START,
                          css_classes=["cover", "card"], overflow=Gtk.Overflow.HIDDEN)

        def show(texture):
            cover.set_from_paintable(texture)

        self.window.app.covers.get(self.album, show)
        box.append(cover)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
        info.append(Gtk.Label(label=self.album["album"] or _("Onbekend album"), xalign=0, wrap=True,
                              css_classes=["title-1"]))
        info.append(Gtk.Label(label=self.album["artist"] or _("Onbekende artiest"), xalign=0, wrap=True,
                              css_classes=["title-4"]))
        details = []
        if self.album.get("year"):
            details.append(str(self.album["year"]))
        details.append(ngettext("{n} nummer", "{n} nummers", len(self.tracks)).format(n=len(self.tracks)))
        total = sum(t["duration"] or 0 for t in self.tracks)
        if total:
            details.append(format_time(total))
        sources = {"folder": _("map"), "jellyfin": "Jellyfin"}
        details.append(join_and(sorted({sources.get(t["source"], t["source"]) for t in self.tracks})))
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
        row.add_prefix(Gtk.Label(label=number, width_chars=4, xalign=1, css_classes=["dim-label", "numeric"]))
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

