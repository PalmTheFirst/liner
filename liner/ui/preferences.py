from gi.repository import Adw, GLib, Gtk

from ..core import locations
from ..i18n import LANGUAGES, _
from . import writetarget
from .sources import choose_folders, network_mounts, open_jellyfin_login, unlink_jellyfin


def _upper_first(text):
    return text[:1].upper() + text[1:]


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title=_("Voorkeuren"))
        self.app = app

        page = Adw.PreferencesPage(title=_("Bibliotheek"), icon_name="folder-music-symbolic")
        self.add(page)

        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text=_("Mappen toevoegen"),
                         css_classes=["flat"], valign=Gtk.Align.CENTER)
        add.connect("clicked", lambda *_: choose_folders(self.get_root(), app, self._refresh))
        self.folders = Adw.PreferencesGroup(
            title=_("Mappen"),
            description=_("Muziek uit deze mappen komt in je bibliotheek: een map op deze computer, of op een "
                          "netwerkschijf (SMB, NFS …) die je in Bestanden hebt gekoppeld. Is een netwerkschijf "
                          "even weg, dan blijft je bibliotheek staan."),
            header_suffix=add)
        page.add(self.folders)
        self.mounts = Adw.PreferencesGroup(
            title=_("Gekoppelde netwerkschijven"),
            description=_("Kies hier een map op een schijf die al in Fedora/GNOME is gekoppeld. Een andere "
                          "schijf koppel je in Bestanden via ‘Andere locaties’, bijv. smb://server/map."))
        page.add(self.mounts)

        self.jellyfin = Adw.PreferencesGroup(title="Jellyfin")
        page.add(self.jellyfin)

        online = Adw.PreferencesGroup(
            title=_("Online"),
            description=_("Liner stuurt alleen titels, namen en MusicBrainz-ID's, nooit je bestanden."))
        artwork = Adw.SwitchRow(title=_("Ontbrekende hoezen online zoeken"),
                                subtitle="Cover Art Archive, Deezer, iTunes",
                                active=app.config.get("online_artwork", True))
        artwork.connect("notify::active", self._on_artwork)
        online.add(artwork)
        mb = Adw.SwitchRow(title=_("Albums vergelijken met MusicBrainz"),
                           subtitle=_("Automatisch bij het openen van een album"),
                           active=app.config.get("musicbrainz", True))
        mb.connect("notify::active", lambda row, _p: self._set("musicbrainz", row.get_active()))
        online.add(mb)
        tips = Adw.SwitchRow(title=_("Advies op de startpagina"),
                             subtitle=_("Vergelijkbare artiesten via Deezer en ListenBrainz"),
                             active=app.config.get("discover", True))
        tips.connect("notify::active", lambda row, _p: self._set("discover", row.get_active()))
        online.add(tips)
        web = Adw.SwitchRow(title=_("Achtergrondinformatie van Wikipedia"),
                            subtitle=_("Een kort verhaal over het nummer, het album en de artiest"),
                            active=app.config.get("web_info", True))
        web.connect("notify::active", lambda row, _p: self._set_web_info(row.get_active()))
        online.add(web)
        page.add(online)

        edit = Adw.PreferencesGroup(title=_("Aanpassen"),
                                    description=_("Waar ‘Gelijk maken’ in Controle de wijzigingen opslaat."))
        self.target_text = Gtk.Label(xalign=0, wrap=True, margin_top=12, margin_bottom=12, margin_start=12,
                                     margin_end=12, css_classes=["dim-label"])
        edit.add(writetarget.combo_row(app, on_changed=self._update_target_text))
        edit.add(Adw.PreferencesRow(activatable=False, child=self.target_text))
        self._update_target_text()
        page.add(edit)

        general = Adw.PreferencesGroup(title=_("Algemeen"))
        names = [_("Systeemtaal")] + [name for _code, name in LANGUAGES]
        codes = [""] + [code for code, _name in LANGUAGES]
        language = Adw.ComboRow(title=_("Taal"), subtitle=_("Werkt na herstarten"),
                                model=Gtk.StringList.new(names))
        current = app.config.get("language", "")
        language.set_selected(codes.index(current) if current in codes else 0)
        language.connect("notify::selected", lambda row, _p: self._set_language(codes[row.get_selected()]))
        general.add(language)
        page.add(general)

        self._rows = []
        self._refresh()

    def _refresh(self):
        for group, row in self._rows:
            group.remove(row)
        self._rows = []

        folders = self.app.config.folders
        if not folders:
            self._add(self.folders, Adw.ActionRow(title=_("Nog geen mappen"), css_classes=["dim-label"]))
        for folder in folders:
            row = Adw.ActionRow(title=GLib.markup_escape_text(folder),
                                subtitle=GLib.markup_escape_text(_upper_first(writetarget.where_label([folder]))))
            network = locations.describe(folder)["network"]
            row.add_prefix(Gtk.Image(icon_name="folder-remote-symbolic" if network else "folder-symbolic"))
            remove = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=_("Map verwijderen"),
                                css_classes=["flat"], valign=Gtk.Align.CENTER)
            remove.connect("clicked", lambda _b, f=folder: self._remove_folder(f))
            row.add_suffix(remove)
            self._add(self.folders, row)

        mounts = network_mounts()
        if not mounts:
            self._add(self.mounts, Adw.ActionRow(title=_("Geen netwerkschijf gekoppeld"), css_classes=["dim-label"]))
        for name, path, uri in mounts:
            row = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle=GLib.markup_escape_text(uri))
            row.add_prefix(Gtk.Image(icon_name="folder-remote-symbolic"))
            pick = Gtk.Button(label=_("Map kiezen…"), valign=Gtk.Align.CENTER)
            pick.connect("clicked", lambda _b, p=path: choose_folders(self.get_root(), self.app, self._refresh,
                                                                      initial=p))
            row.add_suffix(pick)
            self._add(self.mounts, row)

        info = self.app.config.get("jellyfin")
        if info:
            row = Adw.ActionRow(title=GLib.markup_escape_text(info.get("server_name") or info["server"]),
                                subtitle=GLib.markup_escape_text(_("Ingelogd als {user}").format(user=info["user"])))
            unlink = Gtk.Button(label=_("Ontkoppelen"), valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
            unlink.connect("clicked", lambda *_: (unlink_jellyfin(self.app), self._refresh()))
            row.add_suffix(unlink)
        else:
            row = Adw.ActionRow(title=_("Niet gekoppeld"),
                                subtitle=_("Speel muziek van je Jellyfin-server af"))
            link = Gtk.Button(label=_("Koppelen…"), valign=Gtk.Align.CENTER)
            link.connect("clicked", lambda *_: open_jellyfin_login(self, self.app, self._refresh))
            row.add_suffix(link)
        self._add(self.jellyfin, row)

    def _add(self, group, row):
        group.add(row)
        self._rows.append((group, row))

    def _update_target_text(self):
        self.target_text.set_label(writetarget.explanation(writetarget.current(self.app), self.app.config.folders))

    def _remove_folder(self, folder):
        self.app.config.remove_folder(folder)
        self.app.library.remove_under("folder", folder)
        self.app.covers.forget()
        self._refresh()
        self.app.sources_changed()

    def _on_artwork(self, row, _pspec):
        self._set("online_artwork", row.get_active())

    def _set_web_info(self, value):
        self._set("web_info", value)
        for win in self.app.get_windows():
            if hasattr(win, "now_playing"):
                win.now_playing.refresh_web_info()

    def _set(self, key, value):
        self.app.config[key] = value
        self.app.config.save()

    def _set_language(self, code):
        self.app.config["language"] = code
        self.app.config.save()
