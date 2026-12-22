import errno
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SUPERVISOR = '172.30.32.2'
API_VERSION = 2
ADDON_VERSION = '3.2.1'
DATA_FRESH_SECONDS = 30
# Consecutive damaged frames after which the TPI session is reopened instead of only resynchronised.
BAD_FRAME_LIMIT = 3
RESYNC_SECONDS = 10
# 502 detail: a disarm command was sent while the system is not armed.
NOT_ARMED_ERROR = '023'
ZONE_TYPES = {'door', 'motion', 'smoke', 'glass_break', 'water', 'other'}
# TPI 071 accepts up to 6 keystrokes: digits, * #, F/A/P alarm keys, a–e function keys and < > arrows.
KEY_PATTERN = re.compile(r'[0-9*#FAPabcde<>]{1,6}')
ARM_COMMANDS = {'away': '033', 'home': '031', 'night': '032'}
LED_NAMES = ['ready', 'armed', 'memory', 'bypass', 'trouble', 'program', 'fire', 'backlight']
FEATURES = ('arming', 'disarming', 'keypad', 'bypass', 'chime', 'pgm')
PANEL_OPTIONS = ('keypad', 'zones', 'accounts', 'events', 'outputs', 'sound')
lock = threading.RLock()
generation = 0
last_by_account = {}
state = dict(status='Rozłączono', live=False, z={}, p={}, issues={}, events=[], host='', last='')


def stamp():
    return datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %z')


def frame(s):
    b = s.encode('ascii')
    return b + ('%02X\r\n' % (sum(b) % 256)).encode()


zones = {
    '601': ('alarm', 'Alarm', 'Alarm linii'),
    '602': ('alarm', 'Powrót', 'Koniec alarmu linii'),
    '603': ('tamper', 'Alarm', 'Sabotaż'),
    '604': ('tamper', 'Powrót', 'Koniec sabotażu'),
    '605': ('fault', 'Usterka', 'Awaria linii'),
    '606': ('fault', 'Powrót', 'Linia sprawna'),
    '609': ('open', 'Linia', 'Naruszenie'),
    '610': ('open', 'Linia', 'Powrót do normy'),
}
parts = {
    '650': 'Gotowa do uzbrojenia',
    '651': 'Brak gotowości do uzbrojenia',
    '652': 'Uzbrojona',
    '653': 'Możliwe wymuszone uzbrojenie',
    '654': 'ALARM',
    '655': 'Rozbrojona',
    '656': 'Czas na wyjście',
    '657': 'Czas na wejście',
    '700': 'Uzbrojenie przez użytkownika',
    '701': 'Uzbrojenie specjalne',
    '750': 'Rozbrojenie przez użytkownika',
    '751': 'Rozbrojenie specjalne',
}
other = {
    '501': 'Błąd sumy kontrolnej',
    '502': 'Błąd TPI',
    '505': 'Stan sesji logowania',
    '510': 'Kontrolki klawiatury',
    '511': 'Migające kontrolki',
    '550': 'Czas centrali',
    '560': 'Połączenie przychodzące na linii telefonicznej',
    '561': 'Raport temperatury wewnętrznej',
    '562': 'Raport temperatury zewnętrznej',
    '615': 'Odebrano czasy ostatniej aktywności linii',
    '616': 'Blokady linii',
    '620': 'Użyto kodu pod przymusem',
    '645': 'Przekazano raport o zdarzeniu',
    '648': 'Koniec odbioru danych',
    '658': 'Klawiatura zablokowana po błędnych kodach',
    '659': 'Nieudane uzbrojenie',
    '660': 'Wyjście PGM w toku',
    '663': 'Gong włączony',
    '664': 'Gong wyłączony',
    '670': 'Błędny kod',
    '671': 'Funkcja niedostępna',
    '672': 'Nieudane uzbrojenie',
    '673': 'Partycja zajęta',
    '674': 'Trwa odliczanie do automatycznego uzbrojenia',
    '680': 'Trwa programowanie instalatora',
    '700': 'Uzbrojenie',
    '701': 'Uzbrojenie specjalne',
    '702': 'Uzbrojenie z pominięciem części linii',
    '750': 'Rozbrojenie',
    '751': 'Rozbrojenie specjalne',
    '816': 'Bufor zdarzeń centrali prawie pełny',
    '849': 'Szczegóły usterek',
    '896': 'Moduł przesłał informacje o sieci',
    '900': 'Centrala oczekuje kodu użytkownika',
    '912': 'Użyto wyjścia PGM',
    '921': 'Centrala oczekuje kodu głównego',
    '922': 'Centrala oczekuje kodu instalatora',
}
# Reports about one partition that do not change its armed/disarmed state.
partition_notices = ('658', '659', '660', '670', '671', '672', '674')
# Code that starts a condition; the next code (start + 1) always ends it. Starts may be odd or even.
pairs = {
    621: 'Alarm pożarowy z klawiatury',
    623: 'Wezwanie pomocy',
    625: 'Alarm napadowy',
    631: 'Alarm czujki dymu (obwód dwuprzewodowy)',
    800: 'Słaby akumulator',
    802: 'Brak zasilania AC',
    806: 'Usterka sygnalizatora',
    810: 'Usterka linii telefonicznej',
    814: 'Brak łączności ze stacją monitorowania',
    829: 'Sabotaż modułu systemu',
    840: 'Usterka systemu',
    842: 'Usterka obwodu pożarowego',
}
PANIC_FAULTS = ('621', '623', '625')

options = Path('/data/options.json')
settings = json.loads(options.read_text()) if options.exists() else {}
key = settings.get('bridge_key', '')


def mapping(text, limit):
    out = {}
    for item in (text or '').split(';'):
        a, sep, b = item.strip().partition('=')
        a = a.strip()
        b = b.strip()
        if not item.strip():
            continue
        if (
            not sep
            or not re.fullmatch('[0-9]{1,4}', a)
            or not 1 <= int(a) <= limit
            or not b.isprintable()
            or not 1 <= len(b) <= 40
            or b.isnumeric()
            or str(int(a)) in out
        ):
            raise ValueError('Sprawdź format nazw lub powtórzony numer w opcjach DSC Direct')
        out[str(int(a))] = b
    return out


def zone_type_mapping(text):
    out = mapping(text, 64)
    for zone, kind in out.items():
        kind = kind.lower()
        if kind not in ZONE_TYPES:
            raise ValueError('Typ linii musi być jednym z: door, motion, smoke, glass_break, water, other')
        out[zone] = kind
    return out


def parse_zone_types(text):
    try:
        return zone_type_mapping(text), False
    except (AttributeError, TypeError, ValueError):
        return {}, True


def number_mapping(text, key_limit, value_limit):
    out = {}
    for item in (text or '').split(';'):
        if not item.strip():
            continue
        a, sep, b = item.strip().partition('=')
        a = a.strip()
        b = b.strip()
        if (
            not sep
            or not re.fullmatch('[0-9]{1,2}', a)
            or not re.fullmatch('[0-9]{1,2}', b)
            or not 1 <= int(a) <= key_limit
            or not 1 <= int(b) <= value_limit
            or str(int(a)) in out
        ):
            raise ValueError('Sprawdź przypisanie linii do partycji, np. 1=1;2=1;5=2')
        out[str(int(a))] = str(int(b))
    return out


def option_name(value, what):
    if not isinstance(value, str) or not value.strip().isprintable() or not 1 <= len(value.strip()) <= 40:
        raise ValueError(what + ': nazwa musi mieć 1–40 znaków')
    return value.strip()


def option_number(entry, field, limit, seen, what):
    value = entry.get(field) if isinstance(entry, dict) else None
    if type(value) is not int or not 1 <= value <= limit or str(value) in seen:
        raise ValueError(what + ': podaj unikalne ' + field + ' 1–' + str(limit))
    return str(value)


def zone_options(entries):
    """zones: [{zone, name?, type?, partition?}] → names, types and partitions of auto-detected zones."""
    names, kinds, parts = {}, {}, {}
    if not isinstance(entries, list):
        raise ValueError('Opcja zones musi być listą')
    seen = set()
    for entry in entries:
        zone = option_number(entry, 'zone', 64, seen, 'zones')
        seen.add(zone)
        if entry.get('name') not in (None, ''):
            names[zone] = option_name(entry['name'], 'zones L' + zone)
        kind = entry.get('type')
        if kind not in (None, ''):
            if not isinstance(kind, str) or kind.lower() not in ZONE_TYPES:
                raise ValueError('zones L' + zone + ': typ musi być jednym z: ' + ', '.join(sorted(ZONE_TYPES)))
            kinds[zone] = kind.lower()
        part = entry.get('partition')
        if part is not None:
            if type(part) is not int or not 1 <= part <= 8:
                raise ValueError('zones L' + zone + ': partition musi być 1–8')
            parts[zone] = str(part)
    return names, kinds, parts


def numbered_names(entries, field, limit, what):
    if isinstance(entries, str):
        return mapping(entries, limit)
    if not isinstance(entries, list):
        raise ValueError('Opcja ' + what + ' musi być listą')
    out = {}
    for entry in entries:
        number = option_number(entry, field, limit, out, what)
        out[number] = option_name(entry.get('name'), what + ' ' + number)
    return out


def partition_options(entries, legacy=0):
    out = numbered_names(entries, 'partition', 8, 'partitions')
    legacy = str(legacy)
    if not out and re.fullmatch('[1-8]', legacy):
        out = {legacy: 'Partycja ' + legacy}
    return out


def legacy_text(name):
    value = settings.get(name)
    return value if isinstance(value, str) else ''


aliases = mapping(settings.get('aliases'), 9999)
# Structured `zones` entries win over the older text options labels/zone_types/zone_partitions.
zone_names, zone_kinds, zone_parts = zone_options(settings.get('zones') or [])
labels = mapping(legacy_text('labels'), 64)
labels.update(zone_names)
zone_types, zone_types_invalid = parse_zone_types(legacy_text('zone_types'))
zone_types.update(zone_kinds)
# Only partitions described in options are exposed and controllable (one partition = one apartment).
partition_names = partition_options(settings.get('partitions') or [], settings.get('arm_partition', 0))
zone_partition_config = number_mapping(legacy_text('zone_partitions'), 64, 8)
zone_partition_config.update(zone_parts)
pgm_outputs = numbered_names(settings.get('pgm_outputs') or [], 'output', 4, 'pgm_outputs')
state.update(
    bridge_host=socket.gethostname(),
    actions={},
    labels=labels,
    zone_types=zone_types,
    zone_types_invalid=zone_types_invalid,
    seen=[],
    faults={},
    partitions=[],
    zone_part={},
    bypassed=[],
    bypass_known=False,
    leds={},
    busy={},
)
boot = secrets.token_hex(10)
seq = 0
queue = deque(maxlen=500)
DB = None
channel = None
until = received = 0
# Journal-only quiet period after a mid-session status refresh; it does not block commands.
resync_until = 0.0
last_write = 0.0
connection_started = 0.0
reconnect_count = 0
connected_once = False
controls = {}
try:
    raw_digits = settings.get('pin_length', 4)
    digits = int(raw_digits) if str(raw_digits) in ('4', '6') else 0
except (TypeError, ValueError):
    digits = 0
trace = deque(maxlen=100)
state.update(sync=[], notice='', storage='')


def history(path, host):
    global DB
    try:
        DB = sqlite3.connect(path, check_same_thread=False, timeout=1)
        DB.execute('CREATE TABLE IF NOT EXISTS journal(host TEXT,t TEXT,g TEXT,m TEXT,c TEXT)')
        state['events'] = [
            list(r)
            for r in DB.execute('SELECT t,g,m,c FROM journal WHERE host=? ORDER BY rowid DESC LIMIT 1000', (host,))
        ]
    except sqlite3.Error:
        DB = None
        state['storage'] = 'Historia tylko w pamięci — błąd otwarcia bazy.'


def persist(row):
    if DB is None:
        return
    try:
        with DB:
            DB.execute('INSERT INTO journal VALUES(?,?,?,?,?)', (state['host'], *row))
            DB.execute('DELETE FROM journal WHERE rowid <= (SELECT max(rowid) FROM journal)-1000')
    except sqlite3.Error:
        state['storage'] = 'Błąd zapisu historii. Sprawdź wolne miejsce.'


def session_live():
    return bool(state['live'] and channel is not None)


def data_is_fresh(now=None):
    return (
        session_live() and received > 0 and (time.monotonic() if now is None else now) - received <= DATA_FRESH_SECONDS
    )


def record_connected_session(now=None):
    global connection_started, reconnect_count, connected_once
    if connected_once:
        reconnect_count += 1
    connected_once = True
    connection_started = time.monotonic() if now is None else now


def snapshot_metrics():
    uptime = int(max(0, time.monotonic() - connection_started)) if session_live() and connection_started else 0
    return dict(
        storage_problem=bool(state.get('storage')),
        connection_uptime_seconds=uptime,
        reconnect_count=max(0, int(reconnect_count)),
    )


def ctl(p):
    c = controls.get(p)
    if c is None:
        c = controls[p] = dict(
            nonce=secrets.token_urlsafe(24),
            blocked=0.0,
            deadline=0.0,
            disarm_block=0.0,
            disarm_wait=0.0,
            disarm_code=None,
            notice='',
            pending=None,
            chime=None,
            chime_wait=0.0,
            chime_want=None,
            bypass_wait=0.0,
            bypass_target=None,
            bypass_keys=[],
            pgm_block=0.0,
        )
    return c


def renew(p):
    ctl(p)['nonce'] = secrets.token_urlsafe(24)


def renew_all():
    for p in partition_names:
        renew(p)


def feature(name):
    return settings.get('ha_' + name) is True


def bypass_needs_code():
    return settings.get('bypass_code') is True


def typing_code():
    """A bypass sequence with a code is still being typed; other keys would end up inside it."""
    now = time.monotonic()
    return any(x['bypass_keys'] and now < x['bypass_wait'] for x in controls.values())


def features():
    return {name: feature(name) for name in FEATURES}


def panel_ui():
    """Dashboard cards and key sound; everything not explicitly switched off in the options stays on."""
    return {name: settings.get('panel_' + name) is not False for name in PANEL_OPTIONS}


def accounts():
    """DSC accounts from `aliases` plus any account seen in arm/disarm reports, with its last operation."""
    return [
        dict(number=int(n), name=aliases.get(n, ''), last=last_by_account.get(n))
        for n in sorted(set(aliases) | set(last_by_account), key=int)
    ]


def described(p):
    return isinstance(p, str) and p in partition_names


def valid_pin(pin):
    return isinstance(pin, str) and len(pin) == digits and bool(re.fullmatch('[0-9]+', pin))


def zone_partitions():
    out = dict(state['zone_part'])
    out.update(zone_partition_config)
    return out


def transmit(cmd):
    """Send one TPI command, spacing writes so fast keypad clicks are not merged or dropped."""
    global last_write
    if channel is None:
        raise OSError('Brak sesji TPI')
    wait = last_write + 0.05 - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    channel.sendall(frame(cmd))
    last_write = time.monotonic()


def partition_status(p):
    return {
        parts['650']: 'disarmed',
        parts['651']: 'disarmed',
        parts['653']: 'disarmed',
        parts['655']: 'disarmed',
        parts['656']: 'arming',
        parts['657']: 'pending',
        parts['654']: 'triggered',
        'Uzbrojona • poza domem': 'armed_away',
        'Uzbrojona • w domu': 'armed_home',
        'Uzbrojona • poza domem bez zwłoki': 'armed_night',
        'Uzbrojona • w domu bez zwłoki': 'armed_night',
    }.get(state['p'].get(p))


def panic_active():
    return any(v[0] for k, v in state['faults'].items() if k in PANIC_FAULTS)


def syncing():
    return time.monotonic() < max(until, resync_until)


def partition_alarm(p, tamper=True):
    """Alarm in this apartment; zones without a known partition count for every partition."""
    zp = zone_partitions()
    return (
        state['p'].get(p) == 'ALARM'
        or panic_active()
        or any((z.get('alarm') or (tamper and z.get('tamper'))) and zp.get(i, p) == p for i, z in state['z'].items())
    )


def arm_reason(p):
    now = time.monotonic()
    if not feature('arming'):
        return 'Uzbrajanie zdalne wyłączone w opcjach DSC Direct.'
    if not described(p):
        return 'Partycja nie jest opisana w opcji partitions.'
    if digits not in (4, 6):
        return 'Ustaw długość PIN-u (4 lub 6).'
    if not data_is_fresh(now):
        return 'Brak aktualnej sesji TPI.'
    if now < until:
        return 'Trwa synchronizacja.'
    c = ctl(p)
    if now < c['blocked'] or now < c['deadline']:
        return 'Odczekaj przed kolejną próbą. Sprawdź stan na klawiaturze.'
    if p in state['busy']:
        return state['busy'][p] + '. Poczekaj na gotowość partycji.'
    if state['p'].get(p) != parts['650']:
        return 'Wymagana gotowość partycji P' + p + ' bez wymuszenia.'
    if partition_alarm(p):
        return 'Aktywny alarm lub sabotaż linii.'
    return ''


def arm(req):
    with lock:
        if not isinstance(req, dict) or not {'token', 'pin', 'partition'} <= set(req) <= {
            'token',
            'pin',
            'partition',
            'mode',
        }:
            return 409, 'Odśwież panel i sprawdź partycję.'
        p = req['partition']
        mode = req.get('mode', 'away')
        if not described(p) or mode not in ARM_COMMANDS or req['token'] != ctl(p)['nonce']:
            return 409, 'Odśwież panel i sprawdź partycję.'
        why = arm_reason(p)
        if why:
            return 409, why
        pin = req.pop('pin')
        if not valid_pin(pin):
            return 400, 'Sprawdź długość kodu.'
        c = ctl(p)
        now = time.monotonic()
        c['nonce'] = secrets.token_urlsafe(24)
        c['blocked'] = now + 60
        c['deadline'] = now + 180
        try:
            if mode == 'away':
                transmit(ARM_COMMANDS[mode] + p + pin)
            else:
                # 031/032 carry no code; the panel answers 900 and the code is sent once with 200.
                c['pending'] = dict(code=pin, expires=now + 10)
                transmit(ARM_COMMANDS[mode] + p)
        except OSError:
            c['pending'] = None
            c['notice'] = 'P' + p + ' · Nieznany wynik wysyłki. Sprawdź centralę, nie ponawiaj.'
            return 503, c['notice']
        finally:
            pin = None
        c['notice'] = (
            'P'
            + p
            + ' · Wysłano żądanie uzbrojenia ('
            + {'away': 'poza domem', 'home': 'w domu', 'night': 'bez zwłoki wejścia'}[mode]
            + '). Czekam na stan centrali.'
        )
        event('System', c['notice'], partition=int(p))
        return 202, c['notice']


def disarm_reason(p, status, fresh):
    now = time.monotonic()
    if not feature('disarming'):
        return 'Rozbrajanie zdalne jest wyłączone.'
    if not described(p):
        return 'Partycja nie jest opisana w opcji partitions.'
    if not fresh or now < until or digits not in (4, 6):
        return 'Brak gotowej sesji DSC.'
    if status not in ('armed_away', 'armed_home', 'armed_night', 'arming', 'pending'):
        return 'Partycja nie jest uzbrojona ani w trakcie uzbrajania.'
    if partition_alarm(p, tamper=False):
        return 'Alarm aktywny. Użyj klawiatury.'
    if now < ctl(p)['disarm_block']:
        return 'Próba już wysłana. Sprawdź klawiaturę.'
    return ''


def disarm(req):
    with lock:
        if not isinstance(req, dict) or set(req) != {'partition', 'token', 'pin'} or not described(req['partition']):
            return 409, 'Sprawdź stan centrali.'
        p = req['partition']
        info = partition_info(p)
        if not info.get('disarm_token') or req['token'] != info['disarm_token']:
            return 409, 'Sprawdź stan centrali.'
        pin = req.pop('pin')
        if not valid_pin(pin):
            return 400, 'Sprawdź długość kodu.'
        c = ctl(p)
        now = time.monotonic()
        c['nonce'] = secrets.token_urlsafe(24)
        c['disarm_block'] = now + 60
        c['disarm_wait'] = now + 12
        c['deadline'] = 0
        # EVL4 may refuse 040 before the exit delay ends; see check_disarm.
        c['disarm_code'] = pin if info['status'] == 'arming' else None
        try:
            transmit('040' + p + pin)
        except OSError:
            c['disarm_wait'] = 0
            c['disarm_code'] = None
            c['notice'] = 'P' + p + ' · Nieznany wynik rozbrajania. Sprawdź klawiaturę.'
            return 503, c['notice']
        finally:
            pin = None
        c['notice'] = 'P' + p + ' · Żądanie rozbrojenia wysłane. Czekam na centralę.'
        event('System', c['notice'], partition=int(p))
        return 202, c['notice']


def keypad(req):
    """Forward a single click (or a short key string) exactly like a physical keypad would."""
    with lock:
        if not feature('keypad'):
            return 403, 'Klawiatura zdalna jest wyłączona w opcjach DSC Direct.'
        if not isinstance(req, dict) or set(req) != {'partition', 'keys'}:
            return 400, 'Format'
        p = req['partition']
        keys = req.pop('keys')
        if not described(p):
            return 409, 'Partycja nie jest opisana w opcji partitions.'
        if not isinstance(keys, str) or not KEY_PATTERN.fullmatch(keys):
            return 400, 'Niedozwolony klawisz.'
        if not session_live():
            return 409, 'Brak sesji TPI.'
        if typing_code():
            return 409, 'Trwa wpisywanie kodu bypassu. Spróbuj za chwilę.'
        try:
            transmit('071' + p + keys)
        except OSError:
            return 503, 'Nie wysłano klawisza. Sprawdź połączenie z EVL4.'
        finally:
            keys = None
        return 202, 'OK'


def bypass(req):
    with lock:
        if not feature('bypass'):
            return 403, 'Bypass zdalny jest wyłączony w opcjach DSC Direct.'
        if not isinstance(req, dict) or not {'partition', 'zone', 'bypass'} <= set(req) <= {
            'partition',
            'zone',
            'bypass',
            'pin',
        }:
            return 400, 'Format'
        p, zone, want, pin = req['partition'], req['zone'], req['bypass'], req.pop('pin', None)
        if not described(p):
            return 409, 'Partycja nie jest opisana w opcji partitions.'
        if (
            not isinstance(zone, str)
            or not re.fullmatch('[1-9][0-9]?', zone)
            or int(zone) > 64
            or not isinstance(want, bool)
        ):
            return 400, 'Format'
        if zone_partitions().get(zone) != p:
            return 409, 'Linia L' + zone.zfill(2) + ' nie jest przypisana do P' + p + '.'
        if not data_is_fresh():
            return 409, 'Brak aktualnej sesji TPI.'
        if partition_status(p) != 'disarmed':
            return 409, 'Bypass jest możliwy tylko przy rozbrojonej partycji.'
        if p in state['busy']:
            return 409, state['busy'][p] + '. Poczekaj na gotowość partycji.'
        c = ctl(p)
        now = time.monotonic()
        if now < c['bypass_wait']:
            return 409, 'Poprzednia zmiana bypassu czeka na potwierdzenie.'
        if typing_code():
            return 409, 'Trwa wpisywanie kodu bypassu. Spróbuj za chwilę.'
        if state['bypass_known'] and (zone in state['bypassed']) == want:
            return 200, 'Bez zmian.'
        if bypass_needs_code():
            if pin is None:
                return 409, 'Centrala wymaga kodu do bypassu. Podaj kod DSC.'
            if not valid_pin(pin):
                return 400, 'Sprawdź długość kodu.'
        elif pin is not None:
            # Without the code prompt the panel would read these digits as zone numbers.
            return 409, 'Kod do bypassu jest wyłączony w opcjach DSC Direct (bypass_code).'
        keys = '*1' + (pin or '') + zone.zfill(2) + '#'
        # 071 takes up to 6 keys; the rest follows once EVL4 acknowledges the previous part.
        chunks = [keys[i : i + 6] for i in range(0, len(keys), 6)]
        try:
            transmit('071' + p + chunks.pop(0))
        except OSError:
            return 503, 'Nie wysłano. Sprawdź połączenie z EVL4.'
        finally:
            pin = keys = None
        c['bypass_keys'] = chunks
        c['bypass_wait'] = now + 10
        c['bypass_target'] = (zone, want)
        c['notice'] = (
            'P'
            + p
            + ' · '
            + ('Bypass' if want else 'Cofnięcie bypassu')
            + ' L'
            + zone.zfill(2)
            + ' wysłane. Czekam na raport centrali.'
        )
        event('System', c['notice'], partition=int(p), zone=int(zone))
        return 202, c['notice']


def chime(req):
    with lock:
        if not feature('chime'):
            return 403, 'Sterowanie gongiem jest wyłączone w opcjach DSC Direct.'
        if not isinstance(req, dict) or set(req) != {'partition', 'enabled'} or not isinstance(req['enabled'], bool):
            return 400, 'Format'
        p = req['partition']
        if not described(p):
            return 409, 'Partycja nie jest opisana w opcji partitions.'
        if not session_live():
            return 409, 'Brak sesji TPI.'
        if typing_code():
            return 409, 'Trwa wpisywanie kodu bypassu. Spróbuj za chwilę.'
        c = ctl(p)
        now = time.monotonic()
        if c['chime'] is req['enabled']:
            return 200, 'Bez zmian.'
        if now < c['chime_wait']:
            return 409, 'Poprzednia zmiana gongu czeka na potwierdzenie.'
        try:
            transmit('071' + p + '*4')
        except OSError:
            return 503, 'Nie wysłano. Sprawdź połączenie z EVL4.'
        c['chime_wait'] = now + 3
        c['chime_want'] = (req['enabled'], now + 10) if c['chime'] is None else None
        return 202, 'P' + p + ' · Przełączono gong. Czekam na raport centrali.'


def pgm(req):
    with lock:
        if not feature('pgm'):
            return 403, 'Wyjścia PGM są wyłączone w opcjach DSC Direct.'
        if not isinstance(req, dict) or not {'partition', 'output'} <= set(req) <= {'partition', 'output', 'pin'}:
            return 400, 'Format'
        p, output, pin = req['partition'], req['output'], req.pop('pin', None)
        if not described(p):
            return 409, 'Partycja nie jest opisana w opcji partitions.'
        if not isinstance(output, str) or output not in pgm_outputs:
            return 409, 'Wyjście PGM nie jest opisane w opcji pgm_outputs.'
        if pin is not None and not valid_pin(pin):
            return 400, 'Sprawdź długość kodu.'
        if not session_live():
            return 409, 'Brak sesji TPI.'
        c = ctl(p)
        now = time.monotonic()
        if now < c['pgm_block']:
            return 409, 'Odczekaj chwilę przed kolejnym wyzwoleniem.'
        c['pgm_block'] = now + 2
        if pin:
            c['pending'] = dict(code=pin, expires=now + 10)
        try:
            transmit('020' + p + output)
        except OSError:
            c['pending'] = None
            return 503, 'Nie wysłano. Sprawdź połączenie z EVL4.'
        finally:
            pin = None
        c['notice'] = 'P' + p + ' · Wyzwolono ' + pgm_outputs[output] + ' (PGM ' + output + ').'
        event('System', c['notice'], partition=int(p))
        return 202, c['notice']


def answer_code_request(d):
    """Reply to 900 once, only for a request this add-on started within the last 10 s."""
    now = time.monotonic()
    waiting = [(p, c) for p, c in controls.items() if c['pending'] and c['pending']['expires'] > now]
    match = [x for x in waiting if x[0] == d[:1]] or (waiting if len(waiting) == 1 else [])
    if not match:
        return False
    c = match[0][1]
    code = c['pending']['code']
    c['pending'] = None
    try:
        transmit('200' + (code + '00' if len(code) == 4 else code))
        return True
    except OSError:
        return False
    finally:
        code = None


def cancel_exit_delay(p, x):
    """Type the code once like a physical keypad, only while the exit delay is still running.

    On a disarmed partition the same keys would arm it.
    """
    code = x['disarm_code']
    x['disarm_code'] = None
    if code is None or partition_status(p) != 'arming' or typing_code():
        return False
    try:
        transmit('071' + p + code)
        return True
    except OSError:
        return False
    finally:
        code = None


def check_disarm(c='', d=''):
    now = time.monotonic()
    for p, x in controls.items():
        if not x['disarm_wait']:
            continue
        if now >= x['disarm_wait'] or not state['live']:
            msg = 'Brak potwierdzenia rozbrojenia. Sprawdź klawiaturę.'
        elif (c == '655' and d == p) or (c == '750' and re.fullmatch(p + '[0-9]{4}', d)) or (c == '751' and d == p):
            msg = 'Centrala potwierdziła rozbrojenie.'
        elif c == '502' and d == NOT_ARMED_ERROR and cancel_exit_delay(p, x):
            continue
        elif c in ('501', '502', '900') or (c in ('658', '670', '671') and d[:1] in ('', p)) or (c == '654' and d == p):
            msg = 'Nie potwierdzono rozbrojenia. Sprawdź klawiaturę.'
        else:
            continue
        x['disarm_wait'] = 0
        x['disarm_code'] = None
        x['notice'] = 'P' + p + ' · ' + msg
        event('System', x['notice'], partition=int(p))


def check_bypass(c='', d=''):
    now = time.monotonic()
    for p, x in controls.items():
        if not x['bypass_wait']:
            continue
        zone, want = x['bypass_target']
        if c == '616' and not x['bypass_keys']:
            ok = (zone in state['bypassed']) == want
            msg = (
                ('Centrala potwierdziła ' if ok else 'Centrala nie zmieniła stanu — sprawdź kod i opcję bypass_code: ')
                + ('bypass' if want else 'cofnięcie bypassu')
                + ' L'
                + zone.zfill(2)
                + '.'
            )
        elif c in ('501', '502') or (c in ('658', '670', '671') and d[:1] in ('', p)):
            msg = 'Centrala odrzuciła bypass L' + zone.zfill(2) + ' (' + other[c] + '). Sprawdź klawiaturę.'
        elif now >= x['bypass_wait'] or not state['live']:
            msg = 'Brak potwierdzenia bypassu L' + zone.zfill(2) + '. Sprawdź klawiaturę.'
        else:
            continue
        x['bypass_wait'] = 0
        x['bypass_target'] = None
        x['bypass_keys'] = []
        x['notice'] = 'P' + p + ' · ' + msg
        event('System', x['notice'], partition=int(p))


def continue_bypass():
    for p, x in controls.items():
        if x['bypass_keys']:
            try:
                transmit('071' + p + x['bypass_keys'].pop(0))
            except OSError:
                # An incomplete sequence is never resumed; check_bypass reports the missing confirmation.
                x['bypass_keys'] = []
            return


def check_chime(p):
    """*4 only toggles, so a request made with an unknown state may need one more toggle."""
    x = controls.get(p)
    if x is None or x['chime_want'] is None:
        return
    want, expires = x['chime_want']
    x['chime_want'] = None
    if x['chime'] is want or time.monotonic() > expires or typing_code():
        return
    try:
        transmit('071' + p + '*4')
        x['chime_wait'] = time.monotonic() + 3
    except OSError:
        x['notice'] = 'P' + p + ' · Gong ma inny stan niż żądany. Sprawdź połączenie z EVL4.'


def observe(c, d):
    if settings.get('diagnostics') is True:
        safe = d.upper() if c in ('849', '510', '511') and re.fullmatch('[0-9a-fA-F]{2}', d) else '…'
        trace.appendleft([stamp(), 'TPI', 'RX ' + c + ' ' + safe, c])
    now = time.monotonic()
    for x in controls.values():
        if x['pending'] and x['pending']['expires'] <= now:
            x['pending'] = None
    if c == '900' and answer_code_request(d):
        c = '900-answered'
    if c == '673' and d in partition_names:
        renew(d)
    elif c == '680':
        renew_all()
    if c in parts and d[:1] in partition_names:
        renew(d[:1])
    check_disarm(c, d)
    check_bypass(c, d)
    if c == '500' and d == '071':
        continue_bypass()
    if c in ('663', '664'):
        check_chime(d)
    for p, x in controls.items():
        if not x['deadline']:
            continue
        if now > x['deadline']:
            x['deadline'] = 0
            x['notice'] = 'P' + p + ' · Brak potwierdzenia w terminie. Sprawdź stan centrali.'
        elif c in ('501', '502', '900') or (c in ('658', '659', '670', '671', '672') and d[:1] in ('', p)):
            x['notice'] = 'P' + p + ' · Błąd lub żądanie kodu. Sprawdź centralę. Bez automatycznego ponowienia.'
            x['deadline'] = 0
        elif d[:1] == p and c in ('652', '655', '656', '654'):
            x['notice'] = 'P' + p + ' · ' + state['p'].get(p, 'Sprawdź stan')
            if c != '656':
                x['deadline'] = 0


def event(group, msg, code='—', **attrs):
    global seq
    t = stamp()
    row = [t, group, msg, code]
    if (
        syncing()
        and code in ('610', '650', '651', '653', '655', '673', '510', '511')
        and not attrs.pop('transition', False)
    ):
        state['sync'].insert(0, row)
        del state['sync'][200:]
        return
    seq += 1
    state['events'].insert(0, row)
    del state['events'][1000:]
    persist(row)
    queue.append(dict(seq=seq, time=t, category=group, message=msg, code=code, **attrs))


def entities():
    result = {'connection': [state['live'], 'Połączenie EVL4']}

    def put(k, v, title):
        result[k] = [v, title]

    for i in state['seen']:
        z = state['z'].get(i, {})
        title = 'L' + i.zfill(2) + ' · ' + labels.get(i, 'Linia ' + i)
        for field, name in [('open', 'Naruszenie'), ('alarm', 'Alarm'), ('tamper', 'Sabotaż'), ('fault', 'Usterka')]:
            put('l' + i + '_' + field, z.get(field), title + ' · ' + name)
    for i in sorted(partition_names) if partition_names else state['partitions']:
        # Described partitions become their own HA device, so the "P1 ·" prefix is not needed there.
        prefix = '' if i in partition_names else 'P' + i + ' · '
        put('p' + i, state['p'].get(i), prefix + 'Stan')
        for action, title in [('arm', 'Ostatnie uzbrojenie'), ('disarm', 'Ostatnie rozbrojenie')]:
            a = state['actions'].get(i + action, {})
            put('p' + i + '_' + action, a.get('actor'), prefix + title)
    for k, v in state['faults'].items():
        put('fault_' + k, v[0], v[1])
    put('latest', queue[-1]['message'][:250] if queue else None, 'Ostatnie zdarzenie')
    return result


def parse(c, d):
    if c == '500':
        return
    if c == '673' and re.fullmatch('[1-8]', d):
        state['busy'][d] = other[c]
        return event('System', 'Partycja zajęta · P' + d, c, partition=int(d))
    group = 'System'
    msg = other.get(c, 'Nierozpoznane zdarzenie DSC · kod ' + c)
    n = int(c)
    start = n if n in pairs else n - 1
    a = {}
    if c in zones:
        if not re.fullmatch('[1-8][0-9]{3}' if n <= 604 else '[0-9]{3}', d) or not 1 <= int(d[-3:]) <= 64:
            return event('System', 'Niepoprawny numer linii w raporcie DSC', c)
        i = str(int(d[-3:]))
        field, group, msg = zones[c]
        z = state['z'].setdefault(i, {})
        previous = z.get(field)
        z[field] = bool(n % 2)
        a = {'zone': int(i), 'field': field, 'active': z[field]}
        if n == 610 and previous is True and syncing():
            a['transition'] = True
        if n != 610 or i in labels or i in state['seen']:
            if i not in state['seen']:
                state['seen'].append(i)
                save()
        msg += ' · L' + i.zfill(2) + (' · ' + labels[i] if i in labels else '')
        if len(d) == 4:
            a['partition'] = int(d[0])
            msg += ' · P' + d[0]
            if state['zone_part'].get(i) != d[0]:
                state['zone_part'][i] = d[0]
                save()
    elif c in parts or c == '702':
        if (c == '650' and not re.fullmatch('[1-8]', d)) or not re.fullmatch('[1-8][0-9]*', d):
            return event('System', 'Brak poprawnego numeru partycji', c)
        p = d[0]
        state['busy'].pop(p, None)
        a['partition'] = int(p)
        group = 'Alarm' if c == '654' else 'Partycja'
        v = parts.get(c, other.get(c))
        if c in ('650', '651', '653', '655') and p in state['p'] and syncing():
            a['transition'] = True
        if n in (700, 701, 750, 751):
            action = 'arm' if n < 750 else 'disarm'
            uid = int(d[1:]) if n in (700, 750) and len(d) == 5 and int(d[1:]) else None
            if n in (750, 751):
                state['p'][p] = 'Rozbrojona'
            elif state['p'].get(p) == parts['650']:
                state['p'][p] = 'Oczekiwanie na stan centrali'
            actor = (
                (aliases.get(str(uid), 'Użytkownik') + ' (nr ' + str(uid) + ')')
                if uid
                else 'Brak identyfikatora użytkownika'
            )
            a.update(action=action, user_number=uid, actor=actor)
            v = other[c] + ' · ' + actor
            when = stamp()
            state['actions'][p + action] = dict(actor=actor, time=when, partition=p, action=action)
            if uid:
                last_by_account[str(uid)] = dict(action=action, partition=p, time=when)
        elif n != 702:
            if c == '652':
                v += {
                    '0': ' • poza domem',
                    '1': ' • w domu',
                    '2': ' • poza domem bez zwłoki',
                    '3': ' • w domu bez zwłoki',
                }.get(d[1:2], '')
            state['p'][p] = v
        msg = 'P' + p + ' · ' + v
    elif start in pairs:
        active = n == start
        name = pairs[start]
        suffix = ''
        if start == 840 and re.fullmatch('[1-8]', d):
            a['partition'] = int(d)
            suffix = ' · P' + d
        name += suffix
        state['faults'][str(start) + ('_' + d if suffix else '')] = [active, name]
        if active:
            state['issues'][name] = True
            group = 'Alarm' if start < 700 else 'Usterka'
            msg = name
        else:
            state['issues'].pop(name, None)
            group = 'Powrót'
            msg = 'Koniec: ' + name
    elif c == '620':
        group = 'Alarm'
    elif c == '680':
        for p in partition_names:
            state['busy'][p] = msg
    elif c in partition_notices and re.fullmatch('[1-8][0-9]*', d):
        a['partition'] = int(d[0])
        msg = 'P' + d[0] + ' · ' + msg
    elif c == '912' and re.fullmatch('[1-8][1-4]', d):
        a.update(partition=int(d[0]), output=int(d[1]))
        msg = 'P' + d[0] + ' · ' + msg + ' ' + d[1] + (' · ' + pgm_outputs[d[1]] if d[1] in pgm_outputs else '')
    elif c in ('510', '511', '849') and re.fullmatch('[A-Fa-f0-9]{2}', d):
        names = (
            [
                'gotowość',
                'czuwanie',
                'pamięć alarmu',
                'blokada linii',
                'usterka',
                'programowanie',
                'pożar',
                'podświetlenie',
            ]
            if c != '849'
            else [
                'wymagany serwis',
                'brak zasilania sieciowego',
                'linia telefoniczna',
                'błąd łączności',
                'awaria linii',
                'sygnał sabotażu linii (zweryfikuj na klawiaturze)',
                'słaba bateria urządzenia',
                'utrata czasu',
            ]
        )
        msg += ': ' + (', '.join(v for i, v in enumerate(names) if int(d, 16) & (1 << i)) or 'brak aktywnych wskazań')
        if c != '849':
            state['leds'][c] = int(d, 16)
        if c == '849':
            group = 'Usterka' if int(d, 16) else 'Powrót'
            msg += ' · maska 0x' + d.upper()
            state['detail'] = msg
    elif c == '502' and re.fullmatch('[0-9]{3}', d):
        msg += ' · numer błędu ' + d
    elif c == '616' and re.fullmatch('[0-9a-fA-F]{16}', d):
        bits = int.from_bytes(bytes.fromhex(d), 'little')
        msg += ': ' + (', '.join('L' + str(i + 1) for i in range(64) if bits >> i & 1) or 'brak')
        state['bypassed'] = [str(i + 1) for i in range(64) if bits >> i & 1]
        state['bypass_known'] = True
    elif c in ('663', '664') and re.fullmatch('[1-8]', d):
        ctl(d)['chime'] = c == '663'
        ctl(d)['chime_wait'] = 0
        a['partition'] = int(d)
        msg = 'P' + d + ' · ' + msg
    if 'partition' in a and c not in ('840', '841') and str(a['partition']) not in state['partitions']:
        state['partitions'].append(str(a['partition']))
    event(group, msg, c, **a)


def led_info():
    """Keypad LEDs (TPI reports them for partition 1 only): on, flash or off."""
    if '510' not in state['leds']:
        return {}
    on = state['leds'].get('510', 0)
    flash = state['leds'].get('511', 0)
    return {n: ('flash' if flash >> i & 1 else 'on' if on >> i & 1 else 'off') for i, n in enumerate(LED_NAMES)}


def partition_info(p):
    check_disarm()
    check_bypass()
    c = ctl(p)
    status = partition_status(p)
    fresh = data_is_fresh()
    arm_why = arm_reason(p)
    disarm_why = disarm_reason(p, status, fresh)
    return dict(
        name=partition_names[p],
        state=state['p'].get(p),
        status=status if fresh else None,
        fresh=fresh,
        ready=state['p'].get(p) == parts['650'] and p not in state['busy'],
        alarm=partition_alarm(p),
        trouble=bool(state['issues']),
        arm_token=None if arm_why else c['nonce'],
        arm_reason=arm_why,
        disarm_token=None if disarm_why else c['nonce'],
        disarm_reason=disarm_why,
        chime=c['chime'],
        notice=c['notice'],
    )


def control_snapshot():
    return dict(
        partitions={p: partition_info(p) for p in sorted(partition_names)},
        features=features(),
        digits=digits,
        zone_partitions=zone_partitions(),
        bypassed=list(state['bypassed']) if state['bypass_known'] else None,
        bypass_code=bypass_needs_code(),
        pgm_outputs=dict(pgm_outputs),
        keypad_leds=led_info(),
    )


def diagnostic_info():
    age = round(max(0, time.monotonic() - received), 1) if received else None
    return dict(
        api_version=API_VERSION,
        addon_version=ADDON_VERSION,
        generated_at=stamp(),
        live=session_live(),
        data_fresh=data_is_fresh(),
        data_age_seconds=age,
        freshness_threshold_seconds=DATA_FRESH_SECONDS,
        last_received=state['last'],
        status=state['status'],
        detail=state.get('detail', ''),
        storage=state.get('storage', ''),
        diagnostics_enabled=settings.get('diagnostics') is True,
        trace=list(trace) if settings.get('diagnostics') is True else [],
        zone_types_invalid=zone_types_invalid,
        zones_seen=len(state['seen']),
        partitions=list(state['partitions']),
        described_partitions=sorted(partition_names),
        zone_partitions=zone_partitions(),
        features=features(),
        boot=boot,
        seq=seq,
    )


ACTIONS = {
    '/arm': ('arming', arm),
    '/disarm': ('disarming', disarm),
    '/keypad': ('keypad', keypad),
    '/bypass': ('bypass', bypass),
    '/chime': ('chime', chime),
    '/pgm': ('pgm', pgm),
}


def read_json(handler):
    if handler.headers.get_content_type() != 'application/json' or handler.headers.get('Transfer-Encoding'):
        raise ValueError
    handler.connection.settimeout(4)
    n = int(handler.headers.get('Content-Length', '0'))
    if not 1 <= n <= 256:
        raise ValueError
    return json.loads(handler.rfile.read(n))


class Bridge(BaseHTTPRequestHandler):
    def respond(self, status, msg):
        b = json.dumps({'message': msg}).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        self.close_connection = True
        action = ACTIONS.get(self.path)
        # Read the bounded body first so early refusals are not seen by the client as a reset connection.
        try:
            req = read_json(self)
        except (ValueError, OSError):
            req = None
        if (
            not action
            or not key
            or len(key) < 32
            or not secrets.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer ' + key).encode())
        ):
            return self.respond(403, 'Niedostępne')
        if not feature(action[0]):
            return self.respond(403, 'Funkcja wyłączona w opcjach aplikacji DSC Direct (ha_' + action[0] + ').')
        if req is None:
            return self.respond(400, 'Format')
        status, msg = action[1](req)
        self.respond(status, msg)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if (
            not key
            or len(key) < 32
            or not secrets.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer ' + key).encode())
        ):
            return self.send_error(403)
        if self.path not in ('/snapshot', '/diagnostics'):
            return self.send_error(404)
        with lock:
            if self.path == '/diagnostics':
                data = diagnostic_info()
            else:
                cursor = self.headers.get('X-Cursor', '')
                match = re.fullmatch(r'([0-9a-f]{20}):([0-9]{1,16})', cursor) if cursor else None
                after = int(match.group(2)) if match else 0
                oldest = queue[0]['seq'] if queue else seq + 1
                events_gap = bool(cursor and not match)
                if match:
                    if match.group(1) != boot or after > seq or after < oldest - 1:
                        events_gap = True
                    if match.group(1) != boot or after > seq:
                        after = 0
                elif not cursor and seq > len(queue):
                    events_gap = True
                data = dict(
                    api_version=API_VERSION,
                    addon_version=ADDON_VERSION,
                    boot=boot,
                    seq=seq,
                    live=session_live(),
                    data_fresh=data_is_fresh(),
                    last_received=state['last'],
                    freshness_threshold_seconds=DATA_FRESH_SECONDS,
                    items=entities(),
                    zone_types=zone_types,
                    events=[x for x in queue if x['seq'] > after],
                    events_gap=events_gap,
                    actions=state['actions'],
                )
                data.update(control_snapshot())
                data.update(snapshot_metrics())
            b = json.dumps(data).encode()
        self.send_response(200)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        if self.path == '/diagnostics':
            self.send_header('Content-Disposition', 'attachment; filename="dsc-direct-diagnostics.json"')
        self.end_headers()
        self.wfile.write(b)


cache = Path('/data/dsc/detected.json')


def restore(host):
    try:
        old = json.loads(cache.read_text())
        if old['host'] == host:
            state['seen'] = [str(i) for i in range(1, 65) if str(i) in old['lines']]
            learned = old.get('zone_partitions', {})
            state['zone_part'] = {
                z: p
                for z, p in learned.items()
                if re.fullmatch('[1-9][0-9]?', str(z)) and int(z) <= 64 and re.fullmatch('[1-8]', str(p))
            }
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    # Described zones appear immediately; others appear once the panel reports activity.
    for i in [*labels, *zone_types, *zone_partition_config]:
        if i not in state['seen']:
            state['seen'].append(i)


def save():
    try:
        if not cache.parent.exists():
            return
        temp = cache.with_suffix('.tmp')
        temp.write_text(json.dumps(dict(host=state['host'], lines=state['seen'], zone_partitions=state['zone_part'])))
        temp.replace(cache)
    except OSError:
        print('Brak zapisu listy linii', flush=True)


def connection_options(opts):
    host = str(ipaddress.IPv4Address(str(opts.get('evl_host', '')).strip()))
    addr = ipaddress.IPv4Address(host)
    if not any(
        addr in ipaddress.ip_network(net) for net in ('10.0.0.0/8', '192.168.0.0/16', '172.16.0.0/12')
    ) or addr in ipaddress.ip_network('172.30.32.0/23'):
        raise ValueError
    port = int(opts.get('evl_port', 4025))
    pwd = opts.get('evl_password', '')
    if not 1 <= port <= 65535 or not isinstance(pwd, str) or not re.fullmatch('[ -~]{1,32}', pwd):
        raise ValueError
    return host, port, pwd


def worker(opts, sleep=time.sleep):
    try:
        host, port, pwd = connection_options(opts)
    except (ValueError, TypeError):
        msg = 'Sprawdź adres IPv4, port i hasło EVL4 w konfiguracji aplikacji. Zapisz i uruchom ją ponownie.'
        with lock:
            state.update(status=msg, live=False)
            event('System', msg)
        print(msg, flush=True)
        return
    history('/data/dsc/events.db', host)
    delay = 10
    while True:
        with lock:
            state.update(
                live=False,
                status='Łączenie z EVL4…',
                host=host,
                z={},
                p={},
                issues={},
                partitions=[],
                faults={},
                last='',
                leds={},
                bypassed=[],
                bypass_known=False,
                busy={},
            )
            restore(host)
        result = read_session(generation, host, port, pwd)
        if result == 'stop':
            return
        if result == 'lost':
            delay = 10
        with lock:
            state['status'] += f' Kolejna próba za {delay} s.'
        sleep(delay)
        delay = min(300, delay * 2)


def decode_frame(raw):
    """Split a TPI line into (code, data); None when it is malformed or its checksum is wrong."""
    raw = re.sub(rb'^\d\d:\d\d:\d\d ', b'', raw.rstrip(b'\r'))
    if len(raw) < 5 or not raw.isascii() or not raw[:3].isdigit():
        return None
    body = raw[:-2].decode('ascii')
    if frame(body)[:-2] != raw:
        return None
    return body[:3], body[3:]


def read_session(g, host, port, password):
    global channel, received, until, resync_until
    sent = online = rejected = damaged = False
    bad_frames = 0
    phase = 'TCP'
    try:
        print('TCP: łączenie z EVL4, port', port, flush=True)
        with socket.create_connection((host, port), timeout=7) as sock:
            phase = 'Powitanie TPI'
            print('TCP: połączono. Czekam na powitanie DSC.', flush=True)
            sock.settimeout(1)
            buf = b''
            start = last = poll = time.monotonic()
            while g == generation:
                now = time.monotonic()
                if not online and now - start > 10:
                    raise TimeoutError
                if online and now - last > 48:
                    raise TimeoutError
                if online and now - poll > 20:
                    with lock:
                        sock.sendall(frame('000'))
                        poll = now
                if damaged and now > resync_until:
                    # The lost frame may have been a state change, so ask the panel for all states again.
                    damaged = False
                    with lock:
                        resync_until = now + RESYNC_SECONDS
                        event('System', 'Odrzucono uszkodzoną ramkę TPI. Pobieram stany ponownie.')
                        sock.sendall(frame('001'))
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    raise ConnectionError
                buf += chunk
                if len(buf) > 16384:
                    raise ValueError
                while b'\n' in buf:
                    raw, buf = buf.split(b'\n', 1)
                    decoded = decode_frame(raw)
                    if decoded is None:
                        bad_frames += 1
                        if not online or bad_frames >= BAD_FRAME_LIMIT:
                            raise ValueError
                        damaged = True
                        continue
                    bad_frames = 0
                    c, d = decoded
                    last = time.monotonic()
                    with lock:
                        if g != generation:
                            return
                        if not online:
                            if c == '505' and d == '3' and not sent:
                                phase = 'Logowanie'
                                start = now
                                sent = True
                                sock.sendall(frame('005' + password))
                                password = ''
                            elif c == '505' and d == '1' and sent:
                                channel = sock
                                received = time.monotonic()
                                record_connected_session(received)
                                until = received + 10
                                renew_all()
                                state.update(sync=[], detail='')
                                trace.clear()
                                online = True
                                phase = 'Sesja TPI'
                                print('TPI: zalogowano. Pobieram stany.', flush=True)
                                sock.sendall(frame('001'))
                                state.update(status='Połączono', live=True, last=stamp())
                                event('System', 'Połączono • pobieranie stanów')
                            elif c == '505':
                                rejected = sent and d == '0'
                                raise PermissionError
                            else:
                                continue
                        else:
                            received = last
                            parse(c, d)
                            observe(c, d)
                        state['last'] = stamp()
    except Exception as e:
        with lock:
            if g != generation:
                return
            channel = None
            state['live'] = False
            check_disarm()
            check_bypass()
            for p, x in controls.items():
                x['pending'] = None
                if x['deadline']:
                    x['notice'] = 'P' + p + ' · Utrata sesji. Sprawdź wynik na klawiaturze.'
                    x['deadline'] = 0
            result = 'lost' if online else 'retry'
            if rejected:
                detail = 'EVL4 nie zaakceptował logowania. Sprawdź lokalne hasło i zrestartuj aplikację.'
                result = 'stop'
            elif sent and not online:
                detail = 'Brak potwierdzenia po wysłaniu hasła.'
            elif isinstance(e, ValueError):
                detail = 'Nieprawidłowe ramki DSC. Sprawdź protokół, port i okablowanie.'
            elif isinstance(e, TimeoutError):
                detail = {
                    'TCP': 'Brak odpowiedzi na próbę połączenia (7 s). Sprawdź adres, trasę i reguły sieci.',
                    'Powitanie TPI': 'TCP działa, ale brak powitania DSC 5053 (10 s). Sprawdź port i inne sesje TPI.',
                    'Sesja TPI': 'Brak odpowiedzi modułu przez 48 s po zalogowaniu.',
                }.get(phase, 'Brak odpowiedzi.')
            elif isinstance(e, ConnectionRefusedError):
                detail = 'Odmowa połączenia. Sprawdź port, dostępność TPI i innych klientów.'
            elif isinstance(e, ConnectionResetError):
                detail = 'Druga strona zresetowała połączenie.'
            elif isinstance(e, ConnectionError):
                detail = 'Połączenie zostało zamknięte. Sprawdź, czy inny klient nie zajmuje TPI.'
            elif isinstance(e, PermissionError) and phase == 'Powitanie TPI':
                detail = 'Nieoczekiwany status logowania DSC.'
            elif isinstance(e, OSError):
                detail = {
                    errno.ENETUNREACH: 'Sieć nieosiągalna.',
                    errno.EHOSTUNREACH: 'Host nieosiągalny.',
                    errno.EACCES: 'System odmówił połączenia.',
                }.get(e.errno, 'Błąd systemowy: ' + str(e.errno))
            else:
                detail = 'Błąd aplikacji: ' + type(e).__name__
            msg = phase + ': ' + detail
            state.update(live=False, status=msg)
            event('System', msg)
            print(msg, flush=True)
            return result


class Web(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, code=200, download=False):
        page = isinstance(obj, bytes)
        b = obj if page else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', ('text/html' if page else 'application/json') + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header(
            'Content-Security-Policy',
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'",
        )
        self.send_header('Content-Length', str(len(b)))
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="dsc-direct-diagnostics.json"')
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        self.close_connection = True
        action = ACTIONS.get(self.path)
        try:
            req = read_json(self)
        except (ValueError, OSError):
            req = None
        if (
            not self.valid()
            or not action
            or self.headers.get('X-Panel') != '1'
            or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'
        ):
            return self.reply({}, 403)
        if not feature(action[0]):
            return self.reply({'message': 'Funkcja wyłączona w opcjach DSC Direct.'}, 403)
        if req is None:
            return self.reply({}, 400)
        status, msg = action[1](req)
        return self.reply({'message': msg}, status)

    def valid(self):
        return self.client_address[0] == SUPERVISOR

    def do_GET(self):
        if not self.valid():
            return self.reply({}, 403)
        if self.path == '/':
            return self.reply(Path(__file__).with_name('DSC.html').read_bytes())
        if self.path == '/state' and self.headers.get('X-Panel') == '1':
            with lock:
                data = json.loads(json.dumps(state))
                data.update(control_snapshot())
                data.update(
                    trace=list(trace),
                    diag=settings.get('diagnostics') is True,
                    live=session_live(),
                    data_fresh=data_is_fresh(),
                    ui=panel_ui(),
                    accounts=accounts(),
                    addon_version=ADDON_VERSION,
                )
                data['z'] = {k: data['z'].get(k, {}) for k in state['seen']}
            return self.reply(data)
        if self.path == '/diagnostics' and self.headers.get('X-Panel') == '1':
            with lock:
                data = diagnostic_info()
            return self.reply(data, download=True)
        self.reply({}, 404)


if __name__ == '__main__':
    if not re.fullmatch('[A-Za-z0-9_-]{32,128}', key):
        raise SystemExit('Ustaw bridge_key: 32–128 losowych znaków A-Z a-z 0-9 _ -')
    print('DSC Direct | Host mostka:', socket.gethostname(), flush=True)
    os.umask(0o077)
    if os.getuid() == 0:
        Path('/data/dsc').mkdir(exist_ok=True)
        os.chown('/data/dsc', 65534, 65534)
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
    bridge = ThreadingHTTPServer(('0.0.0.0', 8100), Bridge)
    threading.Thread(target=bridge.serve_forever, daemon=True).start()
    with ThreadingHTTPServer(('0.0.0.0', 8099), Web) as server:
        threading.Thread(target=worker, args=(settings,), daemon=True).start()
        server.serve_forever()
