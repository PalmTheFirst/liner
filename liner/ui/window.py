import random
import threading
import time

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from .. import APP_NAME
from ..core import scanner
from ..i18n import _, format_number, ngettext
from ..player import Player
from . import look
from .album import AlbumPage
from .artist import ArtistPage, ArtistsView
from .home import HomePage
from .nowplaying import NowPlayingPanel
from .playerbar import PlayerBar
from .sources import choose_folders, open_jellyfin_login
from .utils import run_async


class AlbumItem(GObject.Object):
    def __init__(self, data):
        super().__init__()
        self.data = data


class LinerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, default_width=1100, default_height=720)
        self.app = app
        self._scanning = False
        self._cancel = threading.Event()
        self.checks_cancel = threading.Event()
        self._checks_page = None

        self.player = Player(self._uri_for)
        self.player.connect("error", lambda _p, msg: self.toast(_("Kan niet afspelen: {msg}").format(msg=msg)))
        self._counted = False
        self.player.connect("track-changed", self._on_track_changed)
        self.player.connect("position", self._on_position)

        self.toasts = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.nav.add(self._build_albums_page())
        self.nav.connect("popped", lambda _nav, page: hasattr(page, "cleanup") and page.cleanup())

        # Speelt nu-paneel rechts (zoals in Gelei), afspeelbalk onderaan over de hele breedte.
        self.now_playing = NowPlayingPanel(self)
        self.split = Adw.OverlaySplitView(sidebar_position=Gtk.PackType.END, show_sidebar=False,
                                          min_sidebar_width=340, max_sidebar_width=420, sidebar_width_fraction=0.3,
                                          enable_show_gesture=False, content=self.nav, sidebar=self.now_playing)
        outer = Adw.ToolbarView(content=self.split)
        self.playerbar = PlayerBar(self)
        outer.add_bottom_bar(self.playerbar.frame)
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 860sp"))
        breakpoint.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(breakpoint)
        for name, callback in (("now-playing", self._toggle_now_playing), ("lyrics", self._toggle_lyrics)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        app.set_accels_for_action("win.now-playing", ["<Control>p"])
        app.set_accels_for_action("win.lyrics", ["<Control>l"])
        self.toasts.set_child(outer)
        self.set_content(self.toasts)

        key = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_key)
        self.add_controller(key)

        self.reload()
        if app.config.folders or app.jellyfin:
            self.rescan()

    # --------------------------------------------------------------- opbouw

    def _build_albums_page(self):
        header = Adw.HeaderBar()
        self.views = Adw.ViewStack(vhomogeneous=False)
        header.set_title_widget(Adw.ViewSwitcher(stack=self.views, policy=Adw.ViewSwitcherPolicy.WIDE))

        self.search_button = Gtk.ToggleButton(icon_name="system-search-symbolic", tooltip_text=_("Zoeken"))
        header.pack_start(self.search_button)
        self.spinner = Adw.Spinner(visible=False, tooltip_text=_("Bibliotheek wordt bijgewerkt"))
        header.pack_start(self.spinner)
        checks = Gtk.Button(icon_name="checkbox-checked-symbolic",
                            tooltip_text=_("Controle: vergelijken met MusicBrainz"))
        checks.connect("clicked", lambda *_: self.open_checks())
        header.pack_start(checks)

        menu = Gio.Menu()
        section = Gio.Menu()
        section.append(_("Bibliotheek bijwerken"), "app.rescan")
        section.append(_("Voorkeuren"), "app.preferences")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append(_("Over {name}").format(name=APP_NAME), "app.about")
        section.append(_("Afsluiten"), "app.quit")
        menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text=_("Hoofdmenu")))

        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Zoek op album of artiest"), hexpand=True)
        self.search_entry.connect("search-changed", self._on_search)
        clamp = Adw.Clamp(maximum_size=480, child=self.search_entry)
        search_bar = Gtk.SearchBar(child=clamp, key_capture_widget=self)
        search_bar.connect_entry(self.search_entry)
        self.search_button.bind_property("active", search_bar, "search-mode-enabled",
                                         GObject.BindingFlags.BIDIRECTIONAL)

        # Leeg: uitleg en knoppen om een bron toe te voegen.
        empty = Adw.StatusPage(icon_name="folder-music-symbolic", title=_("Nog geen muziek"),
                               description=_("Kies één of meer mappen met muziek (ook op een netwerkschijf) "
                                             "of koppel je Jellyfin-server."))
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        add = Gtk.Button(label=_("Mappen kiezen…"), css_classes=["pill", "suggested-action"])
        add.connect("clicked", lambda *_: choose_folders(self, self.app))
        buttons.append(add)
        link = Gtk.Button(label=_("Jellyfin koppelen…"), css_classes=["pill"])
        link.connect("clicked", lambda *_: open_jellyfin_login(self, self.app))
        buttons.append(link)
        empty.set_child(buttons)

        # Albums in een raster.
        self.store = Gio.ListStore(item_type=AlbumItem)
        self._filter = Gtk.CustomFilter.new(self._matches)
        filtered = Gtk.FilterListModel(model=self.store, filter=self._filter)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_tile)
        factory.connect("bind", self._bind_tile)
        grid = Gtk.GridView(model=Gtk.NoSelection(model=filtered), factory=factory, max_columns=12,
                            single_click_activate=True, css_classes=["album-grid"])
        grid.connect("activate", lambda _g, pos: self.open_album(filtered.get_item(pos).data))
        scrolled = Gtk.ScrolledWindow(child=grid, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(empty, "empty")
        self.stack.add_named(scrolled, "albums")

        self.home = HomePage(self)
        self.views.add_titled_with_icon(self.home, "home", _("Start"), "go-home-symbolic")
        self.views.add_titled_with_icon(self.stack, "albums", _("Albums"), "media-optical-cd-audio-symbolic")
        self.artists = ArtistsView(self)
        self.views.add_titled_with_icon(self.artists, "artists", _("Artiesten"), "system-users-symbolic")
        self.views.connect("notify::visible-child-name", lambda *_: self.update_backdrop())
        self.search_button.connect("toggled", lambda b: b.get_active() and self.views.get_visible_child_name() == "home"
                                   and self.views.set_visible_child_name("albums"))

        view = Adw.ToolbarView(content=self.views, css_classes=["blur-page"])
        view.add_top_bar(header)
        view.add_top_bar(search_bar)
        # De wazige hoes van de startpagina loopt door achter de kopbalk.
        self.main_backdrop = look.BlurBin(child=view, height=560)
        return Adw.NavigationPage(title=APP_NAME, tag="albums", child=self.main_backdrop)

    def update_backdrop(self):
        on_home = self.views.get_visible_child_name() == "home"
        self.main_backdrop.set_texture(self.home.backdrop if on_home else None)

    def _setup_tile(self, _factory, item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["album-tile"])
        cover = Gtk.Stack(css_classes=["cover", "cover-shadow"], overflow=Gtk.Overflow.HIDDEN,
                          width_request=170, height_request=170, halign=Gtk.Align.CENTER)
        cover.add_named(Gtk.Image(icon_name="media-optical-cd-audio-symbolic", pixel_size=64,
                                  css_classes=["dim-label"]), "placeholder")
        cover.add_named(Gtk.Picture(content_fit=Gtk.ContentFit.COVER), "picture")
        box.append(cover)
        box.append(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, hexpand=True, css_classes=["heading"]))
        box.append(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["dim-label", "caption"]))
        item.set_child(box)

    def _bind_tile(self, _factory, item):
        album = item.get_item().data
        box = item.get_child()
        cover = box.get_first_child()
        title = cover.get_next_sibling()
        artist = title.get_next_sibling()
        title.set_label(album["album"] or _("Onbekend album"))
        artist.set_label(album["artist"] or _("Onbekende artiest"))
        cover.set_visible_child_name("placeholder")
        key = album["album_key"]
        box.album_key = key

        def show(texture):
            if getattr(box, "album_key", None) == key:  # tegel is intussen niet hergebruikt
                cover.get_child_by_name("picture").set_paintable(texture)
                cover.set_visible_child_name("picture")

        self.app.covers.get(album, show)

    def _matches(self, item):
        text = self.search_entry.get_text().strip().casefold()
        if not text:
            return True
        album = item.data
        return text in (album["album"] or "").casefold() or text in (album["artist"] or "").casefold()

    # ------------------------------------------------------------ bibliotheek

    def reload(self):
        albums = self.app.library.albums()
        self.store.splice(0, self.store.get_n_items(), [AlbumItem(a) for a in albums])
        self.stack.set_visible_child_name("albums" if albums else "empty")
        self.app.albums_by_key = {a["album_key"]: a for a in albums}
        self.artists.reload()
        self.spinner.set_tooltip_text(ngettext("{n} album", "{n} albums", len(albums)).format(
            n=format_number(len(albums))))
        self.home.refresh()

    def rescan(self):
        if self._scanning:
            return
        self._scanning = True
        self._cancel.clear()
        self.spinner.set_visible(True)
        self.spinner.set_tooltip_text(_("Bibliotheek bijwerken…"))

        def progress(state):
            GLib.idle_add(self._show_progress, state)

        def done(unavailable):
            self._scanning = False
            self.spinner.set_visible(False)
            self.reload()
            for source in unavailable:
                self.toast(_("Niet bereikbaar: {source}").format(source=source))

        def failed(error):
            self._scanning = False
            self.spinner.set_visible(False)
            self.reload()
            self.toast(_("Bijwerken mislukt: {error}").format(error=error))

        run_async(scanner.rescan, self.app.config, self.app.library, progress, self._cancel.is_set,
                  on_done=done, on_error=failed)

    def _show_progress(self, state):
        kind, _source, n = state
        if self._scanning:
            text = (_("Jellyfin: {n} nummers") if kind == "jellyfin" else _("Mappen: {n} bestanden"))
            self.spinner.set_tooltip_text(text.format(n=format_number(n)))
        return GLib.SOURCE_REMOVE

    # ------------------------------------------------------------- navigatie

    def open_album(self, album):
        self.nav.push(AlbumPage(self, album))

    def open_artist(self, name):
        artist = self.app.library.artist(name)
        if not artist:
            self.toast(_("{name} staat niet in je bibliotheek").format(name=name))
            return
        existing = self.nav.find_page("artist:" + artist["name"].casefold())
        if existing:
            self.nav.pop_to_page(existing)
        else:
            self.nav.push(ArtistPage(self, artist))

    def _on_search(self, entry):
        self._filter.changed(Gtk.FilterChange.DIFFERENT)
        self.artists.set_search(entry.get_text())

    # ------------------------------------------------------------- Speelt nu

    def _toggle_now_playing(self, *_args):
        if self.player.current is None:
            return
        show = not (self.split.get_show_sidebar() and self.now_playing.pages.get_visible_child_name() == "playing")
        self.now_playing.show_page("playing")
        self.split.set_show_sidebar(show)

    def _toggle_lyrics(self, *_args):
        if self.player.current is None:
            return
        show = not (self.split.get_show_sidebar() and self.now_playing.pages.get_visible_child_name() == "lyrics")
        self.now_playing.show_page("lyrics")
        self.split.set_show_sidebar(show)

    def close_now_playing(self):
        self.split.set_show_sidebar(False)

    def play_album(self, album, shuffle=False):
        tracks = self.app.library.album_tracks(album["album_key"])
        if shuffle:
            random.shuffle(tracks)
        self.player.play_tracks(tracks, 0)

    # ---------------------------------------------------------- luisteren

    def _on_track_changed(self, _player):
        self._counted = False

    def _on_position(self, _player, position, duration):
        """Een nummer telt als beluisterd na de helft (of na 4 minuten), net als bij scrobbelen."""
        track = self.player.current
        if self._counted or not track or duration < 20 or position < min(duration / 2, 240):
            return
        self._counted = True
        self.app.library.record_play(track["id"], time.time())
        if track["source"] == "jellyfin" and self.app.jellyfin:
            run_async(self.app.jellyfin.mark_played, track["ref"], on_error=lambda _e: None)
        self.home.refresh()

    def open_checks(self):
        from .mbview import ChecksPage

        if self._checks_page is None:
            self._checks_page = ChecksPage(self)
        if self.nav.find_page("checks") is None:
            self.nav.push(self._checks_page)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def _uri_for(self, track):
        if track["source"] == "jellyfin" and self.app.jellyfin:
            return self.app.jellyfin.stream_url(track["ref"])
        return Gio.File.new_for_path(track["ref"]).get_uri()

    def _on_key(self, _ctrl, keyval, _code, state):
        if isinstance(self.get_focus(), Gtk.Editable):
            return False
        if keyval == Gdk.KEY_space and not state & Gdk.ModifierType.CONTROL_MASK:
            self.player.toggle()
            return True
        if keyval == Gdk.KEY_f and state & Gdk.ModifierType.CONTROL_MASK:
            self.search_button.set_active(True)
            return True
        return False

    def cleanup(self):
        self._cancel.set()
        self.checks_cancel.set()
        self.player.shutdown()
