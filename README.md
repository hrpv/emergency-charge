# emergency-charge

Automatische Notladung für Victron-ESS-Systeme (Cerbo GX, Venus OS), wenn das BMS wegen einer zu niedrigen Zellspannung die Entladung sperrt.

Das Script erkennt den Unterspannungsalarm, schaltet den ESS-Modus auf **„Batterien aufgeladen halten“** (Keep batteries charged), lädt die Batterie voll, hält sie noch einige Stunden und stellt danach den vorherigen Modus wieder her. Genau diesen Ablauf macht man sonst von Hand.

> **Status:** Bitte vor dem Einsatz mit `--status`, `--dry-run` und dem Probelauf prüfen.
Am 25.12.2026 lief die erste Notladung nach einem echten Alarm vollständig durch: Auslöser war „Low battery“ am Multiplus bei 20 % SOC, vermutlich durch die 48-h-Standby-Abschaltung des Seplos BMS. Nach 4 h 22 min waren 98 % SOC erreicht, nach 3 h Haltezeit wurde der ESS-Modus automatisch zurückgestellt.

## Hintergrund

Bei LiFePO4-Speichern mit ESS tritt im Winter gelegentlich Folgendes auf:

1. Eine einzelne Zelle fällt bei niedrigem SOC (hier ca. 21 %) und höherer Last unter die BMS-Schwelle.
2. Das BMS setzt die Entladestrombegrenzung (DCL) auf 0 A und meldet „Low voltage“. Das Multiplus zeigt „Low battery“.
3. Die Anlage läuft aus dem Netz, die Batterie bleibt aber gesperrt. Der Alarm bleibt, bis die PV die schwächste Zelle wieder über die Freigabeschwelle des BMS hebt. Im beobachteten Fall dauerte das 15 Stunden.

Warum das ESS nicht von selbst nachlädt:

- Der SOC steht über dem Mindest-SOC. Die automatische Nachladung des ESS greift erst, wenn der SOC deutlich darunter fällt (laut Victron-Handbuch 5 % unter dem Mindest-SOC). Der Zellalarm kommt aber früher.
- Mit ESS-Assistent und CAN-BMS (DVCC) sind die DC-Abschalt- und Neustartwerte in VEConfigure wirkungslos. Das BMS entscheidet.
- Ohne „Enable battery monitor“ im Multiplus lädt dieses nur mit wenigen Watt nach. Das reicht nicht, um die schwächste Zelle über die Freigabeschwelle zu heben.

Die eigentliche Ursache ist meist eine Unbalance der Zellen. Wer im Winter oft tief entlädt und selten voll lädt, kommt kaum in den Bereich, in dem das Balancing wirkt. Eine gelegentliche Vollladung mit Top-Balancing behebt das in der Regel. Dieses Script automatisiert genau diese Vollladung im Fehlerfall.

## Funktionsweise

**Start.** Das Script prüft alle 10 Sekunden, ob eine dieser Bedingungen länger als `CONFIRM_SECONDS` (30 s) anliegt:

- BMS-Alarm „Low voltage“ (`/Alarms/LowVoltage` am Batterie-Dienst)
- Multiplus-Alarm „Low battery“ (`/Alarms/LowBattery` am VE.Bus-Dienst)
- schwächste Zelle unter `START_MIN_CELL_V` (Standard 2,95 V)

Voraussetzung ist, dass Netz anliegt und der Modus „Batterien aufgeladen halten“ nicht schon aktiv ist.

**Startfenster.** Gestartet wird nur zwischen `START_TIME` (08:00) und `END_TIME` (16:00) in Ortszeit. Tritt der Alarm abends auf, wartet das Script bis zum nächsten Morgen. Verschwindet der Alarm vorher von selbst, etwa durch PV-Ladung, gibt es keine Notladung. Optional startet die Notladung erst bei ausreichender PV-Leistung (`MIN_PV_W`), spätestens zur `PV_FALLBACK_TIME`.

**Laden.** Das Script merkt sich den bisherigen ESS-Modus in `state.json` und schreibt `/Settings/CGwacs/BatteryLife/State = 9`. Gelesen wird ansonsten nur. Es wird nichts anderes geschrieben.

**Ende.** Ab `STOP_SOC` (97,5 %) bleibt der Modus noch `HOLD_AFTER_FULL_SECONDS` (3 Stunden) aktiv, dann stellt das Script den vorherigen Modus wieder her.

**Absicherungen.**

- Zeitlimit `MAX_TOTAL_SECONDS` (12 h) für die ganze Notladung, danach `COOLDOWN_SECONDS` (1 h) Pause.
- Ändern Sie den ESS-Modus während der Notladung selbst, beendet das Script seine Steuerung, ohne etwas zurückzusetzen.
- Nach einem Absturz oder Neustart des Dienstes wird ein offener Modus aus `state.json` wiederhergestellt.
  - Ist der ESS-Modus bei der Rückstellung nicht lesbar (z. B. weil D-Bus nach einem Neustart noch nicht bereit ist), bleibt `state.json` erhalten und die Rückstellung wird im nächsten Zyklus wiederholt. Nur ein lesbarer, anderer Modus gilt als externe Änderung.
- Beim Beenden des Dienstes (`SIGTERM`) wird der Modus ebenfalls zurückgesetzt.

## Hinweise zum Modus „Batterien aufgeladen halten“

- **Höhere Ladespannung:** Laut Victron-Handbuch (DVCC mit ESS-Assistent) wird in diesem Modus ein fester Solar-Offset von 0,4 V (48-V-System) auf die Ladespannung aufgeschlagen. Bei einem DVCC-Limit von 55,2 V lagen im beobachteten Fall rund 55,6 bis 55,8 V an, also ca. 3,49 V pro Zelle. Für eine seltene Notladung ist das in Ordnung. Dauerhaft sollte der Modus nicht aktiv sein. [Victron-Handbuch zu DVCC](https://www.victronenergy.com/media/pg/Venus_GX/en/dvcc---distributed-voltage-and-current-control.html)
*12.6. DVCC for systems with the ESS Assistant
A fixed solar offset of 0.4V (value for 48V system, divide by 4 for 12V) is applied when ESS-mode is set to Optimised in combination with the Feed-in excess solar charger power-setting enabled, or when ESS-mode is set to Keep batteries charged.*


- **Netzbezug:** Es wird mit dem DVCC-Ladestrom geladen (im Beispiel 50 A, also bis ca. 2,5 kW aus dem Netz plus PV).
- **Andere Programme:** Alles, was ebenfalls `/Settings/CGwacs/BatteryLife/State` schreibt, kollidiert mit diesem Script.

## Getestet mit

- MultiPlus-II 48/5000 mit ESS-Assistent, Cerbo GX
- Seplos BMS 10E über CAN (Victron-Protokoll), 16 × LFP, 280 Ah, DVCC aktiv
- PV (AC-gekoppelt) auf der Netzseite (`/Ac/PvOnGrid/...`)
- Probelauf (siehe unten) erfolgreich: Start der Notladung, Haltezeit und Rückstellung auf den vorherigen Modus. Der Moduswechsel war im VRM-Portal sichtbar.
- Am Gerät per D-Bus bestätigt: Moduswerte `1` (Optimiert mit BatteryLife), `9` (Batterien aufgeladen halten), `10` (Optimiert ohne BatteryLife). Bei aktivem BatteryLife zeigte der Pfad zeitweise `5`, das Script rechnet 1 bis 8 bei der Rückstellung auf `1` um.

Andere BMS, Firmware-Versionen und Anlagen sollten die Werte unbedingt selbst prüfen (siehe nächster Abschnitt).

## Vor der Installation prüfen

Per SSH auf dem Cerbo:

```sh
# ESS-Moduswerte: Modus in der Oberfläche umschalten und jeweils auslesen
dbus -y com.victronenergy.settings /Settings/CGwacs/BatteryLife/State GetValue

# Zeitzone im GX
dbus -y com.victronenergy.settings /Settings/System/TimeZone GetValue

# PV-Leistung: welche Pfade liefern Werte?
dbus -y com.victronenergy.system / GetValue | grep -i pv
```

Danach das Script selbst prüfen:

```sh
python3 emergency_charge.py --status
```

Dort sollten ESS-Modus (`ess_mode`), schwächste Zelle (`min_cell`), Alarme, PV-Leistung (`pv_w`) und Ortszeit (`local_time`) plausibel sein.

```sh
python3 emergency_charge.py --dry-run
```

läuft wie der Dienst, schaltet aber nichts und schreibt nur Logzeilen.

## Probelauf (ca. 2 Minuten)

Mit einem Probelauf lässt sich der komplette Ablauf prüfen, ohne auf einen echten Alarm zu warten. Dafür werden die Schwellwerte vorübergehend so verändert, dass die Notladung sofort anläuft:

1. Im Script vorübergehend ändern: `START_MIN_CELL_V = 3.5`, `STOP_SOC = 20` und `HOLD_AFTER_FULL_SECONDS = 60`.
2. Im Startfenster (Standard 08:00 bis 16:00 Uhr, Ortszeit) **im Vordergrund starten, nicht als Dienst:** `python3 emergency_charge.py`
3. Folgendes sollte zu sehen sein:
   - Nach ca. 30 s erscheint „Notladung START …“, und der ESS-Modus springt auf 9 („Batterien aufgeladen halten“).
   - Danach folgt „SOC … erreicht, halte noch 1 min“.
   - Nach einer weiteren Minute erscheint „Notladung beendet …, ESS-Modus zurück auf 10“ (bzw. der Modus, der vorher aktiv war).
4. Der Moduswechsel lässt sich parallel in der Remote Console oder im VRM-Portal beobachten.
5. Danach die drei Werte wieder auf die ursprünglichen zurücksetzen (`2.95`, `97.5`, `3 * 3600`).

Während des Probelaufs wird 1 bis 2 Minuten aus dem Netz geladen. Mit Strg+C lässt sich der Lauf jederzeit abbrechen, das Script stellt dabei den vorherigen Modus wieder her. Läuft der Probelauf außerhalb des Startfensters, erscheint stattdessen eine Zeile, dass die Notladung auf das Startfenster wartet.

## Installation

Beide Dateien (`emergency_charge.py`, `install.sh`) auf den Cerbo kopieren, z. B. nach `/data`, und dort ausführen:

```sh
sh install.sh
```

Das legt einen daemontools-Dienst an, trägt ihn in `/data/rc.local` ein (damit er nach Neustart und Firmware-Update wieder eingehängt wird) und startet ihn.

| Aufgabe | Befehl |
|---|---|
| Log ansehen | `tail -f /var/log/emergency_charge/current \| tai64nlocal` |
| Dienst neu starten (nach Änderung der Konfiguration) | `svc -t /service/emergency-charge` |
| Dienststatus | `svstat /service/emergency-charge` |
| Entfernen | `sh install.sh uninstall` |

Das Log liegt unter `/var/log` und geht bei einem Neustart des Cerbo verloren. Im Normalbetrieb ohne Alarm bleibt es bewusst leer, das Script schreibt nur bei Ereignissen.

## Konfiguration

Alle Werte stehen am Anfang von `emergency_charge.py`.

| Parameter | Standard | Bedeutung |
|---|---|---|
| `START_MIN_CELL_V` | 2,95 | Start auch ohne Alarm, wenn die schwächste Zelle darunter fällt |
| `CONFIRM_SECONDS` | 30 | Bedingung muss so lange anliegen (Lastspitzen ignorieren) |
| `START_TIME` / `END_TIME` | 08:00 / 16:00 | Zeitfenster, in dem die Notladung starten darf |
| `MIN_PV_W` | 0 (aus) | Start erst bei mindestens dieser PV-Leistung |
| `PV_FALLBACK_TIME` | 13:00 | spätester Start trotz zu wenig PV (nur bei `MIN_PV_W` > 0) |
| `STOP_SOC` | 97,5 | Volladung gilt ab diesem SOC als erreicht |
| `HOLD_AFTER_FULL_SECONDS` | 3 h | Haltezeit im Modus nach Erreichen von `STOP_SOC` |
| `MAX_TOTAL_SECONDS` | 12 h | Zeitlimit für die gesamte Notladung |
| `COOLDOWN_SECONDS` | 1 h | Pause nach einer Notladung |
| `MODE_KEEP_CHARGED` / `MODE_BL_ON` / `MODE_BL_OFF` | 9 / 1 / 10 | Moduswerte, bitte am eigenen Gerät prüfen |
| `TIMEZONE` | `Europe/Berlin` | Zeitzone für das Startfenster (leer = Einstellung aus dem GX) |
| `TZ_STD_OFFSET_H` | 1 | Fallback-Versatz zu UTC, falls Python kein `zoneinfo` hat |

**Zeitzone.** Die Shell des Cerbo zeigt UTC. Auf älteren Venus-OS-Versionen hat Python kein `zoneinfo`. Dann verwendet das Script die EU-Sommerzeitregel (letzter Sonntag im März und Oktober) mit `TZ_STD_OFFSET_H`. Prüfen Sie `local_time` in `--status`.

**PV-Leistung.** Das Script summiert `/Ac/PvOnOutput/L1..L3/Power`, `/Ac/PvOnGrid/L1..L3/Power` und `/Dc/Pv/Power` vom Dienst `com.victronenergy.system` und überspringt leere Werte. Das ist nur relevant, wenn `MIN_PV_W` größer als 0 ist.

## Grenzen

- Die Zellspannung wird über `/System/MinCellVoltage` des Batterie-Dienstes gelesen. Das setzt ein BMS voraus, das diesen Wert liefert.
- Das Script behebt nicht die Ursache. Eine dauerhaft schwächere Zelle bleibt schwächer, das Script verhindert nur lange Alarmphasen. Wer häufiger Alarme sieht, sollte Zellspannungen einzeln auslesen und die Kapazität der auffälligen Zellen prüfen.
- Nutzung auf eigene Verantwortung. Das Script schaltet den ESS-Modus und damit den Netzbezug Ihrer Anlage.

## Lizenz

[MIT-Lizenz](LICENSE): Die Nutzung, Änderung und Weitergabe ist frei, auch kommerziell. Es gibt keine Gewährleistung.
