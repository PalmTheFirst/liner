"""Kaart met achtergrondinformatie van Wikipedia (zie core/wiki.py). Overgenomen uit Gelei."""

from gi.repository import Adw, GLib, Gtk, Pango

from .. import i18n
from ..core import wiki
from ..i18n import _
from .utils import run_async


def web_info_enabled(app):
    return app.config.get("web_info", True)


def _markup_paragraphs(paragraphs):
    parts = []
    for p in paragraphs:
        if p.startswith("§"):
            parts.append(f"<b>{GLib.markup_escape_text(p[1:])}</b>")
        else:
            parts.append(GLib.markup_escape_text(p))
    return "\n\n".join(parts)


class WikiCard(Gtk.Box):
    """Titel, ingekorte samenvatting, 'Meer lezen' met de achtergrondsecties en een bronlink.

    load(func, *args) haalt de informatie op de achtergrond op; zonder resultaat verbergt
    de kaart zich.
    """

    def __init__(self, title="", collapsed_lines=5):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, visible=False,
                         css_classes=["card", "wiki-card"], overflow=Gtk.Overflow.HIDDEN)
        self._lines = collapsed_lines
        self._gen = 0
        self._retry_id = 0
        self._expanded = False
        self._summary = []

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=16, margin_end=16,
                       margin_top=14, margin_bottom=8)
        self.title = Gtk.Label(label=title, xalign=0, wrap=True, css_classes=["heading"])
        body.append(self.title)

        self.spinner = Gtk.Box(spacing=8)
        self.spinner.append(Adw.Spinner(width_request=16, height_request=16))
        self.spinner.append(Gtk.Label(label=_("Informatie ophalen…"), xalign=0, css_classes=["dim-label"]))
        body.append(self.spinner)

        self.summary = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                 ellipsize=Pango.EllipsizeMode.END, lines=collapsed_lines, css_classes=["wiki-text"])
        body.append(self.summary)

        self.sections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, visible=False)
        body.append(self.sections)

        self.footer = Gtk.Box(spacing=6, margin_bottom=4)
        self.more = Gtk.Button(label=_("Meer lezen"), halign=Gtk.Align.START, visible=False,
                               css_classes=["flat", "wiki-more"])
        self.more.connect("clicked", lambda *_: self._toggle())
        self.footer.append(self.more)
        self.footer.append(Gtk.Box(hexpand=True))
        self.source = Gtk.LinkButton(label="Wikipedia", visible=False, css_classes=["wiki-source"])
        self.footer.append(self.source)
        body.append(self.footer)
        self.append(body)

    # --------------------------------------------------------------- laden

    def clear(self):
        self._gen += 1
        self._cancel_retry()
        self.set_visible(False)

    def load(self, func, *args):
        self._gen += 1
        gen = self._gen
        self._cancel_retry()
        self._expanded = False
        self.set_visible(True)
        self.spinner.set_visible(True)
        for widget in (self.summary, self.sections, self.more, self.source):
            widget.set_visible(False)

        def failed(e):
            if gen != self._gen:
                return
            if isinstance(e, wiki.RateLimited):
                self._show_message(_("Wikipedia vraagt even geduld; opnieuw proberen over {retry_after} s…").format(
                    retry_after=e.retry_after))
                self._retry_id = GLib.timeout_add_seconds(e.retry_after + 1, self._retry, gen, func, args)
            else:
                self.set_visible(False)  # geen verbinding: dan maar geen kaart

        run_async(func, *args, on_done=lambda info: gen == self._gen and self._show(info), on_error=failed)

    def _retry(self, gen, func, args):
        self._retry_id = 0
        if gen == self._gen and self.get_mapped():
            self.load(func, *args)
        return GLib.SOURCE_REMOVE

    def _cancel_retry(self):
        if self._retry_id:
            GLib.source_remove(self._retry_id)
            self._retry_id = 0

    def _show_message(self, text):
        self.spinner.set_visible(False)
        self.summary.set_lines(-1)
        self.summary.set_ellipsize(Pango.EllipsizeMode.NONE)
        self.summary.set_markup(f"<i>{GLib.markup_escape_text(text)}</i>")
        self.summary.set_visible(True)

    def _show(self, info):
        self.spinner.set_visible(False)
        if not info:
            self.set_visible(False)
            return
        self._summary = info["summary"]
        self.summary.set_visible(True)

        while child := self.sections.get_first_child():
            self.sections.remove(child)
        for section in info.get("sections") or []:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.append(Gtk.Label(label=section["title"], xalign=0, wrap=True, css_classes=["wiki-section-title"]))
            text = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True,
                             css_classes=["wiki-text"])
            text.set_markup(_markup_paragraphs(section["paragraphs"]))
            box.append(text)
            self.sections.append(box)

        lang = info.get("lang")
        # Artikel in een andere taal dan de interface: dat erbij zetten.
        self.source.set_label(f"Wikipedia ({wiki.language_name(lang)})" if lang and lang != i18n.current_language
                              else "Wikipedia")
        self.source.set_uri(info.get("url") or "https://wikipedia.org")
        self.source.set_tooltip_text(info.get("title"))
        self.source.set_visible(True)
        self._expanded = False
        self._apply_expanded()
        # 'Meer lezen' alleen als er iets in te klappen valt.
        has_more = bool(info.get("sections")) or len(self._summary) > 1
        self.more.set_visible(has_more)
        if not has_more:
            # Eén alinea: alleen 'Meer lezen' als die echt is afgekapt.
            GLib.idle_add(self._update_more_button, self._gen)

    def _update_more_button(self, gen):
        if gen == self._gen:
            layout = self.summary.get_layout()
            self.more.set_visible(bool(layout and layout.is_ellipsized()) or self._expanded)
        return GLib.SOURCE_REMOVE

    def _toggle(self):
        self._expanded = not self._expanded
        self._apply_expanded()

    def _apply_expanded(self):
        expanded = self._expanded
        # Pango beperkt regels per alinea; ingeklapt dus alleen de eerste alinea tonen.
        self.summary.set_markup(_markup_paragraphs(self._summary if expanded else self._summary[:1]))
        self.summary.set_lines(-1 if expanded else self._lines)
        self.summary.set_ellipsize(Pango.EllipsizeMode.NONE if expanded else Pango.EllipsizeMode.END)
        self.summary.set_selectable(expanded)
        self.sections.set_visible(expanded and self.sections.get_first_child() is not None)
        self.more.set_label(_("Minder") if expanded else _("Meer lezen"))
