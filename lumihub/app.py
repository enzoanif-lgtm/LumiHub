"""LumiHub — toutes tes lampes (Tapo Wi-Fi + Sunset lamps Bluetooth) au même endroit.

Lancement :  python app.py            (ouvre la fenêtre de l'appli)
             python app.py --demo     (fausses lampes, pour essayer l'interface)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from aiohttp import web  # noqa: E402

from config import Config, data_dir  # noqa: E402

log = logging.getLogger("lumihub")
WEB = HERE / "web"
DEFAULT_PORT = 8765


# ---------------------------------------------------------------- journal
def setup_logging(debug: bool):
    log.setLevel(logging.DEBUG if debug else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.handlers.RotatingFileHandler(data_dir() / "lumihub.log", maxBytes=1_000_000,
                                              backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if sys.stdout is not None:  # pythonw n'a pas de console
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)


# ------------------------------------------------------------------ cœur
class Hub:
    def __init__(self, demo: bool):
        self.demo = demo
        self.config = Config(data_dir() / "demo-config.json") if demo else Config()
        if demo:
            import demo as demo_mod

            self.tapo, self.sunset = demo_mod.build(self.config)
        else:
            from sunset import SunsetManager
            from tapo import TapoManager

            self.tapo = TapoManager(self.config)
            self.sunset = SunsetManager(self.config)
        self.last_request = time.time()
        self.bye_at: float | None = None
        self.stop_event = asyncio.Event()

    def all_lamps(self):
        return list(self.tapo.lamps.values()) + list(self.sunset.lamps.values())

    def find(self, lamp_id):
        for l in self.all_lamps():
            if l.id == lamp_id:
                return l
        return None

    async def discover_all(self):
        await asyncio.gather(self.tapo.discover(), self.sunset.scan(), return_exceptions=True)

    def state(self):
        def safe(l):
            try:
                return l.to_dict()
            except Exception as exc:  # noqa: BLE001
                log.exception("état %s", getattr(l, "id", "?"))
                return {"id": l.id, "kind": l.kind, "name": l.id, "online": False, "error": str(exc),
                        "caps": {}, "on": False}

        return {
            "demo": self.demo,
            "lamps": [safe(l) for l in self.all_lamps()],
            "tapo": {"scanning": self.tapo.scanning, "error": self.tapo.error,
                     "notice": self.tapo.notice, "has_credentials": self.tapo.has_credentials,
                     "email": self.config["tapo_email"]},
            "sunset": {"scanning": self.sunset.scanning, "error": self.sunset.error},
            "scenes": sorted(self.config["scenes"].keys(), key=str.lower),
            "settings": {"email": self.config["tapo_email"],
                         "manual_ips": self.config["manual_ips"],
                         "ble_idle_disconnect": self.config["ble_idle_disconnect"]},
        }

    async def close(self):
        await asyncio.gather(self.tapo.close(), self.sunset.close(), return_exceptions=True)
        try:
            self.config.save()
        except Exception:
            pass


# ------------------------------------------------------------------ API
def build_app(hub: Hub) -> web.Application:
    routes = web.RouteTableDef()

    @web.middleware
    async def activity(request, handler):
        if not request.path.startswith("/api/bye"):
            hub.last_request = time.time()
        return await handler(request)

    async def body(request):
        try:
            return await request.json()
        except Exception:
            return {}

    @routes.get("/")
    async def index(_):
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})

    @routes.get("/api/ping")
    async def ping(_):
        return web.json_response({"app": "lumihub"})

    @routes.get("/api/state")
    async def state(_):
        return web.json_response(hub.state())

    @routes.post("/api/lamp/{id}")
    async def set_lamp(request):
        lamp = hub.find(request.match_info["id"])
        if not lamp:
            raise web.HTTPNotFound()
        data = await body(request)
        cmd = {}
        if "on" in data:
            cmd["on"] = bool(data["on"])
        for k in ("brightness", "color", "color_temp", "scene"):
            if k in data and data[k] is not None:
                cmd[k] = data[k]
                cmd["on"] = True  # changer couleur/luminosité allume la lampe
        lamp.set(cmd)
        return web.json_response(lamp.to_dict())

    @routes.post("/api/all")
    async def set_all(request):
        on = bool((await body(request)).get("on"))
        for l in hub.all_lamps():
            l.set({"on": on})
        return web.json_response(hub.state())

    @routes.post("/api/scan")
    async def scan(_):
        asyncio.create_task(hub.discover_all())
        await asyncio.sleep(0.05)
        return web.json_response(hub.state())

    @routes.post("/api/rename")
    async def rename(request):
        data = await body(request)
        name = (data.get("name") or "").strip()[:40]
        if name:
            hub.config["names"][data["id"]] = name
        else:
            hub.config["names"].pop(data.get("id"), None)
        hub.config.save()
        return web.json_response(hub.state())

    @routes.post("/api/forget")
    async def forget(request):
        data = await body(request)
        if str(data.get("id", "")).startswith("ble:"):
            hub.sunset.forget(data["id"])
            hub.config.save()
        return web.json_response(hub.state())

    @routes.post("/api/settings")
    async def settings(request):
        data = await body(request)
        if "email" in data:
            hub.config["tapo_email"] = data["email"].strip()
        if data.get("password"):
            hub.config.set_password(data["password"])
        if "manual_ips" in data:
            ips = data["manual_ips"]
            if isinstance(ips, str):
                ips = [x.strip() for x in ips.replace(",", "\n").splitlines()]
            hub.config["manual_ips"] = [x for x in ips if x]
        if "ble_idle_disconnect" in data:
            try:
                hub.config["ble_idle_disconnect"] = max(0, int(data["ble_idle_disconnect"]))
            except (TypeError, ValueError):
                pass
        hub.config.save()
        asyncio.create_task(hub.tapo.discover())
        await asyncio.sleep(0.05)
        return web.json_response(hub.state())

    @routes.post("/api/scenes/save")
    async def scene_save(request):
        name = ((await body(request)).get("name") or "").strip()[:30]
        if not name:
            raise web.HTTPBadRequest(text="nom manquant")
        hub.config["scenes"][name] = {l.id: l.snapshot() for l in hub.all_lamps()}
        hub.config.save()
        return web.json_response(hub.state())

    @routes.post("/api/scenes/apply")
    async def scene_apply(request):
        name = (await body(request)).get("name")
        scene = hub.config["scenes"].get(name)
        if scene is None:
            raise web.HTTPNotFound()
        for lamp_id, snap in scene.items():
            lamp = hub.find(lamp_id)
            if not lamp:
                continue
            snap = dict(snap)
            if snap.get("on") is False:
                lamp.set({"on": False})
                continue
            if "scene" in snap and snap["scene"] is not None:
                snap["scene"] = int(snap["scene"]) - 0x80 if snap["scene"] >= 0x80 else snap["scene"]
            lamp.set(snap)
        return web.json_response(hub.state())

    @routes.post("/api/scenes/delete")
    async def scene_delete(request):
        hub.config["scenes"].pop((await body(request)).get("name"), None)
        hub.config.save()
        return web.json_response(hub.state())

    @routes.get("/api/diagnostic")
    async def diagnostic(_):
        import platform

        lines = ["LumiHub — rapport de diagnostic",
                 f"Python {platform.python_version()} · {platform.platform()}"]
        for mod in ("kasa", "bleak", "aiohttp"):
            try:
                from importlib.metadata import version
                lines.append(f"{mod} {version('python-kasa' if mod == 'kasa' else mod)}")
            except Exception:
                lines.append(f"{mod} ?")
        try:
            import kasa.transports as _t
            lines.append("Support TPAP : " + ("oui" if hasattr(_t, "TpapTransport") else "non"))
        except Exception:
            pass
        lines += ["", "== Tapo (Wi-Fi) =="] + (hub.tapo.report or ["(pas encore de recherche)"])
        lines += ["", "== Sunset lamps (Bluetooth) =="] + (hub.sunset.report or ["(pas encore de recherche)"])
        try:
            tail = (data_dir() / "lumihub.log").read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            lines += ["", "== Journal (fin) =="] + tail
        except Exception:
            pass
        text = "\n".join(lines)
        email = hub.config["tapo_email"]
        if email:  # on masque l'adresse dans le rapport à copier
            user, _, dom = email.partition("@")
            text = text.replace(email, (user[:2] + "***@" + dom) if dom else "***")
        return web.Response(text=text)

    @routes.post("/api/bye")
    async def bye(_):
        hub.bye_at = time.time()
        return web.Response(status=204)

    @routes.post("/api/quit")
    async def quit_(_):
        hub.stop_event.set()
        return web.Response(status=204)

    app = web.Application(middlewares=[activity])
    app.add_routes(routes)
    app.router.add_static("/static/", WEB)
    return app


# --------------------------------------------------------------- fenêtre
def find_app_browser() -> str | None:
    if sys.platform == "win32":
        cands = []
        for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base:
                cands += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                          Path(base) / "Google/Chrome/Application/chrome.exe",
                          Path(base) / "BraveSoftware/Brave-Browser/Application/brave.exe"]
        for c in cands:
            if c.exists():
                return str(c)
        return None
    for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    return None


def open_window(url: str, force_browser: bool):
    exe = None if force_browser else find_app_browser()
    if exe:
        profile = data_dir() / "window-profile"
        args = [exe, f"--app={url}", f"--user-data-dir={profile}", "--start-maximized",
                "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            return subprocess.Popen(args, creationflags=flags)
        except Exception:
            log.exception("Impossible d'ouvrir la fenêtre, ouverture dans le navigateur")
    webbrowser.open(url)
    return None


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read()).get("app") == "lumihub"
    except Exception:
        return False


# ------------------------------------------------------------------ main
async def main(args):
    url = f"http://127.0.0.1:{args.port}/"
    if already_running(args.port):
        log.info("LumiHub tourne déjà, ouverture d'une fenêtre")
        if not args.no_window:
            open_window(url, args.browser)
        return

    hub = Hub(args.demo)
    runner = web.AppRunner(build_app(hub), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", args.port)
    await site.start()
    log.info("LumiHub prêt sur %s%s", url, " (démo)" if args.demo else "")

    asyncio.create_task(hub.discover_all())

    proc = None if args.no_window else open_window(url, args.browser)
    started = time.time()

    async def watch_window():
        if proc is None:
            return
        await asyncio.to_thread(proc.wait)
        # Si le navigateur rend la main tout de suite, il a délégué à une
        # instance existante : on se fie alors au signal « bye » de la page.
        if time.time() - started > 5:
            log.info("Fenêtre fermée")
            hub.stop_event.set()

    async def watch_bye():
        while not hub.stop_event.is_set():
            await asyncio.sleep(1)
            if hub.bye_at and time.time() - hub.bye_at > 6 and hub.last_request < hub.bye_at:
                log.info("Page fermée")
                hub.stop_event.set()

    tasks = [asyncio.create_task(watch_window())]
    if not args.no_window:
        tasks.append(asyncio.create_task(watch_bye()))
    try:
        await hub.stop_event.wait()
    finally:
        for t in tasks:
            t.cancel()
        await hub.close()
        await runner.cleanup()
        log.info("LumiHub arrêté")


def cli():
    p = argparse.ArgumentParser(description="LumiHub")
    p.add_argument("--demo", action="store_true", help="fausses lampes pour tester l'interface")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-window", action="store_true", help="serveur seul, sans ouvrir de fenêtre")
    p.add_argument("--browser", action="store_true", help="ouvrir dans le navigateur par défaut")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()
    setup_logging(args.debug)
    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    cli()
