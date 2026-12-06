"""Overzicht van één album naast MusicBrainz, met de mogelijkheid om de verschillen over te nemen.

Bovenaan het album (titel, artiest, jaar), daaronder alle nummers in de volgorde van de release.
Per verschil zie je jouw waarde en die van MusicBrainz, met de letters die verschillen gemarkeerd,
en een vinkje. 'Gelijk maken' schrijft de aangevinkte wijzigingen weg (zie core/fixer.py); daarna
kan het nog ongedaan worden gemaakt.
"""

from difflib import SequenceMatcher

from gi.repository import Adw, GLib, Gtk, Pango

from ..core import checker, fixer
from ..i18n import _, ngettext
from . import writetarget
from .mbview import FIELDS, esc, open_uri, release_line, versions_button
from .utils import run_async
from .widgets import cover_image

DELETED = 'background="#e01b24" bgalpha="35%" strikethrough="true"'
INSERTED = 'background="#2ec27e" bgalpha="40%" weight="bold"'


def diff_markup(ours, theirs):
    """Pango-markup voor (jouw waarde, die van MusicBrainz), met de verschillende stukken gemarkeerd."""
    a, b = "" if ours is None else str(ours), "" if theirs is None else str(theirs)
    if not a:
        return f"<i>{esc(None)}</i>", f"<span {INSERTED}>{GLib.markup_escape_text(b)}</span>"
    left, right = [], []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        old, new = GLib.markup_escape_text(a[i1:i2]), GLib.markup_escape_text(b[j1:j2])
        if op == "equal":
            left.append(old)
            right.append(new)
        else:
            if old:
                left.append(f"<span {DELETED}>{old}</span>")
            if new:
                right.append(f"<span {INSERTED}>{new}</span>")
    return "".join(left), "".join(right)


class DiffLine(Gtk.Box):
    """[✓] Veld   jouw waarde  →  MusicBrainz"""

    def __init__(self, option, writable, on_toggled):
        super().__init__(spacing=10)
        self.option = option
        self.check = Gtk.CheckButton(active=writable, sensitive=writable, valign=Gtk.Align.CENTER)
        self.check.connect("toggled", lambda *_: on_toggled())
        self.append(self.check)
        if option["field"] == "ids":
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            text.append(Gtk.Label(label=_("MusicBrainz-ID's en ontbrekende tags toevoegen"), xalign=0, wrap=True))
            text.append(Gtk.Label(label=_("Vult ook titels en tracknummers aan die nu alleen in de bestandsnaam staan, "
                                    "en Liner, Jellyfin en Picard herkennen het album later meteen"),
                                  xalign=0, wrap=True, css_classes=["dim-label", "caption"]))
            self.append(text)
            return
        self.append(Gtk.Label(label=FIELDS.get(option["field"], option["field"]), xalign=0, width_chars=14,
                              max_width_chars=14, wrap=True, css_classes=["dim-label", "caption"]))
        ours, theirs = diff_markup(option["ours"], option["theirs"])
        values = Gtk.Box(spacing=8, hexpand=True)
        values.append(Gtk.Label(label=ours, use_markup=True, xalign=0, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR, hexpand=True, css_classes=["check-ours"]))
        values.append(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"], valign=Gtk.Align.CENTER))
        values.append(Gtk.Label(label=theirs, use_markup=True, xalign=0, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR, hexpand=True))
        self.append(values)
        if option["kind"] == "minor":
            self.append(Gtk.Label(label=_("schrijfwijze"), valign=Gtk.Align.CENTER, css_classes=["check-tag"]))
        if not writable:
            self.set_tooltip_text(_("Alleen een Jellyfin-beheerder kan dit aanpassen"))


class AlbumCheckPage(Adw.NavigationPage):
    def __init__(self, window, album):
        super().__init__(title=album["album"] or _("Onbekend album"), tag="check:" + album["album_key"])
        self.window = window
        self.app = window.app
        self.album = album
        self.key = album["album_key"]
        self.result: dict | None = None
        self.lines = []
        self._admin = None        # Jellyfin-beheerder? None = nog niet bekend
        self._busy = False
        self._routes, self._why = {}, {}

        header = Adw.HeaderBar()
        to_album = Gtk.Button(icon_name="media-optical-cd-audio-symbolic", tooltip_text=_("Naar album"))
        to_album.connect("clicked", lambda *_: window.open_album(self.album))
        header.pack_end(to_album)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=_("Opnieuw vergelijken"))
        refresh.connect("clicked", lambda *_: self.load())
        header.pack_end(refresh)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                                         width_request=32, height_request=32), "loading")
        self.status = Adw.StatusPage(icon_name="dialog-question-symbolic")
        self.stack.add_named(self.status, "status")
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24,
                               margin_start=16, margin_end=16)
        self.stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=960, child=self.content),
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "result")

        # Onderaan: hoeveel is aangevinkt, alles/niets, gelijk maken.
        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.selected_label = Gtk.Label(xalign=0, hexpand=True, css_classes=["dim-label"])
        bar.append(self.selected_label)
        all_button = Gtk.Button(label=_("Alles"), css_classes=["flat"])
        all_button.connect("clicked", lambda *_: self._select(lambda line: True))
        bar.append(all_button)
        none_button = Gtk.Button(label=_("Niets"), css_classes=["flat"])
        none_button.connect("clicked", lambda *_: self._select(lambda line: False))
        bar.append(none_button)
        self.apply_button = Gtk.Button(label=_("Gelijk maken"), css_classes=["pill", "suggested-action"])
        self.apply_button.connect("clicked", lambda *_: self._confirm())
        bar.append(self.apply_button)
        self.bottom = Gtk.Revealer(child=bar, transition_type=Gtk.RevealerTransitionType.SLIDE_UP)

        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        view.add_bottom_bar(self.bottom)
        self.set_child(view)
        self.load()

    # ---------------------------------------------------------------- laden

    def load(self):
        if self._busy:
            return
        self._busy = True
        self.stack.set_visible_child_name("loading")
        self.bottom.set_reveal_child(False)
        client = self.app.jellyfin
        need_admin = self._admin is None and client is not None

        def work():
            result = checker.check_album(self.app.library, self.key)
            admin = self._admin
            if need_admin and client is not None:
                try:
                    admin = client.is_admin()
                except Exception:  # noqa: BLE001 - dan maar niet aanpassen op de server
                    admin = False
            return result, admin

        def done(value):
            self._busy = False
            self.result, admin = value
            if admin is not None:
                self._admin = admin
            self._show()

        def failed(error):
            self._busy = False
            self.status.set_icon_name("network-offline-symbolic")
            self.status.set_title(_("MusicBrainz is niet bereikbaar"))
            self.status.set_description(esc(error))
            self.stack.set_visible_child_name("status")

        run_async(work, on_done=done, on_error=failed)

    def _writable(self, option):
        """Kan deze wijziging met het gekozen doel (bestanden/Jellyfin) worden opgeslagen?"""
        return all(self._routes.get(key) is not None for key in option["refs"])

    def _compute_routes(self):
        if not self.result:
            return
        comparison = self.result["comparison"]
        keys = [(t["source"], t["ref"]) for t in comparison["tracks"]] + \
            [(e["source"], e["ref"]) for e in comparison["extra"]]
        admin = bool(self._admin and self.app.jellyfin)
        self._routes, self._why = fixer.route(self.app.library, keys, writetarget.current(self.app), admin)

    # ---------------------------------------------------------------- tonen

    def _show(self):
        result = self.result
        while child := self.content.get_first_child():
            self.content.remove(child)
        self.lines = []
        if not result or not result["release"]:
            self.status.set_icon_name("dialog-question-symbolic")
            self.status.set_title(_("Niet gevonden op MusicBrainz"))
            self.status.set_description(_("Controleer de albumtitel en artiest, of voeg het album toe op "
                                          "musicbrainz.org."))
            self.stack.set_visible_child_name("status")
            return
        rel = result["release"]
        comparison = result["comparison"]
        options = fixer.options(result)
        album_options = [o for o in options if o["scope"] == "album"]
        track_options = {}
        for o in options:
            if o["scope"] == "track":
                track_options.setdefault((o["track"]["source"], o["track"]["ref"]), []).append(o)

        self.content.append(self._head(result))
        self._compute_routes()
        self.content.append(self._target_group())

        # Album
        group = Adw.PreferencesGroup(title=_("Album"))
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        for field, ours, theirs in (("album", self._ours("album"), rel["title"]),
                                    ("album_artist", self._ours("album_artist"), rel["artist"]),
                                    ("year", self._ours("year"), None)):
            option = next((o for o in album_options if o["field"] == field), None)
            if option:   # het veld staat al in de regel met het vinkje
                listbox.append(self._row(None, [option], None, None))
            else:
                listbox.append(self._row(None, [], FIELDS[field], esc(ours)))
        ids = next((o for o in album_options if o["field"] == "ids"), None)
        if ids:
            listbox.append(self._row(None, [ids], None, None))
        group.add(listbox)
        self.content.append(group)

        # Nummers in de volgorde van de release, met wat ontbreekt en wat extra is.
        multi_disc = (rel.get("disc_count") or 1) > 1
        entries = [(t["theirs"]["disc"], t["theirs"]["number"], "track", t) for t in comparison["tracks"]]
        entries += [(m["disc"], m["number"], "missing", m) for m in comparison["missing"]]
        entries.sort(key=lambda e: (e[0] or 1, e[1] or 0))
        group = Adw.PreferencesGroup(title=_("Nummers"), description=esc(release_line(rel)))
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        for disc, number, what, entry in entries:
            label = f"{disc}.{number}" if multi_disc else str(number or "")
            if what == "missing":
                row = self._row(label, [], esc(entry["title"]), _("Ontbreekt in je bibliotheek"), dim=True)
            else:
                opts = track_options.get((entry["source"], entry["ref"]), [])
                row = self._row(label, opts, esc(entry["theirs"]["title"]), None)
            listbox.append(row)
        for extra in comparison["extra"]:
            listbox.append(self._row(str(extra.get("track_no") or ""), [], esc(extra["title"]),
                                     _("Staat niet op deze release"), dim=True))
        group.add(listbox)
        self.content.append(group)

        self.stack.set_visible_child_name("result")
        self.bottom.set_reveal_child(bool(self.lines))
        self._update_selection()

    def _target_group(self):
        """Waar de wijzigingen terechtkomen, met uitleg, en wat er niet kan met deze keuze."""
        group = Adw.PreferencesGroup(title=_("Waar worden de wijzigingen opgeslagen?"))
        target = writetarget.current(self.app)
        if self.app.jellyfin:
            # Opnieuw opbouwen ná het signaal: de keuzelijst zelf wordt dan ook vervangen.
            group.add(writetarget.combo_row(self.app, on_changed=lambda: GLib.idle_add(self._rebuild)))
        jelly = [key[1] for key in self._routes.values() if key and key[0] == "jellyfin"]
        files = [key[1] for key in self._routes.values() if key and key[0] == "folder"]
        if files and not jelly:
            shown = "files"
        elif jelly and not files:
            shown = "jellyfin"
        else:
            shown = target
        roots = writetarget.folder_roots(self.app, files)
        text = Gtk.Label(label=writetarget.explanation(shown, roots), xalign=0, wrap=True,
                         margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        info = Adw.PreferencesRow(activatable=False, child=text)
        group.add(info)

        reasons = {}
        for key, reason in self._why.items():
            reasons.setdefault(reason, []).append(key)
        subtitles = {
            fixer.NO_FILE: _("Liner kan de bestanden niet bereiken. Voeg in Voorkeuren de map toe waar je muziek "
                             "staat (bijv. op je netwerkschijf), of kies ‘Jellyfin’ of ‘Automatisch’."),
            fixer.NO_JELLYFIN: _("Kies ‘De muziekbestanden’ of ‘Automatisch’ om ze aan te passen."),
            fixer.NOT_ADMIN: _("Alleen een beheerder kan metadata in Jellyfin aanpassen. Log in met een "
                               "beheerdersaccount, voeg de map met je muziek toe, of pas het aan in Jellyfin zelf."),
        }
        for reason, keys in reasons.items():
            row = Adw.ActionRow(title=self._reason_title(reason, len(keys)), subtitle=subtitles[reason])
            row.set_subtitle_lines(4)
            row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
            if reason == fixer.NO_FILE:
                button = Gtk.Button(label=_("Voorkeuren"), action_name="app.preferences", valign=Gtk.Align.CENTER)
                row.add_suffix(button)
            group.add(row)
        return group

    @staticmethod
    def _reason_title(reason, n):
        if reason == fixer.NO_FILE:
            text = ngettext("{n} nummer staat alleen in Jellyfin", "{n} nummers staan alleen in Jellyfin", n)
        elif reason == fixer.NO_JELLYFIN:
            text = ngettext("{n} nummer staat niet in Jellyfin", "{n} nummers staan niet in Jellyfin", n)
        else:
            text = ngettext("{n} nummer kan niet in Jellyfin worden aangepast",
                            "{n} nummers kunnen niet in Jellyfin worden aangepast", n)
        return text.format(n=n)

    def _rebuild(self):
        if self.result and self.result.get("release"):
            self._show()
        return GLib.SOURCE_REMOVE

    def _ours(self, field):
        tracks = self.app.library.album_tracks(self.key)
        return next((t[field] for t in tracks if t.get(field)), None) or (
            tracks[0].get("artist") if field == "album_artist" and tracks else None)

    def _head(self, result):
        rel = result["release"]
        box = Gtk.Box(spacing=18)
        cover = cover_image(96)
        self.app.covers.get(self.album, cover.set_from_paintable)
        box.append(cover)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER, hexpand=True)
        info.append(Gtk.Label(label=_("Vergeleken met MusicBrainz"), xalign=0, css_classes=["caption-heading",
                                                                                            "accent"]))
        info.append(Gtk.Label(label=f"{rel['artist']} – {rel['title']}", xalign=0, wrap=True,
                              css_classes=["title-2"]))
        sure = _("zelf gekozen") if result.get("chosen") else _("{n}% zeker").format(n=result["confidence"])
        info.append(Gtk.Label(label=f"{release_line(rel)} · {sure}", xalign=0, wrap=True, css_classes=["dim-label"]))
        different, minor, missing = self._counts(result)
        parts = []
        if different:
            parts.append(ngettext("{n} verschil", "{n} verschillen", different).format(n=different))
        if minor:
            parts.append(ngettext("{n} verschil in schrijfwijze", "{n} verschillen in schrijfwijze",
                                  minor).format(n=minor))
        if missing:
            parts.append(ngettext("{n} nummer ontbreekt", "{n} nummers ontbreken", missing).format(n=missing))
        info.append(Gtk.Label(label=" · ".join(parts) or _("Je tags komen overeen met MusicBrainz"), xalign=0,
                              wrap=True, css_classes=["heading"]))
        box.append(info)
        buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        buttons.append(versions_button(self.window, self.key, result, self.load))
        link = Gtk.Button(icon_name="adw-external-link-symbolic", tooltip_text=_("Openen op musicbrainz.org"),
                          valign=Gtk.Align.CENTER, css_classes=["flat"])
        link.connect("clicked", lambda *_: open_uri(self, rel["url"]))
        buttons.append(link)
        box.append(buttons)
        return box

    @staticmethod
    def _counts(result):
        from ..core import compare
        return compare.summary(result["comparison"])

    def _row(self, number, options, title, note, dim=False):
        """Eén regel in een lijst: nummer, titel, en per verschil een regel met vinkje."""
        row = Gtk.ListBoxRow(activatable=False, css_classes=["check-row"])
        box = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=10, margin_bottom=10)
        if number is not None:
            box.append(Gtk.Label(label=number, width_chars=4, xalign=1, valign=Gtk.Align.START,
                                 css_classes=["dim-label", "numeric"]))
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        top = Gtk.Box(spacing=8)
        if title:
            top.append(Gtk.Label(label=title, use_markup=True, xalign=0, wrap=True, hexpand=True,
                                 css_classes=["dim-label"] if dim else []))
        if note:
            top.append(Gtk.Label(label=note, use_markup=True, xalign=1 if title else 0, hexpand=not title,
                                 wrap=True, css_classes=["dim-label"]))
        if not options and not dim:
            top.append(Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"],
                                 tooltip_text=_("Klopt")))
        if title or note:
            column.append(top)
        for option in options:
            line = DiffLine(option, self._writable(option), self._update_selection)
            self.lines.append(line)
            column.append(line)
        box.append(column)
        row.set_child(box)
        return row

    # ------------------------------------------------------------ selecteren

    def _select(self, wanted):
        for line in self.lines:
            if line.check.get_sensitive():
                line.check.set_active(wanted(line))

    def _chosen(self):
        return {line.option["id"] for line in self.lines if line.check.get_active() and line.check.get_sensitive()}

    def _update_selection(self):
        chosen = self._chosen()
        changes = fixer.routed_changes(fixer.plan(self.result, chosen), self._routes) if chosen else {}
        self.selected_label.set_label(
            ngettext("{n} van {total} wijziging aangevinkt", "{n} van {total} wijzigingen aangevinkt",
                     len(self.lines)).format(n=len(chosen), total=len(self.lines))
            + (" · " + ngettext("{n} nummer", "{n} nummers", len(changes)).format(n=len(changes)) if changes else ""))
        self.apply_button.set_sensitive(bool(changes) and not self._busy)

    # ------------------------------------------------------------ toepassen

    def _confirm(self):
        changes = fixer.routed_changes(fixer.plan(self.result, self._chosen()), self._routes)
        if not changes:
            return
        files = [ref for source, ref in changes if source == "folder"]
        items = [ref for source, ref in changes if source == "jellyfin"]
        body = []
        if files:
            body.append(ngettext("{n} muziekbestand {where} wordt blijvend aangepast: de tags komen in het "
                                 "bestand zelf.",
                                 "{n} muziekbestanden {where} worden blijvend aangepast: de tags komen in de "
                                 "bestanden zelf.", len(files)).format(
                n=len(files), where=writetarget.where_label(writetarget.folder_roots(self.app, files))))
        if items:
            body.append(ngettext("{n} nummer wordt aangepast in de database van je Jellyfin-server; het bestand "
                                 "zelf blijft zoals het is.",
                                 "{n} nummers worden aangepast in de database van je Jellyfin-server; de "
                                 "bestanden zelf blijven zoals ze zijn.", len(items)).format(n=len(items)))
        counts = fixer.describe_changes(changes)
        names = dict(FIELDS, ids=_("MusicBrainz-ID's"))
        body.append(_("Wat er verandert:") + "\n" + "\n".join(
            f"• {names.get(field, field)}: " + ngettext("{n} nummer", "{n} nummers", n).format(n=n)
            for field, n in sorted(counts.items(), key=lambda kv: -kv[1])))
        body.append(_("Je kunt dit direct daarna nog ongedaan maken."))
        dialog = Adw.AlertDialog(heading=_("Gelijk maken aan MusicBrainz?"), body="\n\n".join(body))
        dialog.add_response("cancel", _("Annuleren"))
        dialog.add_response("apply", _("Gelijk maken"))
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("apply")
        dialog.connect("response", lambda _d, response: response == "apply" and self._apply(changes))
        dialog.present(self.get_root())

    def _apply(self, changes, undoing=False):
        self._busy = True
        self.apply_button.set_sensitive(False)
        self.stack.set_visible_child_name("loading")
        old_key = self.key
        library, client = self.app.library, self.app.jellyfin

        def work():
            return fixer.apply(library, client, changes)

        def done(value):
            self._busy = False
            count, failed, undo = value
            new_key = fixer.new_album_key(library, changes, old_key)
            library.move_check(old_key, new_key)
            self.key = new_key
            self.window.reload()
            self.album = self.app.albums_by_key.get(new_key) or self.album
            if failed:
                self._show_failures(failed)
            if count:
                text = (ngettext("{n} nummer teruggezet", "{n} nummers teruggezet", count) if undoing else
                        ngettext("{n} nummer aangepast", "{n} nummers aangepast", count)).format(n=count)
                toast = Adw.Toast(title=text, timeout=8)
                if not undoing and undo:
                    toast.set_button_label(_("Ongedaan maken"))
                    toast.connect("button-clicked", lambda *_: self._apply(undo, undoing=True))
                self.window.toasts.add_toast(toast)
            self.load()

        def error(e):
            self._busy = False
            self.window.toast(_("Aanpassen mislukt: {error}").format(error=e))
            self.load()

        run_async(work, on_done=done, on_error=error)

    def _show_failures(self, failed):
        lines = []
        for source, ref, message in failed[:8]:
            track = self.app.library.find(source, ref) or {}
            lines.append(f"• {track.get('title') or ref}: {message}")
        if len(failed) > 8:
            lines.append("…")
        dialog = Adw.AlertDialog(
            heading=ngettext("{n} nummer kon niet worden aangepast", "{n} nummers konden niet worden aangepast",
                             len(failed)).format(n=len(failed)),
            body="\n".join(lines))
        dialog.add_response("ok", _("OK"))
        dialog.present(self.get_root())
