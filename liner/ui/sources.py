"""Bronnen toevoegen: mappen kiezen en inloggen op Jellyfin."""

from gi.repository import Adw, Gio, GLib, Gtk

from ..core.sources.jellyfin import AuthError, JellyfinClient, ServerNotFound
from ..i18n import _
from .utils import run_async


NETWORK_SCHEMES = ("smb", "sftp", "nfs", "afp", "dav", "davs", "ftp", "ftps")


def network_mounts():
    """Netwerkschijven die nu in GNOME (Bestanden) gekoppeld zijn: [(naam, pad, uri)]."""
    found = []
    for mount in Gio.VolumeMonitor.get().get_mounts():
        root = mount.get_root()
        if root.get_uri_scheme() in NETWORK_SCHEMES and root.get_path():
            found.append((mount.get_name(), root.get_path(), root.get_uri()))
    return found


def choose_folders(parent, app, on_added=None, initial=None):
    """Systeemkiezer voor één of meer mappen, op deze computer of op een gekoppelde netwerkschijf.

    initial: pad waar de kiezer begint (bijv. de hoofdmap van een netwerkschijf); anders de
    map Muziek. In de Flatpak geeft het portaal de app blijvend toegang tot de gekozen mappen.
    """
    dialog = Gtk.FileDialog(title=_("Muziekmappen kiezen"), modal=True)
    start = initial or GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC)
    if start:
        dialog.set_initial_folder(Gio.File.new_for_path(start))

    def done(_dialog, result):
        try:
            files = dialog.select_multiple_folders_finish(result)
        except GLib.Error:
            return  # geannuleerd
        folders = [f.get_path() for f in files if f.get_path()]
        if not folders:
            return
        app.config.add_folders(folders)
        app.sources_changed()
        if on_added:
            on_added()

    dialog.select_multiple_folders(parent, None, done)


def open_jellyfin_login(parent, app, on_done=None):
    JellyfinLogin(app, on_done).present(parent)


class JellyfinLogin(Adw.Dialog):
    def __init__(self, app, on_done=None):
        super().__init__(title=_("Jellyfin koppelen"), content_width=420)
        self.app = app
        self.on_done = on_done

        header = Adw.HeaderBar()
        view = Adw.ToolbarView(content=None)
        view.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=24,
                      margin_start=24, margin_end=24)
        group = Adw.PreferencesGroup(description=_("Zonder http:// of poort werkt ook; dan wordt 8096 geprobeerd."))
        old = app.config.get("jellyfin") or {}
        self.server = Adw.EntryRow(title=_("Server"), text=old.get("address", ""))
        self.user = Adw.EntryRow(title=_("Gebruikersnaam"), text=old.get("user", ""))
        self.password = Adw.PasswordEntryRow(title=_("Wachtwoord"))
        for row in (self.server, self.user, self.password):
            group.add(row)
        self.password.connect("entry-activated", lambda *_: self._login())
        box.append(group)

        self.error = Gtk.Label(wrap=True, visible=False, css_classes=["error"])
        box.append(self.error)
        self.button = Gtk.Button(label=_("Inloggen"), css_classes=["pill", "suggested-action"],
                                 halign=Gtk.Align.CENTER)
        self.button.connect("clicked", lambda *_: self._login())
        box.append(self.button)
        view.set_content(box)
        self.set_child(view)

    def _login(self):
        address, user, password = self.server.get_text(), self.user.get_text(), self.password.get_text()
        self.button.set_sensitive(False)
        self.error.set_visible(False)
        device_id = self.app.config.device_id()

        def work():
            client, info = JellyfinClient.discover(address, device_id)
            client.authenticate(user, password)
            return client, info

        def done(result):
            client, info = result
            # Het wachtwoord wordt niet bewaard, alleen het toegangstoken.
            self.app.config["jellyfin"] = {
                "address": address.strip(), "server": client.server, "server_id": info.get("Id"),
                "server_name": info.get("ServerName"), "user": user, "user_id": client.user_id,
                "token": client.token,
            }
            self.app.config.save()
            self.app.sources_changed()
            if self.on_done:
                self.on_done()
            self.close()

        def failed(error):
            self.button.set_sensitive(True)
            if isinstance(error, AuthError):
                text = _("Gebruikersnaam of wachtwoord klopt niet.")
            elif isinstance(error, ServerNotFound):
                text = str(error)
            else:
                text = _("Inloggen mislukt: {error}").format(error=error)
            self.error.set_label(text)
            self.error.set_visible(True)

        run_async(work, on_done=done, on_error=failed)


def unlink_jellyfin(app):
    client = app.jellyfin
    app.config.pop("jellyfin", None)
    app.config.save()
    app.library.clear_source("jellyfin")
    app.covers.forget()
    if client:
        run_async(client.logout, on_error=lambda _e: None)
    app.sources_changed()
