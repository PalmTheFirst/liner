"""Afspelen met GStreamer (playbin3), met wachtrij, willekeurig en herhalen. Werkt zonder GTK."""

import random
from typing import ClassVar

from gi.repository import GLib, GObject, Gst


class Player(GObject.Object):
    __gsignals__: ClassVar[dict] = {
        "track-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "state-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "queue-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "modes-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "volume-changed": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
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
        self.shuffle = False
        self.repeat = "none"   # "none", "all" of "one"
        self._original = None  # volgorde van de wachtrij vóór willekeurig
        self._volume = 1.0
        self._bin = Gst.ElementFactory.make("playbin3") or Gst.ElementFactory.make("playbin")
        fakevideo = Gst.ElementFactory.make("fakesink")
        if fakevideo:
            self._bin.set_property("video-sink", fakevideo)
        bus = self._bin.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", lambda *_: self._on_eos())
        bus.connect("message::error", self._on_error)
        self._bin.connect("about-to-finish", self._about_to_finish)
        self._gapless_next = None
        GLib.timeout_add(500, self._tick)

    # ---------------------------------------------------------------- status

    @property
    def current(self):
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def _next_index(self):
        if self.repeat == "one":
            return self.index
        if self.index + 1 < len(self.queue):
            return self.index + 1
        return 0 if self.repeat == "all" and self.queue else None

    @property
    def has_next(self):
        return self._next_index() is not None

    @property
    def upcoming(self):
        """[(index, nummer)] van wat hierna komt."""
        return list(enumerate(self.queue))[self.index + 1:]

    # ------------------------------------------------------------- wachtrij

    def play_tracks(self, tracks, start=0):
        self.queue = list(tracks)
        self._original = None
        if self.shuffle and self.queue:
            self._shuffle_rest(start)
            start = 0
        self._load(start)
        self.emit("queue-changed")

    def play_at(self, index):
        self._load(index)

    def add_next(self, tracks):
        """Nummers direct na het huidige nummer in de wachtrij zetten."""
        at = self.index + 1 if self.current else len(self.queue)
        self.queue[at:at] = list(tracks)
        if self.current is None:
            self._load(at)
        self.emit("queue-changed")

    def set_shuffle(self, on):
        if on == self.shuffle:
            return
        self.shuffle = on
        if on and self.queue:
            self._shuffle_rest(self.index)
        elif not on and self._original:
            current = self.current
            self.queue = self._original
            self._original = None
            self.index = next((i for i, t in enumerate(self.queue) if t is current), 0)
        self.emit("modes-changed")
        self.emit("queue-changed")

    def _shuffle_rest(self, start):
        """Huidige nummer vooraan, de rest in willekeurige volgorde."""
        self._original = list(self.queue)
        first = self.queue[start] if 0 <= start < len(self.queue) else None
        rest = [t for i, t in enumerate(self.queue) if i != start]
        random.shuffle(rest)
        self.queue = ([first] if first is not None else []) + rest
        self.index = 0 if first is not None else -1

    def cycle_repeat(self):
        self.repeat = {"none": "all", "all": "one", "one": "none"}[self.repeat]
        self.emit("modes-changed")

    # -------------------------------------------------------------- afspelen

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
        self.emit("queue-changed")

    def _about_to_finish(self, _bin):
        # Draait op een GStreamer-thread: volgende URI direct zetten voor naadloos afspelen.
        nxt = self._next_index()
        if nxt is not None and nxt != self.index:
            self._gapless_next = nxt
            self._bin.set_property("uri", self._resolve(self.queue[nxt]))
            GLib.idle_add(self._gapless_started, nxt)

    def _gapless_started(self, nxt):
        if self._gapless_next == nxt:
            self.index = nxt
            self._gapless_next = None
            self.emit("track-changed")
            self.emit("queue-changed")
        return GLib.SOURCE_REMOVE

    def _on_eos(self):
        nxt = self._next_index()
        if nxt is None:
            self.stop()
        else:
            self._load(nxt)

    def toggle(self):
        if self.current is None:
            return
        self.playing = not self.playing
        self._bin.set_state(Gst.State.PLAYING if self.playing else Gst.State.PAUSED)
        self.emit("state-changed")

    def next(self):
        if self.index + 1 < len(self.queue):
            self._load(self.index + 1)
        elif self.repeat == "all" and self.queue:
            self._load(0)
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

    def clear(self):
        """Stoppen en de wachtrij leegmaken (de afspeelbalk en het paneel verdwijnen dan)."""
        self._gapless_next = None
        self._bin.set_state(Gst.State.NULL)
        self.queue, self.index, self._original = [], -1, None
        self.playing = False
        self.emit("track-changed")
        self.emit("state-changed")
        self.emit("queue-changed")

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

    def get_volume(self):
        return self._volume

    def set_volume(self, value):
        value = max(0.0, min(1.0, value))
        if abs(value - self._volume) < 1e-4:
            return
        self._volume = value
        # Kubisch: de schuifbalk voelt dan natuurlijk aan (zoals in GNOME).
        self._bin.set_property("volume", value ** 3)
        self.emit("volume-changed", value)

    def _tick(self):
        if self.playing:
            self.emit("position", self.position(), self.duration())
        return GLib.SOURCE_CONTINUE

    def _on_error(self, _bus, message):
        err, _debug = message.parse_error()
        self.emit("error", err.message)
        if self.index + 1 < len(self.queue):
            self._load(self.index + 1)
        else:
            self.stop()

    def shutdown(self):
        self._bin.set_state(Gst.State.NULL)
