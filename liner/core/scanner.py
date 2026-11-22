"""Alle ingestelde bronnen bijwerken."""

from . import sources
from .sources import folder, jellyfin


def rescan(config, library, progress=None, cancelled=lambda: False):
    """Blokkerend. Werkt elke bron bij; geeft een lijst met onbereikbare bronnen terug.

    progress((soort, bron, aantal)) meldt af en toe hoe ver het is.
    """
    unavailable = []
    for root in config.folders:
        try:
            folder.scan(library, root, progress and (lambda n, r=root: progress(("folder", r, n))), cancelled)
        except sources.SourceUnavailable:
            unavailable.append(root)
    client = jellyfin.JellyfinClient.from_config(config)
    if client:
        try:
            jellyfin.sync(library, client, progress and (lambda n: progress(("jellyfin", client.server, n))),
                          cancelled)
        except (sources.SourceUnavailable, jellyfin.ServerError, jellyfin.AuthError):
            unavailable.append(client.server)
    return unavailable
