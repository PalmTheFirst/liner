"""Afspelen met GStreamer (playbin3), met een wachtrij. Werkt zonder GTK."""

from gi.repository import GLib, GObject, Gst


class Player(GObject.Object):
    __gsignals__ = {
        "track-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "state-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "position": (GObject.SignalFlags.RUN_FIRST, None, (float, float)),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, resolve_uri):
        """resolve_uri(track) → URI om af te spelen (file:// of http(s)://)."""
        super().__init__()
        self._resolve = resolve_uri
        self.queue = []
        self.index = -1
        self.playing = False
        self._bin = Gst.ElementFactory.make("playbin3") or Gst.ElementFactory.make("playbin")
        fakevideo = Gst.ElementFactory.make("fakesink")
        if fakevideo:
            self._bin.set_property("video-sink", fakevideo)
        bus = self._bin.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", lambda *_: self.next())
        bus.connect("message::error", self._on_error)
        self._bin.connect("about-to-finish", self._about_to_finish)
        self._gapless_next = None
        GLib.timeout_add(500, self._tick)

    @property
    def current(self):
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def play_tracks(self, tracks, start=0):
        self.queue = list(tracks)
        self._load(start)

    def _load(self, index):
        self._gapless_next = None
        if not 0 <= index < len(self.queue):
            self.stop()
            return
        self.index = index
        self._bin.set_state(Gst.State.NULL)
        self._bin.set_property("uri", self._resolve(self.queue[index]))
        self._bin.set_state(Gst.State.PLAYING)
        self.playing = True
        self.emit("track-changed")
        self.emit("state-changed")

    def _about_to_finish(self, _bin):
        # Draait op een GStreamer-thread: volgende URI direct zetten voor naadloos afspelen.
        nxt = self.index + 1
        if nxt < len(self.queue):
            self._gapless_next = nxt
            self._bin.set_property("uri", self._resolve(self.queue[nxt]))
            GLib.idle_add(self._gapless_started, nxt)

    def _gapless_started(self, nxt):
        if self._gapless_next == nxt:
            self.index = nxt
            self._gapless_next = None
            self.emit("track-changed")
        return GLib.SOURCE_REMOVE

    def toggle(self):
        if self.current is None:
            return
        self.playing = not self.playing
        self._bin.set_state(Gst.State.PLAYING if self.playing else Gst.State.PAUSED)
        self.emit("state-changed")

    def next(self):
        if self.index + 1 < len(self.queue):
            self._load(self.index + 1)
        else:
            self.stop()

    def previous(self):
        if self.position() > 3 or self.index <= 0:
            self.seek(0)
        else:
            self._load(self.index - 1)

    def stop(self):
        self._bin.set_state(Gst.State.NULL)
        self.playing = False
        self.emit("state-changed")

    def seek(self, seconds):
        self._bin.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                              int(max(0, seconds) * Gst.SECOND))

    def position(self):
        ok, pos = self._bin.query_position(Gst.Format.TIME)
        return pos / Gst.SECOND if ok else 0.0

    def duration(self):
        ok, dur = self._bin.query_duration(Gst.Format.TIME)
        if ok and dur > 0:
            return dur / Gst.SECOND
        return float((self.current or {}).get("duration") or 0)

    def set_volume(self, value):
        self._bin.set_property("volume", max(0.0, min(1.0, value)))

    def _tick(self):
        if self.playing:
            self.emit("position", self.position(), self.duration())
        return GLib.SOURCE_CONTINUE

    def _on_error(self, _bus, message):
        err, _debug = message.parse_error()
        self.emit("error", err.message)
        self.next()

    def shutdown(self):
        self._bin.set_state(Gst.State.NULL)
