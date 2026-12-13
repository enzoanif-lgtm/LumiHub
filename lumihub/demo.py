"""Mode démo (python app.py --demo) : fausses lampes pour tester l'interface."""
from __future__ import annotations

from common import clamp, hs_to_hex, kelvin_to_hex


class FakeLamp:
    def __init__(self, kind, id_, name, model, color, on=True, brightness=80, ct=None, caps=None):
        self.kind, self.id, self._name, self.model = kind, id_, name, model
        self.on, self.brightness, self.color, self.ct = on, brightness, color, ct
        self.scene = None
        self.mode = "white" if ct else "color"
        self.caps = caps or {"brightness": True, "color": True, "color_temp": kind == "tapo",
                             "scenes": 20 if kind == "sunset" else 0}
        self.config = None

    @property
    def name(self):
        return (self.config["names"].get(self.id) if self.config else None) or self._name

    def to_dict(self):
        return {
            "id": self.id, "kind": self.kind, "name": self.name, "model": self.model,
            "detail": "démo", "online": True, "busy": False,
            "link": "wifi" if self.kind == "tapo" else "idle",
            "device_type": "Plug" if not self.caps["brightness"] else "Bulb",
            "on": self.on, "on_known": True, "brightness": self.brightness if self.caps["brightness"] else None,
            "color": self.color, "color_temp": self.ct, "mode": self.mode, "scene": self.scene,
            "caps": self.caps, "ct_min": 2500 if self.caps["color_temp"] else None,
            "ct_max": 6500 if self.caps["color_temp"] else None, "error": None,
        }

    def snapshot(self):
        s = {"on": self.on, "brightness": self.brightness}
        if self.mode == "white":
            s["color_temp"] = self.ct
        elif self.mode == "scene":
            s["scene"] = self.scene
        else:
            s["color"] = self.color
        return s

    def set(self, cmd):
        if "on" in cmd:
            self.on = bool(cmd["on"])
        if "brightness" in cmd:
            self.brightness = int(clamp(cmd["brightness"], 1, 100))
        if "color" in cmd:
            self.color, self.mode, self.ct = cmd["color"], "color", None
        if "color_temp" in cmd:
            self.ct, self.mode = int(cmd["color_temp"]), "white"
            self.color = kelvin_to_hex(self.ct)
        if "scene" in cmd:
            self.scene = 0x80 + int(cmd["scene"])
            self.mode = "scene"


class DemoManager:
    def __init__(self, kind, lamps, config):
        self.kind = kind
        self.lamps = {l.id: l for l in lamps}
        for l in lamps:
            l.config = config
        self.scanning = False
        self.error = None
        self.notice = None
        self.has_credentials = True
        self.report = ["(mode démo)"]

    async def discover(self):
        pass

    async def scan(self):
        pass

    def forget(self, lamp_id):
        self.lamps.pop(lamp_id, None)

    async def close(self):
        pass


def build(config):
    tapo = DemoManager("tapo", [
        FakeLamp("tapo", "tapo:demo1", "Salon", "Tapo L530E", hs_to_hex(28, 60), True, 70),
        FakeLamp("tapo", "tapo:demo2", "Bureau", "Tapo L530E", kelvin_to_hex(4000), True, 100, ct=4000),
        FakeLamp("tapo", "tapo:demo3", "Chambre", "Tapo L530E", hs_to_hex(265, 80), False, 40),
        FakeLamp("tapo", "tapo:demo4", "Ruban LED TV", "Tapo L900", hs_to_hex(190, 90), True, 55,
                 caps={"brightness": True, "color": True, "color_temp": False, "scenes": 0}),
        FakeLamp("tapo", "tapo:demo5", "Prise guirlande", "Tapo P110", None, True,
                 caps={"brightness": False, "color": False, "color_temp": False, "scenes": 0}),
    ], config)
    sunset = DemoManager("sunset", [
        FakeLamp("sunset", "ble:AA:BB:CC:00:11:22", "Sunset chambre", "Sunset lamp · Bluetooth", "#ff5a1f", True, 90),
        FakeLamp("sunset", "ble:AA:BB:CC:00:11:33", "Sunset lights", "Sunset lamp · Bluetooth", "#ff2d6f", False, 60),
    ], config)
    return tapo, sunset
