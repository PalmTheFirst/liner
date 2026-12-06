"""Waar staat een muziekmap: op deze computer of op een netwerkschijf (SMB, NFS, SFTP …)?

Gebruikt om in de interface duidelijk te maken wáár Liner iets aanpast. Puur Python, géén GTK.
"""

import os
import re

# Pad van een netwerklocatie die via GNOME Bestanden (GVfs) is gekoppeld:
# /run/user/1000/gvfs/smb-share:server=nas,share=muziek/…
_GVFS = re.compile(r"/gvfs/(?P<scheme>[a-z0-9]+)(?:-share)?:(?P<params>[^/]+)")
_PROTOCOLS = {"smb": "SMB", "cifs": "SMB", "smb3": "SMB", "nfs": "NFS", "nfs4": "NFS", "sftp": "SFTP",
              "fuse.sshfs": "SFTP", "afp": "AFP", "dav": "WebDAV", "davs": "WebDAV", "ftp": "FTP"}


def describe(path):
    """{'network': bool, 'protocol': 'SMB'|…|None, 'server': …, 'share': …} voor een map of bestand."""
    match = _GVFS.search(path or "")
    if match:
        params = dict(p.split("=", 1) for p in match.group("params").split(",") if "=" in p)
        return {"network": True, "protocol": _PROTOCOLS.get(match.group("scheme"), match.group("scheme").upper()),
                "server": params.get("server") or params.get("host"), "share": params.get("share")}
    mount = _mount_for(path)
    if mount and mount[1] in _PROTOCOLS:
        server, _sep, share = mount[0].lstrip("/").partition("/")
        if ":" in mount[0] and not mount[0].startswith("//"):     # nfs: server:/pad
            server, _sep, share = mount[0].partition(":")
        return {"network": True, "protocol": _PROTOCOLS[mount[1]], "server": server or None,
                "share": share.strip("/") or None}
    return {"network": False, "protocol": None, "server": None, "share": None}


def _mount_for(path):
    """(bron, bestandssysteem) van het koppelpunt waar dit pad onder valt, uit /proc/mounts."""
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            mounts = [line.split()[:3] for line in f]
    except OSError:
        return None
    path = os.path.abspath(path or "/")
    best = None
    for source, target, fstype in mounts:
        target = target.replace("\\040", " ")
        inside = path == target or path.startswith(target.rstrip("/") + "/")
        if inside and (best is None or len(target) > len(best[0])):
            best = (target, source, fstype)
    return (best[1], best[2]) if best else None
