# Minimale type-informatie voor PyGObject, zodat Zed/basedpyright de imports herkent.
# De GTK-modules (Gtk, Adw, GLib …) worden pas tijdens het draaien gemaakt; hier staan ze als Any.

def require_version(namespace: str, version: str) -> None: ...
