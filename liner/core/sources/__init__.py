"""Bronnen waar muziek vandaan komt: mappen (ook op een netwerkschijf) en Jellyfin."""


class SourceUnavailable(Exception):
    """De bron is nu niet bereikbaar (schijf niet aangekoppeld, server offline).

    De bibliotheek blijft dan staan; er wordt niets verwijderd.
    """
