"""Outils partagés : file de commandes, conversions de couleurs."""
from __future__ import annotations

import asyncio
import colorsys
import math
import logging

log = logging.getLogger("lumihub")


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return "#{:02x}{:02x}{:02x}".format(int(r), int(g), int(b))


def hex_to_hs(h: str) -> tuple[int, int]:
    """Couleur hex -> (teinte 0-360, saturation 0-100)."""
    r, g, b = hex_to_rgb(h)
    hh, ss, _ = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    return round(hh * 360) % 360, round(ss * 100)


def hs_to_hex(hue: int, sat: int) -> str:
    r, g, b = colorsys.hsv_to_rgb((hue % 360) / 360, clamp(sat, 0, 100) / 100, 1.0)
    return rgb_to_hex(round(r * 255), round(g * 255), round(b * 255))


def kelvin_to_hex(k: int) -> str:
    """Approximation de la couleur d'un blanc à k kelvins (pour l'affichage)."""
    t = clamp(k, 1000, 40000) / 100
    if t <= 66:
        r = 255
        g = 99.4708025861 * math.log(t) - 161.1195681661
        b = 0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307
    else:
        r = 329.698727446 * ((t - 60) ** -0.1332047592)
        g = 288.1221695283 * ((t - 60) ** -0.0755148492)
        b = 255
    return rgb_to_hex(clamp(r, 0, 255), clamp(g, 0, 255), clamp(b, 0, 255))


class CommandQueue:
    """Regroupe les commandes rapides (ex. glisser un curseur) et n'envoie que la
    dernière valeur. Une seule commande à la fois par appareil."""

    def __init__(self, apply_fn, label: str):
        self._apply = apply_fn
        self._label = label
        self._pending: dict = {}
        self._event = asyncio.Event()
        self.lock = asyncio.Lock()
        self.busy = False
        self._task: asyncio.Task | None = None

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name=f"queue-{self._label}")

    def push(self, cmd: dict):
        self._pending.update(cmd)
        self._event.set()
        self.start()

    @property
    def has_pending(self) -> bool:
        return bool(self._pending) or self.busy

    async def _run(self):
        while True:
            await self._event.wait()
            self._event.clear()
            while self._pending:
                cmd, self._pending = self._pending, {}
                self.busy = True
                try:
                    async with self.lock:
                        await self._apply(cmd)
                except asyncio.CancelledError:
                    raise
                except Exception:  # l'appareil gère et affiche l'erreur
                    log.exception("Commande échouée pour %s : %s", self._label, cmd)
                finally:
                    self.busy = False

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
