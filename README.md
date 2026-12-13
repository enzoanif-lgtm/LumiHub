# LumiHub

Toutes mes lampes connectées au même endroit, depuis le PC (Windows) :

- **TP-Link Tapo** (Wi-Fi) : lampes L530 / L430C, prise P100, pilotées en local avec [python-kasa](https://github.com/python-kasa/python-kasa).
- **Sunset lamps** de l'appli **MeRGBW** (Bluetooth LE) : pilotées avec [bleak](https://github.com/hbldh/bleak), d'après le protocole décodé par [davidanthoff/ha-mergbw](https://github.com/davidanthoff/ha-mergbw).

Fonctions : allumer / éteindre, luminosité, couleurs, blanc chaud/froid, effets des Sunset lamps, « tout allumer / tout éteindre », ambiances enregistrées, diagnostic intégré.

![Interface](docs/interface.png)

## Installation

1. Télécharger le dépôt, le dézipper.
2. Lancer `Installer.bat` (installe Python si besoin, les modules, et un raccourci sur le Bureau).
3. Ouvrir LumiHub, renseigner le compte TP-Link dans les réglages, cliquer sur **Rechercher**.

Détails et dépannage : [LISEZMOI.txt](LISEZMOI.txt).

## Structure

| Fichier | Rôle |
|---|---|
| `lumihub/app.py` | serveur local (aiohttp) + ouverture de la fenêtre |
| `lumihub/tapo.py` | découverte et contrôle des appareils Tapo |
| `lumihub/sunset.py` | protocole Bluetooth des Sunset lamps (trame `0x55 cmd 0xFF len … checksum`) |
| `lumihub/web/index.html` | interface |
| `lumihub/demo.py` | mode démo (`python lumihub/app.py --demo`) |
| `vendor/` | python-kasa avec support TPAP (version non officielle, voir `vendor/LISEZMOI-python-kasa.txt`) |
