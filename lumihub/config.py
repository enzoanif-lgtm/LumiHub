"""Configuration locale (dans %APPDATA%\\LumiHub sous Windows)."""
from __future__ import annotations

import base64
import json
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("lumihub")

KEYRING_SERVICE = "LumiHub"


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "LumiHub"
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {
    "tapo_email": "",
    "manual_ips": [],
    "names": {},            # id -> nom choisi dans LumiHub
    "sunset_known": {},     # adresse BLE -> nom annoncé
    "sunset_state": {},     # adresse BLE -> {color, brightness} mémorisés
    "scenes": {},           # nom -> {id -> état}
    "ble_idle_disconnect": 20,
}


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / "config.json")
        self.data = json.loads(json.dumps(DEFAULTS))
        self.load()

    def load(self):
        try:
            if self.path.exists():
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                self.data.update(stored)
        except Exception:
            log.exception("Config illisible, valeurs par défaut utilisées")

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v

    # --- mot de passe TP-Link : gestionnaire d'identifiants Windows si possible
    _pw_cache: tuple | None = None

    def get_password(self) -> str:
        email = self["tapo_email"]
        if not email:
            return ""
        if self._pw_cache and self._pw_cache[0] == email:
            return self._pw_cache[1]
        pw = self._read_password(email)
        self._pw_cache = (email, pw)
        return pw

    def _read_password(self, email: str) -> str:
        try:
            import keyring

            pw = keyring.get_password(KEYRING_SERVICE, email)
            if pw:
                return pw
        except Exception:
            log.debug("keyring indisponible", exc_info=True)
        enc = self.data.get("tapo_password_fallback", "")
        return base64.b64decode(enc).decode("utf-8") if enc else ""

    def set_password(self, pw: str):
        email = self["tapo_email"]
        self._pw_cache = (email, pw)
        try:
            import keyring

            keyring.set_password(KEYRING_SERVICE, email, pw)
            self.data.pop("tapo_password_fallback", None)
            return
        except Exception:
            log.warning("keyring indisponible, mot de passe stocké localement (encodé)")
        self.data["tapo_password_fallback"] = base64.b64encode(pw.encode("utf-8")).decode()
