from gi.repository import Gtk, Pango

from ..i18n import _
from . import look
from .utils import format_time


class PlayerBar(Gtk.Box):
    """Afspeelbalk onderin: hoes, titel, knoppen en voortgang."""

    def __init__(self, window):
        super().__init__(spacing=12, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8,
                         css_classes=["player-bar"])
        self.window = window
        # De balk zelf staat in een BlurBin: wazige hoes en accentkleur van wat er speelt.
        self.frame = look.BlurBin(child=self)
        self.frame.set_visible(False)
        self.frame.add_css_class("bar-blur")
        player = window.player

        self.cover = Gtk.Image(pixel_size=48, icon_name="media-optical-cd-audio-symbolic",
                               css_classes=["cover"], overflow=Gtk.Overflow.HIDDEN, valign=Gtk.Align.CENTER)
        self.append(self.cover)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, width_request=180)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["heading"])
        self.artist = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label", "caption"])
        text.append(self.title)
        text.append(self.artist)
        self.append(text)

        buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        prev = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text=_("Vorige"), css_classes=["flat"])
        prev.connect("clicked", lambda *_: player.previous())
        self.play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=_("Afspelen/pauzeren"),
                               css_classes=["circular", "suggested-action"])
        self.play.connect("clicked", lambda *_: player.toggle())
        nxt = Gtk.Button(icon_name="media-skip-forward-symbolic", tooltip_text=_("Volgende"), css_classes=["flat"])
        nxt.connect("clicked", lambda *_: player.next())
        for b in (prev, self.play, nxt):
            buttons.append(b)
        self.append(buttons)

        self.elapsed = Gtk.Label(label="0:00", css_classes=["dim-label", "numeric", "caption"])
        self.scale = Gtk.Scale(hexpand=True, valign=Gtk.Align.CENTER, draw_value=False)
        self.scale.set_range(0, 1)
        self.scale.connect("change-value", self._on_seek)
        self.total = Gtk.Label(label="0:00", css_classes=["dim-label", "numeric", "caption"])
        self.append(self.elapsed)
        self.append(self.scale)
        self.append(self.total)

        volume = Gtk.Scale(width_request=100, valign=Gtk.Align.CENTER, draw_value=False,
                           tooltip_text=_("Volume"))
        volume.set_range(0, 1)
        volume.set_value(1)
        volume.connect("value-changed", lambda s: player.set_volume(s.get_value()))
        self.append(Gtk.Image(icon_name="audio-volume-high-symbolic", css_classes=["dim-label"]))
        self.append(volume)

        player.connect("track-changed", self._on_track)
        player.connect("state-changed", self._on_state)
        player.connect("position", self._on_position)

    def _on_track(self, player):
        track = player.current
        if not track:
            return
        self.frame.set_visible(True)
        self.title.set_label(track["title"] or "")
        self.artist.set_label(track["artist"] or track["album_artist"] or "")
        self.scale.set_range(0, max(1.0, float(track["duration"] or 1)))
        self.total.set_label(format_time(track["duration"]))
        self.cover.set_from_icon_name("media-optical-cd-audio-symbolic")
        album = next((a for a in self._albums() if a["album_key"] == track["album_key"]), None)
        if album:
            self.window.app.covers.get(album, lambda texture: self._set_cover(track, texture))
            self.window.app.covers.get_look(album, lambda result: self._set_look(track, result))

    def _set_look(self, track, result):
        if self.window.player.current is track:
            self.frame.set_texture(result[0])
            look.set_accent(self.frame, result[1])

    def _albums(self):
        store = self.window.store
        return (store.get_item(i).data for i in range(store.get_n_items()))

    def _set_cover(self, track, texture):
        if self.window.player.current is track:
            self.cover.set_from_paintable(texture)

    def _on_state(self, player):
        self.play.set_icon_name("media-playback-pause-symbolic" if player.playing
                                else "media-playback-start-symbolic")

    def _on_position(self, _player, position, duration):
        if duration > 0:
            self.scale.set_range(0, duration)
            self.total.set_label(format_time(duration))
        self.scale.set_value(position)
        self.elapsed.set_label(format_time(position))

    def _on_seek(self, _scale, _scroll, value):
        self.window.player.seek(value)
        return False
