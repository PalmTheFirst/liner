"""Startpagina: verder luisteren, recent en meest beluisterd, nieuw, lang niet gehoord en advies."""

import random
import time

from gi.repository import Adw, GLib, Gtk, Pango

from ..core import discover
from ..i18n import _, join_and, ngettext
from . import look
from .utils import run_async
from .widgets import Shelf, album_card, cover_image


def esc(text):
    return GLib.markup_escape_text(text or "")


class HomePage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.app = window.app
        self._suggestions = None
        self._loading_suggestions = False
        self._pending_refresh = False

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=36, margin_top=24,
                               margin_bottom=36, margin_start=24, margin_end=24)
        clamp = Adw.Clamp(maximum_size=1240, tightening_threshold=1000, child=self.content)
        self.scrolled = Gtk.ScrolledWindow(child=clamp, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.append(self.scrolled)
        self.backdrop = None   # wazige hoes; het venster tekent hem achter de kopbalk en deze pagina

    # ----------------------------------------------------------------- opbouw

    def refresh(self):
        """Opnieuw opbouwen (na een scan of als er iets beluisterd is)."""
        if not self.get_mapped():
            self._pending_refresh = True
            return
        self._pending_refresh = False
        position = self.scrolled.get_vadjustment().get_value()
        while child := self.content.get_first_child():
            self.content.remove(child)

        library = self.app.library
        now = time.time()
        home = library.home(now)
        recent_tracks = library.recent_tracks(1)

        hero_album = None
        if recent_tracks:
            hero_album = next((a for a in home["recent"] if a["album_key"] == recent_tracks[0]["album_key"]), None)
        hero_label = _("Verder luisteren")
        if hero_album is None and home["never"]:
            hero_album = random.choice(home["never"])
            hero_label = _("Probeer eens")
        if hero_album:
            self.content.append(self._hero(hero_album, hero_label))
            self.app.covers.get_look(hero_album, self._apply_look)
        else:
            self.backdrop = None
            self.window.update_backdrop()

        top = library.top_tracks(10)
        if top:
            self.content.append(self._top_tracks(top))

        def shelf(title, albums, subtitle=None, caption=None):
            if not albums:
                return
            s = Shelf(title, subtitle)
            for album in albums:
                s.add(album_card(self.window, album, subtitle=caption(album) if caption else None))
            self.content.append(s)

        shelf(_("Recent beluisterd"), home["recent"])
        shelf(_("Nieuw toegevoegd"), home["added"])
        shelf(_("Lang niet gehoord"), home["forgotten"], _("Albums die je vaak luisterde, maar al een tijd niet meer"))
        never = list(home["never"])
        random.Random(time.strftime("%Y%m%d")).shuffle(never)  # elke dag een andere selectie
        shelf(_("Nog nooit beluisterd"), never[:16], _("Uit je eigen bibliotheek, elke dag een nieuwe selectie"))

        if self.app.config.get("discover", True):
            self.discover = Shelf(_("Ontdekken"), _("Artiesten die lijken op wat jij veel luistert"))
            self.content.append(self.discover)
            self._fill_discover()

        if not self.content.get_first_child():
            self.content.append(Adw.StatusPage(icon_name="folder-music-symbolic", title=_("Nog geen muziek"),
                                               description=_("Voeg een map of je Jellyfin-server toe in de "
                                                             "Voorkeuren.")))
        GLib.idle_add(lambda: self.scrolled.get_vadjustment().set_value(position) and False)

    def mark_stale(self):
        """Na het luisteren: bij de volgende keer tonen opnieuw opbouwen, niet terwijl je kijkt.

        Alles opnieuw opbouwen kost even tijd en laat de pagina verspringen; midden in een nummer
        voelt dat schokkerig aan.
        """
        self._pending_refresh = True

    def do_map(self):
        Gtk.Box.do_map(self)
        if self._pending_refresh:
            GLib.idle_add(lambda: self.refresh() and False)

    def _apply_look(self, result):
        texture, accent = result
        self.backdrop = texture
        self.window.update_backdrop()
        look.set_accent(self.hero, accent)

    def _hero(self, album, label):
        box = Gtk.Box(spacing=28, css_classes=["hero"])
        cover = cover_image(220)
        self.app.covers.get(album, cover.set_from_paintable)
        cover_button = Gtk.Button(child=cover, css_classes=["flat", "hero-cover"], valign=Gtk.Align.CENTER)
        cover_button.connect("clicked", lambda *_: self.window.open_album(album))
        box.append(cover_button)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
        info.append(Gtk.Label(label=label.upper(), xalign=0, css_classes=["caption-heading", "accent"]))
        info.append(Gtk.Label(label=album["album"], xalign=0, wrap=True, css_classes=["title-1"]))
        info.append(Gtk.Label(label=album["artist"] or "", xalign=0, wrap=True, css_classes=["title-4"]))
        details = [str(album["year"]) if album.get("year") else None,
                   ngettext("{n} nummer", "{n} nummers", album["tracks"]).format(n=album["tracks"])]
        info.append(Gtk.Label(label=" · ".join(d for d in details if d), xalign=0, css_classes=["dim-label"]))
        actions = Gtk.Box(spacing=12, margin_top=12)
        play = Gtk.Button(label=_("Afspelen"), css_classes=["pill", "suggested-action"])
        play.connect("clicked", lambda *_: self.window.play_album(album))
        actions.append(play)
        shuffle = Gtk.Button(icon_name="media-playlist-shuffle-symbolic", tooltip_text=_("Willekeurig"),
                             css_classes=["circular"], valign=Gtk.Align.CENTER)
        shuffle.connect("clicked", lambda *_: self.window.play_album(album, shuffle=True))
        actions.append(shuffle)
        info.append(actions)
        box.append(info)
        self.hero = box
        return box

    def _top_tracks(self, tracks):
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        section.append(Gtk.Label(label=_("Meest beluisterd"), xalign=0, css_classes=["title-3"]))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=1,
                           column_spacing=12, row_spacing=4, homogeneous=True, activate_on_single_click=True)
        albums = {a["album_key"]: a for a in self.app.library.albums()}
        for index, track in enumerate(tracks):
            row = Gtk.Box(spacing=12, css_classes=["track-tile"])
            row.append(Gtk.Label(label=str(index + 1), width_chars=2, xalign=1, css_classes=["dim-label", "numeric"]))
            cover = cover_image(44)
            album = albums.get(track["album_key"])
            if album:
                self.app.covers.get(album, cover.set_from_paintable)
            row.append(cover)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
            text.append(Gtk.Label(label=track["title"] or "", xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                  css_classes=["heading"]))
            text.append(Gtk.Label(label=track["artist"] or track["album_artist"] or "", xalign=0,
                                  ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label", "caption"]))
            row.append(text)
            row.append(Gtk.Label(label=ngettext("{n} keer", "{n} keer", track["play_count"]).format(
                n=track["play_count"]), css_classes=["dim-label", "caption", "numeric"]))
            child = Gtk.FlowBoxChild(child=row)
            child.track_index = index
            flow.append(child)
        flow.connect("child-activated", lambda _f, child: self.window.player.play_tracks(tracks, child.track_index))
        section.append(flow)
        return section

    # --------------------------------------------------------------- advies

    def _fill_discover(self):
        if self._suggestions is not None:
            self._show_suggestions(self._suggestions)
            return
        spinner = Adw.Spinner(halign=Gtk.Align.START, margin_start=12, height_request=48)
        self.discover.add(spinner)
        if self._loading_suggestions:
            return
        self._loading_suggestions = True

        def done(result):
            self._loading_suggestions = False
            self._suggestions = result or []
            self._show_suggestions(self._suggestions)

        def failed(_error):
            self._loading_suggestions = False
            self.discover.set_visible(False)

        run_async(discover.suggest, self.app.library, on_done=done, on_error=failed)

    def _show_suggestions(self, suggestions):
        shelf = getattr(self, "discover", None)
        if shelf is None or shelf.get_parent() is None:
            return
        while child := shelf.row.get_first_child():
            shelf.row.remove(child)
        if not suggestions:
            shelf.set_visible(False)
            return
        for entry in suggestions:
            shelf.add(self._artist_card(entry))

    def _artist_card(self, entry):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=150)
        avatar = Adw.Avatar(size=150, text=entry["name"], show_initials=True)
        self.app.covers.remote(entry.get("picture"), avatar.set_custom_image)
        box.append(avatar)
        box.append(Gtk.Label(label=entry["name"], ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                             css_classes=["heading"]))
        box.append(Gtk.Label(label=_("Omdat je {names} luistert").format(names=join_and(entry["because"][:2])),
                             wrap=True, justify=Gtk.Justification.CENTER, lines=2,
                             ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                             css_classes=["dim-label", "caption"]))
        button = Gtk.Button(child=box, css_classes=["flat", "album-card"])
        button.connect("clicked", lambda *_: ArtistDialog(self.window, entry).present(self.window))
        return button


class ArtistDialog(Adw.Dialog):
    """Een voorgestelde artiest: albums, en links om te luisteren of te kopen."""

    def __init__(self, window, entry):
        super().__init__(title=entry["name"], content_width=560, content_height=640)
        self.window = window
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=24,
                      margin_start=24, margin_end=24)

        top = Gtk.Box(spacing=18)
        avatar = Adw.Avatar(size=96, text=entry["name"], show_initials=True)
        window.app.covers.remote(entry.get("picture"), avatar.set_custom_image)
        top.append(avatar)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        info.append(Gtk.Label(label=entry["name"], xalign=0, wrap=True, css_classes=["title-2"]))
        info.append(Gtk.Label(label=_("Omdat je {names} luistert").format(names=join_and(entry["because"])),
                              xalign=0, wrap=True, css_classes=["dim-label"]))
        links = Gtk.Box(spacing=8, margin_top=6)
        for label, uri in (("Deezer", entry["link"]), ("Bandcamp", discover.bandcamp_url(entry["name"]))):
            b = Gtk.Button(label=label, css_classes=["pill", "small-pill"])
            b.connect("clicked", lambda _b, u=uri: Gtk.UriLauncher.new(u).launch(self.window, None, None))
            links.append(b)
        info.append(links)
        top.append(info)
        box.append(top)

        self.albums = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        box.append(self.albums)
        self.spinner = Adw.Spinner(height_request=48)
        box.append(self.spinner)
        view.set_content(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.set_child(view)
        run_async(discover.artist_albums, entry["id"], on_done=self._show, on_error=lambda _e: self._show([]))

    def _show(self, albums):
        self.spinner.set_visible(False)
        kinds = {"album": _("Album"), "ep": "EP", "single": _("Single"), "compile": _("Verzamelalbum")}
        for album in albums[:30]:
            row = Adw.ActionRow(title=esc(album["title"]),
                                subtitle=esc(" · ".join(x for x in (kinds.get(album["type"], ""), album["year"]) if x)),
                                activatable=bool(album.get("link")))
            cover = cover_image(56)
            self.window.app.covers.remote(album.get("cover"), cover.set_from_paintable)
            row.add_prefix(cover)
            if album.get("link"):
                row.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
                row.connect("activated", lambda _r, u=album["link"]: Gtk.UriLauncher.new(u).launch(
                    self.window, None, None))
            self.albums.append(row)
        if not albums:
            self.albums.append(Adw.ActionRow(title=_("Geen albums gevonden")))
