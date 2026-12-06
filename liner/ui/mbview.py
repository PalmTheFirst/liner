"""MusicBrainz in de interface: het blok op de albumpagina en de pagina 'Controle'."""

from gi.repository import Adw, GLib, Gtk, Pango

from ..core import checker
from ..i18n import _, format_number, ngettext
from .utils import run_async

FIELDS = {
    "album": _("Albumtitel"),
    "album_artist": _("Albumartiest"),
    "year": _("Jaar (eerste uitgave)"),
    "title": _("Titel"),
    "track_no": _("Tracknummer"),
    "disc_no": _("Schijf"),
    "artist": _("Artiest"),
}


def esc(text):
    return GLib.markup_escape_text(str(text if text not in (None, "") else "—"))


def release_line(rel):
    parts = [rel.get("date")[:4] if rel.get("date") else None, rel.get("country"), rel.get("format"),
             ngettext("{n} nummer", "{n} nummers", rel.get("track_count") or 0).format(n=rel.get("track_count") or 0)]
    return " · ".join(p for p in parts if p)


def open_uri(widget, uri):
    Gtk.UriLauncher.new(uri).launch(widget.get_root(), None, None)


def versions_button(window, key, result, on_change):
    """Knop met een keuzelijst van andere versies (persingen) van dit album."""
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["navigation-sidebar"])
    current = result["release"]["id"]
    if result.get("chosen"):
        auto = Adw.ActionRow(title=_("Automatisch kiezen"), activatable=True)
        auto.release_id = None
        listbox.append(auto)
    for c in result["candidates"][:25]:
        row = Adw.ActionRow(title=esc(f"{c['artist']} – {c['title']}"), subtitle=esc(release_line(c)),
                            activatable=True)
        row.release_id = c["id"]
        if c["id"] == current:
            row.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
        listbox.append(row)
    scrolled = Gtk.ScrolledWindow(child=listbox, propagate_natural_height=True, max_content_height=420,
                                  min_content_width=380, hscrollbar_policy=Gtk.PolicyType.NEVER)
    popover = Gtk.Popover(child=scrolled)
    button = Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text=_("Andere versie kiezen"),
                            popover=popover, valign=Gtk.Align.CENTER, css_classes=["flat"],
                            sensitive=bool(result["candidates"]))

    def chosen(_list, row):
        popover.popdown()
        if row.release_id != current or row.release_id is None:
            window.app.library.choose_release(key, row.release_id)
            on_change()

    listbox.connect("row-activated", chosen)
    return button


# --------------------------------------------------------------- albumpagina


class MusicBrainzSection(Gtk.Box):
    """Vergelijkt het album met MusicBrainz en toont de verschillen."""

    def __init__(self, window, album, on_checked=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.window = window
        self.album = album
        self.on_checked = on_checked
        self._busy = False

        self.status = Adw.PreferencesGroup(title="MusicBrainz")
        self.append(self.status)
        self.details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.append(self.details)
        self._status_row = None

        if window.app.config.get("musicbrainz", True):
            self.run()
        else:
            row = Adw.ActionRow(title=_("Vergelijk dit album met MusicBrainz"),
                                subtitle=_("Zoekt het album op en laat zien waar jouw tags afwijken"))
            button = Gtk.Button(label=_("Vergelijken"), valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda *_: self.run())
            row.add_suffix(button)
            self._set_status_row(row)

    def _set_status_row(self, row):
        if self._status_row:
            self.status.remove(self._status_row)
        self._status_row = row
        self.status.add(row)

    def run(self):
        if self._busy:
            return
        self._busy = True
        row = Adw.ActionRow(title=_("Zoeken op MusicBrainz…"))
        row.add_suffix(Adw.Spinner())
        self._set_status_row(row)
        self._clear_details()
        run_async(checker.check_album, self.window.app.library, self.album["album_key"],
                  on_done=self._show, on_error=self._failed)

    def _failed(self, error):
        self._busy = False
        row = Adw.ActionRow(title=_("MusicBrainz is niet bereikbaar"), subtitle=esc(error))
        retry = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=_("Opnieuw"), valign=Gtk.Align.CENTER,
                           css_classes=["flat"])
        retry.connect("clicked", lambda *_: self.run())
        row.add_suffix(retry)
        self._set_status_row(row)

    def _clear_details(self):
        while child := self.details.get_first_child():
            self.details.remove(child)

    def _show(self, result):
        self._busy = False
        if self.on_checked:
            self.on_checked()
        if not result or not result["release"]:
            row = Adw.ActionRow(title=_("Niet gevonden op MusicBrainz"),
                                subtitle=_("Controleer de albumtitel en artiest, of voeg het album toe op "
                                           "musicbrainz.org."))
            row.add_prefix(Gtk.Image(icon_name="dialog-question-symbolic"))
            self._set_status_row(row)
            return

        rel = result["release"]
        comparison = result["comparison"]
        row = Adw.ActionRow(title=esc(f"{rel['artist']} – {rel['title']}"),
                            subtitle=esc(release_line(rel) + " · " + (
                                _("zelf gekozen") if result.get("chosen") else
                                _("{n}% zeker").format(n=result["confidence"]))))
        row.set_subtitle_lines(2)
        confident = result["confidence"] >= 80 or result.get("chosen")
        row.add_prefix(Gtk.Image(icon_name="object-select-symbolic" if confident else "dialog-warning-symbolic",
                                 css_classes=["success" if confident else "warning"]))
        row.add_suffix(self._versions_button(result))
        link = Gtk.Button(icon_name="adw-external-link-symbolic", tooltip_text=_("Openen op musicbrainz.org"),
                          valign=Gtk.Align.CENTER, css_classes=["flat"])
        link.connect("clicked", lambda *_: open_uri(self, rel["url"]))
        row.add_suffix(link)
        self._set_status_row(row)

        different, minor = [], []
        for d in comparison["album"]:
            (minor if d["kind"] == "minor" else different).append((None, d))
        for t in comparison["tracks"]:
            for d in t["diffs"]:
                (minor if d["kind"] == "minor" else different).append((t, d))

        if different or minor:
            review = Adw.PreferencesGroup()
            row = Adw.ButtonRow(title=_("Alle verschillen bekijken en gelijk maken"),
                                end_icon_name="go-next-symbolic")
            row.connect("activated", lambda *_: self.window.open_album_check(self.album))
            review.add(row)
            self.details.append(review)

        if not different and not minor and not comparison["missing"] and not comparison["extra"]:
            ok = Adw.PreferencesGroup()
            done = Adw.ActionRow(title=_("Je tags komen overeen met MusicBrainz"))
            done.add_prefix(Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]))
            ok.add(done)
            self.details.append(ok)
            return

        if different:
            group = Adw.PreferencesGroup(
                title=ngettext("{n} verschil", "{n} verschillen", len(different)).format(n=len(different)))
            for track, d in different:
                group.add(self._diff_row(track, d))
            self.details.append(group)

        lists = Adw.PreferencesGroup()
        if minor:
            expander = Adw.ExpanderRow(
                title=ngettext("{n} verschil in schrijfwijze", "{n} verschillen in schrijfwijze",
                               len(minor)).format(n=len(minor)),
                subtitle=_("Hoofdletters, ’ of ', of “feat.” in de titel in plaats van bij de artiest"))
            for track, d in minor:
                expander.add_row(self._diff_row(track, d))
            lists.add(expander)
        if comparison["missing"]:
            expander = Adw.ExpanderRow(
                title=ngettext("{n} nummer ontbreekt", "{n} nummers ontbreken",
                               len(comparison["missing"])).format(n=len(comparison["missing"])),
                subtitle=_("Staan op deze release, maar niet in je bibliotheek"))
            for m in comparison["missing"]:
                number = f"{m['disc']}.{m['number']}" if (rel.get("disc_count") or 1) > 1 else str(m["number"])
                expander.add_row(Adw.ActionRow(title=esc(m["title"]), subtitle=esc(number)))
            lists.add(expander)
        if comparison["extra"]:
            expander = Adw.ExpanderRow(
                title=ngettext("{n} nummer staat niet op deze release",
                               "{n} nummers staan niet op deze release",
                               len(comparison["extra"])).format(n=len(comparison["extra"])),
                subtitle=_("Misschien een bonusnummer, of een andere versie van het album"))
            for e in comparison["extra"]:
                expander.add_row(Adw.ActionRow(title=esc(e["title"]), subtitle=esc(e.get("track_no"))))
            lists.add(expander)
        if lists.get_first_child() is not None and (minor or comparison["missing"] or comparison["extra"]):
            self.details.append(lists)

    def _diff_row(self, track, d):
        where = FIELDS.get(d["field"], d["field"])
        if track:
            where = _("Nummer {n} · {field}").format(n=track.get("track_no") or "?", field=where)
        row = Adw.ActionRow(title=esc(where), use_markup=True)
        row.set_subtitle(_("Jij: {ours}\nMusicBrainz: {theirs}").format(ours=esc(d["ours"]), theirs=esc(d["theirs"])))
        row.set_subtitle_lines(4)
        row.add_css_class("property")
        return row

    def _versions_button(self, result):
        return versions_button(self.window, self.album["album_key"], result, self.run)


# ------------------------------------------------------------- controlepagina


class ChecksPage(Adw.NavigationPage):
    """Alle albums met de uitkomst van de laatste vergelijking; 'Alles controleren' werkt ze bij."""

    def __init__(self, window):
        super().__init__(title=_("Controle"), tag="checks")
        self.window = window
        self._cancel = window.checks_cancel   # het venster zet dit bij afsluiten
        self._running = False

        header = Adw.HeaderBar()
        self.button = Gtk.Button(label=_("Alles controleren"), css_classes=["suggested-action"])
        self.button.connect("clicked", self._toggle_run)
        header.pack_end(self.button)

        self.progress = Gtk.ProgressBar(visible=False, css_classes=["osd"])
        self.summary = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.list.connect("row-activated", lambda _l, row: window.open_album_check(row.album))

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=24, margin_bottom=24,
                          margin_start=16, margin_end=16)
        content.append(Gtk.Label(label=_("Liner zoekt elk album op MusicBrainz en vergelijkt de titels, "
                                         "nummers en jaartallen met jouw tags. Klik op een album om alle "
                                         "verschillen te zien en ze over te nemen."),
                                 xalign=0, wrap=True))
        content.append(self.summary)
        content.append(self.list)

        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=860, child=content),
                                                          vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(header)
        view.add_top_bar(self.progress)
        self.set_child(view)
        self.connect("shown", lambda *_: self.refresh())
        self.refresh()

    def refresh(self):
        while row := self.list.get_first_child():
            self.list.remove(row)
        checks = self.window.app.library.checks()
        albums = self.window.app.library.albums()

        def order(album):
            c = checks.get(album["album_key"]) or {}
            if not c.get("checked"):
                return 2, 0
            if not c.get("release_id"):
                return 0, 0
            return (1 if c["different"] or c["missing"] or (c["confidence"] or 0) < 80 else 3), -(c["different"] or 0)

        counts = {"ok": 0, "diff": 0, "none": 0, "todo": 0}
        for album in sorted(albums, key=order):
            c = checks.get(album["album_key"]) or {}
            self.list.append(self._row(album, c, counts))
        self.summary.set_label(_("{ok} in orde · {diff} met verschillen · {none} niet gevonden · "
                                 "{todo} nog niet gecontroleerd").format(**{k: format_number(v)
                                                                            for k, v in counts.items()}))

    def _row(self, album, c, counts):
        row = Adw.ActionRow(title=esc(album["album"]), subtitle=esc(album["artist"]), activatable=True)
        row.album = album
        if not c.get("checked"):
            icon, css, text = "content-loading-symbolic", "dim-label", _("Nog niet gecontroleerd")
            counts["todo"] += 1
        elif not c.get("release_id"):
            icon, css, text = "dialog-question-symbolic", "error", _("Niet gevonden")
            counts["none"] += 1
        else:
            parts = []
            if c["different"]:
                parts.append(ngettext("{n} verschil", "{n} verschillen", c["different"]).format(n=c["different"]))
            if c["missing"]:
                parts.append(ngettext("{n} ontbreekt", "{n} ontbreken", c["missing"]).format(n=c["missing"]))
            if c["minor"]:
                parts.append(ngettext("{n} schrijfwijze", "{n} schrijfwijze", c["minor"]).format(n=c["minor"]))
            if (c["confidence"] or 0) < 80 and not c.get("chosen"):
                parts.append(_("{n}% zeker").format(n=c["confidence"]))
            if c["different"] or c["missing"] or ((c["confidence"] or 0) < 80 and not c.get("chosen")):
                icon, css = "dialog-warning-symbolic", "warning"
                counts["diff"] += 1
            else:
                icon, css = "object-select-symbolic", "success"
                counts["ok"] += 1
            text = " · ".join(parts) or _("In orde")
        row.add_prefix(Gtk.Image(icon_name=icon, css_classes=[css]))
        row.add_suffix(Gtk.Label(label=text, css_classes=["dim-label"], ellipsize=Pango.EllipsizeMode.END))
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        return row

    def _toggle_run(self, *_args):
        if self._running:
            self._cancel.set()
            return
        self._running = True
        self._cancel.clear()
        self.button.set_label(_("Stoppen"))
        self.button.remove_css_class("suggested-action")
        self.progress.set_visible(True)
        self.progress.set_fraction(0)
        keys = [a["album_key"] for a in self.window.app.library.albums()]
        library = self.window.app.library
        cancel = self._cancel

        def work():
            errors = 0
            for i, key in enumerate(keys):
                if cancel.is_set():
                    break
                try:
                    checker.check_album(library, key)
                except Exception:  # noqa: BLE001 - netwerk; volgende album proberen
                    errors += 1
                GLib.idle_add(self._step, (i + 1) / len(keys))
            return errors

        run_async(work, on_done=self._finished, on_error=lambda _e: self._finished(-1))

    def _step(self, fraction):
        self.progress.set_fraction(fraction)
        if int(fraction * 100) % 10 == 0:
            self.refresh()
        return GLib.SOURCE_REMOVE

    def _finished(self, errors):
        self._running = False
        self.button.set_label(_("Alles controleren"))
        self.button.add_css_class("suggested-action")
        self.progress.set_visible(False)
        self.refresh()
        if errors:
            self.window.toast(_("Niet alle albums konden worden gecontroleerd; probeer het later opnieuw."))
