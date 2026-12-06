"""De keuze waar Liner wijzigingen opslaat (in de bestanden of in Jellyfin), met uitleg erbij."""

import os

from gi.repository import Adw, Gtk

from ..core import fixer, locations
from ..i18n import _


def target_names():
    return {"auto": _("Automatisch"), "files": _("De muziekbestanden"), "jellyfin": _("Jellyfin")}


def current(app):
    target = app.config.get("write_target", "auto")
    return target if target in fixer.TARGETS else "auto"


def where_label(paths):
    """'op je netwerkschijf ‘muziek’ (SMB, nas.local)', 'op deze computer', of beide."""
    places = []
    for path in paths:
        info = locations.describe(path)
        if info["network"]:
            name = info["share"] or info["server"] or _("netwerkschijf")
            details = ", ".join(p for p in (info["protocol"], info["server"]) if p)
            text = _("op je netwerkschijf ‘{name}’ ({details})").format(name=name, details=details)
        else:
            text = _("op deze computer")
        if text not in places:
            places.append(text)
    return _(" en ").join(places)


def explanation(target, folders=()):
    """Wat er gebeurt met dit doel, in gewone taal."""
    where = where_label(folders) if folders else ""
    files = (_("Liner schrijft de tags in de muziekbestanden zelf{where}. Dat is blijvend: Jellyfin, andere "
               "spelers en Picard zien het ook (Jellyfin na de volgende bibliotheekscan).")
             .format(where=" " + where if where else ""))
    jellyfin = _("Liner past alleen de gegevens in de database van je Jellyfin-server aan; de bestanden zelf "
                 "blijven zoals ze zijn. Bij een volledige herscan kan Jellyfin terugvallen op de tags in de "
                 "bestanden. Hiervoor is een Jellyfin-beheerdersaccount nodig.")
    if target == "files":
        return files
    if target == "jellyfin":
        return jellyfin
    return _("In de muziekbestanden als Liner die kan bereiken via je muziekmappen, anders in Jellyfin.") + \
        "\n\n" + files + "\n\n" + jellyfin


def combo_row(app, on_changed=None):
    """ComboRow 'Tags aanpassen in' die de instelling meteen bewaart."""
    names = target_names()
    row = Adw.ComboRow(title=_("Tags aanpassen in"), model=Gtk.StringList.new([names[t] for t in fixer.TARGETS]))
    row.set_selected(fixer.TARGETS.index(current(app)))

    def changed(*_args):
        app.config["write_target"] = fixer.TARGETS[row.get_selected()]
        app.config.save()
        if on_changed:
            on_changed()

    row.connect("notify::selected", changed)
    return row


def folder_roots(app, refs):
    """De muziekmappen (uit Voorkeuren) waar deze bestanden onder vallen."""
    roots = []
    for ref in refs:
        for folder in app.config.folders:
            if ref.startswith(folder.rstrip(os.sep) + os.sep) and folder not in roots:
                roots.append(folder)
    return roots or list(refs)[:1]
