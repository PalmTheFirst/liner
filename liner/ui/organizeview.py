"""Pagina 'Bestanden ordenen': eerst laten zien wat er waarheen gaat, pas na bevestiging verplaatsen."""

import os

from gi.repository import Adw, GLib, Gtk

from ..core import organizer
from ..i18n import _, format_number, ngettext
from .utils import run_async


def esc(text):
    return GLib.markup_escape_text(str(text or ""))


class OrganizePage(Adw.NavigationPage):
    def __init__(self, window):
        super().__init__(title=_("Bestanden ordenen"), tag="organize")
        self.window = window
        self.app = window.app
        self.plan = None
        self._busy = False

        header = Adw.HeaderBar()
        self.undo_button = Gtk.Button(label=_("Laatste ordening ongedaan maken"), css_classes=["flat"],
                                      visible=False)
        self.undo_button.connect("clicked", lambda *_: self._confirm_undo())
        header.pack_end(self.undo_button)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.status = Adw.StatusPage()
        self.stack.add_named(self.status, "status")
        busy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER,
                       halign=Gtk.Align.CENTER)
        busy.append(Adw.Spinner(width_request=32, height_request=32))
        self.busy_label = Gtk.Label(css_classes=["dim-label"])
        busy.append(self.busy_label)
        self.progress = Gtk.ProgressBar(width_request=320, visible=False)
        busy.append(self.progress)
        self.stack.add_named(busy, "busy")
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24,
                               margin_start=16, margin_end=16)
        self.stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=960, child=self.content),
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "plan")

        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.summary = Gtk.Label(xalign=0, hexpand=True, wrap=True, css_classes=["dim-label"])
        bar.append(self.summary)
        self.go = Gtk.Button(label=_("Ordenen"), css_classes=["pill", "suggested-action"])
        self.go.connect("clicked", lambda *_: self._confirm())
        bar.append(self.go)
        self.bottom = Gtk.Revealer(child=bar, transition_type=Gtk.RevealerTransitionType.SLIDE_UP)

        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        view.add_bottom_bar(self.bottom)
        self.set_child(view)
        self.load()

    # --------------------------------------------------------------- plannen

    def load(self):
        self.undo_button.set_visible(organizer.last_journal() is not None)
        folders = self.app.config.folders
        if not folders:
            self.status.set_icon_name("folder-music-symbolic")
            self.status.set_title(_("Nog geen muziekmappen"))
            self.status.set_description(_("Ordenen werkt op de muziekbestanden zelf. Voeg in Voorkeuren de map "
                                          "toe waar je muziek staat, bijvoorbeeld op je netwerkschijf."))
            button = Gtk.Button(label=_("Voorkeuren"), action_name="app.preferences", halign=Gtk.Align.CENTER,
                                css_classes=["pill"])
            self.status.set_child(button)
            self.stack.set_visible_child_name("status")
            self.bottom.set_reveal_child(False)
            return
        self._show_busy(_("Mappen bekijken…"))
        library = self.app.library

        def work():
            return [organizer.plan(library, folder) for folder in folders if os.path.isdir(folder)]

        run_async(work, on_done=self._show_plans, on_error=self._failed)

    def _show_busy(self, text, progress=False):
        self.busy_label.set_label(text)
        self.progress.set_visible(progress)
        self.progress.set_fraction(0)
        self.stack.set_visible_child_name("busy")
        self.bottom.set_reveal_child(False)

    def _failed(self, error):
        self.status.set_icon_name("dialog-error-symbolic")
        self.status.set_title(_("Er ging iets mis"))
        self.status.set_description(esc(error))
        self.status.set_child(None)
        self.stack.set_visible_child_name("status")

    def _show_plans(self, plans):
        self.plans = plans
        while child := self.content.get_first_child():
            self.content.remove(child)

        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        intro.append(Gtk.Label(label=_("Liner zet je muziek in een vaste mappenstructuur, met de namen uit de "
                                       "tags. Hoezen, scans, songteksten en andere bestanden in een albummap "
                                       "gaan mee."), xalign=0, wrap=True))
        example = Gtk.Label(label="Artiest/(2024) Album [24bit-96kHz] FLAC/01. Titel.flac", xalign=0, wrap=True,
                            selectable=True, css_classes=["monospace", "dim-label"])
        intro.append(example)
        self.content.append(intro)

        notes = Adw.PreferencesGroup()
        tip = Adw.ActionRow(title=_("Maak eerst de tags gelijk"),
                            subtitle=_("De mapnamen komen uit de tags. Kijk in Controle of de albumtitels, "
                                       "artiesten en jaartallen kloppen."))
        tip.set_subtitle_lines(3)
        tip.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic", css_classes=["accent"]))
        checks = Gtk.Button(label=_("Controle"), valign=Gtk.Align.CENTER)
        checks.connect("clicked", lambda *_: self.window.open_checks())
        tip.add_suffix(checks)
        notes.add(tip)
        if self.app.jellyfin:
            warn = Adw.ActionRow(title=_("Jellyfin ziet verplaatste bestanden als nieuwe nummers"),
                                 subtitle=_("Staan deze mappen ook in je Jellyfin-bibliotheek, dan raak je daar "
                                            "de luistertellingen en favorieten van deze nummers kwijt. In Liner "
                                            "blijven ze voor de muziekmappen bewaard."))
            warn.set_subtitle_lines(4)
            warn.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
            notes.add(warn)
        self.content.append(notes)

        albums = [a for p in plans for a in p["albums"]]
        files = sum(len(a["moves"]) + len(a["extras"]) for a in albums)
        unchanged = sum(p["unchanged"] for p in plans)
        if not albums:
            self.status.set_icon_name("object-select-symbolic")
            self.status.set_title(_("Alles staat al op zijn plek"))
            self.status.set_description(ngettext("{n} album is al geordend.", "{n} albums zijn al geordend.",
                                                 unchanged).format(n=format_number(unchanged)))
            self.status.set_child(None)
            self.stack.set_visible_child_name("status")
            return

        group = Adw.PreferencesGroup(
            title=ngettext("{n} album wordt verplaatst", "{n} albums worden verplaatst", len(albums)).format(
                n=format_number(len(albums))),
            description=ngettext("{n} album staat al goed.", "{n} albums staan al goed.", unchanged).format(
                n=format_number(unchanged)) if unchanged else None)
        for plan in plans:
            for album in plan["albums"]:
                group.add(self._album_row(plan["root"], album))
        self.content.append(group)

        skipped = [d for p in plans for d in p["skipped"]]
        left = [(p["root"], f) for p in plans for f in p["left"]]
        if skipped or left:
            stays = Adw.PreferencesGroup(title=_("Blijft staan"))
            if skipped:
                row = Adw.ExpanderRow(
                    title=ngettext("{n} map met muziek zonder album- of artiesttag",
                                   "{n} mappen met muziek zonder album- of artiesttag", len(skipped)).format(
                        n=len(skipped)),
                    subtitle=_("Vul eerst de tags in; dan weet Liner waar ze heen moeten."))
                for d in skipped:
                    row.add_row(Adw.ActionRow(title=esc(os.path.basename(d)), subtitle=esc(os.path.dirname(d))))
                stays.add(row)
            if left:
                row = Adw.ExpanderRow(
                    title=ngettext("{n} bestand hoort niet duidelijk bij één album",
                                   "{n} bestanden horen niet duidelijk bij één album", len(left)).format(n=len(left)),
                    subtitle=_("Bijvoorbeeld scans naast losse schijven. Die blijven in de oude map staan."))
                for root, f in left[:200]:
                    row.add_row(Adw.ActionRow(title=esc(os.path.basename(f)),
                                              subtitle=esc(os.path.relpath(os.path.dirname(f), root))))
                stays.add(row)
            self.content.append(stays)

        self.summary.set_label(ngettext("{n} bestand", "{n} bestanden", files).format(n=format_number(files)) +
                               " · " + ngettext("{n} album", "{n} albums", len(albums)).format(n=len(albums)))
        self.go.set_sensitive(True)
        self.stack.set_visible_child_name("plan")
        self.bottom.set_reveal_child(True)

    def _album_row(self, root, album):
        new = os.path.relpath(album["new_dir"], root)
        old = os.path.relpath(album["old_dirs"][0], root) if len(album["old_dirs"]) == 1 else \
            os.path.relpath(os.path.commonpath(album["old_dirs"]), root)
        row = Adw.ExpanderRow(title=esc(new), subtitle=esc(_("nu: {path}").format(path=old)))
        row.set_title_lines(2)
        row.set_subtitle_lines(2)
        count = len(album["moves"]) + len(album["extras"])
        row.add_suffix(Gtk.Label(label=ngettext("{n} bestand", "{n} bestanden", count).format(n=count),
                                 css_classes=["dim-label", "caption"]))
        for a, b in album["moves"] + album["extras"]:
            line = Adw.ActionRow(title=esc(os.path.relpath(b, album["new_dir"])),
                                 subtitle=esc(_("nu: {path}").format(path=os.path.relpath(a, root))))
            line.set_title_lines(2)
            line.set_subtitle_lines(2)
            row.add_row(line)
        return row

    # ------------------------------------------------------------ uitvoeren

    def _confirm(self):
        albums = [a for p in self.plans for a in p["albums"]]
        files = sum(len(a["moves"]) + len(a["extras"]) for a in albums)
        dialog = Adw.AlertDialog(
            heading=_("Bestanden ordenen?"),
            body=ngettext("Liner verplaatst {files} bestanden van {n} album naar de nieuwe mappen.",
                          "Liner verplaatst {files} bestanden van {n} albums naar de nieuwe mappen.",
                          len(albums)).format(files=format_number(files), n=len(albums))
            + "\n\n" + _("Je kunt dit daarna ongedaan maken."))
        dialog.add_response("cancel", _("Annuleren"))
        dialog.add_response("go", _("Ordenen"))
        dialog.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", lambda _d, response: response == "go" and self._execute())
        dialog.present(self.get_root())

    def _progress(self, n, total):
        GLib.idle_add(lambda: self.progress.set_fraction(n / max(1, total)) or GLib.SOURCE_REMOVE)

    def _execute(self):
        self._show_busy(_("Bestanden verplaatsen…"), progress=True)
        library = self.app.library
        plans = self.plans

        def work():
            moved, failed = 0, []
            for plan in plans:
                n, f, _journal = organizer.execute(library, plan, self._progress)
                moved += n
                failed += f
            return moved, failed

        def done(value):
            moved, failed = value
            self.window.reload()
            self._report(failed)
            if moved:
                toast = Adw.Toast(title=ngettext("{n} bestand verplaatst", "{n} bestanden verplaatst", moved).format(
                    n=format_number(moved)), timeout=10)
                toast.set_button_label(_("Ongedaan maken"))
                toast.connect("button-clicked", lambda *_: self._undo())
                self.window.toasts.add_toast(toast)
            self.load()

        run_async(work, on_done=done, on_error=self._failed)

    def _confirm_undo(self):
        dialog = Adw.AlertDialog(heading=_("Laatste ordening ongedaan maken?"),
                                 body=_("Alle bestanden gaan terug naar hun oude map en naam."))
        dialog.add_response("cancel", _("Annuleren"))
        dialog.add_response("undo", _("Ongedaan maken"))
        dialog.connect("response", lambda _d, response: response == "undo" and self._undo())
        dialog.present(self.get_root())

    def _undo(self):
        journal = organizer.last_journal()
        if not journal:
            return
        self._show_busy(_("Bestanden terugzetten…"), progress=True)
        library = self.app.library

        def done(value):
            count, failed = value
            self.window.reload()
            self._report(failed)
            self.window.toast(ngettext("{n} bestand teruggezet", "{n} bestanden teruggezet", count).format(
                n=format_number(count)))
            self.load()

        run_async(organizer.undo, library, journal, self._progress, on_done=done, on_error=self._failed)

    def _report(self, failed):
        if not failed:
            return
        lines = [f"• {os.path.basename(path)}: {message}" for path, message in failed[:10]]
        if len(failed) > 10:
            lines.append("…")
        dialog = Adw.AlertDialog(
            heading=ngettext("{n} bestand kon niet worden verplaatst", "{n} bestanden konden niet worden verplaatst",
                             len(failed)).format(n=len(failed)),
            body="\n".join(lines))
        dialog.add_response("ok", _("OK"))
        dialog.present(self.get_root())
