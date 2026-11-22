"""Herbruikbare onderdelen: albumkaarten en horizontale planken."""

from gi.repository import Adw, Gtk, Pango

from ..i18n import _


def cover_image(size, icon="media-optical-cd-audio-symbolic"):
    image = Gtk.Image(icon_name=icon, pixel_size=size, css_classes=["cover", "cover-shadow"],
                      overflow=Gtk.Overflow.HIDDEN)
    image.set_size_request(size, size)
    return image


def album_card(window, album, size=168, subtitle=None):
    """Kaart met hoes, titel en artiest; klikken opent het album, de ronde knop speelt het af."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=size)
    cover = cover_image(size)
    window.app.covers.get(album, cover.set_from_paintable)

    play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=_("Afspelen"),
                      halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=8, margin_bottom=8,
                      css_classes=["circular", "suggested-action", "card-play"])
    play.connect("clicked", lambda *_: window.play_album(album))
    overlay = Gtk.Overlay(child=cover)
    overlay.add_overlay(play)
    box.append(overlay)

    title = Gtk.Label(label=album["album"] or _("Onbekend album"), xalign=0, ellipsize=Pango.EllipsizeMode.END,
                      max_width_chars=1, css_classes=["heading"])
    box.append(title)
    box.append(Gtk.Label(label=subtitle or album["artist"] or _("Onbekende artiest"), xalign=0,
                         ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, css_classes=["dim-label", "caption"]))

    button = Gtk.Button(child=box, css_classes=["flat", "album-card"], tooltip_text=album["album"] or "")
    button.connect("clicked", lambda *_: window.open_album(album))
    return button


class Shelf(Gtk.Box):
    """Kop met titel en een rij kaarten die horizontaal scrollt (ook met de pijltjesknoppen)."""

    def __init__(self, title, subtitle=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        header = Gtk.Box(spacing=6)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(Gtk.Label(label=title, xalign=0, css_classes=["title-3"]))
        if subtitle:
            text.append(Gtk.Label(label=subtitle, xalign=0, wrap=True, css_classes=["dim-label"]))
        header.append(text)
        self.row = Gtk.Box(spacing=14, margin_bottom=6)
        self.scrolled = Gtk.ScrolledWindow(child=self.row, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                           hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        adjustment = self.scrolled.get_hadjustment()
        self._animation = Adw.TimedAnimation(widget=self, value_from=0, value_to=0, duration=350,
                                             target=Adw.PropertyAnimationTarget.new(adjustment, "value"))
        self.back = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["circular", "flat"],
                               tooltip_text=_("Terug"), valign=Gtk.Align.CENTER)
        self.forward = Gtk.Button(icon_name="go-next-symbolic", css_classes=["circular", "flat"],
                                  tooltip_text=_("Verder"), valign=Gtk.Align.CENTER)
        self.back.connect("clicked", lambda *_: self._scroll(-1))
        self.forward.connect("clicked", lambda *_: self._scroll(1))
        header.append(self.back)
        header.append(self.forward)
        for signal in ("changed", "value-changed"):
            adjustment.connect(signal, lambda *_: self._update_arrows())
        self.append(header)
        self.append(self.scrolled)

    def add(self, widget):
        self.row.append(widget)

    def _scroll(self, direction):
        adj = self.scrolled.get_hadjustment()
        target = adj.get_value() + direction * adj.get_page_size() * 0.85
        target = max(adj.get_lower(), min(target, adj.get_upper() - adj.get_page_size()))
        self._animation.set_value_from(adj.get_value())
        self._animation.set_value_to(target)
        self._animation.play()

    def _update_arrows(self):
        adj = self.scrolled.get_hadjustment()
        scrollable = adj.get_upper() - adj.get_page_size() > 1
        self.back.set_visible(scrollable)
        self.forward.set_visible(scrollable)
        self.back.set_sensitive(adj.get_value() > adj.get_lower() + 1)
        self.forward.set_sensitive(adj.get_value() < adj.get_upper() - adj.get_page_size() - 1)
