import os

from gi.repository import Adw, Gdk, Gio, Gtk

from .. import APP_ID, APP_NAME, VERSION
from ..core.config import Config
from ..core.library import Library
from ..core.sources.jellyfin import JellyfinClient
from ..i18n import _
from .covers import Covers
from .utils import shutdown_pools

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


class LinerApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.config = Config()
        self.library = Library()
        self.covers = Covers(self)
        self.jellyfin = JellyfinClient.from_config(self.config)
        self.albums_by_key = {}

    def album_for(self, track):
        """Het album (dict uit Library.albums) waar een nummer bij hoort."""
        return self.albums_by_key.get(track["album_key"])

    def do_startup(self):
        Adw.Application.do_startup(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        display = Gdk.Display.get_default()

        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, "style.css"))
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # Pictogram vinden als de app vanuit de bronmap draait.
        icons = os.path.join(ROOT, "data", "icons")
        if os.path.isdir(icons):
            Gtk.IconTheme.get_for_display(display).add_search_path(icons)

        for name, callback, accels in (
            ("quit", lambda *_: self.quit(), ["<Control>q"]),
            ("about", self._on_about, []),
            ("preferences", self._on_preferences, ["<Control>comma"]),
            ("rescan", lambda *_: self._window_call("rescan"), ["<Control>r", "F5"]),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)

    def do_activate(self):
        from .window import LinerWindow

        win = self.props.active_window or LinerWindow(self)
        win.present()

    def do_shutdown(self):
        for win in self.get_windows():
            if hasattr(win, "cleanup"):
                win.cleanup()
        shutdown_pools()
        self.library.close()
        Adw.Application.do_shutdown(self)

    def _window_call(self, name, *args):
        win = self.props.active_window
        if win and hasattr(win, name):
            getattr(win, name)(*args)

    def sources_changed(self):
        """Na het toevoegen/verwijderen van een map of Jellyfin-account."""
        self.jellyfin = JellyfinClient.from_config(self.config)
        self._window_call("rescan")

    def _on_about(self, *_args):
        Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            comments=_("Speel je eigen muziekbibliotheek af, aangevuld met gegevens van internet."),
            website="https://github.com/PalmTheFirst/liner",
            license_type=Gtk.License.GPL_3_0,
        ).present(self.props.active_window)

    def _on_preferences(self, *_args):
        from .preferences import PreferencesDialog

        PreferencesDialog(self).present(self.props.active_window)
