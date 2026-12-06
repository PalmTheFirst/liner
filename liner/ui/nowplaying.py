"""'Speelt nu'-paneel aan de rechterkant: grote hoes, bediening, wachtrij, songtekst en achtergrond-
informatie van Wikipedia over het nummer, het album en de artiest.

Zelfde opbouw als in Gelei. Achtergrond en accentkleur komen van de hoes van het nummer.
"""

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..core import wiki
from ..i18n import _
from . import look
from .lyricsview import LyricsView
from .utils import format_time, quality, quality_tag
from .widgets import cover_image
from .wikicard import WikiCard, web_info_enabled

QUEUE_PREVIEW = 5


def scroll_passthrough(scale):
    """Het scrollwiel verschuift de schuifbalk niet, maar scrolt het paneel eromheen."""
    controller = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
    controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def on_scroll(ctrl, _dx, dy):
        scrolled = scale.get_ancestor(Gtk.ScrolledWindow)
        if scrolled is not None and dy:
            adj = scrolled.get_vadjustment()
            delta = dy if ctrl.get_unit() == Gdk.ScrollUnit.SURFACE else dy * 50
            adj.set_value(adj.get_value() + delta)
        return True

    controller.connect("scroll", on_scroll)
    scale.add_controller(controller)


def track_tile(app, track):
    """Hoesje, titel, artiest en duur van een nummer op één regel."""
    box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=8, margin_end=10)
    cover = cover_image(40)
    album = app.album_for(track)
    if album:
        app.covers.get(album, cover.set_from_paintable)
    box.append(cover)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
    text.append(Gtk.Label(label=track["title"] or "", xalign=0, ellipsize=Pango.EllipsizeMode.END,
                          max_width_chars=1))
    text.append(Gtk.Label(label=track["artist"] or track["album_artist"] or "", xalign=0,
                          ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["dim-label", "caption"]))
    box.append(text)
    box.append(Gtk.Label(label=format_time(track["duration"]), css_classes=["dim-label", "numeric", "caption"]))
    return box


class QueueRow(Gtk.ListBoxRow):
    def __init__(self, app, index, track):
        super().__init__(child=track_tile(app, track))
        self.index = index


class NowPlayingPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.app = window.app
        player = self.player = window.player
        self._seek_lock = 0
        self._show_all_queue = False
        self._queue_idle = 0
        self._queue_stale = False
        self._web_loaded_for = None

        self.backdrop = look.BlurBin()
        self.backdrop.add_css_class("sidebar-blur")
        self.backdrop.set_vexpand(True)
        self.append(self.backdrop)

        toolbar = Adw.ToolbarView(css_classes=["blur-page"])
        header = Adw.HeaderBar()
        self.pages = Adw.ViewStack(vexpand=True)
        switcher = Adw.InlineViewSwitcher(stack=self.pages, display_mode=Adw.InlineViewSwitcherDisplayMode.LABELS,
                                          css_classes=["round", "flat"])
        header.set_title_widget(switcher)
        header.pack_start(Gtk.Button(icon_name="sidebar-show-right-symbolic", tooltip_text=_("Paneel verbergen"),
                                     action_name="win.hide-now-playing"))
        toolbar.add_top_bar(header)

        self.scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=20, margin_end=20,
                          margin_top=6, margin_bottom=24)
        self.scrolled.set_child(content)
        self.pages.add_titled_with_icon(self.scrolled, "playing", _("Speelt nu"), "media-playback-start-symbolic")
        self.lyrics = LyricsView(window, player)
        self.pages.add_titled_with_icon(self._lyrics_page(), "lyrics", _("Songtekst"),
                                        "media-view-subtitles-symbolic")
        self.pages.connect("notify::visible-child-name", lambda *_: self._on_page_changed())
        toolbar.set_content(self.pages)
        self.backdrop.set_child(toolbar)

        # Hoes
        self.cover = cover_image(300)
        cover_button = Gtk.Button(child=self.cover, tooltip_text=_("Naar album"), halign=Gtk.Align.CENTER,
                                  css_classes=["flat", "cover-button"])
        cover_button.connect("clicked", lambda *_: self._open_album())
        content.append(cover_button)

        # Titel, artiest, album
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=4)
        self.title = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2,
                               ellipsize=Pango.EllipsizeMode.END, css_classes=["title-2"])
        text.append(self.title)
        self.artist_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.artist_button = Gtk.Button(child=self.artist_label, halign=Gtk.Align.START, tooltip_text=_("Naar artiest"),
                                        css_classes=["flat", "inline-link"])
        self.artist_button.connect("clicked", lambda *_: self._open_artist())
        text.append(self.artist_button)
        self.album_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label"])
        self.album_button = Gtk.Button(child=self.album_label, halign=Gtk.Align.START, tooltip_text=_("Naar album"),
                                       css_classes=["flat", "inline-link"])
        self.album_button.connect("clicked", lambda *_: self._open_album())
        text.append(self.album_button)
        content.append(text)

        # Kwaliteit
        row = Gtk.Box(spacing=6)
        self.tag = Gtk.Label(visible=False, valign=Gtk.Align.CENTER, css_classes=["quality-tag"])
        self.quality = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True,
                                 css_classes=["caption", "quality-label"])
        row.append(self.tag)
        row.append(self.quality)
        content.append(row)

        # Tijdlijn
        timeline = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.scale = Gtk.Scale(draw_value=False, hexpand=True, css_classes=["np-scale"])
        self.scale.set_range(0, 1)
        self.scale.connect("change-value", self._on_scale)
        scroll_passthrough(self.scale)
        timeline.append(self.scale)
        times = Gtk.Box()
        self.pos_label = Gtk.Label(label="0:00", xalign=0, hexpand=True, margin_start=10,
                                   css_classes=["numeric", "caption", "dim-label"])
        self.dur_label = Gtk.Label(label="0:00", xalign=1, margin_end=10, css_classes=["numeric", "caption", "dim-label"])
        times.append(self.pos_label)
        times.append(self.dur_label)
        timeline.append(times)
        content.append(timeline)

        # Bediening
        controls = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.shuffle = Gtk.ToggleButton(icon_name="media-playlist-shuffle-symbolic", tooltip_text=_("Willekeurig"),
                                        valign=Gtk.Align.CENTER)
        self._shuffle_handler = self.shuffle.connect("toggled", lambda b: player.set_shuffle(b.get_active()))
        prev = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text=_("Vorige"), valign=Gtk.Align.CENTER)
        prev.connect("clicked", lambda *_: player.previous())
        self.play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=_("Afspelen/pauzeren"),
                               css_classes=["circular", "suggested-action", "np-play"])
        self.play.connect("clicked", lambda *_: player.toggle())
        self.next_button = Gtk.Button(icon_name="media-skip-forward-symbolic", tooltip_text=_("Volgende"),
                                      valign=Gtk.Align.CENTER)
        self.next_button.connect("clicked", lambda *_: player.next())
        self.repeat = Gtk.Button(icon_name="media-playlist-repeat-symbolic", tooltip_text=_("Herhalen: uit"),
                                 valign=Gtk.Align.CENTER)
        self.repeat.connect("clicked", lambda *_: player.cycle_repeat())
        for b in (self.shuffle, prev, self.play, self.next_button, self.repeat):
            if b is not self.play:
                b.add_css_class("flat")
                b.add_css_class("circular")
            controls.append(b)
        content.append(controls)

        volume = Gtk.Box(spacing=6, margin_start=8, margin_end=8)
        self.volume_icon = Gtk.Image(icon_name="audio-volume-high-symbolic", css_classes=["dim-label"])
        volume.append(self.volume_icon)
        self.volume = Gtk.Scale(hexpand=True, draw_value=False,
                                adjustment=Gtk.Adjustment(lower=0, upper=1, step_increment=0.05, page_increment=0.1,
                                                          value=player.get_volume()))
        self._volume_handler = self.volume.connect("value-changed", lambda s: player.set_volume(s.get_value()))
        scroll_passthrough(self.volume)
        volume.append(self.volume)
        content.append(volume)

        # Wachtrij
        self.queue_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=10)
        head = Gtk.Box()
        head.append(Gtk.Label(label=_("Volgende in de wachtrij"), xalign=0, hexpand=True, css_classes=["heading"]))
        self.queue_toggle = Gtk.Button(label=_("Alles tonen"), css_classes=["flat", "caption"])
        self.queue_toggle.connect("clicked", self._toggle_queue)
        head.append(self.queue_toggle)
        self.queue_box.append(head)
        self.queue_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list", "np-list"])
        self.queue_list.connect("row-activated", lambda _l, row: player.play_at(row.index))
        self.queue_box.append(self.queue_list)
        content.append(self.queue_box)

        # Achtergrondinformatie van Wikipedia
        self.track_card = WikiCard()
        self.album_card = WikiCard()
        self.artist_card = WikiCard()
        artist_open = Gtk.Button(label=_("Naar artiest"), halign=Gtk.Align.START, css_classes=["flat", "wiki-more"])
        artist_open.connect("clicked", lambda *_: self._open_artist())
        self.artist_card.footer.insert_child_after(artist_open, self.artist_card.more)
        for card in (self.track_card, self.album_card, self.artist_card):
            card.set_margin_top(4)
            content.append(card)

        player.connect("track-changed", lambda *_: self._update_track())
        player.connect("state-changed", lambda *_: self._on_state())
        player.connect("queue-changed", lambda *_: self._update_queue())
        player.connect("modes-changed", lambda *_: self._update_modes())
        player.connect("volume-changed", self._on_volume_changed)
        self._update_modes()
        GLib.timeout_add(500, self._tick)

    def _lyrics_page(self):
        """Songtekst met onderaan een compacte balk: hoes, titel en bediening."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self.lyrics)
        bar = Gtk.Box(spacing=10, margin_start=14, margin_end=14, margin_top=6, margin_bottom=14,
                      css_classes=["lyrics-mini"])
        self.mini_cover = cover_image(44)
        bar.append(self.mini_cover)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        self.mini_title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                                    css_classes=["heading"])
        self.mini_artist = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                                     css_classes=["caption", "dim-label"])
        text.append(self.mini_title)
        text.append(self.mini_artist)
        bar.append(text)
        prev = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text=_("Vorige"), valign=Gtk.Align.CENTER,
                          css_classes=["circular", "flat"])
        prev.connect("clicked", lambda *_: self.player.previous())
        self.mini_play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=_("Afspelen/pauzeren"),
                                    valign=Gtk.Align.CENTER, css_classes=["circular", "suggested-action"])
        self.mini_play.connect("clicked", lambda *_: self.player.toggle())
        nxt = Gtk.Button(icon_name="media-skip-forward-symbolic", tooltip_text=_("Volgende"), valign=Gtk.Align.CENTER,
                         css_classes=["circular", "flat"])
        nxt.connect("clicked", lambda *_: self.player.next())
        for b in (prev, self.mini_play, nxt):
            bar.append(b)
        page.append(bar)
        return page

    def show_page(self, name):
        self.pages.set_visible_child_name(name)

    def _on_page_changed(self):
        self.lyrics.set_wanted(self.pages.get_visible_child_name() == "lyrics" and self.get_mapped())

    # --------------------------------------------------------------- updates

    def _update_track(self):
        track = self.player.current
        if not track:
            return
        self.title.set_label(track["title"] or "")
        self.artist_label.set_label(track["artist"] or track["album_artist"] or "")
        album = track["album"] or ""
        self.album_label.set_label(f"{album} · {track['year']}" if album and track["year"] else album)
        self.album_button.set_visible(bool(album))
        self.mini_title.set_label(track["title"] or "")
        self.mini_artist.set_label(track["artist"] or track["album_artist"] or "")
        tag = quality_tag(track)
        self.tag.set_label(tag or "")
        self.tag.set_visible(bool(tag))
        self.quality.set_label(quality(track))
        self.scale.set_value(0)
        self.pos_label.set_label("0:00")
        self.dur_label.set_label(format_time(track["duration"]))
        self.scrolled.get_vadjustment().set_value(0)
        self._web_loaded_for = None
        if self.get_mapped():
            self._load_web_info()
        for image in (self.cover, self.mini_cover):
            image.set_from_icon_name("media-optical-cd-audio-symbolic")
        info = self.app.album_for(track)
        if info:
            def show(texture, t=track):
                if self.player.current is t:
                    self.cover.set_from_paintable(texture)
                    self.mini_cover.set_from_paintable(texture)

            def apply(result, t=track):
                if self.player.current is t:
                    self.backdrop.set_texture(result[0])
                    look.set_accent(self, result[1])

            self.app.covers.get(info, show)
            self.app.covers.get_look(info, apply)

    def refresh_web_info(self):
        """Na het aan- of uitzetten in Voorkeuren."""
        self._web_loaded_for = None
        if self.get_mapped():
            self._load_web_info()

    def _load_web_info(self):
        """Pas ophalen als het paneel te zien is; dan maar één keer per nummer."""
        track = self.player.current
        if not track or self._web_loaded_for is track:
            return
        self._web_loaded_for = track
        cards = (self.track_card, self.album_card, self.artist_card)
        if not web_info_enabled(self.app):
            for card in cards:
                card.clear()
            return
        artist = track["artist"] or track["album_artist"] or ""
        album_artist = track["album_artist"] or artist
        title = track["title"] or ""
        self.track_card.title.set_label(_("Over “{name}”").format(name=title))
        self.track_card.load(wiki.track_info, title, artist)
        album = self.app.album_for(track) or {}
        if track["album"]:
            self.album_card.title.set_label(_("Over {album}").format(album=track["album"]))
            self.album_card.load(wiki.album_info, track["album"], album_artist,
                                 album.get("mb_release_group") or track.get("mb_release_group"),
                                 album.get("mb_album") or track.get("mb_album"))
        else:
            self.album_card.clear()
        if album_artist:
            self.artist_card.title.set_label(_("Over {name}").format(name=album_artist))
            # De MusicBrainz-ID hoort bij de artiest van het nummer; alleen gebruiken als dat dezelfde is.
            mbid = track.get("mb_artist") if not track["album_artist"] or track["album_artist"] == track["artist"] else None
            self.artist_card.load(wiki.artist_info, album_artist, mbid)
        else:
            self.artist_card.clear()

    def _update_modes(self):
        p = self.player
        self.shuffle.handler_block(self._shuffle_handler)
        self.shuffle.set_active(p.shuffle)
        self.shuffle.handler_unblock(self._shuffle_handler)
        icons = {"none": "media-playlist-repeat-symbolic", "all": "media-playlist-repeat-symbolic",
                 "one": "media-playlist-repeat-song-symbolic"}
        labels = {"none": _("Herhalen: uit"), "all": _("Herhalen: alles"), "one": _("Herhalen: dit nummer")}
        self.repeat.set_icon_name(icons[p.repeat])
        self.repeat.set_tooltip_text(labels[p.repeat])
        (self.repeat.remove_css_class if p.repeat == "none" else self.repeat.add_css_class)("mode-on")
        self._update_queue()

    def _update_queue(self):
        # Eén nummer starten geeft meerdere signalen achter elkaar (nummer, wachtrij, modus): de lijst
        # maar één keer opnieuw opbouwen, en alleen als het paneel te zien is.
        if not self._queue_idle:
            self._queue_idle = GLib.idle_add(self._rebuild_queue)

    def do_map(self):
        Gtk.Box.do_map(self)
        self._on_page_changed()
        if self._queue_stale:
            self._update_queue()
        self._load_web_info()

    def _rebuild_queue(self):
        self._queue_idle = 0
        self.next_button.set_sensitive(self.player.has_next)
        if not self.get_mapped():
            self._queue_stale = True
            return GLib.SOURCE_REMOVE
        self._queue_stale = False
        upcoming = self.player.upcoming
        if self.player.repeat == "all" and self.player.queue:
            upcoming += list(enumerate(self.player.queue))[:self.player.index]
        self.queue_list.remove_all()
        shown = upcoming if self._show_all_queue else upcoming[:QUEUE_PREVIEW]
        for index, track in shown[:300]:
            self.queue_list.append(QueueRow(self.app, index, track))
        self.queue_box.set_visible(bool(upcoming))
        self.queue_toggle.set_visible(len(upcoming) > QUEUE_PREVIEW)
        self.queue_toggle.set_label(_("Minder tonen") if self._show_all_queue else
                                    _("Alles tonen ({n})").format(n=len(upcoming)))
        return GLib.SOURCE_REMOVE

    def _toggle_queue(self, *_args):
        self._show_all_queue = not self._show_all_queue
        self._update_queue()

    def _on_state(self):
        icon = "media-playback-pause-symbolic" if self.player.playing else "media-playback-start-symbolic"
        self.play.set_icon_name(icon)
        self.mini_play.set_icon_name(icon)

    def _on_volume_changed(self, _player, value):
        self.volume.handler_block(self._volume_handler)
        self.volume.set_value(value)
        self.volume.handler_unblock(self._volume_handler)
        icon = ("audio-volume-muted-symbolic" if value <= 0 else "audio-volume-low-symbolic" if value < 0.34
                else "audio-volume-medium-symbolic" if value < 0.67 else "audio-volume-high-symbolic")
        self.volume_icon.set_from_icon_name(icon)

    def _on_scale(self, _scale, _scroll, value):
        self._seek_lock = GLib.get_monotonic_time() + 800_000
        self.pos_label.set_label(format_time(value))
        self.player.seek(value)
        return False

    def _tick(self):
        if self.player.current and self.get_mapped() and GLib.get_monotonic_time() > self._seek_lock:
            dur, pos = self.player.duration(), self.player.position()
            self.scale.set_range(0, max(1, dur))
            self.scale.set_value(pos)
            self.pos_label.set_label(format_time(pos))
            self.dur_label.set_label(format_time(dur))
        return GLib.SOURCE_CONTINUE

    def _open_album(self):
        track = self.player.current
        album = track and self.app.album_for(track)
        if album:
            self._leave_overlay()
            self.window.open_album(album)

    def _open_artist(self):
        track = self.player.current
        if track:
            self._leave_overlay()
            self.window.open_artist(track["album_artist"] or track["artist"])

    def _leave_overlay(self):
        """In een smal venster ligt het paneel over de inhoud: wegschuiven, anders zie je de pagina niet."""
        if self.window.split.get_collapsed():
            self.window.split.set_show_sidebar(False)
