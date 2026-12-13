"""Sunset lamps (appli MeRGBW) en Bluetooth Low Energy.

Protocole (décodé par la communauté, cf. github.com/davidanthoff/ha-mergbw) :
  trame = 0x55  commande  0xFF  longueur_totale  données…  checksum
  0x00 état, 0x01 alimentation (01/00), 0x03 couleur (R G B),
  0x05 luminosité (0-100 %), 0x06 scène (0x80-0x93)
La lampe n'accepte qu'UNE connexion à la fois : LumiHub se déconnecte
automatiquement après quelques secondes d'inactivité pour laisser la place
à l'appli du téléphone.
"""
from __future__ import annotations

import asyncio
import logging
import time

from common import CommandQueue, clamp, hex_to_rgb

log = logging.getLogger("lumihub")

ADV_SERVICE = "00003519-0000-1000-8000-00805f9b34fb"
WRITE_CHAR = "0000fff3-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR = "0000fff4-0000-1000-8000-00805f9b34fb"

CMD_STATUS, CMD_POWER, CMD_COLOR, CMD_BRIGHTNESS, CMD_SCENE = 0x00, 0x01, 0x03, 0x05, 0x06
SCENE_IDS = list(range(0x80, 0x94))  # 20 scènes intégrées

# Une seule opération de connexion BLE à la fois (la pile Bluetooth de Windows
# n'aime pas les connexions simultanées).
_CONNECT_SEM: asyncio.Semaphore | None = None


def _sem() -> asyncio.Semaphore:
    global _CONNECT_SEM
    if _CONNECT_SEM is None:
        _CONNECT_SEM = asyncio.Semaphore(1)
    return _CONNECT_SEM


def checksum(data: bytes) -> int:
    s = sum(data)
    while s > 0xFF:
        s = (s >> 8) + (s & 0xFF)
    return (~s) & 0xFF


def frame(cmd: int, payload: bytes = b"") -> bytes:
    body = bytes([0x55, cmd, 0xFF, len(payload) + 5]) + payload
    return body + bytes([checksum(body)])


class SunsetLamp:
    kind = "sunset"

    def __init__(self, address: str, adv_name: str, config, ble_device=None):
        self.address = address
        self.adv_name = adv_name or "Sunset lights"
        self.config = config
        self.ble_device = ble_device
        self.id = "ble:" + address
        saved = config["sunset_state"].get(address, {})
        self.on: bool | None = None
        self.brightness: int = saved.get("brightness", 100)
        self.color: str = saved.get("color", "#ff6a1a")
        self.scene: int | None = saved.get("scene")
        self.mode: str = saved.get("mode", "color")  # color | scene
        self.rssi: int | None = None
        self.last_seen = 0.0
        self.state = "idle"  # idle | connecting | connected
        self.error: str | None = None
        self._client = None
        self._idle_task: asyncio.Task | None = None
        self._status_future: asyncio.Future | None = None
        self.queue = CommandQueue(self._apply, self.id)

    # ------------------------------------------------------------------ état
    @property
    def name(self) -> str:
        return self.config["names"].get(self.id) or self.adv_name

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "model": "Sunset lamp · Bluetooth",
            "detail": self.address,
            "online": self.error is None,
            "busy": self.queue.has_pending or self.state == "connecting",
            "link": self.state,
            "on": bool(self.on),
            "on_known": self.on is not None,
            "brightness": self.brightness,
            "color": self.color,
            "color_temp": None,
            "mode": self.mode,
            "scene": self.scene,
            "caps": {"brightness": True, "color": True, "color_temp": False,
                     "scenes": len(SCENE_IDS)},
            "error": self.error,
        }

    def snapshot(self) -> dict:
        snap = {"on": bool(self.on), "brightness": self.brightness}
        if self.mode == "scene" and self.scene is not None:
            snap["scene"] = self.scene
        else:
            snap["color"] = self.color
        return snap

    def _remember(self):
        self.config["sunset_state"][self.address] = {
            "color": self.color, "brightness": self.brightness,
            "scene": self.scene, "mode": self.mode,
        }

    # ------------------------------------------------------------ commandes
    def set(self, cmd: dict):
        """Mise à jour optimiste + envoi en arrière-plan."""
        flags = {}
        if "color" in cmd:
            self.color = cmd["color"]
            self.mode = "color"
            flags["color"] = True
        if "brightness" in cmd:
            self.brightness = int(clamp(cmd["brightness"], 1, 100))
            flags["brightness"] = True
        if "scene" in cmd:
            self.scene = SCENE_IDS[int(clamp(cmd["scene"], 0, len(SCENE_IDS) - 1))]
            self.mode = "scene"
            flags["scene"] = True
        if "on" in cmd:
            want = bool(cmd["on"])
            if want and self.on is True:
                flags["want_on"] = True  # déjà allumée : on n'envoie que les changements
            else:
                flags["on"] = want
            self.on = want
        self._remember()
        self.queue.push(flags)

    def request_status(self):
        self.queue.push({"status": True})

    # ------------------------------------------------------------ bluetooth
    async def _ensure_connected(self) -> bool:
        """Retourne True si une nouvelle connexion vient d'être établie."""
        if self._client is not None and self._client.is_connected:
            return False
        from bleak import BleakClient

        async with _sem():
            self.state = "connecting"
            target = self.ble_device or self.address
            client = BleakClient(target, disconnected_callback=self._on_disconnect, timeout=15.0)
            try:
                await client.connect()
            except Exception:
                self.state = "idle"
                raise
            self._client = client
            self.state = "connected"
            try:
                await client.start_notify(NOTIFY_CHAR, self._on_notify)
            except Exception:
                log.warning("%s : notifications indisponibles", self.address, exc_info=True)
        return True

    def _on_disconnect(self, _client):
        self._client = None
        self.state = "idle"

    def _on_notify(self, _sender, data: bytearray):
        data = bytes(data)
        log.debug("%s <- %s", self.address, data.hex())
        if len(data) >= 6 and data[0] == 0x56 and data[1] == CMD_STATUS and data[3] >= 0x07:
            self.on = data[4] == 0x01
            if 1 <= data[5] <= 100:
                self.brightness = data[5]
            if self._status_future and not self._status_future.done():
                self._status_future.set_result(True)

    async def _write(self, payload: bytes):
        log.debug("%s -> %s", self.address, payload.hex())
        await self._client.write_gatt_char(WRITE_CHAR, payload)
        await asyncio.sleep(0.06)

    async def _send_look(self):
        if self.mode == "scene" and self.scene is not None:
            await self._write(frame(CMD_SCENE, bytes([self.scene])))
        else:
            await self._write(frame(CMD_COLOR, bytes(hex_to_rgb(self.color))))
        await self._write(frame(CMD_BRIGHTNESS, bytes([self.brightness])))

    async def _apply(self, flags: dict):
        last_exc = None
        for attempt in range(2):
            try:
                fresh = await self._ensure_connected()
                if fresh and "on" not in flags:
                    flags = dict(flags, status=True)  # resynchronise l'état réel (téléphone…)
                await self._apply_connected(flags)
                self.error = None
                self._schedule_idle_disconnect()
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                log.warning("%s : tentative %d échouée (%s)", self.address, attempt + 1, exc)
                await self._disconnect()
                await asyncio.sleep(0.8)
        self.error = _friendly_ble_error(last_exc)

    async def _apply_connected(self, flags: dict):
        if flags.get("status"):
            loop = asyncio.get_running_loop()
            self._status_future = loop.create_future()
            await self._write(frame(CMD_STATUS))
            try:
                await asyncio.wait_for(self._status_future, 3)
            except asyncio.TimeoutError:
                log.info("%s : pas de réponse d'état", self.address)
        if flags.get("want_on") and self.on is False and "on" not in flags:
            flags = dict(flags, on=True)  # éteinte depuis le téléphone entre-temps
            self.on = True
        if "on" in flags:
            if flags["on"]:
                await self._write(frame(CMD_POWER, b"\x01"))
                await asyncio.sleep(0.25)
                await self._send_look()  # la lampe ignore couleur/luminosité quand elle est éteinte
            else:
                await self._write(frame(CMD_POWER, b"\x00"))
            return
        if self.on is False:
            return  # mémorisé, sera appliqué au prochain allumage
        if flags.get("scene"):
            await self._write(frame(CMD_SCENE, bytes([self.scene])))
        if flags.get("color"):
            await self._write(frame(CMD_COLOR, bytes(hex_to_rgb(self.color))))
        if flags.get("brightness"):
            await self._write(frame(CMD_BRIGHTNESS, bytes([self.brightness])))

    def _schedule_idle_disconnect(self):
        if self._idle_task:
            self._idle_task.cancel()
        delay = self.config["ble_idle_disconnect"]
        if delay and delay > 0:
            self._idle_task = asyncio.create_task(self._idle_disconnect(delay))

    async def _idle_disconnect(self, delay):
        try:
            await asyncio.sleep(delay)
            if not self.queue.has_pending:
                async with self.queue.lock:
                    await self._disconnect()
        except asyncio.CancelledError:
            pass

    async def _disconnect(self):
        client, self._client = self._client, None
        self.state = "idle"
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def close(self):
        await self.queue.stop()
        if self._idle_task:
            self._idle_task.cancel()
        await self._disconnect()


def _friendly_ble_error(exc) -> str:
    msg = str(exc) or exc.__class__.__name__
    low = msg.lower()
    if "not found" in low or "introuvable" in low or "timeout" in low or isinstance(exc, asyncio.TimeoutError):
        return ("Lampe injoignable. Vérifie qu'elle est branchée, assez proche du PC, "
                "et que l'appli MeRGBW du téléphone est fermée (une seule connexion possible).")
    if "turned off" in low or "radio" in low or "adapter" in low:
        return "Le Bluetooth du PC semble désactivé."
    return f"Erreur Bluetooth : {msg}"


class SunsetManager:
    def __init__(self, config):
        self.config = config
        self.lamps: dict[str, SunsetLamp] = {}
        self.scanning = False
        self.error: str | None = None
        self.last_scan = 0.0
        self.report: list[str] = []
        # lampes déjà connues : affichées même avant le scan
        for addr, name in config["sunset_known"].items():
            self.lamps[addr] = SunsetLamp(addr, name, config)

    async def scan(self, timeout: float = 8.0):
        if self.scanning:
            return
        self.scanning = True
        self.error = None
        try:
            from bleak import BleakScanner

            found = await BleakScanner.discover(timeout=timeout, return_adv=True)
            report = [f"Appareils Bluetooth vus : {len(found)}"]
            for addr, (dev, adv) in sorted(found.items(), key=lambda kv: -(kv[1][1].rssi or -999))[:40]:
                nm = adv.local_name or dev.name or "(sans nom)"
                ux = ",".join(u[4:8] for u in (adv.service_uuids or []))
                report.append(f"  {addr}  {nm}  rssi={adv.rssi}  services={ux or '-'}")
            self.report = report
            new = []
            for addr, (dev, adv) in found.items():
                name = adv.local_name or dev.name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                if "sunset" not in name.lower() and ADV_SERVICE not in uuids:
                    continue
                lamp = self.lamps.get(addr)
                if lamp is None:
                    lamp = SunsetLamp(addr, name or "Sunset lights", self.config, dev)
                    self.lamps[addr] = lamp
                    new.append(lamp)
                else:
                    lamp.ble_device = dev
                    if name:
                        lamp.adv_name = name
                lamp.rssi = adv.rssi
                lamp.last_seen = time.time()
                self.config["sunset_known"][addr] = lamp.adv_name
            self.config.save()
            log.info("Scan BLE : %d lampe(s) Sunset trouvée(s)", sum(1 for l in self.lamps.values() if l.last_seen))
            for lamp in self.lamps.values():
                if lamp.on is None:
                    lamp.request_status()
        except Exception as exc:  # noqa: BLE001
            log.exception("Scan Bluetooth impossible")
            self.error = _friendly_scan_error(exc)
            self.report = [f"ERREUR scan : {exc!r}"]
        finally:
            self.scanning = False
            self.last_scan = time.time()

    def forget(self, lamp_id: str):
        addr = lamp_id.removeprefix("ble:")
        lamp = self.lamps.pop(addr, None)
        self.config["sunset_known"].pop(addr, None)
        self.config["sunset_state"].pop(addr, None)
        if lamp:
            asyncio.create_task(lamp.close())

    async def close(self):
        await asyncio.gather(*(l.close() for l in self.lamps.values()), return_exceptions=True)


def _friendly_scan_error(exc) -> str:
    low = str(exc).lower()
    if "turned off" in low or "powered off" in low or "radio" in low:
        return "Le Bluetooth du PC est désactivé : active-le puis relance la recherche."
    if "no bluetooth adapters" in low or "adapter" in low or "bluez" in low or "dbus" in low:
        return "Aucun adaptateur Bluetooth trouvé sur ce PC."
    return f"Recherche Bluetooth impossible : {exc}"
