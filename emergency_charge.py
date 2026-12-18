#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Notladung bei BMS-/Multiplus-Unterspannungsalarm (Venus OS / Cerbo GX).

Prinzip: Bei Low-Voltage-Alarm (oder sehr niedriger Zellspannung) wird der ESS-Modus
auf "Batterien aufgeladen halten" (Keep batteries charged) gestellt. Die Batterie wird
dann aus dem Netz bis STOP_SOC geladen und noch HOLD_AFTER_FULL_SECONDS gehalten.
Danach wird der vorherige Modus wiederhergestellt.

Startfenster: Die Notladung startet nur zwischen START_TIME und END_TIME (Ortszeit des
Cerbo). Ein Alarm außerhalb des Fensters (z. B. abends) wartet bis zum nächsten Morgen.
Verschwindet der Alarm bis dahin von selbst (z. B. durch PV-Ladung), gibt es keine Notladung.
Optional (MIN_PV_W > 0): Start erst bei ausreichender PV-Leistung, spätestens ab PV_FALLBACK_TIME.

Geschrieben wird nur /Settings/CGwacs/BatteryLife/State (com.victronenergy.settings).

Aufruf:
  emergency_charge.py            Dienst (Endlosschleife)
  emergency_charge.py --status   Messwerte und aktuellen ESS-Modus ausgeben
  emergency_charge.py --dry-run  Dienst, setzt aber nichts, nur Log
"""
import json
import os
import signal
import sys
import time
from datetime import datetime, timedelta, timezone

import dbus

# ---------------- Konfiguration ----------------
START_MIN_CELL_V = 2.95        # Start auch ohne Alarm, wenn schwächste Zelle darunter fällt
STOP_SOC = 97.5                # Volladung gilt als erreicht ab diesem SOC (BMS zeigt max. 98 %)
HOLD_AFTER_FULL_SECONDS = 3 * 3600   # so lange nach Erreichen von STOP_SOC im Modus bleiben
MAX_TOTAL_SECONDS = 12 * 3600  # Sicherheits-Zeitlimit für die gesamte Notladung
COOLDOWN_SECONDS = 60 * 60     # Pause nach einer Notladung
CONFIRM_SECONDS = 30           # Bedingung muss so lange anliegen (Lastspitzen ignorieren)
POLL_SECONDS = 10
STATE_FILE = '/data/emergency_charge/state.json'

# Zeitzone für das Startfenster. Der Cerbo-Shell zeigt UTC, deshalb wird die Zeitzone explizit gesetzt.
# '' = Zeitzone aus den GX-Einstellungen (/Settings/System/TimeZone) verwenden.
TIMEZONE = 'Europe/Berlin'
# Fallback, falls Python auf dem Cerbo kein zoneinfo hat (ältere Version): EU-Sommerzeitregel
# (letzter Sonntag im März/Oktober, 01:00 UTC) mit diesem Standardversatz zu UTC.
TZ_STD_OFFSET_H = 1            # 1 = MEZ/MESZ (Deutschland)

# Startfenster (Ortszeit gemäß TIMEZONE, (Stunde, Minute))
START_TIME = (8, 0)            # frühester Start der Notladung
END_TIME = (16, 0)             # nach dieser Uhrzeit wird nicht mehr gestartet (dann am nächsten Morgen)
MIN_PV_W = 0                   # >0: Start erst, wenn PV-Leistung mindestens so hoch ist (0 = aus)
PV_FALLBACK_TIME = (13, 0)     # ... oder wenn diese Uhrzeit erreicht ist (nur bei MIN_PV_W > 0)

# Werte von /Settings/CGwacs/BatteryLife/State (per --status am Gerät prüfen!)
MODE_KEEP_CHARGED = 9          # Batterien aufgeladen halten
MODE_BL_ON = 1                 # Optimiert mit BatteryLife
MODE_BL_OFF = 10               # Optimiert ohne BatteryLife
# -----------------------------------------------

BUS_ITEM = 'com.victronenergy.BusItem'
SETTINGS = 'com.victronenergy.settings'
MODE_PATH = '/Settings/CGwacs/BatteryLife/State'

DRY_RUN = '--dry-run' in sys.argv
bus = dbus.SystemBus()


def log(msg):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), msg, flush=True)


def find_service(prefix):
    for name in bus.list_names():
        name = str(name)
        if name.startswith(prefix):
            return name
    return None


def get_value(service, path):
    if not service:
        return None
    try:
        v = bus.get_object(service, path, introspect=False).GetValue(dbus_interface=BUS_ITEM)
    except dbus.DBusException:
        return None
    if isinstance(v, dbus.Array) and len(v) == 0:  # ungültiger Wert
        return None
    return v


def num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def get_mode():
    v = num(get_value(SETTINGS, MODE_PATH))
    return None if v is None else int(v)


def set_mode(value):
    """Schreibt den Modus und prüft per Rücklesen. True bei Erfolg."""
    if DRY_RUN:
        log('[dry-run] ESS-Modus würde auf %d gesetzt' % value)
        return True
    bus.get_object(SETTINGS, MODE_PATH, introspect=False).SetValue(
        dbus.Int32(int(value)), dbus_interface=BUS_ITEM)
    time.sleep(2)
    return get_mode() == value


def mode_to_restore(orig):
    """Dynamische BatteryLife-Zustände auf den zugehörigen Modus abbilden."""
    if orig in (10, 11, 12):
        return MODE_BL_OFF
    if orig is not None and 1 <= orig <= 8:
        return MODE_BL_ON
    return orig


SYSTEM = 'com.victronenergy.system'
PV_PATHS = ['/Ac/PvOnOutput/L%d/Power' % i for i in (1, 2, 3)] + \
           ['/Ac/PvOnGrid/L%d/Power' % i for i in (1, 2, 3)] + ['/Dc/Pv/Power']


def pv_power():
    """Summe aller PV-Leistungen (AC-gekoppelt am Ausgang/Eingang, DC) in W, None wenn nichts lesbar."""
    vals = [num(get_value(SYSTEM, p)) for p in PV_PATHS]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def _last_sunday(year, month):
    d = datetime(year, month, 31, 1, 0, tzinfo=timezone.utc)   # März und Oktober haben 31 Tage
    return d - timedelta(days=(d.weekday() + 1) % 7)


def eu_local_now():
    """Ortszeit nach EU-Sommerzeitregel, ohne zoneinfo."""
    utc = datetime.now(timezone.utc)
    dst = _last_sunday(utc.year, 3) <= utc < _last_sunday(utc.year, 10)
    off = TZ_STD_OFFSET_H + (1 if dst else 0)
    return utc.astimezone(timezone(timedelta(hours=off), 'CEST' if dst else 'CET'))


def local_now():
    """Aktuelle Ortszeit: zoneinfo (TIMEZONE) wenn verfügbar, sonst EU-Sommerzeitregel."""
    try:
        from zoneinfo import ZoneInfo
        name = TIMEZONE or get_value(SETTINGS, '/Settings/System/TimeZone')
        return datetime.now(ZoneInfo(str(name)))
    except Exception as e:  # noqa
        if not getattr(local_now, 'warned', False):
            log('Hinweis: zoneinfo nicht nutzbar (%s), verwende EU-Sommerzeitregel mit UTC%+d' % (
                type(e).__name__, TZ_STD_OFFSET_H))
            local_now.warned = True
        return eu_local_now()


def in_window(now_dt):
    t = (now_dt.hour, now_dt.minute)
    if not (START_TIME <= t < END_TIME):
        return False
    if MIN_PV_W > 0 and t < PV_FALLBACK_TIME:
        pv = pv_power()
        if pv is None or pv < MIN_PV_W:
            return False
    return True


def read_state():
    batt = find_service('com.victronenergy.battery')
    vebus = find_service('com.victronenergy.vebus')
    return {
        'batt': batt,
        'vebus': vebus,
        'soc': num(get_value(batt, '/Soc')),
        'volt': num(get_value(batt, '/Dc/0/Voltage')),
        'min_cell': num(get_value(batt, '/System/MinCellVoltage')),
        'bms_alarm': num(get_value(batt, '/Alarms/LowVoltage'), 0),
        'vebus_alarm': num(get_value(vebus, '/Alarms/LowBattery'), 0),
        'ac_connected': num(get_value(vebus, '/Ac/ActiveIn/Connected')),
        'ess_mode': get_mode(),
        'pv_w': pv_power(),
        'local_time': local_now().strftime('%Y-%m-%d %H:%M:%S %Z'),
    }


def save_state(orig):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, 'w') as f:
        json.dump({'original_mode': orig, 'restore_mode': mode_to_restore(orig)}, f)


def clear_state():
    if os.path.exists(STATE_FILE) and not DRY_RUN:
        os.remove(STATE_FILE)


def restore_original(reason):
    """Stellt den gespeicherten ESS-Modus wieder her.

    True  = erledigt (oder nichts zu tun)
    False = später erneut versuchen (State-Datei bleibt erhalten)
    """
    if not os.path.exists(STATE_FILE):
        return True
    try:
        with open(STATE_FILE) as f:
            data = json.load(f)
        target = data.get('restore_mode')
        cur = get_mode()
        if target is None:
            log('Notladung beendet (%s), kein gespeicherter Modus' % reason)
        elif cur is None:
            # Modus nicht lesbar (z. B. D-Bus gerade nicht erreichbar): NICHT als externe Änderung
            # werten, State-Datei behalten und später erneut versuchen.
            if not getattr(restore_original, 'warned_unreadable', False):
                log('ESS-Modus nicht lesbar, Rückstellung (%s) wird wiederholt' % reason)
                restore_original.warned_unreadable = True
            return False
        elif cur != MODE_KEEP_CHARGED:
            log('Notladung beendet (%s), ESS-Modus wurde extern auf %s geändert, nicht zurückgesetzt' % (
                reason, cur))
        elif set_mode(target):
            log('Notladung beendet (%s), ESS-Modus zurück auf %d' % (reason, target))
        else:
            log('FEHLER: ESS-Modus konnte nicht auf %d zurückgesetzt werden (gespeichert in %s)' % (
                target, STATE_FILE))
            return False  # State-Datei behalten, Wiederholung im nächsten Zyklus
        clear_state()
        restore_original.warned_unreadable = False
        return True
    except Exception as e:  # noqa
        log('FEHLER beim Wiederherstellen des ESS-Modus: %r' % (e,))
        return False


def main():
    if '--status' in sys.argv:
        for k, v in read_state().items():
            print('%-14s %s' % (k, v))
        return

    restore_original('Neustart des Dienstes')  # Rest einer unterbrochenen Notladung

    def on_term(signum, frame):
        restore_original('Dienst beendet')
        sys.exit(0)
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    log('Gestartet (Start bei Alarm oder Zelle < %.2f V; Ziel SOC %.1f %%, danach %d min halten; Fenster %02d:%02d-%02d:%02d, Ortszeit jetzt %s)%s' % (
        START_MIN_CELL_V, STOP_SOC, HOLD_AFTER_FULL_SECONDS // 60,
        START_TIME[0], START_TIME[1], END_TIME[0], END_TIME[1],
        local_now().strftime('%H:%M %Z'), ' [dry-run]' if DRY_RUN else ''))

    phase = None            # None | 'charging' | 'holding'
    t_start = t_full = 0.0
    cond_since = None
    waiting = False
    t_end = -COOLDOWN_SECONDS

    while True:
        try:
            if phase is None and os.path.exists(STATE_FILE):
                restore_original('Wiederholung')  # offene Rückstellung nach einem Fehlschlag
            s = read_state()
            now = time.time()
            alarm = s['bms_alarm'] > 0 or s['vebus_alarm'] > 0
            cell_low = s['min_cell'] is not None and s['min_cell'] < START_MIN_CELL_V
            low = alarm or cell_low

            if phase is None:
                if (low and s['ac_connected'] != 0 and s['ess_mode'] not in (None, MODE_KEEP_CHARGED)
                        and now - t_end >= COOLDOWN_SECONDS):
                    cond_since = cond_since or now
                    if now - cond_since >= CONFIRM_SECONDS:
                        if in_window(local_now()):
                            log('Notladung START: Zelle min %s V, SOC %s %%, BMS-Alarm %s, Multi-Alarm %s, ESS-Modus %s, PV %s W' % (
                                s['min_cell'], s['soc'], s['bms_alarm'], s['vebus_alarm'], s['ess_mode'], s['pv_w']))
                            cond_since = None
                            waiting = False
                            if DRY_RUN:
                                set_mode(MODE_KEEP_CHARGED)
                                t_end = now
                            else:
                                save_state(s['ess_mode'])
                                if set_mode(MODE_KEEP_CHARGED):
                                    phase = 'charging'
                                    t_start = now
                                else:
                                    log('FEHLER: ESS-Modus konnte nicht gesetzt werden, Abbruch')
                                    clear_state()
                                    t_end = now
                        elif not waiting:
                            waiting = True
                            log('Alarm erkannt (Zelle min %s V, SOC %s %%), Notladung wartet auf Startfenster ab %02d:%02d' % (
                                s['min_cell'], s['soc'], START_TIME[0], START_TIME[1]))
                else:
                    if waiting:
                        log('Bedingung ist ohne Notladung entfallen (Zelle min %s V, SOC %s %%)' % (s['min_cell'], s['soc']))
                        waiting = False
                    cond_since = None
            else:
                reason = None
                if s['ess_mode'] not in (None, MODE_KEEP_CHARGED):
                    log('ESS-Modus wurde extern auf %s geändert, Notladung wird beendet ohne Rücksetzen' % s['ess_mode'])
                    clear_state()
                    phase = None
                    t_end = now
                elif now - t_start > MAX_TOTAL_SECONDS:
                    reason = 'Zeitlimit'
                elif phase == 'charging':
                    if not alarm and s['soc'] is not None and s['soc'] >= STOP_SOC:
                        phase = 'holding'
                        t_full = now
                        log('SOC %s %% erreicht, halte noch %d min' % (s['soc'], HOLD_AFTER_FULL_SECONDS // 60))
                elif phase == 'holding':
                    if now - t_full >= HOLD_AFTER_FULL_SECONDS:
                        reason = 'Haltezeit nach Volladung erreicht'
                if reason:
                    restore_original(reason)
                    phase = None
                    t_end = now
        except Exception as e:  # noqa
            log('Fehler im Zyklus: %r' % (e,))
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    main()
