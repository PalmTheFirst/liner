"""Artiestenpagina en de tab 'Artiesten'."""

import random

from gi.repository import Adw, Gio, GLib, GObject, Gtk, Pango

from ..core import discover, wiki
from ..i18n import _, format_number, ngettext
from . import look
from .widgets import Shelf, album_card, cover_image
from .utils import format_time, run_async
from .wikicard import WikiCard, web_info_enabled


def esc(text):
    return GLib.markup_escape_text(text or "")


def artist_details(artist):
    parts = [ngettext("{n} album", "{n} albums", artist["albums"]).format(n=artist["albums"]),
             ngettext("{n} nummer", "{n} nummers", artist["tracks"]).format(n=format_number(artist["tracks"]))]
    if artist["plays"]:
        parts.append(ngettext("{n} keer beluisterd", "{n} keer beluisterd", artist["plays"]).format(
            n=format_number(artist["plays"])))
    return " · ".join(parts)


class ArtistPage(Adw.NavigationPage):
    def __init__(self, window, artist):
        super().__init__(title=artist["name"], tag="artist:" + artist["name"].casefold())
        self.window = window
        self.app = window.app
        self.artist = artist
        library = self.app.library
        self.albums = library.artist_albums(artist["name"])
        self.tracks = library.artist_tracks(artist["name"])
        source = self.app.covers.artist_source(artist)

        view = Adw.ToolbarView(css_classes=["blur-page"])
        view.add_top_bar(Adw.HeaderBar())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=32, margin_top=24, margin_bottom=36,
                          margin_start=24, margin_end=24)

        # Kop: foto, naam, cijfers, afspelen
        head = Gtk.Box(spacing=28)
        avatar = Adw.Avatar(size=200, text=artist["name"], show_initials=True, css_classes=["cover-shadow"])
        self.app.covers.get(source, avatar.set_custom_image)
        head.append(avatar)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
        info.append(Gtk.Label(label=_("ARTIEST"), xalign=0, css_classes=["caption-heading", "accent"]))
        info.append(Gtk.Label(label=artist["name"], xalign=0, wrap=True, css_classes=["title-1", "artist-name"]))
        info.append(Gtk.Label(label=artist_details(artist), xalign=0, css_classes=["dim-label"]))
        actions = Gtk.Box(spacing=12, margin_top=12)
        play = Gtk.Button(label=_("Afspelen"), css_classes=["pill", "suggested-action"])
        play.connect("clicked", lambda *_: self._play(False))
        actions.append(play)
        shuffle = Gtk.Button(icon_name="media-playlist-shuffle-symbolic", tooltip_text=_("Willekeurig"),
                             css_classes=["circular"], valign=Gtk.Align.CENTER)
        shuffle.connect("clicked", lambda *_: self._play(True))
        actions.append(shuffle)
        info.append(actions)
        head.append(info)
        content.append(head)

        if web_info_enabled(self.app):
            card = WikiCard(_("Over {name}").format(name=artist["name"]), collapsed_lines=6)
            card.load(wiki.artist_info, artist["name"], artist.get("mbid"))
            content.append(card)

        # Populair: meest beluisterd (of anders de eerste nummers)
        popular = self.tracks[:5]
        if popular:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            played = any(t["play_count"] for t in popular)
            section.append(Gtk.Label(label=_("Populair") if played else _("Nummers"), xalign=0,
                                     css_classes=["title-3"]))
            listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
            for index, track in enumerate(popular):
                listbox.append(self._track_row(index, track))
            listbox.connect("row-activated", lambda _l, row: self.window.player.play_tracks(self.tracks, row.index))
            section.append(listbox)
            content.append(section)

        # Albums
        if self.albums:
            shelf = Shelf(_("Albums"))
            for album in self.albums:
                shelf.add(album_card(window, album, subtitle=str(album["year"] or "")))
            content.append(shelf)

        # Lijkt op
        self.related = Shelf(_("Lijkt op"), _("Artiesten uit je bibliotheek eerst, daarna nieuwe tips"))
        self.related.set_visible(False)
        content.append(self.related)
        if self.app.config.get("discover", True):
            run_async(discover.related, library, artist["name"], on_done=self._show_related,
                      on_error=lambda _e: None)

        clamp = Adw.Clamp(maximum_size=1240, tightening_threshold=1000, child=content)
        view.set_content(Gtk.ScrolledWindow(child=clamp, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.backdrop = look.BlurBin(child=view, height=560)
        self.set_child(self.backdrop)
        self.app.covers.get_look(source, self._apply_look)

    def _apply_look(self, result):
        self.backdrop.set_texture(result[0])
        look.set_accent(self, result[1])

    def _track_row(self, index, track):
        row = Adw.ActionRow(title=esc(track["title"]), subtitle=esc(track["album"]), activatable=True)
        row.index = index
        row.add_prefix(Gtk.Label(label=str(index + 1), width_chars=2, xalign=1, css_classes=["dim-label", "numeric"]))
        cover = cover_image(40)
        album = self.app.album_for(track)
        if album:
            self.app.covers.get(album, cover.set_from_paintable)
        row.add_prefix(cover)
        if track["play_count"]:
            row.add_suffix(Gtk.Label(label=ngettext("{n} keer", "{n} keer", track["play_count"]).format(
                n=track["play_count"]), css_classes=["dim-label", "caption"]))
        row.add_suffix(Gtk.Label(label=format_time(track["duration"]), css_classes=["dim-label", "numeric"]))
        return row

    def _play(self, shuffle):
        # Op albumvolgorde (nieuwste album eerst), of willekeurig.
        order = {a["album_key"]: i for i, a in enumerate(self.albums)}
        tracks = sorted(self.tracks, key=lambda t: (order.get(t["album_key"], 999), t["disc_no"] or 1,
                                                    t["track_no"] or 999))
        if shuffle:
            random.shuffle(tracks)
        self.window.player.play_tracks(tracks, 0)

    def _show_related(self, entries):
        if not entries:
            return
        from .home import ArtistDialog

        for entry in entries[:16]:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=140)
            avatar = Adw.Avatar(size=140, text=entry["name"], show_initials=True)
            self.app.covers.remote(entry.get("picture"), avatar.set_custom_image)
            box.append(avatar)
            box.append(Gtk.Label(label=entry["name"], ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                                 css_classes=["heading"]))
            box.append(Gtk.Label(label=_("In je bibliotheek") if entry["owned"] else _("Nieuw voor jou"),
                                 css_classes=["caption", "accent" if entry["owned"] else "dim-label"]))
            button = Gtk.Button(child=box, css_classes=["flat", "album-card"])
            if entry["owned"]:
                button.connect("clicked", lambda _b, n=entry["owned"]: self.window.open_artist(n))
            else:
                button.connect("clicked", lambda _b, e=entry: ArtistDialog(self.window, e).present(self.window))
            self.related.add(button)
        self.related.set_visible(True)


# ------------------------------------------------------------------- tab


class ArtistItem(GObject.Object):
    def __init__(self, data):
        super().__init__()
        self.data = data


class ArtistsView(Gtk.Box):
    """Alle artiesten in een raster met foto's (van Jellyfin of Deezer)."""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.app = window.app
        self.store = Gio.ListStore(item_type=ArtistItem)
        self._filter = Gtk.CustomFilter.new(self._matches)
        filtered = Gtk.FilterListModel(model=self.store, filter=self._filter)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup)
        factory.connect("bind", self._bind)
        grid = Gtk.GridView(model=Gtk.NoSelection(model=filtered), factory=factory, max_columns=12,
                            single_click_activate=True, css_classes=["album-grid"])
        grid.connect("activate", lambda _g, pos: self.window.open_artist(filtered.get_item(pos).data["name"]))
        self.append(Gtk.ScrolledWindow(child=grid, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.search_text = ""

    def reload(self):
        self.store.splice(0, self.store.get_n_items(), [ArtistItem(a) for a in self.app.library.artists()])

    def set_search(self, text):
        self.search_text = text.strip().casefold()
        self._filter.changed(Gtk.FilterChange.DIFFERENT)

    def _matches(self, item):
        return not self.search_text or self.search_text in item.data["name"].casefold()

    def _setup(self, _factory, item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=170)
        box.append(Adw.Avatar(size=150, show_initials=True, halign=Gtk.Align.CENTER, css_classes=["cover-shadow"]))
        box.append(Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["heading"]))
        box.append(Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["dim-label", "caption"]))
        item.set_child(box)

    def _bind(self, _factory, item):
        artist = item.get_item().data
        box = item.get_child()
        avatar = box.get_first_child()
        name = avatar.get_next_sibling()
        details = name.get_next_sibling()
        avatar.set_text(artist["name"])
        avatar.set_custom_image(None)
        name.set_label(artist["name"])
        details.set_label(ngettext("{n} album", "{n} albums", artist["albums"]).format(n=artist["albums"]))
        key = artist["name"]
        box.artist_key = key

        def show(texture):
            if getattr(box, "artist_key", None) == key:
                avatar.set_custom_image(texture)

        self.app.covers.get(self.app.covers.artist_source(artist), show)

