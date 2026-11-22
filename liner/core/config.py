import json
import os
import uuid

from . import paths


class Config(dict):
    """Instellingen in config.json (op Linux ~/.config/liner, alleen leesbaar voor jou).

    Sleutels:
      folders        lijst met muziekmappen
      jellyfin       {"server", "server_id", "server_name", "user", "user_id", "token"} of afwezig
      online_artwork ontbrekende hoezen online zoeken (standaard aan)
      language       "" = systeemtaal
    """

    def __init__(self, path=None):
        super().__init__()
        self.path = path or os.path.join(paths.config_dir(), "config.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.update(json.load(f))
        except (OSError, ValueError):
            pass

    @property
    def folders(self):
        return list(self.get("folders") or [])

    def add_folders(self, folders):
        current = self.folders
        for folder in folders:
            folder = os.path.normpath(folder)
            if folder not in current:
                current.append(folder)
        self["folders"] = current
        self.save()

    def remove_folder(self, folder):
        self["folders"] = [f for f in self.folders if f != folder]
        self.save()

    def device_id(self):
        if not self.get("device_id"):
            self["device_id"] = uuid.uuid4().hex
            self.save()
        return self["device_id"]

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self, f, indent=2)
        os.replace(tmp, self.path)
