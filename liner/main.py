import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Adw", "1")
gi.require_version("Gst", "1.0")

from gi.repository import Gst  # noqa: E402


def main(localedir=None):
    # Taal kiezen vóór de rest geladen wordt (sommige teksten staan op moduleniveau).
    from . import i18n
    from .core.config import Config

    i18n.setup(Config().get("language", ""), localedir)
    Gst.init(None)
    from .ui.application import LinerApplication

    return LinerApplication().run(sys.argv)
