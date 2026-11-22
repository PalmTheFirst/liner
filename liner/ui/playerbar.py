"""Afspeelbalk onderaan, zoals in Gelei.

Links (groot): hoes, titel, artiest en album met de kwaliteit; klikken opent het album.
Midden: bediening met de tijdlijn eronder. Rechts: volume, songtekst, Speelt nu-paneel, stoppen.
Achtergrond en accentkleur komen van de hoes van het nummer dat speelt.
"""

from gi.repository import Adw, GLib, Gtk, Pango

from ..i18n import _
from . import look
from .utils import format_time, quality, quality_tag
from .widgets import cover_image


class PlayerBar(Gtk.Box):
    def __init__(self, window):
        super().__init__(spacing=12, margin_start=10, margin_end=10, margin_top=8, margin_bottom=8,
                         css_classes=["player-bar"])
        self.window = window
        self.app = window.app
        player = self.player = window.player
        self._seek_lock = 0
        self.frame = look.BlurBin(child=self)
        self.frame.add_css_class("bar-blur")
        self.frame.set_visible(False)

        # Links: hoes + titel, artiest, album en kwaliteit
        left = Gtk.Box(spacing=12)
        self.cover = cover_image(64)
        left.append(self.cover)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=1)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["heading"])
        self.artist = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
        self.album = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                               css_classes=["dim-label", "caption"])
        quality_row = Gtk.Box(spacing=6)
        self.tag = Gtk.Label(visible=False, valign=Gtk.Align.CENTER, css_classes=["quality-tag"])
        self.quality = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, hexpand=True,
                                 css_classes=["caption", "quality-label"])
        quality_row.append(self.tag)
        quality_row.append(self.quality)
        for w in (self.title, self.artist, self.album, quality_row):
            text.append(w)
        left.append(text)
        self.left_button = Gtk.Button(child=left, width_request=340, hexpand=False, css_classes=["flat", "bar-left"],
                                      tooltip_text=_("Naar album"))
        self.left_button.connect("clicked", lambda *_: self._open_album())
        self.append(self.left_button)

        # Midden: knoppen + tijdlijn
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        buttons = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.shuffle = Gtk.ToggleButton(icon_name="media-playlist-shuffle-symbolic", tooltip_text=_("Willekeurig"),
                                        css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        self._shuffle_handler = self.shuffle.connect("toggled", lambda b: player.set_shuffle(b.get_active()))
        prev = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text=_("Vorige"),
                          css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        prev.connect("clicked", lambda *_: player.previous())
        self.play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=_("Afspelen/pauzeren"),
                               css_classes=["circular", "suggested-action", "bar-play"])
        self.play.connect("clicked", lambda *_: player.toggle())
        self.next_button = Gtk.Button(icon_name="media-skip-forward-symbolic", tooltip_text=_("Volgende"),
                                      css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        self.next_button.connect("clicked", lambda *_: player.next())
        self.repeat = Gtk.Button(icon_name="media-playlist-repeat-symbolic", tooltip_text=_("Herhalen: uit"),
                                 css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        self.repeat.connect("clicked", lambda *_: player.cycle_repeat())
        for b in (self.shuffle, prev, self.play, self.next_button, self.repeat):
            buttons.append(b)
        center.append(buttons)
        timeline = Gtk.Box(spacing=6)
        self.pos_label = Gtk.Label(label="0:00", width_chars=5, xalign=1, css_classes=["numeric", "caption"])
        self.scale = Gtk.Scale(hexpand=True, draw_value=False)
        self.scale.set_range(0, 1)
        self.scale.connect("change-value", self._on_scale)
        self.dur_label = Gtk.Label(label="0:00", width_chars=5, xalign=0, css_classes=["numeric", "caption"])
        for w in (self.pos_label, self.scale, self.dur_label):
            timeline.append(w)
        center.append(timeline)
        self.append(center)

        # Rechts: volume, songtekst, paneel, stoppen
        right = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
        self.volume = Gtk.ScaleButton(
            icons=["audio-volume-muted-symbolic", "audio-volume-high-symbolic",
                   "audio-volume-low-symbolic", "audio-volume-medium-symbolic"],
            adjustment=Gtk.Adjustment(lower=0, upper=1, step_increment=0.05, page_increment=0.1,
                                      value=player.get_volume()),
            tooltip_text=_("Volume"), css_classes=["flat"])
        self.volume.connect("value-changed", lambda _b, v: player.set_volume(v))
        player.connect("volume-changed", lambda _p, v: abs(self.volume.get_value() - v) > 1e-4
                       and self.volume.set_value(v))
        right.append(self.volume)
        right.append(Gtk.Button(icon_name="media-view-subtitles-symbolic", tooltip_text=_("Songtekst (Ctrl+L)"),
                                action_name="win.lyrics", css_classes=["flat"]))
        right.append(Gtk.Button(icon_name="sidebar-show-right-symbolic", tooltip_text=_("Speelt nu-paneel (Ctrl+P)"),
                                action_name="win.now-playing", css_classes=["flat"]))
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text=_("Stoppen"),
                           css_classes=["flat", "circular"])
        close.connect("clicked", lambda *_: self._close())
        right.append(close)
        # Links en rechts even breed, zodat de bediening echt in het midden staat.
        right_side = Adw.Bin(child=right)
        self.side_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self.side_group.add_widget(self.left_button)
        self.side_group.add_widget(right_side)
        self.append(right_side)

        player.connect("track-changed", lambda *_: self._update_track())
        player.connect("state-changed", lambda *_: self._on_state())
        player.connect("modes-changed", lambda *_: self._update_modes())
        player.connect("queue-changed", lambda *_: self.next_button.set_sensitive(player.has_next))
        GLib.timeout_add(500, self._tick)

    def _update_track(self):
        track = self.player.current
        if not track:
            return
        self.frame.set_visible(True)
        self.title.set_label(track["title"] or "")
        self.artist.set_label(track["artist"] or track["album_artist"] or "")
        album = track["album"] or ""
        self.album.set_label(f"{album} · {track['year']}" if album and track["year"] else album)
        tag = quality_tag(track)
        self.tag.set_label(tag or "")
        self.tag.set_visible(bool(tag))
        self.quality.set_label(quality(track))
        self.scale.set_value(0)
        self.pos_label.set_label("0:00")
        self.dur_label.set_label(format_time(track["duration"]))
        self.next_button.set_sensitive(self.player.has_next)
        self.cover.set_from_icon_name("media-optical-cd-audio-symbolic")
        info = self.app.album_for(track)
        if info:
            def show(texture, t=track):
                if self.player.current is t:
                    self.cover.set_from_paintable(texture)

            def apply(result, t=track):
                if self.player.current is t:
                    self.frame.set_texture(result[0])
                    look.set_accent(self.frame, result[1])

            self.app.covers.get(info, show)
            self.app.covers.get_look(info, apply)

    def _update_modes(self):
        p = self.player
        self.shuffle.handler_block(self._shuffle_handler)
        self.shuffle.set_active(p.shuffle)
        self.shuffle.handler_unblock(self._shuffle_handler)
        self.repeat.set_icon_name("media-playlist-repeat-song-symbolic" if p.repeat == "one"
                                  else "media-playlist-repeat-symbolic")
        self.repeat.set_tooltip_text({"none": _("Herhalen: uit"), "all": _("Herhalen: alles"),
                                      "one": _("Herhalen: dit nummer")}[p.repeat])
        (self.repeat.remove_css_class if p.repeat == "none" else self.repeat.add_css_class)("mode-on")
        self.next_button.set_sensitive(p.has_next)

    def _on_state(self):
        self.play.set_icon_name("media-playback-pause-symbolic" if self.player.playing
                                else "media-playback-start-symbolic")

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
            self.window.open_album(album)

    def _close(self):
        self.player.stop()
        self.frame.set_visible(False)
        self.window.close_now_playing()
