# Elke module uit gi.repository (Gtk, Adw, GLib, Gst …) is voor de typechecker 'Any'.
from typing import Any

Adw: Any
Gdk: Any
GdkPixbuf: Any
Gio: Any
GLib: Any
GObject: Any
Graphene: Any
Gsk: Any
Gst: Any
Gtk: Any
Pango: Any

def __getattr__(name: str) -> Any: ...
