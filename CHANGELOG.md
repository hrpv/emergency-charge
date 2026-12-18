# Changelog

Alle wesentlichen Änderungen an diesem Projekt stehen in dieser Datei.
Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionen an [Semantic Versioning](https://semver.org/lang/de/).

## [1.0.1] - 2026-12-18

### Behoben

- **ESS-Modus blieb auf „Batterien aufgeladen halten“ hängen, wenn er bei der Rückstellung nicht lesbar war.**

  *Problem:* `restore_original()` stellt nach einer Notladung den vorherigen ESS-Modus wieder her. Konnte der aktuelle Modus in diesem Moment nicht gelesen werden (Rückgabewert `None`, z. B. weil D-Bus oder der Settings-Dienst nach einem Neustart des Cerbo noch nicht bereit war), wertete das Script das als „Modus wurde extern geändert“. Es setzte den Modus nicht zurück und löschte die `state.json`. Die Anlage blieb dadurch dauerhaft in „Batterien aufgeladen halten“, und der gemerkte ursprüngliche Modus war verloren.

  *Betroffene Stellen:* Alle Wege, die `restore_original()` nutzen, also Neustart des Dienstes mit offener Notladung, Beenden des Dienstes (`SIGTERM`) und das reguläre Ende der Notladung (Haltezeit oder Zeitlimit).

  *Korrektur:*
  - `restore_original()` meldet jetzt, ob die Rückstellung erledigt ist (`True`) oder wiederholt werden muss (`False`).
  - Ist der Modus nicht lesbar, bleibt die `state.json` erhalten. Im Log erscheint einmalig „ESS-Modus nicht lesbar, Rückstellung … wird wiederholt“.
  - Der Hauptzyklus versucht eine offene Rückstellung alle 10 Sekunden erneut, solange keine Notladung läuft.
  - Nur ein lesbarer, anderer Modus als „Batterien aufgeladen halten“ gilt weiterhin als externe Änderung. Das Script setzt dann nichts zurück und löscht die `state.json`.

  *Geprüft mit simuliertem D-Bus:*
  - Modus nicht lesbar: Datei bleibt erhalten, kein Schreibzugriff.
  - Modus noch 9: Rückstellung auf den gespeicherten Modus, Datei wird gelöscht.
  - Modus extern geändert: keine Rückstellung, Datei wird gelöscht.
  - Drei Fehlversuche, danach lesbar: Rückstellung im vierten Zyklus mit genau einem Schreibzugriff.

  Der Hinweis kam aus dem [Akkudoktor-Forum](https://akkudoktor.net/t/automatische-vollladung-fuer-top-balancing-von-lfp-akkus-bei-zellunterspannung-im-winter-victron-cerbo-gx-python-script/43380).

### Geändert

- README: Das Wiederholungsverhalten bei nicht lesbarem ESS-Modus steht jetzt bei den Absicherungen.

## [1.0.0] - 2026-12

Erste Veröffentlichung.

### Hinzugefügt

- Erkennung von BMS-Unterspannungsalarm (`/Alarms/LowVoltage`), Multiplus-Alarm „Low battery“ (`/Alarms/LowBattery`) und Unterschreiten von `START_MIN_CELL_V` an der schwächsten Zelle, mit Bestätigungszeit (`CONFIRM_SECONDS`).
- Umschalten des ESS-Modus auf „Batterien aufgeladen halten“ (`/Settings/CGwacs/BatteryLife/State = 9`), Laden bis `STOP_SOC`, Haltezeit `HOLD_AFTER_FULL_SECONDS` und Wiederherstellung des vorherigen Modus.
- Startfenster (`START_TIME` bis `END_TIME`) mit optionaler PV-Bedingung (`MIN_PV_W`, `PV_FALLBACK_TIME`). Verschwindet die Bedingung vor dem Start, gibt es keine Notladung.
- Sicherungen: Zeitlimit (`MAX_TOTAL_SECONDS`), Pause nach einer Notladung (`COOLDOWN_SECONDS`), Speichern des ursprünglichen Modus in `state.json`, Verzicht auf die Rückstellung bei externer Moduswechsel.
- Zeitzonenbehandlung für das Startfenster: `zoneinfo`, falls verfügbar, sonst EU-Sommerzeitregel mit `TZ_STD_OFFSET_H`.
- Kommandozeilenoptionen `--status` (Messwerte und ESS-Modus anzeigen) und `--dry-run` (nur Logzeilen, nichts schalten).
- `install.sh` zum Einrichten als daemontools-Dienst inklusive Eintrag in `/data/rc.local` und Entfernen mit `sh install.sh uninstall`.
- README mit Hintergrund, Funktionsweise, Probelauf und Konfigurationstabelle sowie MIT-Lizenz.
