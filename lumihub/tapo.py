"""Lampes et prises TP-Link Tapo (Wi-Fi, contrôle local via python-kasa)."""
from __future__ import annotations

import asyncio
import logging
import time

from common import CommandQueue, clamp, hex_to_hs, hs_to_hex, kelvin_to_hex

log = logging.getLogger("lumihub")

AUTH_HELP = ("Accès refusé. Vérifie ton e-mail/mot de passe TP-Link, et active la "
             "compatibilité avec les services tiers dans l'appli Tapo "
             "(photo de profil en haut à gauche ou « Moi » en bas à droite → Services tiers → Compatibilité tierce). Attention : l'e-mail est sensible aux majuscules.")


def _kasa():
    import kasa  # import tardif : l'appli démarre même si la lib manque

    return kasa


class TapoLamp:
    kind = "tapo"

    def __init__(self, dev, config):
        self.dev = dev
        self.config = config
        self.id = "tapo:" + (dev.mac or dev.host).replace(":", "").lower()
        self.error: str | None = None
        self.online = True
        self.overlay: dict = {}  # valeurs demandées pas encore confirmées
        self.queue = CommandQueue(self._apply, self.id)
        self.last_update = time.time()
        self._alias, self._model = "", ""
        self._remember_identity()

    def _remember_identity(self):
        """Mémorise nom et modèle : si la lampe renvoie ensuite une erreur
        (changement de protocole…), python-kasa ne sait plus les lire."""
        try:
            self._alias = self.dev.alias or self._alias
            self._model = self.dev.model or self._model
        except Exception:
            pass

    @property
    def light(self):
        kasa = _kasa()
        try:
            return self.dev.modules.get(kasa.Module.Light)
        except Exception:
            return None

    @property
    def name(self) -> str:
        return self.config["names"].get(self.id) or self._alias or self._model or self.dev.host

    def _caps(self):
        light = self.light
        ct = light.get_feature("color_temp") if light else None
        has_ct = bool(ct) and (ct.maximum_value or 0) > (ct.minimum_value or 0)
        return {
            "brightness": bool(light and light.has_feature("brightness")),
            "color": bool(light and light.has_feature("hsv")),
            "color_temp": has_ct,
            "scenes": 0,
        }, (ct.minimum_value if has_ct else None), (ct.maximum_value if has_ct else None)

    def to_dict(self) -> dict:
        try:
            return self._to_dict()
        except Exception as exc:  # noqa: BLE001
            log.debug("état illisible %s : %r", self.id, exc)
            return {
                "id": self.id, "kind": self.kind, "name": self.name,
                "model": f"Tapo {self._model}".strip(), "detail": self.dev.host,
                "online": False, "busy": False, "link": "wifi", "device_type": "",
                "on": False, "on_known": False, "brightness": None, "color": None,
                "color_temp": None, "mode": "color", "scene": None,
                "caps": {"brightness": False, "color": False, "color_temp": False, "scenes": 0},
                "ct_min": None, "ct_max": None,
                "error": self.error or "La lampe ne répond plus correctement : clique sur Rechercher.",
            }

    def _to_dict(self) -> dict:
        caps, ct_min, ct_max = self._caps()
        light = self.light
        d = {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "model": f"Tapo {self._model}" if self._model else "Tapo",
            "detail": self.dev.host,
            "online": self.online,
            "busy": self.queue.has_pending,
            "link": "wifi",
            "device_type": getattr(self.dev.device_type, "name", ""),
            "on": bool(self.dev.is_on) if self.online else False,
            "on_known": self.online,
            "brightness": None, "color": None, "color_temp": None,
            "mode": "color", "scene": None,
            "caps": caps, "ct_min": ct_min, "ct_max": ct_max,
            "error": self.error,
        }
        try:
            if caps["brightness"]:
                d["brightness"] = light.brightness
            if caps["color_temp"] and light.color_temp:
                d["color_temp"] = light.color_temp
                d["mode"] = "white"
                d["color"] = kelvin_to_hex(light.color_temp)
            elif caps["color"]:
                h, s, _ = light.hsv
                d["color"] = hs_to_hex(h, s)
        except Exception:
            log.debug("lecture état %s", self.id, exc_info=True)
        d.update(self.overlay)
        return d

    def snapshot(self) -> dict:
        d = self.to_dict()
        snap = {"on": d["on"]}
        if d["brightness"] is not None:
            snap["brightness"] = d["brightness"]
        if d["mode"] == "white" and d["color_temp"]:
            snap["color_temp"] = d["color_temp"]
        elif d["caps"]["color"] and d["color"]:
            snap["color"] = d["color"]
        return snap

    def set(self, cmd: dict):
        cmd = dict(cmd)
        if "brightness" in cmd:
            cmd["brightness"] = int(clamp(cmd["brightness"], 1, 100))
        ov = {}
        if "on" in cmd:
            ov["on"] = bool(cmd["on"])
        if "brightness" in cmd:
            ov["brightness"] = cmd["brightness"]
        if "color" in cmd:
            ov.update(color=cmd["color"], mode="color", color_temp=None)
            cmd.pop("color_temp", None)
        elif "color_temp" in cmd:
            ov.update(color_temp=cmd["color_temp"], mode="white", color=kelvin_to_hex(cmd["color_temp"]))
        self.overlay.update(ov)
        self.queue.push(cmd)

    async def _apply(self, cmd: dict):
        dev, light = self.dev, self.light
        try:
            if cmd.get("on") is False:
                await dev.turn_off()
            else:
                if cmd.get("on") and not dev.is_on:
                    await dev.turn_on()
                caps, _, _ = self._caps()
                if light is not None:
                    if "color" in cmd and caps["color"]:
                        h, s = hex_to_hs(cmd["color"])
                        b = cmd.get("brightness") or light.brightness or 100
                        await light.set_hsv(h, s, int(b))
                    elif "color_temp" in cmd and caps["color_temp"]:
                        await light.set_color_temp(int(cmd["color_temp"]), brightness=cmd.get("brightness"))
                    elif "brightness" in cmd and caps["brightness"]:
                        await light.set_brightness(int(cmd["brightness"]))
            await dev.update()
            self.online, self.error = True, None
        except Exception as exc:  # noqa: BLE001
            self.error = friendly_tapo_error(exc)
            log.warning("Tapo %s : %s", self.dev.host, exc)
        finally:
            if not self.queue._pending:
                self.overlay.clear()

    async def refresh(self):
        if self.queue.has_pending or self.queue.lock.locked():
            return
        async with self.queue.lock:
            try:
                await asyncio.wait_for(self.dev.update(), 8)
                self.online, self.error = True, None
                self._remember_identity()
            except Exception as exc:  # noqa: BLE001
                self.online = False
                self.error = friendly_tapo_error(exc)
            self.last_update = time.time()

    async def close(self):
        await self.queue.stop()
        try:
            await self.dev.disconnect()
        except Exception:
            pass


def friendly_tapo_error(exc) -> str:
    kasa = _kasa()
    if isinstance(exc, getattr(kasa, "AuthenticationError", ())):
        return AUTH_HELP
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timed out" in str(exc).lower():
        return "Lampe injoignable sur le réseau (éteinte à l'interrupteur ?)."
    return f"Erreur : {exc}"


class TapoManager:
    ALLOWED = ("Bulb", "LightStrip", "Plug", "Strip", "WallSwitch", "Dimmer")

    def __init__(self, config):
        self.config = config
        self.lamps: dict[str, TapoLamp] = {}
        self.scanning = False
        self.error: str | None = None
        self.notice: str | None = None
        self._refresh_task: asyncio.Task | None = None
        self.report: list[str] = []

    @property
    def has_credentials(self) -> bool:
        return bool(self.config["tapo_email"] and self.config.get_password())

    def _credentials(self):
        if not self.has_credentials:
            return None
        return _kasa().Credentials(self.config["tapo_email"], self.config.get_password())

    async def discover(self):
        if self.scanning:
            return
        self.scanning = True
        self.error = self.notice = None
        report = []
        try:
            kasa = _kasa()
            creds = self._credentials()
            targets = broadcast_targets()
            report.append("Compte TP-Link : " + (f"{self.config['tapo_email']!r}" if creds else "non renseigné"))
            report.append("Recherche sur : " + ", ".join(targets))
            responders: dict[str, str] = {}
            unsupported: dict[str, str] = {}

            def on_raw(raw):
                ip = raw["meta"]["ip"]
                info = raw.get("discovery_response") or {}
                res = info.get("result", info)
                model = (res.get("device_model") or res.get("system", {}).get("get_sysinfo", {}).get("model")
                         or "?")
                responders[ip] = str(model)

            async def on_unsupported(exc):
                unsupported[str(getattr(exc, "host", "?"))] = str(exc)

            found: dict = {}
            results = await asyncio.gather(*(
                kasa.Discover.discover(target=t, credentials=creds, discovery_timeout=6,
                                       on_discovered_raw=on_raw, on_unsupported=on_unsupported)
                for t in targets), return_exceptions=True)
            for t, res in zip(targets, results):
                if isinstance(res, Exception):
                    report.append(f"  {t} : échec ({res})")
                    log.warning("Découverte %s : %s", t, res)
                else:
                    for ip, dev in res.items():
                        found.setdefault(ip, dev)
            for ip in self.config["manual_ips"]:
                ip = ip.strip()
                if not ip or ip in found:
                    continue
                try:
                    dev = await kasa.Discover.discover_single(ip, credentials=creds, discovery_timeout=4)
                    if dev:
                        found[ip] = dev
                        responders.setdefault(ip, dev.model or "?")
                except Exception as exc:  # noqa: BLE001
                    report.append(f"  IP manuelle {ip} : {exc}")
            report.append(f"Appareils TP-Link qui ont répondu : {len(responders)}")
            for lamp in self.lamps.values():
                if lamp.dev.host in responders and lamp.dev.host not in found:
                    lamp.online = False
                    lamp.error = ("Cette lampe utilise un protocole que la version installée de python-kasa "
                                  "ne gère pas. Relance Installer.bat pour installer le support TPAP.")
            for ip, model in sorted(responders.items()):
                if ip not in found:
                    report.append(f"  {ip} {model} : non pris en charge ({unsupported.get(ip, 'format inconnu')})")

            auth_failed, other_failed = 0, []
            for ip, dev in found.items():
                try:
                    await asyncio.wait_for(dev.update(), 10)
                except Exception as exc:  # noqa: BLE001
                    if isinstance(exc, kasa.AuthenticationError):
                        auth_failed += 1
                        report.append(f"  {ip} {responders.get(ip, '')} : accès refusé ({exc})")
                    else:
                        other_failed.append(ip)
                        report.append(f"  {ip} {responders.get(ip, '')} : erreur ({exc!r})")
                    log.warning("Mise à jour %s impossible : %r", ip, exc)
                    continue
                kind = dev.device_type.name
                report.append(f"  {ip} {dev.model} « {dev.alias} » : OK ({kind})")
                if kind not in self.ALLOWED:
                    continue
                lamp = TapoLamp(dev, self.config)
                old = self.lamps.get(lamp.id)
                if old is not None:
                    old_dev = old.dev
                    old.dev = dev  # on garde la file de commandes existante
                    old.online, old.error = True, None
                    old._remember_identity()
                    if old_dev is not dev:
                        asyncio.create_task(_safe_disconnect(old_dev))
                else:
                    self.lamps[lamp.id] = lamp
            notes = []
            if auth_failed:
                notes.append(f"{auth_failed} appareil(s) trouvé(s) mais accès refusé. "
                             + ("Renseigne ton compte TP-Link dans les réglages." if creds is None else AUTH_HELP))
            if other_failed:
                notes.append(f"{len(other_failed)} appareil(s) trouvé(s) mais injoignable(s) : "
                             + ", ".join(other_failed) + ". Pare-feu ou antivirus ?")
            if not responders:
                notes.append("Aucun appareil TP-Link n'a répondu sur le réseau. Vérifie que le PC est sur le "
                             "même Wi-Fi que les lampes (pas de VPN, pas de réseau invité), et que le pare-feu "
                             "Windows autorise Python sur les réseaux privés.")
            self.notice = " ".join(notes) or None
            log.info("Tapo : %d appareil(s) contrôlable(s)\n%s", len(self.lamps), "\n".join(report))
        except Exception as exc:  # noqa: BLE001
            log.exception("Recherche Tapo")
            self.error = f"Recherche réseau impossible : {exc}"
            report.append(f"ERREUR : {exc!r}")
        finally:
            self.report = report
            self.scanning = False
        self._ensure_refresh_loop()

    def _ensure_refresh_loop(self):
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._refresh_loop())

    async def _refresh_loop(self):
        while True:
            await asyncio.sleep(12)
            if self.lamps:
                await asyncio.gather(*(l.refresh() for l in list(self.lamps.values())),
                                     return_exceptions=True)

    async def close(self):
        if self._refresh_task:
            self._refresh_task.cancel()
        await asyncio.gather(*(l.close() for l in self.lamps.values()), return_exceptions=True)


def broadcast_targets() -> list[str]:
    """Adresse de diffusion de chaque carte réseau (Wi-Fi, Ethernet…) en plus de
    255.255.255.255, que Windows n'envoie parfois que sur une seule interface
    (VPN, WSL, Hyper-V, VirtualBox…)."""
    import ipaddress

    targets = ["255.255.255.255"]
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if not isinstance(ip.ip, str) or ip.ip.startswith(("127.", "169.254.")):
                    continue
                net = ipaddress.IPv4Network(f"{ip.ip}/{ip.network_prefix}", strict=False)
                if 16 <= net.prefixlen <= 30:
                    b = str(net.broadcast_address)
                    if b not in targets:
                        targets.append(b)
    except Exception:  # noqa: BLE001
        log.warning("Liste des interfaces réseau impossible", exc_info=True)
    return targets


async def _safe_disconnect(dev):
    try:
        await dev.disconnect()
    except Exception:
        pass
