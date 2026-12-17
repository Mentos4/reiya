#!/usr/bin/env python3
"""
REI REJOIN Core Global - Terminal / Termux Edition
Single standalone CLI script combining all core functions of REI REJOIN Roblox Account Manager:
- VPhone & Emulator App discovery (su shell execution, dumpsys, pm, cmd, ps, direct name input)
- ROBLOX & CLONE APPS ONLY (Displays exclusively Roblox apps & Roblox clones: com.roblox.client, free.nokaA, Delta, etc.)
- DIRECT MULTI-PACKAGE SELECTION (Typing 1,2 directly sets selected packages to #1 and #2)
- Direct Game Launching via Place ID or Private Server Link
- Exact Match REI REJOIN ASCII Dashboard UI (2-line REI REJOIN block logo + clean settings & live stats table)
- Home Page Rejoin (re-sends the game link to the running app; never force-stops Roblox)
- Direct ActivityProtocolLaunch Component Invocation (Bypasses Home screen to connect directly into game place)
- Instant Home Page & App Exit Re-launch (Triggers immediate rejoin if app is closed or on Home Page)
- Complete Terminal Screen Buffer Flush (os.system('clear') prevents duplicate terminal headers)
- Multi-Window dumpsys inspection (Accurately checks RobloxActivity across side-by-side windows even when Termux is focused)
- System monitoring (CPU, RAM, Uptime, Screenshots)
- Discord Webhook reporting with screenshot attachments
- Automatic Rejoin loop (Retry, Cooldown, Sequential, Cache clear)
- Autoexecute script management
"""

import os
import sys
import time
import json
import re
import argparse
import subprocess
import threading
import shutil
import shlex
import urllib.request
import urllib.error
import urllib.parse
import select
import base64
import copy
import sqlite3

_builtin_print = print
def print(*args, **kwargs):
    """Shadow the builtin everywhere in this module: on a pty that doesn't translate
    '\\n' to CRLF (the same root cause documented for render_live_dashboard's out()),
    plain print() only moves the cursor down a row without returning it to column 0,
    producing the exact staircase/overlap seen in the plain CLI menu (not just the
    live dashboard, which already had its own out()/CRLF fix). Explicit '\\r\\n' makes
    every print() in the script immune to that, menu included. Callers that already
    pass their own end= (one site: a bare ANSI clear-screen sequence) are untouched."""
    kwargs.setdefault('end', '\r\n')
    _builtin_print(*args, **kwargs)

# Script version & timestamp
BUILD_VERSION = "v6.9.89-REI-REJOIN"
BUILD_TIME = "2026-12-17 15:30:00 UTC"
CACHE_CLEAR_INTERVAL_SECONDS = 5 * 60 * 60
CLONE_LAUNCH_DELAY_SECONDS = 5
DASHBOARD_INPUT_GRACE_SECONDS = 1.5

# ==============================================================================
# DEFAULT PRESETS & CONFIGURATION
# ==============================================================================

PRESET_GAMES = [
    ('The Forge',          '76558904092080'),
    ('Anime Origin',       '129932912185311'),
    ('Anime Expedition',   '84515722934860'),
    ('Run a Restaurant',   '77843161404023'),
    ('World Zero',         '2727067538'),
    ('Blue Heater 2',         '16893821047'),
    ('Grow a Garden 2',       '126884695'),
    ('Steal an Egg',          '107778070777162'),
    ('Anime Astral Simulator','102072869879193'),
    ('Anime Dice',             '113290951185459'),
    ('Ride a Pet',             '124216119978534'),
    ('Slayer 2',             '16205713724'),
    ('Pet Simulator',        '8737899170'),
]

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'config.json')

DEFAULT_CONFIG = {
    'offline_wait': 15,
    'retry_count': 3,
    'retry_delay': 30,
    'check_interval': 10,
    'activity_check_interval': 30,
    'dashboard_refresh_interval': 2,
    'app_ram_refresh_interval': 30,
    'launch_wait': CLONE_LAUNCH_DELAY_SECONDS,
    'launch_grace': 25,
    'rejoin_cooldown': 10,
    'sequential_join': True,
    'clear_cache': False,
    'auto_cache_clear_enabled': False,  # cache only, every five hours while Auto Rejoin runs
    'webhook_enabled': False,
    'selected_packages': [],
    'game_method': 'all',
    'game_id': '',
    'game_name': '',
    'package_games': {},
    'package_game_names': {},
    'package_account_names': {},
    'webhook_url': '',
    'webhook_interval': 60,
    'autoexecute_path': '/sdcard/Delta/Autoexecute',
    'home_rejoin_enabled': True,
    'force_landscape': True,  # landscape while a selected clone runs; original rotation restored when none do (needs root)
    'rotation_backup': None,  # {'accel': .., 'user': ..} saved before forcing, so a crash can still be undone
    'auto_sort': True,  # open each Noka clone window in its own small top-right slot (set before it starts)
    # Grace period before a running package stuck on 'Unknown' is force-stopped and
    # relaunched. 0 = rejoin on the first Unknown reading (Home Rejoin turns it off).
    'unknown_stall_seconds': 0,
    'dashboard_width': 40,  # live dashboard table width in columns; user-tunable via Option 6.4
    # Option 13 account-import file. Termux's own home dir needs no storage permission at
    # all; /storage/emulated/0 does, and only works after `termux-setup-storage` has been
    # run once (it needs the ~/storage/shared symlink — scoped storage blocks a bare path
    # read even with the permission granted).
    'login_cookies_path': os.path.join(os.path.expanduser('~'), 'login_cookies.txt'),
    'maintenance_interval_hours': 3,  # 0 = disabled; Option 5 -- periodic system cache drop + clone restart
    # Graphics FastFlags (Option 5): written into each clone's own ClientAppSettings.json
    # before every cold launch, to cut Roblox's own graphics memory/CPU use per clone. A
    # single hardcoded preset per level -- not individually configurable -- see
    # GRAPHICS_PRESETS / build_fastflags() for the exact flags and confidence notes.
    # Default is 'Lowest' (not 'Off'): applied automatically on every cold launch with no
    # Option 5 configuration needed, so a fresh install actually gets the RAM/CPU savings.
    'graphics_preset': 'Lowest',  # Off / Lowest / Low / Medium / High
    'mute_sound': True,  # turn off Roblox in-game sound (GlobalBasicSettings_13.xml + LOWGFX_LUA)
    'ff_custom': {},  # raw FastFlag key/value passthrough -- same role as "Your own FastFlags" in PC bootstrapper apps
}

# Global config state
config = copy.deepcopy(DEFAULT_CONFIG)

PKG_RE = re.compile(r'[A-Za-z0-9._]+')

def valid_pkg(package):
    return bool(PKG_RE.fullmatch(str(package or '')))

_CONFIG_RANGES = {
    'check_interval': (1.0, 300.0),
    'activity_check_interval': (5.0, 600.0),
    'dashboard_refresh_interval': (0.5, 60.0),
    'app_ram_refresh_interval': (10.0, 3600.0),
    'launch_wait': (0.0, 300.0),
    'launch_grace': (5.0, 300.0),
    'offline_wait': (0.0, 300.0),
    'retry_delay': (1.0, 3600.0),
    'rejoin_cooldown': (1.0, 3600.0),
    'webhook_interval': (10.0, 86400.0),
    'dashboard_width': (30, 300),
    'retry_count': (1, 100),
    'unknown_stall_seconds': (0.0, 3600.0),
    'maintenance_interval_hours': (0, 168),
}

def validate_config(values):
    """Return a normalized config while retaining forward-compatible keys."""
    clean = copy.deepcopy(DEFAULT_CONFIG)
    if isinstance(values, dict):
        clean.update(values)

    for key, (minimum, maximum) in _CONFIG_RANGES.items():
        default = DEFAULT_CONFIG[key]
        try:
            number = float(clean.get(key, default))
            number = max(minimum, min(maximum, number))
            clean[key] = int(number) if isinstance(default, int) and not isinstance(default, bool) else number
        except (TypeError, ValueError):
            clean[key] = default

    value = clean.get('selected_packages')
    if not isinstance(value, list):
        value = []
    clean['selected_packages'] = list(dict.fromkeys(str(pkg) for pkg in value if valid_pkg(pkg)))

    for key in ('package_games', 'package_game_names', 'package_account_names'):
        if not isinstance(clean.get(key), dict):
            clean[key] = {}

    if clean.get('game_method') not in ('all', 'each'):
        clean['game_method'] = 'all'

    if clean.get('graphics_preset') not in ('Off', 'Lowest', 'Low', 'Medium', 'High'):
        clean['graphics_preset'] = 'Lowest'
    if not isinstance(clean.get('ff_custom'), dict):
        clean['ff_custom'] = {}
    # v6.9.72 shipped individually-configurable FastFlag toggles; v6.9.74 replaced them
    # with one hardcoded preset per level (explicit user request) -- drop the retired keys.
    # v6.9.76: removed the RAM-limit trim-memory hint entirely (explicit user request) --
    # drop the retired key from configs saved before this change.
    for retired in ('fastflags_enabled', 'ff_disable_post_effects', 'ff_texture_quality', 'ff_force_min_graphics', 'ff_graphics_engine', 'ram_limit_mb'):
        clean.pop(retired, None)

    # v6.8.96 shipped a 90s wait as the Unknown-rejoin default; v6.8.97 rejoins
    # immediately instead, so drop the old default that got written to disk.
    if clean.get('unknown_stall_seconds') == 90:
        clean['unknown_stall_seconds'] = 0
    clean['auto_cache_clear_enabled'] = clean.get('auto_cache_clear_enabled') is True
    clean['sequential_join'] = True  # stagger dispatches; game status does not gate the next app
    clean['launch_wait'] = CLONE_LAUNCH_DELAY_SECONDS  # migrate the retired timed/ingame-gated settings
    clean.pop('rejoin_interval', None)  # retired legacy field
    clean.pop('ram_refresh_interval', None)  # retired 30-second system RAM cache
    clean.pop('system_ram_refresh_interval', None)  # live dumpsys sampling has no cache
    return clean

_CONFIG_LOCK = threading.RLock()

def load_config():
    global config
    with _CONFIG_LOCK:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        saved = {}
        for candidate in (CONFIG_FILE, CONFIG_FILE + '.bak'):
            if not os.path.exists(candidate):
                continue
            try:
                with open(candidate, 'r', encoding='utf-8') as f:
                    saved = json.load(f)
                break
            except Exception as e:
                print(f"[!] Warning loading config from {candidate}: {e}")
        config = validate_config(saved)
        return config

def save_config(cfg=None):
    global config
    with _CONFIG_LOCK:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        target_cfg = validate_config(config if cfg is None else cfg)
        if cfg is None or cfg is config:
            config = target_cfg
        else:
            cfg.clear()
            cfg.update(target_cfg)
        temp_path = CONFIG_FILE + '.tmp'
        backup_path = CONFIG_FILE + '.bak'
        try:
            with open(temp_path, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(target_cfg, f, indent=2, default=str)
                f.write('\n')
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(CONFIG_FILE):
                shutil.copy2(CONFIG_FILE, backup_path)
            os.replace(temp_path, CONFIG_FILE)
        finally:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

# ==============================================================================
# 1. ORIENTATION, APP LAUNCHER, WINDOW TILING & PACKAGE MANAGEMENT
# ==============================================================================

def run_cmd(cmd, timeout=5, input_text=None):
    """Thin subprocess.run(shell=True, timeout=N) wrapper, kept deliberately
    simple. Two earlier attempts at making this "smarter" — start_new_session
    (setsid) and then process_group=0 — each broke su in a different way on
    real devices (setsid detached the controlling terminal/session that su
    needs to grant root; process_group=0 then caused the dashboard to hang
    before its first frame). Both were chasing a minor problem (orphaned
    grandchild processes on the rare timeout) by risking a much worse one
    (su silently failing, or the whole UI stalling). Plain subprocess.run is
    what reliably worked before any of that, so that's what this stays as —
    do not reintroduce process-group/session tricks here without testing
    directly against a real su binary first."""
    # This cloud-phone build exposes root as vu; Termux's su wrapper has no
    # backing su binary. Preserve the same shell payload on that native root API.
    if cmd.startswith('su -c ') and os.access('/system/bin/vu', os.X_OK):
        cmd = '/system/bin/vu -c ' + cmd[len('su -c '):]
    try:
        res = subprocess.run(
            cmd, shell=True, input=input_text,
            capture_output=True, text=True, timeout=timeout,
        )
        return res
    except subprocess.TimeoutExpired as exc:
        def text_output(value):
            return value.decode(errors='replace') if isinstance(value, bytes) else (value or '')
        return subprocess.CompletedProcess(cmd, -1, text_output(exc.stdout), text_output(exc.stderr))
    except Exception:
        return subprocess.CompletedProcess(cmd, -1, '', '')

def check_su_works():
    out = run_cmd("su -c 'id'", timeout=2).stdout
    return 'uid=0' in out or 'root' in out.lower()

_rotation_applied_at = 0.0

def _get_rotation_setting(name):
    out = (run_cmd(f"su -c 'settings get system {name}'", timeout=3).stdout or '').strip()
    return out if out.lstrip('-').isdigit() else None

def force_landscape(force=False):
    """Keep the screen in landscape while clones run. Killing or restarting a clone resets the
    phone's rotation, so the real setting is re-read and re-applied whenever it is not
    landscape (rechecked at most every 10s unless force=True, which launches use). The user's
    own settings are saved first (also in the config file) so restore_rotation() can put them
    back exactly. Needs root."""
    global _rotation_applied_at
    now = time.time()
    if not force and now - _rotation_applied_at < 10:
        return
    _rotation_applied_at = now
    accel, user = _get_rotation_setting('accelerometer_rotation'), _get_rotation_setting('user_rotation')
    if accel is None or user is None:
        return  # no root / unreadable: change nothing rather than lose the original values
    landscape = (accel == '0' and user == '1')
    if not config.get('rotation_backup') and not landscape:
        config['rotation_backup'] = {'accel': accel, 'user': user}
        save_config()
    if landscape:
        return
    run_cmd("su -c 'settings put system accelerometer_rotation 0; settings put system user_rotation 1'", timeout=4)
    time.sleep(1.5)  # a window that starts mid-rotation is clamped to the portrait width

_hold_until = 0.0
_hold_thread = None
_hold_stop = threading.Event()
_hold_lock = threading.Lock()

def stop_hold_landscape():
    """Cancel any active hold_landscape() loop so restore_rotation() is not overwritten."""
    global _hold_until
    with _hold_lock:
        _hold_until = 0.0
        _hold_stop.set()
        thread = _hold_thread
    if thread and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=3)

def hold_landscape(seconds=20):
    """Right after a launch the phone can flip to portrait for a moment (a restart resets the
    rotation setting), and a flip makes the clone's floating window clamp to the portrait width
    and overwrite its saved slot. Re-assert landscape in short root shell bursts (5 checks per
    su fork instead of 1 fork per 0.2s) and allow cancellation via stop_hold_landscape()."""
    global _hold_until, _hold_thread
    with _hold_lock:
        _hold_stop.clear()
        _hold_until = max(_hold_until, time.time() + seconds)
        if _hold_thread and _hold_thread.is_alive():
            return
        burst_cmd = (
            "su -c 'i=0; while [ $i -lt 5 ]; do "
            "[ \"$(settings get system user_rotation)\" != \"1\" ] && "
            "settings put system accelerometer_rotation 0 && settings put system user_rotation 1; "
            "i=$((i+1)); [ $i -lt 5 ] && (sleep 0.4 2>/dev/null || sleep 1); done'"
        )
        def work():
            while not _hold_stop.is_set() and time.time() < _hold_until:
                run_cmd(burst_cmd, timeout=5)
                if _hold_stop.wait(0.2):
                    break
        _hold_thread = threading.Thread(target=work, daemon=True)
        _hold_thread.start()

def restore_rotation():
    """Put the rotation settings back to what they were before force_landscape()."""
    global _rotation_applied_at
    stop_hold_landscape()
    backup = config.get('rotation_backup')
    if not backup:
        return
    accel, user = str(backup.get('accel', '')), str(backup.get('user', ''))
    if accel.lstrip('-').isdigit() and user.lstrip('-').isdigit():
        run_cmd(f"su -c 'settings put system accelerometer_rotation {accel}; settings put system user_rotation {user}'", timeout=4)
    config['rotation_backup'] = None
    _rotation_applied_at = 0.0
    save_config()

def clear_terminal_screen():
    """Clear terminal screen completely preventing duplicate overlapping headers."""
    try:
        os.system('clear' if os.name == 'posix' else 'cls')
    except Exception:
        print("[H[2J[3J", end="")

def prompt(text=''):
    """input() that first discards stray keystrokes. Some Android terminals / cloud-phone
    viewers send Enter twice (CR then LF); the second one would answer the NEXT prompt
    with an empty line, so flush, give a late one time to land, and flush again."""
    try:
        if os.name == 'posix' and sys.stdin.isatty():
            import termios
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
            time.sleep(0.25)
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        pass
    return input(text)

def _parse_pm_lines(text):
    return {line.strip()[8:].strip() for line in (text or '').splitlines() if line.strip().startswith('package:')}

def get_installed_packages():
    """Discover installed packages. Tries cheap strategies first and stops at
    the first one that yields results, so only one or two shells are forked."""
    packages = set()

    # Strategies 1-3: package listings (root first, then plain shell)
    for cmd in ("su -c 'pm list packages'", 'pm list packages -3', 'pm list packages',
                'cmd package list packages', '/system/bin/pm list packages'):
        packages |= _parse_pm_lines(run_cmd(cmd, timeout=5).stdout)
        if packages:
            break

    # Strategy 4: dumpsys package dump
    if not packages:
        out = run_cmd("su -c 'dumpsys package packages'", timeout=5).stdout
        packages |= set(re.findall(r'Package \[([^\]]+)\]', out))

    # Strategy 5: app data dirs and running process names
    if not packages:
        for line in run_cmd("su -c 'ls /data/data'", timeout=5).stdout.splitlines():
            pkg = line.strip()
            if pkg and '.' in pkg and not pkg.startswith('/'):
                packages.add(pkg)
        for line in run_cmd('ps -A', timeout=5).stdout.splitlines():
            parts = line.split()
            name = parts[-1] if parts else ''
            if '.' in name and not name.startswith(('[', '/')):
                packages.add(name)

    # Strategy 6: hard fallback when the package scanner is completely blocked
    if not packages:
        for known in ('com.roblox.client', 'free.nokaA', 'free.nokaB', 'free.nokaC', 'com.delta.client'):
            if "versionName=" in run_cmd(f"dumpsys package {known}", timeout=2).stdout:
                packages.add(known)

    return sorted(packages)

_ROBLOX_KEYWORDS = (
    'roblox', 'noka', 'blox', 'delta', 'arceus', 'executor',
    'codex', 'fluxus', 'trigon', 'vegas', 'hydrogen', 'evon', 'krnl',
)
_roblox_pkg_cache = (0.0, [])
_seen_roblox_pkgs = set()

def get_launcher_roblox_packages():
    """Packages whose launcher activity is a Roblox class (com.roblox.client.*): every clone
    keeps that class even when the package name has no Roblox keyword. Needs root; else empty."""
    out = run_cmd("su -c 'cmd package query-activities --brief -a android.intent.action.MAIN "
                  "-c android.intent.category.LAUNCHER'", timeout=6).stdout or ''
    return set(re.findall(r'(?m)^\s*([A-Za-z0-9._]+)/com\.roblox\.client\.', out))
ROBLOX_PKG_CACHE_TTL = 30  # seconds; full package scans fork several shells

def get_roblox_packages(force=False):
    """Installed Roblox apps, clones and executors plus any saved selection.
    Cached briefly because callers poll it and each scan spawns shells."""
    global _roblox_pkg_cache
    now = time.time()
    if not force and _roblox_pkg_cache[1] and now - _roblox_pkg_cache[0] < ROBLOX_PKG_CACHE_TTL:
        return list(_roblox_pkg_cache[1])
    found = {p for p in get_installed_packages() if any(k in p.lower() for k in _ROBLOX_KEYWORDS)}
    found.update(get_launcher_roblox_packages())  # clones whose name has no Roblox keyword
    found.update(_seen_roblox_pkgs)               # a slow/partial scan must not drop known clones
    found.update(config.get('selected_packages', []))
    _seen_roblox_pkgs.update(p for p in found if valid_pkg(p))
    _roblox_pkg_cache = (now, sorted(found))
    return list(_roblox_pkg_cache[1])

def get_target_packages(cfg):
    """Only explicitly selected packages may be launched or monitored."""
    return list(dict.fromkeys(p for p in cfg.get('selected_packages', []) if valid_pkg(p)))

def get_running_packages(packages):
    """Live packages via one su call, or None if the probe itself failed.

    None (timeout / su error) must never be read as "nothing is running": on a
    loaded phone that would relaunch every healthy game.
    """
    packages = [p for p in packages if valid_pkg(p)]
    if not packages:
        return set()
    cmd = f"su -c 'for p in {' '.join(packages)}; do if pidof \"$p\" >/dev/null; then echo \"$p\"; fi; done'"
    res = run_cmd(cmd, timeout=6)
    return set(res.stdout.split()) if res.returncode == 0 else None

def get_active_package_tasks(packages):
    """Return packages that still own a live Activity, or None when the dump is unavailable.

    A clone may keep a cached process after its window closes, so pidof alone
    cannot prove there is still a game window to monitor. `dumpsys activity
    top` is NOT used: it omits freeform/split-screen clone windows, which made
    healthy games look closed. `dumpsys activity activities` lists every live
    ActivityRecord ("Run #n: ActivityRecord{... pkg/Activity ...}") and drops
    the record as soon as the window is closed. Missing records are cross-checked
    against WindowManager; failed secondary probes return unknown, not closed.
    """
    if not packages:
        return set()
    res = run_cmd("su -c 'dumpsys activity activities'", timeout=8)
    output = res.stdout or ''
    if res.returncode != 0 or 'ACTIVITY MANAGER ACTIVITIES' not in output:
        return None
    active = set(re.findall(r'Run #\d+: ActivityRecord\{\S+ u\d+ ([A-Za-z0-9._]+)/', output))
    active.intersection_update(packages)
    if active.issuperset(packages):
        return active
    # A missing ActivityRecord is not proof that a clone closed. Android builds
    # expose freeform/background activities differently, and dumps can be partial.
    # Cross-check actual Window records before counting a missing-window sample.
    # Do not use mCurrentFocus: only one of several healthy clones owns focus.
    window_res = run_cmd("su -c 'dumpsys window windows'", timeout=8)
    window_output = window_res.stdout or ''
    if window_res.returncode != 0 or 'WINDOW MANAGER WINDOWS' not in window_output:
        return None
    window_packages = set(re.findall(
        r'(?m)^\s*Window #\d+ Window\{\S+ u\d+ ([A-Za-z0-9._]+)/', window_output))
    return active.union(window_packages.intersection(packages))

_screen_size_cache = None  # physical resolution never changes mid-session (see below); cache like _title_bar_px

def get_screen_size():
    """Screen (width, height), always landscape. `wm size` fails for the Termux user on
    some devices, so ask through su first and only then fall back to a plain call.

    Cached after the first successful read: `window_slot_ok()`/`package_slot()` each call
    this, and together they run every WINDOW_CHECK (5s) for every running clone for the
    whole length of a farming session -- that's an `su` shell fork every few seconds,
    forever, for a value that is physically constant (a cloud phone's resolution doesn't
    change at runtime, and the max/min normalization below already absorbs any rotation
    flip). A failed probe (falling through to the 1280x720 fallback) is never cached, so a
    transient `su` hiccup can't freeze in a wrong value for the rest of the run."""
    global _screen_size_cache
    if _screen_size_cache:
        return _screen_size_cache
    for cmd in ("su -c 'wm size'", 'wm size'):
        # `wm size` prints physical first and active override second. Cloud
        # phones commonly use an override, so the last size is the live one.
        matches = re.findall(r'(\d+)x(\d+)', run_cmd(cmd, timeout=3).stdout or '')
        if matches:
            w, h = (int(value) for value in matches[-1])
            _screen_size_cache = (max(w, h), min(w, h))
            return _screen_size_cache
    return 1280, 720

def _build_launch_urls(game_id):
    """Return (roblox:// url, web url) for a place ID / game link / private server link, or None."""
    game_id = str(game_id).strip() or '2753915549'
    link_code = None
    if game_id.startswith('http'):
        parsed = urllib.parse.urlparse(game_id)
        host = (parsed.hostname or '').lower()
        if parsed.scheme not in ('http', 'https') or not (host == 'roblox.com' or host.endswith('.roblox.com')):
            return None
        if parsed.path.rstrip('/') in ('/share', '/share-links'):
            # A share code is NOT a place ID or a legacy privateServerLinkCode.
            # Keep it intact; Roblox resolves it to the private server in-app.
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            codes, types = query.get('code', []), query.get('type', [])
            if (len(codes) != 1 or types != ['Server']
                    or not re.fullmatch(r'[A-Za-z0-9_-]+', codes[0])):
                return None
            share_query = urllib.parse.urlencode({'code': codes[0], 'type': 'Server'})
            return (f'roblox://navigation/share_links?{share_query}',
                    f'https://www.roblox.com/share?{share_query}')
        match = re.search(r'/games/(\d+)', parsed.path)
        if not match:
            return None
        place_id = match.group(1)
        ps_match = re.search(r'privateServerLinkCode=([^&]+)', game_id)
        if ps_match:
            link_code = urllib.parse.unquote(ps_match.group(1))
    elif '?privateServerLinkCode=' in game_id:
        head, tail = game_id.split('?privateServerLinkCode=', 1)
        place_match = re.search(r'(?:/games/)?(\d+)', head)
        place_id = place_match.group(1) if place_match else ''
        link_code = tail.split('&', 1)[0]
    elif game_id.isdigit():
        place_id = game_id
    else:
        return None

    if not place_id or (link_code is not None and not re.fullmatch(r'[A-Za-z0-9_-]+', link_code)):
        return None
    if link_code:
        return (f'roblox://placeId={place_id}&linkCode={link_code}',
                f'https://www.roblox.com/games/{place_id}?privateServerLinkCode={link_code}')
    return f'roblox://placeId={place_id}', f'https://www.roblox.com/games/{place_id}'

# ------------------------------------------------------------------------------
# Window placement. Noka clones draw their own floating window and read its saved
# position from App Cloner prefs ONLY when the process starts. So a window is placed by
# writing its slot into those prefs just before a cold launch: no dragging, no resizing
# of running windows, no gestures.
# ------------------------------------------------------------------------------
STATUS_BAR_H = 48
TITLE_BAR_DP = 48            # Noka's title bar above the game surface, in dp
CORNER_WIDTH_FRAC = 0.35     # largest slot width as a fraction of the screen width
CORNER_ASPECT = 0.7          # game surface height / width
MIN_WIDTH_FRAC = 0.12
# Launch dispatches must never overlap.
_APP_CONTROL_LOCK = threading.RLock()
_title_bar_px = None

def get_title_bar_height():
    """Title bar height in px (48dp scales with the phone's density; measured 102px at 340dpi)."""
    global _title_bar_px
    if _title_bar_px is None:
        found = re.findall(r'density:\s*(\d+)', run_cmd("su -c 'wm density'", timeout=3).stdout or '')
        _title_bar_px = round(TITLE_BAR_DP * int(found[-1]) / 160) if found else 102
    return _title_bar_px

def window_slots(count, width, height, title_h):
    """Game-surface rects (x, y, w, h), one per window. Placement order (explicit user
    request): window 1 bottom-right, window 2 top-right (same column), window 3 the
    bottom of the next column to its left ("bottom-center"), window 4 the top of that
    column ("top-center"), and so on leftward column by column, bottom slot before top
    slot in each. The slot size starts at CORNER_WIDTH_FRAC of the screen and shrinks
    (adding more rows/columns) until all `count` windows fit without overlapping each
    other or leaving the screen."""
    usable = height - STATUS_BAR_H
    frac = CORNER_WIDTH_FRAC
    while True:
        w = int(width * frac)
        h = int(w * CORNER_ASPECT)
        cell_h = h + title_h
        rows, cols = usable // cell_h, width // w
        if (rows >= 1 and cols >= 1 and rows * cols >= count) or frac <= MIN_WIDTH_FRAC:
            break
        frac -= 0.02
    cols, rows = max(1, cols), max(1, rows)
    slots = []
    for i in range(count):
        col, row_in_col = divmod(i, rows)
        col = min(col, cols - 1)  # clamp instead of running off the left edge if MIN_WIDTH_FRAC still couldn't fit everyone
        x = max(0, width - (col + 1) * w)
        y = STATUS_BAR_H + (rows - 1 - row_in_col) * cell_h + title_h  # row_in_col 0 = bottom of this column
        slots.append((x, y, w, h))
    return slots

def set_window_prefs(package, rect):
    """Write the grid cell into the clone's App Cloner floating-window prefs (left/top/right/
    bottom of the game surface). A window STARTED afterwards opens exactly there, so a fresh
    launch needs no dragging at all. A running app keeps its in-memory position and ignores
    the edit until its next start."""
    if not valid_pkg(package):
        return False
    path = f"/data/data/{package}/shared_prefs/{package}_preferences.xml"
    xml = run_cmd(f"su -c 'cat {path}'", timeout=5).stdout or ''
    if 'app_cloner_current_window_left' not in xml:
        return False  # not an App Cloner floating clone (e.g. com.roblox.client)
    x, y, w, h = rect
    for side, value in (('left', x), ('top', y), ('right', x + w), ('bottom', y + h)):
        xml = re.sub(rf'(app_cloner_current_window_{side}" value=")\d+', rf'\g<1>{value}', xml)
    # Overwrite in place (echo | base64 -d >) so the file keeps the app's owner/permissions.
    # Never rely on stdin piping through `su`/`vu`: `/system/bin/vu` does not forward stdin.
    payload = base64.b64encode(xml.encode('utf-8')).decode('ascii')
    if run_cmd(f"su -c 'echo {payload} | base64 -d > {path}'", timeout=6).returncode != 0:
        return False
    written = run_cmd(f"su -c 'cat {path}'", timeout=5).stdout or ''
    return all(f'app_cloner_current_window_{side}" value="{value}"' in written
               for side, value in (('left', x), ('top', y), ('right', x + w), ('bottom', y + h)))

def package_slot(package, packages):
    """(x, y, w, h) slot for `package` (its position in `packages`) on the current screen."""
    width, height = get_screen_size()
    return window_slots(len(packages), width, height, get_title_bar_height())[packages.index(package)]

def place_package(package, packages):
    """Write `package`'s slot so its next cold start opens there."""
    return set_window_prefs(package, package_slot(package, packages))

def place_packages(packages):
    """Write every package's slot. Returns {package: written_ok}."""
    return {pkg: place_package(pkg, packages) for pkg in packages}

# v6.9.81: Roblox only applies a locally-set FastFlag whose name is on its own SIGNED
# allowlist. Confirmed on a live free.nokaA (2.749) by reading the flag variables out of the
# running process: the loader prints the file (`LoadClientSettingsFromLocal`), then its parser
# keeps only the names found in the file's `DFStringAllowedPublicFlags` blob -- base64 JSON of
# {"Signature": <Ed25519, hex>, "Allowed": [...]}. A plain flat file has no blob, so EVERY flag
# was silently dropped. With Roblox's own blob included, the allowed flags take effect. The
# blob cannot be edited (it is signed), so a flag not on the list cannot be applied at all --
# that includes the FPS cap, texture mip skipping, shadow, post-FX, blur and mesh cache flags
# the earlier presets carried. Do not add flags outside FLAG_ALLOWED to a preset.
# One hardcoded FastFlag bundle per level -- NOT individually configurable (explicit user
# request: pick a preset, not a pile of toggles). 'Off' writes nothing. 'Lowest' is tuned for
# an AFK/farming clone sitting in the background, not for actively playing.
# (The two TextureQuality flags are allowed but 2.749 has no such variable; harmless.)
GRAPHICS_PRESETS = {
    'Off': {},
    'Lowest': {
        # Signed-allowlist flags (applied on all Roblox builds):
        'DFIntDebugFRMQualityLevelOverride': '1',                       # quality slider, 1 (lowest) .. 21 (highest)
        'FIntDebugForceMSAASamples': '0',                               # no anti-aliasing
        'DFFlagDisableDPIScale': 'True',                                # render at 1x native scale instead of high-DPI scaling
        'DFFlagTextureQualityOverrideEnabled': 'True',
        'DFIntTextureQualityOverride': '0',                             # 0=Lowest, 1=Low, 2=Med, 3=High
        'FIntFRMMaxGrassDistance': '0',                                 # remove grass
        'FIntFRMMinGrassDistance': '0',
        'FIntGrassMovementReducedMotionFactor': '0',                    # disable grass wind-sway motion
        'DFIntCSGLevelOfDetailSwitchingDistance': '0',                  # force lowest-poly CSG 3D models at all distances
        'DFIntCSGLevelOfDetailSwitchingDistanceL12': '0',
        'DFIntCSGLevelOfDetailSwitchingDistanceL23': '0',
        'DFIntCSGLevelOfDetailSwitchingDistanceL34': '0',
        'DFFlagDebugPauseVoxelizer': 'True',                            # stop lighting voxel updates
        'FFlagDebugSkyGray': 'True',                                    # flat gray sky
        # Extended FPS optimization flags (applied on builds/clones without strict allowlist filtering):
        'FFlagDisablePostFx': 'True',                                   # disable bloom, blur, sunrays, color correction, DOF
        'FIntRenderShadowIntensity': '0',                               # disable shadows
        'FIntRenderShadowmapBias': '0',
        'DFFlagDebugRenderForceTechnologyVoxel': 'True',                # force lightest Voxel lighting engine
        'FFlagDebugForceFutureIsBrightPhase2': 'False',
        'FFlagDebugForceFutureIsBrightPhase3': 'False',
        'FIntRenderLocalLightUpdatesMax': '0',                          # stop dynamic local light updates
        'FIntRenderLocalLightUpdatesMin': '0',
        'FIntRenderLocalLightFadeInMs': '0',
        'FIntDebugTextureManagerSkipMips': '8',                         # skip high-res texture mipmaps (huge VRAM/GPU savings)
        'DFIntTextureCompositorActiveJobs': '1',                        # minimize texture compositor threads
        'FIntRenderGrassDetailStrands': '0',                            # zero grass detail strands
        'FFlagGlobalWindRendering': 'False',                            # disable global wind rendering
        'FFlagGlobalWindActivated': 'False',
        'FFlagFastGPULightCulling3': 'True',                            # faster GPU light culling
        'DFIntCullFactorPixelThresholdMainViewHighQuality': '10000',    # aggressive small-object culling
        'DFIntCullFactorPixelThresholdMainViewLowQuality': '10000',
        'DFIntCullFactorPixelThresholdShadowMapHighQuality': '10000',
        'DFIntCullFactorPixelThresholdShadowMapLowQuality': '10000',
        'FIntTerrainArraySliceSize': '4',                               # smaller terrain update slices
        'DFFlagEnableSoundPreloading': 'False',                         # skip preloading unused audio/meshes/textures
        'DFFlagEnableMeshPreloading2': 'False',
        'DFFlagEnableTexturePreloading': 'False',
        'DFIntNumAssetsMaxToPreload': '0',
    },
    'Low': {
        'DFIntDebugFRMQualityLevelOverride': '4',
        'FIntDebugForceMSAASamples': '0',
        'DFFlagDisableDPIScale': 'True',
        'DFFlagTextureQualityOverrideEnabled': 'True',
        'DFIntTextureQualityOverride': '1',
        'FIntFRMMaxGrassDistance': '0',
        'FIntFRMMinGrassDistance': '0',
        'FIntGrassMovementReducedMotionFactor': '0',
        'DFIntCSGLevelOfDetailSwitchingDistance': '0',
        'FFlagDisablePostFx': 'True',
        'FIntRenderShadowIntensity': '0',
        'DFFlagDebugRenderForceTechnologyVoxel': 'True',
        'FIntDebugTextureManagerSkipMips': '4',
        'FFlagGlobalWindRendering': 'False',
        'FFlagFastGPULightCulling3': 'True',
    },
    'Medium': {
        'DFIntDebugFRMQualityLevelOverride': '10',
        'DFFlagTextureQualityOverrideEnabled': 'True',
        'DFIntTextureQualityOverride': '2',
        'FFlagFastGPULightCulling3': 'True',
    },
    'High': {
        'DFIntDebugFRMQualityLevelOverride': '18',                      # near-max, still pinned
        'DFFlagTextureQualityOverrideEnabled': 'True',
        'DFIntTextureQualityOverride': '3',
    },
}

# Roblox's signed allowlist is only published in the desktop client settings; the Android
# client checks the same signature. Refreshed daily because Roblox can change the list.
FLAG_ALLOWLIST_KEY = 'DFStringAllowedPublicFlags'
FLAG_ALLOWLIST_URL = 'https://clientsettingscdn.roblox.com/v2/settings/application/PCDesktopClient'
FLAG_ALLOWLIST_FILE = os.path.join(os.path.dirname(CONFIG_FILE), 'flag_allowlist.txt')
FLAG_ALLOWLIST_MAX_AGE = 86400
FLAG_ALLOWLIST_RETRY = 600
_flag_allowlist = {'blob': '', 'checked': 0.0}
# Copy taken 2026-12-13, used only when neither the download nor the cache is available.
FLAG_ALLOWLIST_FALLBACK = (
    'eyJTaWduYXR1cmUiOiJkNjFlMTJkNjNkNTA2MWM0ODA3OTBkYTA4Y2FjNmQ4NmY1N2RhN2U0NGI2NDNhNjBiNDMx'
    'OWRhZWNjOTNhZWNkNmE0MjFjMzk3OGRiNzc2ZGU4ZGUwMzk5MWFlZjU2MGI4MjRkMWUwY2UyYTUwMjllMjI4NTdm'
    'M2Q4OTk5OTkwMCIsIkFsbG93ZWQiOlsiREZGbGFnRGVidWdQYXVzZVZveGVsaXplciIsIkRGRmxhZ0Rpc2FibGVE'
    'UElTY2FsZSIsIkRGRmxhZ1RleHR1cmVRdWFsaXR5T3ZlcnJpZGVFbmFibGVkIiwiREZJbnRDU0dMZXZlbE9mRGV0'
    'YWlsU3dpdGNoaW5nRGlzdGFuY2UiLCJERkludENTR0xldmVsT2ZEZXRhaWxTd2l0Y2hpbmdEaXN0YW5jZUwxMiIs'
    'IkRGSW50Q1NHTGV2ZWxPZkRldGFpbFN3aXRjaGluZ0Rpc3RhbmNlTDIzIiwiREZJbnRDU0dMZXZlbE9mRGV0YWls'
    'U3dpdGNoaW5nRGlzdGFuY2VMMzQiLCJERkludERlYnVnRlJNUXVhbGl0eUxldmVsT3ZlcnJpZGUiLCJERkludFRl'
    'eHR1cmVRdWFsaXR5T3ZlcnJpZGUiLCJGRmxhZ0RlYnVnR3JhcGhpY3NQcmVmZXJEM0QxMSIsIkZGbGFnRGVidWdH'
    'cmFwaGljc1ByZWZlck9wZW5HTCIsIkZGbGFnRGVidWdHcmFwaGljc1ByZWZlclZ1bGthbiIsIkZGbGFnRGVidWdT'
    'a3lHcmF5IiwiRkZsYWdIYW5kbGVBbHRFbnRlckZ1bGxzY3JlZW5NYW51YWxseSIsIkZJbnREZWJ1Z0ZvcmNlTVNB'
    'QVNhbXBsZXMiLCJGSW50RlJNTWF4R3Jhc3NEaXN0YW5jZSIsIkZJbnRGUk1NaW5HcmFzc0Rpc3RhbmNlIiwiRklu'
    'dEdyYXNzTW92ZW1lbnRSZWR1Y2VkTW90aW9uRmFjdG9yIl19'
)

def parse_flag_allowlist(blob):
    """Names inside a signed allowlist blob, or [] if it is not one."""
    try:
        data = json.loads(base64.b64decode(blob))
        if len(data['Signature']) == 128 and isinstance(data['Allowed'], list):
            return data['Allowed']
    except Exception:
        pass
    return []

def get_flag_allowlist():
    """Roblox's signed allowlist blob: fresh download, else cache, else built-in copy."""
    now = time.time()
    if _flag_allowlist['blob'] and now - _flag_allowlist['checked'] < FLAG_ALLOWLIST_RETRY:
        return _flag_allowlist['blob']
    cached, age = '', None
    try:
        with open(FLAG_ALLOWLIST_FILE, encoding='ascii') as f:
            cached = f.read().strip()
        age = now - os.path.getmtime(FLAG_ALLOWLIST_FILE)
    except (OSError, ValueError):
        pass
    if not parse_flag_allowlist(cached):
        cached, age = '', None
    blob = cached
    if age is None or age > FLAG_ALLOWLIST_MAX_AGE:
        try:
            fresh = json.loads(_curl_get(FLAG_ALLOWLIST_URL, timeout=20))['applicationSettings'][FLAG_ALLOWLIST_KEY]
        except Exception:
            fresh = ''
        if parse_flag_allowlist(fresh):
            blob = fresh
            try:
                os.makedirs(os.path.dirname(FLAG_ALLOWLIST_FILE), exist_ok=True)
                with open(FLAG_ALLOWLIST_FILE, 'w', encoding='ascii') as f:
                    f.write(fresh)
            except OSError:
                pass
    _flag_allowlist.update(blob=blob or FLAG_ALLOWLIST_FALLBACK, checked=now)
    return _flag_allowlist['blob']

def build_fastflags(cfg):
    """FastFlags to write into every clone before each cold launch: the preset picked in
    Option 5 (`graphics_preset`, see GRAPHICS_PRESETS above) via Roblox's own
    ClientAppSettings.json override mechanism (see write_client_app_settings()), plus
    `ff_custom` -- a raw passthrough for FastFlags the user has verified themselves, same
    role as "Your own FastFlags" in PC bootstrapper apps -- applied last so it overrides
    the preset on a repeated key."""
    flags = dict(GRAPHICS_PRESETS.get(cfg.get('graphics_preset', 'Lowest'), {}))
    custom = cfg.get('ff_custom')
    if isinstance(custom, dict):
        flags.update({str(k): str(v) for k, v in custom.items()})
    return flags

# FastFlags cannot remove particles, effects or animations, so the Lowest preset also drops
# this script into the clone executor's autoexec folder; it runs on every game join.
LOWGFX_LUA = r"""-- REI REJOIN super-low graphics & mute. Client-side only; written by the Lowest preset.
if not game:IsLoaded() then game.Loaded:Wait() end
local env = (getgenv and getgenv()) or _G
if env.REI_LOWGFX then return end
env.REI_LOWGFX = true

local FPS_CAP = 15
local VIEW_DISTANCE = 120   -- parts farther than this (studs) are not drawn
local BLACK_SCREEN = false  -- true = no 3D drawing at all

local Players = game:GetService("Players")
local RunService = game:GetService("RunService")
local Lighting = game:GetService("Lighting")
local SoundService = game:GetService("SoundService")
local me = Players.LocalPlayer

local capped = type(setfpscap) == "function" and pcall(setfpscap, FPS_CAP)
if BLACK_SCREEN then pcall(RunService.Set3dRenderingEnabled, RunService, false) end
pcall(function()
    local ugs = UserSettings():GetService("UserGameSettings")
    ugs.MasterVolume = 0
    ugs.SavedQualityLevel = Enum.SavedQualitySetting.QualityLevel1
end)
pcall(function()
    local rendering = settings():FindFirstChild("Rendering") or settings().Rendering
    rendering.QualityLevel = Enum.QualityLevel.Level01
    rendering.MeshPartDetailLevel = Enum.MeshPartDetailLevel.Level04
    rendering.EagerBulkExecution = false
end)

-- O(1) ClassName lookup avoids ~20 IsA() C-bridge calls per descendant on load.
local REMOVE_CLASS = {
    ParticleEmitter = true, Trail = true, Beam = true, Smoke = true, Fire = true,
    Sparkles = true, Explosion = true, Atmosphere = true, Clouds = true, Sky = true,
    Decal = true, Texture = true, SurfaceAppearance = true, Highlight = true,
    MaterialVariant = true, Shirt = true, Pants = true, ShirtGraphic = true,
    PointLight = true, SpotLight = true, SurfaceLight = true,
}
local removed, stopped, muted, parts, hidden = 0, 0, 0, {}, {}

local function muteAudio(inst)
    pcall(function()
        if inst:IsA("Sound") then
            inst.Volume = 0
            inst.Playing = false
            inst:Stop()
            muted += 1
        elseif inst:IsA("SoundGroup") then
            inst.Volume = 0
            muted += 1
        elseif inst:IsA("SoundEffect") then
            inst.Enabled = false
        end
    end)
end

local function mine(inst)
    local char = me.Character
    return char ~= nil and inst:IsDescendantOf(char)
end

local function quiet(animator)
    local function stop(track)
        if not mine(animator) then track:Stop(0); stopped += 1 end
    end
    animator.AnimationPlayed:Connect(stop)
    if not mine(animator) then
        for _, track in ipairs(animator:GetPlayingAnimationTracks()) do stop(track) end
    end
end

local function clean(inst)
    pcall(function()
        if REMOVE_CLASS[inst.ClassName] or inst:IsA("PostEffect") then
            inst:Destroy(); removed += 1; return
        end
        if inst:IsA("Sound") or inst:IsA("SoundGroup") or inst:IsA("SoundEffect") then
            muteAudio(inst)
            return
        end
        if inst:IsA("Animator") then
            quiet(inst)
        elseif inst:IsA("SpecialMesh") then
            inst.TextureId = ""
        elseif inst:IsA("BasePart") and not inst:IsA("Terrain") then
            inst.CastShadow = false
            inst.Reflectance = 0
            -- not on your own character: material changes its physics
            if not mine(inst) then
                inst.MaterialVariant = ""
                inst.Material = Enum.Material.SmoothPlastic
            end
            if inst:IsA("MeshPart") then inst.TextureID = "" end
            -- studs/inlets are surface types, not materials
            if not inst:IsA("MeshPart") then
                for _, side in ipairs({ "Top", "Bottom", "Left", "Right", "Front", "Back" }) do
                    pcall(function() inst[side .. "Surface"] = Enum.SurfaceType.Smooth end)
                end
            end
            if inst:IsA("UnionOperation") then inst.UsePartColor = true end
            table.insert(parts, inst)
        end
    end)
end

pcall(function()
    Lighting.GlobalShadows = false
    Lighting.FogEnd = 9e9
    Lighting.ShadowSoftness = 0
    Lighting.EnvironmentDiffuseScale = 0
    Lighting.EnvironmentSpecularScale = 0
    Lighting.Brightness = 1
    Lighting.ClockTime = 12
    Lighting.Ambient = Color3.fromRGB(128, 128, 128)
    Lighting.OutdoorAmbient = Color3.fromRGB(128, 128, 128)
    if sethiddenproperty then pcall(sethiddenproperty, Lighting, "Technology", Enum.Technology.Compatibility) end
    local terrain = workspace.Terrain
    terrain.WaterWaveSize, terrain.WaterWaveSpeed, terrain.WaterReflectance = 0, 0, 0
    terrain.WaterTransparency = 0
    if sethiddenproperty then sethiddenproperty(terrain, "Decoration", false) end
end)

for _, root in ipairs({ workspace, Lighting, SoundService, game:GetService("MaterialService"), game:GetService("ReplicatedStorage") }) do
    root.DescendantAdded:Connect(function(inst) task.defer(clean, inst) end)
    for i, inst in ipairs(root:GetDescendants()) do
        clean(inst)
        if i % 1000 == 0 then task.wait() end
    end
end
pcall(function()
    local pg = me:FindFirstChildOfClass("PlayerGui")
    if pg then
        pg.DescendantAdded:Connect(function(inst) task.defer(muteAudio, inst) end)
        for _, inst in ipairs(pg:GetDescendants()) do muteAudio(inst) end
    end
end)

-- Short view distance: hide far parts, a batch per frame.
local reported = false
while true do
    local camera = workspace.CurrentCamera
    local origin = camera and camera.Focus.Position
    local i, seen = #parts, 0
    while origin and i > 0 do
        local part = parts[i]
        if part and part.Parent then
            local far = (part.Position - origin).Magnitude - part.Size.Magnitude / 2 > VIEW_DISTANCE
                and not mine(part)
            if far ~= (hidden[part] == true) then
                part.LocalTransparencyModifier = far and 1 or 0
                hidden[part] = far or nil
            end
        else
            if part then hidden[part] = nil end
            parts[i] = parts[#parts]
            parts[#parts] = nil
        end
        i -= 1
        seen += 1
        if seen % 1500 == 0 then task.wait(); i = math.min(i, #parts) end
    end
    if not reported and writefile then
        reported = true
        local n = 0
        for _ in pairs(hidden) do n += 1 end
        pcall(writefile, "rei_lowgfx_status.txt", string.format(
            "removed=%d animations_stopped=%d muted=%d parts=%d hidden=%d fps_capped=%s",
            removed, stopped, muted, #parts, n, tostring(capped)))
    end
    task.wait(2)
end
"""
LOWGFX_DIRS = (
    '/sdcard/Arceus X/Autoexec',
    '/sdcard/Delta/Autoexecute',
    '/sdcard/Codex/Autoexec',
    '/sdcard/Fluxus/Autoexec',
    '/sdcard/Hydrogen/Autoexec',
)
_lowgfx_synced_state = None

def sync_lowgfx_script(enabled, force=False):
    """Install LOWGFX_LUA into every executor autoexec folder that exists, or remove it.
    Memoized per desired state so multi-clone cold starts don't rewrite the same shared
    executor folders repeatedly."""
    global _lowgfx_synced_state
    enabled = bool(enabled)
    if not force and _lowgfx_synced_state is enabled:
        return
    payload = base64.b64encode(LOWGFX_LUA.encode('ascii')).decode('ascii') if enabled else None
    all_ok = True
    for directory in LOWGFX_DIRS:
        target = f'"{directory}/rei_lowgfx.txt"'
        action = f'echo {payload} | base64 -d > {target}' if enabled else f'rm -f {target}'
        res = run_cmd(f"su -c '[ ! -d \"{directory}\" ] || {action}'", timeout=6)
        if res.returncode != 0:
            all_ok = False
    if all_ok:
        _lowgfx_synced_state = enabled

def apply_roblox_basic_settings(package, mute_sound=True, lowest_graphics=True):
    """Patch Roblox's own GlobalBasicSettings_13.xml before cold start so MasterVolume=0
    (sound off) and SavedQualityLevel=1 (lowest manual graphics quality) take effect natively
    even before/without an executor. Overwrites in place via echo|base64 -d (vu-safe)."""
    if not valid_pkg(package) or (not mute_sound and not lowest_graphics):
        return False
    candidates = (
        f"/data/data/{package}/files/appData/LocalStorage/GlobalBasicSettings_13.xml",
        f"/data/data/{package}/files/GlobalBasicSettings_13.xml",
    )
    updated_any = False
    for path in candidates:
        xml = run_cmd(f"su -c 'cat {path} 2>/dev/null'", timeout=5).stdout or ''
        if '<roblox' not in xml:
            continue
        new_xml = xml
        if mute_sound:
            new_xml = re.sub(
                r'(<float\s+name="MasterVolume">)[^<]*(</float>)',
                r'\g<1>0\g<2>',
                new_xml,
            )
        if lowest_graphics:
            new_xml = re.sub(
                r'(<token\s+name="SavedQualityLevel">)[^<]*(</token>)',
                r'\g<1>1\g<2>',
                new_xml,
            )
        if new_xml != xml:
            payload = base64.b64encode(new_xml.encode('utf-8')).decode('ascii')
            if run_cmd(f"su -c 'echo {payload} | base64 -d > {path}'", timeout=6).returncode == 0:
                updated_any = True
        else:
            updated_any = True
    return updated_any

def apply_graphics(package, cfg):
    """Everything the graphics preset needs on disk before `package` cold-starts."""
    preset = cfg.get('graphics_preset', 'Lowest')
    mute_sound = cfg.get('mute_sound', True)
    sync_lowgfx_script(preset == 'Lowest')
    write_client_app_settings(package, build_fastflags(cfg))
    apply_roblox_basic_settings(package, mute_sound=mute_sound, lowest_graphics=(preset in ('Lowest', 'Low')))

def write_client_app_settings(package, fastflags):
    """Write `fastflags` as Roblox's own ClientAppSettings.json override file inside the
    clone's private data dir -- read once at process start, the exact mechanism PC
    bootstrapper apps (Bloxstrap/Fishstrap-style) use via their own ClientSettings folder,
    just written directly here instead of through a companion launcher app. Needs the
    write before the process starts, same timing as set_window_prefs()/place_package().
    An empty dict removes any previous override file, so turning the feature off doesn't
    leave stale flags applied to the next launch.

    Path confirmed by decompiling the real free.nokaA APK (classes2.dex): the literal
    string "exe/ClientSettings/ClientAppSettings.json" is hardcoded there, right next to
    "exe/ssl/cacert.pem" -- matching a community report that ClientSettings lives "in the
    same folder where ssl is located". The plain files/ClientSettings/ path this used
    before v6.9.80 is NOT referenced anywhere in the app for this file; dropped.

    Also fixes a second, bigger real bug found live on a real device (v6.9.80): writing
    via `su`/root left the directory and file with mode 700/600 (unreadable by the app's
    own non-root process) AND the WRONG SELinux category set -- confirmed live via
    `ls -Z`: Roblox's own legitimate files under files/exe/ carry a per-app MCS category
    set (e.g. `u:object_r:app_data_file:s0:c110,c256,c512,c768`), while a freshly
    `mkdir`/`echo`'d file from a root shell only gets the bare type (`...app_data_file:s0`,
    no categories) -- an MCS category mismatch is an unconditional SELinux deny regardless
    of Unix permission bits, so even a world-readable (644) file was still unreadable to
    Roblox's own confined process. Same root cause/fix pattern as a libssh2 library file
    that needed the same category-copy treatment in an earlier session. Now chmods
    world-readable/traversable AND copies the SELinux category set from the app's own
    `files` directory (always present once the package is installed, carries the same
    per-app category as everything inside it) onto the new directory/file, so Roblox's
    own process can actually open what we just wrote -- previously it would silently fail
    to apply (no crash, just ignored), exactly the "nothing changed in-game" symptom
    reported."""
    if not valid_pkg(package):
        return False
    base_dir = f"/data/data/{package}/files"
    directory = f"{base_dir}/exe/ClientSettings"
    path = f"{directory}/ClientAppSettings.json"
    if not fastflags:
        res = run_cmd(f"su -c 'rm -f {path}'", timeout=5)
        return res.returncode == 0
    # Without Roblox's signed allowlist in the same file, every flag is ignored.
    flags = {FLAG_ALLOWLIST_KEY: get_flag_allowlist(), **fastflags}
    payload = base64.b64encode(json.dumps(flags, sort_keys=True).encode('utf-8')).decode('ascii')
    res = run_cmd(
        f"su -c 'mkdir -p {directory} && echo {payload} | base64 -d > {path} "
        f"&& chmod 755 {directory} && chmod 644 {path} "
        f"&& CTX=$(ls -dZ {base_dir} 2>/dev/null | cut -d\" \" -f1); "
        f"[ -n \"$CTX\" ] && [ \"$CTX\" != \"?\" ] && chcon -R \"$CTX\" {directory} || true'",
        timeout=6,
    )
    return res.returncode == 0

def read_window_rect(package):
    """The clone's CURRENT floating-window rect, straight from its App Cloner prefs file.
    This is what place_package() wrote before the last cold launch, UNLESS a rotation flip
    clamped the window mid-session and overwrote it with the wrong bounds (see this file's
    rotation notes). None if the package isn't an App Cloner floating clone, or the read
    fails -- never treated as a mismatch, since there's nothing to compare."""
    path = f"/data/data/{package}/shared_prefs/{package}_preferences.xml"
    xml = run_cmd(f"su -c 'cat {path}'", timeout=5).stdout or ''
    values = {}
    for side in ('left', 'top', 'right', 'bottom'):
        m = re.search(rf'app_cloner_current_window_{side}" value="(\d+)"', xml)
        if not m:
            return None
        values[side] = int(m.group(1))
    return (values['left'], values['top'], values['right'] - values['left'], values['bottom'] - values['top'])

def window_slot_ok(package, packages, tolerance=4):
    """False only when the clone's actual on-screen window rect no longer matches the slot
    place_package() wrote for it -- the exact symptom of a rotation flip clamping the window
    to the wrong bounds mid-session. Unreadable/not-App-Cloner (e.g. com.roblox.client)
    counts as ok so it's never mistaken for a misplaced window. A window the user deliberately
    MAXIMIZED (App Cloner's own window-chrome button) also counts as ok and is never corrected:
    it's a wide/tall rect covering most of the screen, not the flip-clamped-to-wrong-bounds shape
    the correction is for, and killing+relaunching it on every check cycle is what looked like
    maximizing force-closing the app (observed live on cloud phone 2)."""
    actual = read_window_rect(package)
    if actual is None:
        return True
    width, height = get_screen_size()
    if actual[2] >= 0.75 * width and actual[3] >= 0.6 * height:
        return True  # maximized (or close to it) -- leave it alone
    expected = package_slot(package, packages)
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected))

def kill_single_pid(package, timeout=4):
    """Stop the clone by killing its one process -- NEVER `am force-stop`, which on a
    freeform clone window takes other apps (Termux included) down with it. True if a pid
    was found and killed."""
    pid = (run_cmd(f"su -c 'pidof {package}'", timeout=timeout).stdout or '').strip()
    if pid:
        run_cmd(f"su -c 'kill -9 {pid}'", timeout=timeout)
    return bool(pid)

_private_share_urls = {}  # (package, share code) -> (monotonic expiry, resolved URLs)


def _resolve_private_share_urls(package, navigation_url):
    """Resolve a Server share using that clone's existing session, never a public fallback.

    The cookie stays in process memory and is sent only to Roblox's HTTPS API.
    No password prompt, saved cookie copy, cross-clone session, or cookie logging.
    Missing root/session/network support retains the original private UDL route.
    """
    if not valid_pkg(package) or not navigation_url.startswith('roblox://navigation/share_links?'):
        return None
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(navigation_url).query)
    codes = query.get('code', [])
    if len(codes) != 1 or query.get('type') != ['Server']:
        return None
    key = (package, codes[0])
    cached = _private_share_urls.get(key)
    if cached and time.monotonic() < cached[0]:
        return cached[1]
    # Use the same Python interpreter under root to read the clone's cookie DB
    # read-only. The small helper emits only to this private subprocess pipe.
    reader = (
        'import sqlite3,sys; '
        'p="/data/data/"+sys.argv[1]+"/app_webview/Default/Cookies"; '
        'c=sqlite3.connect("file:"+p+"?mode=ro",uri=True); '
        'r=c.execute("SELECT value FROM cookies WHERE name=? AND host_key IN (?,?) LIMIT 1", '
        '(".ROBLOSECURITY",".roblox.com","www.roblox.com")).fetchone(); '
        'c.close(); sys.stdout.write(r[0] if r else "")'
    )
    command = ' '.join(shlex.quote(v) for v in (sys.executable, '-c', reader, package))
    result = run_cmd('su -c ' + shlex.quote(command), timeout=5)
    cookie = (result.stdout or '').strip()
    if result.returncode != 0 or not cookie.startswith('_|WARNING:') or len(cookie) > 16384 or '\n' in cookie or '\r' in cookie:
        return None
    headers = {'Content-Type': 'application/json', 'Cookie': '.ROBLOSECURITY=' + cookie,
               'Origin': 'https://www.roblox.com', 'Referer': 'https://www.roblox.com/'}
    body = json.dumps({'linkId': codes[0], 'linkType': 'Server'})
    try:
        payload = None
        for attempt in range(2):
            status, resp_headers, resp_body = _curl_post(
                'https://apis.roblox.com/sharelinks/v1/resolve-link',
                body, headers=headers, timeout=8,
            )
            if status == 403 and not attempt:
                csrf = resp_headers.get('x-csrf-token')
                if not csrf:
                    return None
                headers['x-csrf-token'] = csrf
                continue
            if status != 200 or not resp_body:
                return None
            payload = json.loads(resp_body)
            break
        if not isinstance(payload, dict):
            return None
        invite = payload.get('privateServerInviteData', payload)
        if not isinstance(invite, dict) or invite.get('status') != 'Valid':
            return None
        place_id, link_code = str(invite.get('placeId', '')), str(invite.get('linkCode', ''))
        if not place_id.isdigit() or int(place_id) <= 0 or not re.fullmatch(r'[A-Za-z0-9_-]+', link_code):
            return None
        urls = _build_launch_urls(f'https://www.roblox.com/games/{place_id}?privateServerLinkCode={link_code}')
        _private_share_urls[key] = (time.monotonic() + 900, urls)
        return urls
    except (OSError, ValueError, TypeError):
        return None


def launch_game(package, game_id, prefer='component'):
    """True: accepted; False: failed; None: dispatch outcome unknown (do not retry now)."""
    with _APP_CONTROL_LOCK:
        return _launch_game_locked(package, game_id, prefer)


def _launch_game_locked(package, game_id, prefer='component'):
    """Launch Roblox game directly into place ID for targeted clone package.

    Android may deliver an intent to an existing activity rather than start a
    new one. That is an accepted dispatch, not a reason to send another intent
    immediately. Roblox can still ignore a delivered link; the caller checks
    its log and alternates `prefer` on later rejoin attempts if needed.
    Share links use Android Unified Deep Linking and package routing, not the
    bare navigation URI; an accepted dispatch still needs log confirmation.
    """
    package = str(package).strip()
    if not valid_pkg(package):
        return False
    urls = _build_launch_urls(game_id)
    if not urls:
        return False
    url, web_url = urls
    resolved = _resolve_private_share_urls(package, url)
    if resolved:
        url, web_url = resolved
    share_link = url.startswith('roblox://navigation/share_links?')
    if share_link:
        # Android cold starts need UDL metadata. A bare navigation URI may open
        # Home while am start still reports success. Let the selected package
        # route the official AppsFlyer link instead of forcing its place handler.
        navigation_url = url
        udl_query = urllib.parse.urlencode({
            'pid': 'Server', 'is_retargeting': 'false',
            'af_dp': navigation_url, 'af_web_dp': web_url,
            'deep_link_value': navigation_url,
        })
        url = f'https://ro.blox.com/Ebh5?{udl_query}'
        web_url += '&' + urllib.parse.urlencode({'deep_link_value': navigation_url})

    # FLAG_ACTIVITY_NEW_TASK only (0x10000000) — never CLEAR_TASK (0x14000000), which
    # terminates the whole activity stack and restarts Roblox instead of navigating.
    view = "-f 0x10000000 -a android.intent.action.VIEW"
    by_component = f"su -c 'am start -f 0x10000000 -n {package}/com.roblox.client.ActivityProtocolLaunch -a android.intent.action.VIEW -d \"{url}\"'"
    by_package = f"su -c 'am start {view} -p {package} -d \"{url}\"'"
    by_web = f"su -c 'am start {view} -p {package} -d \"{web_url}\"'"
    no_root = f"am start {view} -p {package} -d '{url}'"
    if share_link:
        # Alternate two Android UDL routes only after the monitor confirms Home
        # or a disconnect. Never fall back to a public Place ID or another clone.
        intents = ([by_web, by_package] if prefer == 'package' else [by_package, by_web]) + [by_component, no_root]
    else:
        intents = ([by_package, by_component] if prefer == 'package' else [by_component, by_package]) + [by_web, no_root]

    for cmd in intents:
        res = run_cmd(cmd, timeout=6)
        if res.returncode == -1:
            # A timed-out shell may already have delivered the intent. Defer
            # to the monitor's state probe and cooldown, not another fallback.
            return None
        # A delivered-to-existing-activity warning already dispatched the link.
        # Do not send it again here; the monitor handles a genuinely ignored link.
        output = (res.stdout or '') + '\n' + (res.stderr or '')
        delivered = "intent has been delivered to currently running top-most instance" in output
        if res.returncode == 0 and "Error" not in output and ("not started" not in output or delivered):
            return True
    return False

def _resolve_package_game_id(pkg, cfg):
    """Resolve active Game ID or Private Server Link for a specific package."""
    if cfg.get('game_method', 'all') == 'each':
        return cfg.get('package_games', {}).get(pkg, cfg.get('game_id', ''))
    return cfg.get('game_id', '')

def _place_label(gid):
    return f"Place:{gid[:12]}" if gid else 'No Game Set'

def _resolve_package_game_name(pkg, cfg):
    """Resolve display name of the configured game for a specific package."""
    if cfg.get('game_method', 'all') == 'each':
        name = cfg.get('package_game_names', {}).get(pkg)
        if name:
            return name
        gid = cfg.get('package_games', {}).get(pkg, '')
        if gid:
            return next((gname for gname, pid in PRESET_GAMES if pid == gid), _place_label(gid))
    return cfg.get('game_name') or _place_label(cfg.get('game_id'))

_roblox_username_cache = {}

def _newest_logs_sh(package, count=1):
    """Shell expression listing the `count` newest Roblox log files, as full paths.

    Each directory needs its own glob: `ls -t dirA dirB/*` only globs the last
    directory and prints bare names for the rest, which later commands can't open.
    """
    dirs = ' '.join((f"/data/data/{package}/files/appData/logs", f"/data/data/{package}/files/logs",
                     f"/sdcard/Android/data/{package}/files/appData/logs", f"/sdcard/Android/data/{package}/files/logs"))
    return f'$(ls -t $(for d in {dirs}; do ls -d $d/*.log 2>/dev/null; done) 2>/dev/null | head -n {count})'

def _curl_get(url, headers=None, timeout=10):
    """GET an HTTPS URL via the OS's own /system/bin/curl, not Python's urllib.

    On some cloud-phone Termux installs the bundled _ssl native module can't load
    (`dlopen failed: cannot locate symbol "X509_STORE_get1_objects"` — a Termux
    package/libssl version mismatch), silently breaking every urllib HTTPS call
    while the system's own curl (OpenSSL 3.x) still works fine. Route all
    account-lookup/validation HTTPS calls through this instead of urllib.
    LD_LIBRARY_PATH= clears Termux's own lib path before the call: left set, the
    system curl binary resolves against Termux's bundled (incompatible) libssl
    instead of the system one and fails with "cannot locate symbol
    SSL_get_ex_new_index" — a second, different cause of the same broken-HTTPS
    symptom, hit only when curl is launched from inside a Termux process."""
    hdr_args = ' '.join(f"-H {shlex.quote(f'{k}: {v}')}" for k, v in (headers or {}).items())
    cmd = f"LD_LIBRARY_PATH= /system/bin/curl -s --max-time {int(timeout)} {hdr_args} {shlex.quote(str(url))}"
    res = run_cmd(cmd, timeout=timeout + 3)
    return res.stdout if res.returncode == 0 else ''

def _parse_curl_http_response(raw):
    """Parse `curl -i` output into (status_code, lowercased_headers, body)."""
    if not raw:
        return 0, {}, ''
    text = raw.replace('\r\n', '\n')
    status = 0
    headers = {}
    body = text
    while body.startswith('HTTP/'):
        sep = body.find('\n\n')
        if sep == -1:
            head, body = body, ''
        else:
            head, body = body[:sep], body[sep + 2:]
        lines = head.split('\n')
        parts = lines[0].split()
        status = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        headers = {}
        for line in lines[1:]:
            if ':' in line:
                k, v = line.split(':', 1)
                headers[k.strip().lower()] = v.strip()
        if status != 100 and not (status == 200 and 'connection established' in lines[0].lower()):
            break
    return status, headers, body

def _curl_post(url, body, headers=None, timeout=10):
    """POST JSON over HTTPS via /system/bin/curl (with LD_LIBRARY_PATH cleared),
    returning (status_code, lowercased_headers, response_body). Falls back to urllib
    only when /system/bin/curl is absent (e.g. non-Android dev/test hosts)."""
    if os.access('/system/bin/curl', os.X_OK):
        hdr_args = ' '.join(f"-H {shlex.quote(f'{k}: {v}')}" for k, v in (headers or {}).items())
        cmd = (
            f"LD_LIBRARY_PATH= /system/bin/curl -sS -i --max-time {int(timeout)} "
            f"-X POST {hdr_args} --data-binary @- {shlex.quote(str(url))}"
        )
        res = run_cmd(cmd, timeout=timeout + 3, input_text=body)
        if res.returncode != 0:
            return 0, {}, ''
        return _parse_curl_http_response(res.stdout or '')
    data = body.encode('utf-8') if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=headers or {}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, resp_headers, resp.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError as exc:
        resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else ())}
        return exc.code, resp_headers, ''
    except OSError:
        return 0, {}, ''

def _extract_roblox_identity(text):
    """Read a Roblox username or user ID from logs, preferences, or JSON data (from commit f55b982)."""
    if not text:
        return '', ''

    username_patterns = [
        r'UserName"?%3a"?([A-Za-z0-9_]{3,20})',  # URL-encoded join ticket in Player logs
        r'name=["\'](?:username|user_name|UserName|last_username|account_name|logged_in_user|ROBLOX_USERNAME)["\'][^>]*>\s*([A-Za-z0-9_]{3,20})\s*</',
        r'["\']?(?:username|user_name|UserName|last_username|account_name|logged_in_user|ROBLOX_USERNAME)["\']?\s*[:=]\s*["\']([A-Za-z0-9_]{3,20})["\']',
        r'\b(?:Username|user_name|UserName|Logged\s+in\s+as|LocalPlayer\s+UserName)\s*[:=]?\s*["\']?([A-Za-z0-9_]{3,20})["\']?',
        r'\[FLog::[^\]]+\]\s*(?:Username|User):\s*([A-Za-z0-9_]{3,20})',
    ]
    for pattern in username_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            uname = match.group(1).strip()
            if uname.lower() not in ('system', 'null', 'undefined', 'default', 'unknown', 'true', 'false', 'none', 'string', 'userid', 'username'):
                return uname, ''

    user_id_patterns = [
        r'name=["\'](?:userId|user_id|UserId|ROBLOX_USER_ID)["\'][^>]*>\s*(\d{4,15})\s*</',
        r'name=["\'](?:userId|user_id|UserId|ROBLOX_USER_ID)["\'][^>]*value=["\'](\d{4,15})["\']',
        r'["\']?(?:userId|user_id|UserId|ROBLOX_USER_ID)["\']?\s*[:=]\s*["\']?(\d{4,15})["\']?',
        r'\b(?:User\s*ID|userId|user_id)\s*[:=]?\s*["\']?(\d{4,15})["\']?',
    ]
    for pattern in user_id_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            uid = match.group(1).strip()
            if uid != '0':
                return '', uid

    return '', ''

def get_roblox_username(package):
    """Detect the logged-in Roblox account for a clone from its newest Player logs."""
    if not valid_pkg(package):
        return ''

    now = time.time()
    cached = _roblox_username_cache.get(package)
    if cached:
        name, ts = cached
        ttl = 3600 if name else 10
        if now - ts < ttl:
            return name

    # Logs only: shared_prefs hold Roblox settings-cache junk (UserIds...) with huge lines, no name.
    cmd = (
        f"su -c '"
        f"LOGFILES={_newest_logs_sh(package, 3)}; "
        f"for pat in \"UserName[^,]{{0,40}}\" \"userid:[0-9]{{6,}}\"; do "
        f"for f in $LOGFILES; do r=$(grep -ahoE \"$pat\" \"$f\" 2>/dev/null | tail -n 3); "
        f"if [ -n \"$r\" ]; then echo \"$r\"; break 2; fi; done; done; "
        f"true"  # vu can drop ALL output when the last command exits non-zero
        f"'"
    )

    res = run_cmd(cmd, timeout=4)
    combined_text = res.stdout or ''

    username, user_id = _extract_roblox_identity(combined_text)

    if username:
        _roblox_username_cache[package] = (username, now)
        return username

    if user_id:
        try:
            body = _curl_get(f'https://users.roblox.com/v1/users/{urllib.parse.quote(user_id)}')
            api_name = str(json.loads(body).get('name') or '').strip() if body else ''
            if api_name:
                _roblox_username_cache[package] = (api_name, now)
                return api_name
        except Exception:
            pass

    _roblox_username_cache[package] = ('', now)
    return ''

def get_logged_in_name(package, cfg=None):
    """Custom name, else the detected logged-in Roblox username, else '-' (never a guessed alias)."""
    return ((cfg or config).get('package_account_names', {}).get(package)
            or get_roblox_username(package) or '-')

# ==============================================================================
# COOKIE ACCOUNT IMPORT (Option 13) — one-time, per-clone, from a local text file
# ==============================================================================
# A clone's native Roblox login is NOT the same as a browser's: dropping a
# .ROBLOSECURITY cookie into its embedded WebView cookie store gets it as far as
# `userDidLogin`, but Roblox then gates every real account API call behind its
# own "new device" verification (repeated HTTP 401s on users.roblox.com) until a
# human clears it once for that account, from that clone's own Sign-In screen
# (password or "Email Me a One-Time Code" — this script never submits either).
# After that one-time check, the SAME cookie logs in cleanly with no prompt.
# Verified live: nokaB stuck in a 401 loop pre-verification; after the user
# cleared it, a fresh cold launch with the same cookie went straight to Home
# and joined a real game server, no further input needed.

def _webview_cookies_path(package):
    return f"/data/data/{package}/app_webview/Default/Cookies"

def _read_webview_cookies_db(package):
    """Base64-round-trip the clone's WebView Cookies SQLite file to a local temp
    path Python's sqlite3 can open directly (it lives under another app's UID,
    unreadable to this process without going through root). Returns the local
    path, or '' if the clone has never run (no cookie store exists yet)."""
    b64 = run_cmd(f"su -c 'base64 {_webview_cookies_path(package)} 2>/dev/null'", timeout=6).stdout or ''
    b64 = ''.join(b64.split())
    if not b64:
        return ''
    tmp_path = os.path.join(os.path.dirname(CONFIG_FILE), f'.cookies_{package}.db')
    try:
        with open(tmp_path, 'wb') as f:
            f.write(base64.b64decode(b64))
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
    except Exception:
        return ''
    return tmp_path

def _write_webview_cookies_db(package, local_path):
    """Copy a locally-edited Cookies db back over the clone's own, preserving its
    original owner/permissions. Only effective while the clone's process is
    stopped — a running app holds this file open (WAL) and never re-reads an
    externally overwritten copy; forcing it anyway was observed to hang the app
    indefinitely on its splash screen with no crash and no new log line."""
    try:
        with open(local_path, 'rb') as f:
            payload = base64.b64encode(f.read()).decode('ascii')
    except OSError:
        return False
    path = _webview_cookies_path(package)
    owner = (run_cmd(f"su -c 'stat -c %U:%G {path}'", timeout=4).stdout or '').strip() or None
    if len(payload) <= 65536:
        script = f"rm -f {path}-journal; echo {payload} | base64 -d > {path}"
        if owner:
            script += f"; chown {owner} {path}; chmod 660 {path}"
        return run_cmd(f"su -c {shlex.quote(script)}", timeout=8).returncode == 0
    # Chunk large cookie DBs via shell args (never stdin: /system/bin/vu drops stdin).
    b64_tmp = f"{path}.b64"
    if run_cmd(f"su -c 'rm -f {b64_tmp} {path}-journal'", timeout=4).returncode != 0:
        return False
    for i in range(0, len(payload), 32768):
        chunk = payload[i:i + 32768]
        if run_cmd(f"su -c 'printf %s {chunk} >> {b64_tmp}'", timeout=6).returncode != 0:
            run_cmd(f"su -c 'rm -f {b64_tmp}'", timeout=4)
            return False
    finish = f"base64 -d {b64_tmp} > {path}; rc=$?; rm -f {b64_tmp}"
    if owner:
        finish += f"; chown {owner} {path}; chmod 660 {path}"
    finish += "; exit $rc"
    return run_cmd(f"su -c {shlex.quote(finish)}", timeout=8).returncode == 0

def webview_store_exists(package):
    """True if the clone's WebView Cookies file exists at all. It's only created the
    first time the app's embedded browser view actually runs, so a never-opened app
    (or one whose data was just reset) won't have it yet -- distinct from any other
    reason inject_roblox_cookie() might fail."""
    return run_cmd(f"su -c 'test -f {_webview_cookies_path(package)}'", timeout=4).returncode == 0

def has_roblox_cookie(package):
    """True if the clone's WebView cookie store already holds a .ROBLOSECURITY
    cookie — i.e. it has been logged in before (by this feature or manually)."""
    local_path = _read_webview_cookies_db(package)
    if not local_path:
        return False
    try:
        conn = sqlite3.connect(local_path)
        found = conn.execute(
            "SELECT 1 FROM cookies WHERE host_key='.roblox.com' AND name='.ROBLOSECURITY' LIMIT 1"
        ).fetchone() is not None
        conn.close()
        return found
    except sqlite3.Error:
        return False
    finally:
        for suffix in ('', '-journal'):
            try:
                os.remove(local_path + suffix)
            except OSError:
                pass

def inject_roblox_cookie(package, cookie):
    """Write `cookie` into the clone's WebView cookie store as .ROBLOSECURITY, so
    its own login flow picks up the session instead of showing Create Account /
    Sign In. Caller must ensure the clone's process is stopped first (cold-start
    only — see _write_webview_cookies_db). False if the clone has never run yet
    (its cookie store doesn't exist for Chromium to recreate with our row)."""
    if not valid_pkg(package):
        return False
    local_path = _read_webview_cookies_db(package)
    if not local_path:
        return False
    try:
        conn = sqlite3.connect(local_path)
        now = int((time.time() + 11644473600) * 1_000_000)  # Chromium epoch: microseconds since 1601-01-01
        expires = now + 365 * 24 * 3600 * 1_000_000
        conn.execute("DELETE FROM cookies WHERE host_key='.roblox.com' AND name='.ROBLOSECURITY'")
        conn.execute(
            "INSERT INTO cookies (creation_utc, host_key, top_frame_site_key, name, value, encrypted_value, "
            "path, expires_utc, is_secure, is_httponly, last_access_utc, has_expires, is_persistent, priority, "
            "samesite, source_scheme, source_port, last_update_utc, source_type, has_cross_site_ancestor) "
            "VALUES (?, '.roblox.com', '', '.ROBLOSECURITY', ?, X'', '/', ?, 1, 1, ?, 1, 1, 1, -1, 2, 443, ?, 0, 0)",
            (now, cookie, expires, now, now))
        conn.commit()
        conn.close()
        return _write_webview_cookies_db(package, local_path)
    except sqlite3.Error:
        return False
    finally:
        for suffix in ('', '-journal'):
            try:
                os.remove(local_path + suffix)
            except OSError:
                pass

def validate_roblox_cookie(cookie):
    """(user_id, username) for a live .ROBLOSECURITY cookie, or (None, None) if the
    cookie is dead, revoked, or Roblox's API is unreachable."""
    body = _curl_get('https://users.roblox.com/v1/users/authenticated',
                      headers={'Cookie': f'.ROBLOSECURITY={cookie}'})
    try:
        data = json.loads(body)
        uid, uname = data.get('id'), data.get('name')
        if uid and uname:
            return str(uid), str(uname)
    except (ValueError, AttributeError):
        pass
    return None, None

def resolve_place_name(place_id):
    """The real Roblox game name for a place ID, straight from Roblox's own API --
    never trust a login_cookies.txt label as the display name: the user's own file
    labeled place ID 121864768012064 'World_Zero' when the place is actually 'Fish It'
    (observed live). None if place_id isn't numeric or both API calls fail."""
    place_id = str(place_id).strip()
    if not place_id.isdigit():
        return None
    body = _curl_get(f'https://apis.roblox.com/universes/v1/places/{place_id}/universe')
    try:
        universe_id = json.loads(body).get('universeId')
    except (ValueError, AttributeError):
        universe_id = None
    if not universe_id:
        return None
    body = _curl_get(f'https://games.roblox.com/v1/games?universeIds={universe_id}')
    try:
        games = json.loads(body).get('data') or []
        name = games[0]['name'] if games else None
    except (ValueError, AttributeError, KeyError, IndexError):
        return None
    if not name:
        return None
    # Real Roblox titles carry decorative update tags/emoji (e.g. "[cloud UPD] Fish
    # It! fish-emoji") that count as 1-2 chars in Python's len() but render double-
    # width in most terminals, which would throw off the dashboard's column math.
    name = re.sub(r'\[[^\]]*\]', '', name)
    name = re.sub(r'[^\x00-\x7F]', '', name)
    return name.strip() or None

def browse_for_cookie_file():
    """Use Termux:API's system document picker (if installed) so the user can tap-select
    a file instead of typing a path, for Option 13. Returns the local path the picked
    file's content was copied to, or None if termux-api isn't installed, the user
    cancelled, or nothing came back within the timeout. Needs Termux itself visible/
    foreground on screen: triggered from a background shell (no visible app to host the
    picker window) the picker activity starts but its window never actually draws."""
    if shutil.which('termux-storage-get') is None:
        return None
    dest = os.path.join(os.path.expanduser('~'), '.reiya_picked_cookie_file.txt')
    try:
        subprocess.run(['termux-storage-get', dest], timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass
        return dest
    return None

def parse_login_cookies_file(path):
    """Parse '<Label>_Place_ID = <id>' then 'Account_ID = <cookie>' pairs (blank-
    line separated blocks, order-tolerant) into [{'label', 'place_id', 'cookie'}, ...].
    A block missing either half is dropped rather than guessed at."""
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return []
    accounts = []
    label = place_id = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_place = re.match(r'(?:(.+?)_)?Place_ID\s*=\s*(\S+)', line, re.IGNORECASE)
        m_acct = re.match(r'Account_ID\s*=\s*(.+)', line, re.IGNORECASE)
        if m_place:
            label = m_place.group(1).strip() if m_place.group(1) else None
            place_id = m_place.group(2).strip()
        elif m_acct and place_id:
            accounts.append({'label': label or 'Game', 'place_id': place_id, 'cookie': m_acct.group(1).strip()})
            label = place_id = None
    return accounts

def auto_login_accounts(path, packages, cfg):
    """For each package not already holding a stored login, claim the next unused
    account from `path`, validate its cookie, stop the clone (single-process
    kill, never am force-stop — see CLAUDE.md) and inject the cookie into its
    WebView storage. Deliberately does NOT launch the app: the whole point is to
    stay silent/background-only here. The injected cookie only takes effect, and
    can only be confirmed clear of Roblox's one-time verification gate, the next
    time something actually starts that package (e.g. Option 8). On success,
    auto-selects the package (Option 2) and assigns its paired place ID (Option 3)
    so that next launch needs no further setup. Returns one result dict per
    package."""
    accounts = parse_login_cookies_file(path)
    if not accounts:
        return [{'package': None, 'ok': False, 'detail': f"No '<Label>_Place_ID' / 'Account_ID' pairs found in {path}"}]

    results = []
    used = set()
    for pkg in packages:
        if has_roblox_cookie(pkg):
            results.append({'package': pkg, 'ok': None, 'detail': 'already logged in'})
            continue
        idx, account = next(((i, a) for i, a in enumerate(accounts) if i not in used), (None, None))
        if account is None:
            results.append({'package': pkg, 'ok': False, 'detail': 'no account left in file'})
            continue
        used.add(idx)
        uid, uname = validate_roblox_cookie(account['cookie'])
        if not uid:
            results.append({'package': pkg, 'ok': False, 'detail': 'dead cookie'})
            continue
        if kill_single_pid(pkg):
            time.sleep(2)
        if not inject_roblox_cookie(pkg, account['cookie']):
            detail = 'open it once first, then retry' if not webview_store_exists(pkg) else 'could not write cookie'
            results.append({'package': pkg, 'ok': False, 'detail': detail})
            continue
        cfg.setdefault('selected_packages', [])
        if pkg not in cfg['selected_packages']:
            cfg['selected_packages'].append(pkg)
        cfg['package_account_names'][pkg] = uname
        cfg['game_method'] = 'each'
        cfg['package_games'][pkg] = account['place_id']
        # The file's own label is just whatever the user typed before '_Place_ID' --
        # resolve the place ID itself against Roblox's API for the real game name
        # (e.g. place 121864768012064 was labeled 'World_Zero' but is actually 'Fish It').
        real_name = resolve_place_name(account['place_id'])
        cfg['package_game_names'][pkg] = real_name or account['label']
        shown_name = real_name or account['label']
        results.append({'package': pkg, 'ok': True, 'detail': f"{uname} -> {shown_name}"})
    save_config(cfg)
    return results

def get_package_username(package, cfg, idx, allow_probe=True):
    """Resolve active Roblox username for package using commit f55b982 logic.
    Pass allow_probe=False from the dashboard render thread so UI redraws never
    block on a 4-second root log grep."""
    custom = cfg.get('package_account_names', {}).get(package)
    if custom:
        return custom

    if allow_probe:
        detected = get_roblox_username(package)
    else:
        cached = _roblox_username_cache.get(package)
        detected = cached[0] if cached else ''
    if detected:
        return detected

    parts = package.split('.')
    short_alias = parts[-1] if len(parts) > 1 else package
    if short_alias.lower() == 'client' and len(parts) > 1:
        short_alias = parts[-2]
    if short_alias.lower() == 'roblox':
        short_alias = 'Roblox'
    return short_alias if len(short_alias) >= 2 else f"Acc_{idx:02d}"


def clear_app_cache(package):
    """Clear all app data using Android `pm clear` (legacy function name)."""
    return valid_pkg(package) and run_cmd(f"su -c 'pm clear {package}'", timeout=10).returncode != -1

def supports_cache_only_clear():
    """Older Android builds may lack this flag; never substitute a data wipe."""
    res = run_cmd("su -c '/system/bin/pm help'", timeout=5)
    return res.returncode == 0 and bool(re.search(r'clear[^\n]*--cache-only', res.stdout or ''))


def clear_app_cache_only(package):
    """Clear only the selected primary-user app cache, without stopping/relaunching it."""
    if not valid_pkg(package):
        return False, 'invalid package name'
    res = run_cmd(f"su -c '/system/bin/pm clear --cache-only --user 0 {package}'", timeout=15)
    ok = res.returncode == 0 and any(line.strip() == 'Success' for line in (res.stdout or '').splitlines())
    detail = ((res.stdout or '') + ' ' + (res.stderr or '')).strip().replace('\n', ' ')[:180]
    return ok, ('cache cleared' if ok else f'cache-only cleanup failed (exit {res.returncode}): {detail}')


_DISCONNECT_RE = r'error code: ?(288|277)|disconnected from the experience|disconnectreason'
_EVENT_RE = (_DISCONNECT_RE + r'|SingleSurfaceApp\] (setStage: |userDidLogin|returnToLuaApp: |leaveUGCGame)|'
             r'Connection accepted|NetworkClient\] Client:Disconnect|Disconnection Notification|'
             r'JNIAppBridge\] nativeAppBridgeV2LeaveGame:')
LOG_SETTLE_SECONDS = 3  # quiet time after the home surface reloads before we trust it
TELEPORT_TEARDOWN_SECONDS = 10  # Client:Disconnect this soon after a join is the old connection closing
LEAVE_QUIET_SECONDS = 15  # a leave with nothing after it for this long is a real disconnect
_roblox_home_observations = {}  # package -> (file/event signature, monotonic first seen)

def _log_seconds(raw):
    """App-relative timestamp (seconds) of a grep'd or tailed Player log line."""
    m = re.search(r'Z,(\d+(?:\.\d+)?),', raw or '')
    return float(m.group(1)) if m else None

def _classify_log_events(events, tail_t):
    """Walk Roblox log events in order and return (state, last_event_time).

    States: 'home' (LuaApp surface), 'ingame' (server connection accepted after
    the game stage started), 'joining' (game stage started, no connection yet),
    'disconnected' (error screen / kicked) or 'loading' (app starting, no signal).
    `events` are raw log lines; `tail_t` is the timestamp of the log's last line.
    A teleport logs Client:Disconnect for the OLD connection right after the new
    one is accepted, so a soft disconnect within TELEPORT_TEARDOWN_SECONDS of a
    join is teardown, not a leave. A real leave with nothing after it for
    LEAVE_QUIET_SECONDS counts as disconnected.
    """
    state, last_t, join_t = 'loading', None, None
    pending_leave = None  # time of a soft/hard leave that nothing has superseded
    for line in events:
        t = _log_seconds(line)
        if re.search(_DISCONNECT_RE, line, re.IGNORECASE):
            state, pending_leave = 'disconnected', None
        elif re.search(r'setStage: \(stage:(\w+)\)', line):
            stage = re.search(r'setStage: \(stage:(\w+)\)', line).group(1)
            pending_leave = None
            state = {'LuaApp': 'home', 'UGCGame': 'joining'}.get(stage, 'loading')
            join_t = None
        elif re.search(r'userDidLogin|returnToLuaApp: \(stage:LuaApp\)', line):
            state, pending_leave = 'home', None
        elif 'Connection accepted' in line:
            state, pending_leave, join_t = 'ingame', None, t
        elif re.search(r'Client:Disconnect', line):
            if state == 'ingame' and t is not None and join_t is not None and t - join_t < TELEPORT_TEARDOWN_SECONDS:
                continue  # old connection torn down after a teleport
            if state in ('ingame', 'joining'):
                pending_leave = t if t is not None else tail_t
        elif re.search(r'Disconnection Notification|leaveUGCGame|nativeAppBridgeV2LeaveGame', line):
            if state in ('ingame', 'joining'):
                pending_leave = t if t is not None else tail_t
        else:
            continue
        last_t = t if t is not None else last_t
    if pending_leave is not None and state in ('ingame', 'joining'):
        if tail_t is not None and tail_t - pending_leave >= LEAVE_QUIET_SECONDS:
            return 'disconnected', pending_leave
        return 'loading', pending_leave  # leaving; wait to see whether it returns Home or rejoins
    return state, last_t

def get_roblox_log_state(package):
    """Classify the current Roblox session from its newest Player log.

    One grep pulls the recent session events (stage changes, connection,
    leave/disconnect markers) and `_classify_log_events` replays them in order,
    so a later LuaApp return overrides an old connection and a later UGCGame
    start invalidates old Home. Home must be stable for LOG_SETTLE_SECONDS.
    Returns 'home' | 'ingame' | 'joining' | 'disconnected' | 'loading', or None
    when the log is missing/unreadable (None never triggers a rejoin).
    """
    if not valid_pkg(package):
        return None
    script = (
        f'F={_newest_logs_sh(package)}; [ -n "$F" ] && [ -r "$F" ] || exit 3; '
        'printf "F=%s\\n" "$F"; '
        'printf "T=%s\\n" "$(tail -n 1 "$F" | cut -c1-70)"; '
        f"grep -a -i -E '{_EVENT_RE}' \"$F\" | tail -n 60 | cut -c1-110 | sed 's/^/E=/'; true"
    )
    res = run_cmd(f"su -c {shlex.quote(script)}", timeout=8)
    out = res.stdout or ''
    m_f, m_t = re.search(r'^F=([^\r\n]+)', out, re.MULTILINE), re.search(r'^T=([^\r\n]*)', out, re.MULTILINE)
    if res.returncode != 0 or not m_f or not m_t:
        _roblox_home_observations.pop(package, None)
        return None
    events = re.findall(r'^E=([^\r\n]*)', out, re.MULTILINE)
    tail_t = _log_seconds(m_t.group(1))
    state, event_t = _classify_log_events(events, tail_t)
    if state == 'home':
        signature = (m_f.group(1), event_t, len(events))
        now = time.monotonic()
        previous = _roblox_home_observations.get(package)
        first_seen = previous[1] if previous and previous[0] == signature else now
        _roblox_home_observations[package] = (signature, first_seen)
        log_settled = event_t is not None and tail_t is not None and tail_t - event_t >= LOG_SETTLE_SECONDS
        return 'home' if log_settled or now - first_seen >= LOG_SETTLE_SECONDS else 'loading'
    _roblox_home_observations.pop(package, None)
    return state

def launch_packages_in_order(packages, cfg, stop_event=None):
    """Manual launch queue: wait five seconds between dispatches, not for Ingame."""
    stop_event = stop_event or threading.Event()
    next_launch_at = 0.0
    attempted = set()
    all_ok = True
    for pkg in packages:
        if stop_event.is_set():
            return False
        gid = _resolve_package_game_id(pkg, cfg)
        if not gid or not _build_launch_urls(gid):
            print(f"[{pkg}] Invalid game setting; skipping this app.")
            all_ok = False
            continue
        delay = max(0.0, next_launch_at - time.monotonic())
        if delay and stop_event.wait(delay):
            return False
        print(f"Launching {pkg}; next app waits {CLONE_LAUNCH_DELAY_SECONDS} seconds, not for Ingame...")
        if cfg.get('force_landscape', True):
            force_landscape(force=True)  # the window must start in landscape or it is clamped to the portrait width
            hold_landscape()  # start re-asserting now, not after dispatch (see _loop's launch())
        if cfg.get('auto_sort', True):  # a window that STARTS now opens already in its slot
            place_package(pkg, packages)
        apply_graphics(pkg, cfg)
        outcome = launch_game(pkg, gid)
        next_launch_at = time.monotonic() + CLONE_LAUNCH_DELAY_SECONDS
        attempted.add(pkg)
        if outcome is not True:
            all_ok = False
            print(f"[{pkg}] " + ('Dispatch outcome unknown; no immediate fallback.' if outcome is None
                                  else 'Launch failed; continuing with the next app after the delay.'))
    return all_ok


# ==============================================================================
# 2. DEVICE & SYSTEM STATISTICS
# ==============================================================================

_prev_idle = None
_prev_total = None
_prev_stat_content = None
_last_cpu_pct = 0.0
_proc_read_mode = {}   # path -> 'direct' | 'su' | 'unavailable', decided once per path
_proc_su_cache = {}    # path -> (content, timestamp) — last successful su read

SU_READ_MIN_INTERVAL = 5  # seconds between su re-reads of the same /proc path — matches the dashboard's 5s redraw cadence so stats actually refresh on screen instead of appearing frozen for multiple frames

def _read_proc_file(path, timeout=2):
    """Reads a /proc file, remembering which method actually works so we
    don't keep re-trying a failing one. The dashboard calls this every ~5s
    for as long as it's open — if a path needs su and su ALSO fails (or
    isn't granted), retrying su every single frame forever was itself the
    likely cause of the dashboard appearing to hang/not show up: repeated
    su invocations can trigger root-manager prompts or delays that steal
    focus from Termux. Once a path is confirmed 'unavailable' we stop
    invoking su for it entirely instead of retrying forever, and even when
    su DOES work we throttle re-invoking it to once every
    SU_READ_MIN_INTERVAL seconds (reusing the last reading in between)
    rather than shelling out to su on every single dashboard frame."""
    mode = _proc_read_mode.get(path)

    if mode != 'su':
        try:
            with open(path) as f:
                content = f.read()
            _proc_read_mode[path] = 'direct'
            return content
        except Exception:
            pass

    if mode != 'unavailable':
        cached = _proc_su_cache.get(path)
        if cached and (time.time() - cached[1]) < SU_READ_MIN_INTERVAL:
            return cached[0]
        res = run_cmd(f"su -c 'cat {path}'", timeout=timeout)
        if res.stdout:
            _proc_read_mode[path] = 'su'
            _proc_su_cache[path] = (res.stdout, time.time())
            return res.stdout
        if cached:
            return cached[0]

    _proc_read_mode[path] = 'unavailable'
    return None

def get_cpu_usage():
    """Reads /proc/stat's aggregate 'cpu' line and diffs it against the
    previous read to get a % since last call. Direct open() fails with
    PermissionError on many Android 8+ devices — /proc/stat is restricted
    to root for non-privileged apps (Termux included) by SELinux/hidepid —
    which silently swallowed the exception and made CPU sit frozen at
    0.0% forever.

    _read_proc_file() throttles su-based reads and reuses the last content
    string in between (see SU_READ_MIN_INTERVAL). Diffing against that same
    unchanged content would produce a 0 delta and report 0% on every one of
    those repeated calls, so this only recomputes the percentage when the
    underlying content actually changed, holding the last real reading
    otherwise instead of flickering to 0%."""
    global _prev_idle, _prev_total, _prev_stat_content, _last_cpu_pct
    try:
        content = _read_proc_file('/proc/stat')
        if not content:
            return _last_cpu_pct
        if content == _prev_stat_content:
            return _last_cpu_pct
        _prev_stat_content = content

        line = content.split('\n', 1)[0]
        fields = line.split()
        idle = int(fields[4])
        total = sum(int(x) for x in fields[1:8])
        if _prev_idle is None:
            _prev_idle, _prev_total = idle, total
            return _last_cpu_pct
        idle_diff = idle - _prev_idle
        total_diff = total - _prev_total
        _prev_idle, _prev_total = idle, total
        if total_diff == 0:
            return _last_cpu_pct
        _last_cpu_pct = round((1.0 - idle_diff / total_diff) * 100, 1)
        return _last_cpu_pct
    except Exception:
        return _last_cpu_pct

_last_ram_usage = (0.0, 0.0)
_last_ram_time = 0.0
RAM_CACHE_TTL = 15.0  # seconds

def _kb_to_gb(kb):
    return round(kb / 1024 / 1024, 2)

def _ram_from_proc_meminfo():
    """(used_kb, total_kb) from /proc/meminfo, or None. Cheap: no process spawn when readable."""
    content = _read_proc_file('/proc/meminfo') or ''
    meminfo = {}
    for line in content.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            meminfo[parts[0].rstrip(':')] = int(parts[1])
    total_kb = meminfo.get('MemTotal', 0)
    if total_kb <= 0:
        return None
    avail_kb = meminfo.get('MemAvailable') or (meminfo.get('MemFree', 0) + meminfo.get('Buffers', 0) + meminfo.get('Cached', 0))
    return max(0, total_kb - avail_kb), total_kb

def _ram_from_dumpsys():
    """(used_kb, total_kb) from `dumpsys meminfo`, or None. Heavy: only a fallback."""
    for dump_cmd in ("su -c 'dumpsys meminfo'", 'dumpsys meminfo'):
        res = run_cmd(dump_cmd, timeout=3)
        if res.returncode != 0 or not res.stdout.strip():
            continue
        values = {}
        for label in ('Total RAM', 'Free RAM', 'Used RAM'):
            m = re.search(rf'{label}:\s*([\d,]+)\s*K', res.stdout)
            values[label] = int(m.group(1).replace(',', '')) if m else 0
        total_kb = values['Total RAM']
        if total_kb > 0:
            used_kb = values['Used RAM'] or max(0, total_kb - values['Free RAM'])
            return used_kb, total_kb
    return None

def get_ram_usage():
    """Live system RAM (used_gb, total_gb), cached for RAM_CACHE_TTL seconds.
    /proc/meminfo is tried first because `dumpsys meminfo` is expensive and,
    when polled every dashboard frame, crashes constrained Android shells."""
    global _last_ram_usage, _last_ram_time
    now = time.time()
    if now - _last_ram_time < RAM_CACHE_TTL and _last_ram_usage[1] > 0:
        return _last_ram_usage
    try:
        reading = _ram_from_proc_meminfo() or _ram_from_dumpsys()
        if reading:
            _last_ram_usage = (_kb_to_gb(reading[0]), _kb_to_gb(reading[1]))
    except Exception:
        pass
    _last_ram_time = now  # also throttle failures so a broken reader isn't retried every frame
    return _last_ram_usage

_process_ram_cache = {}  # package -> (ram_mb | None, timestamp)

def _parse_process_ram_kb(content):
    """Parse aggregate PSS in kB from human-readable or CSV dumpsys output."""
    if not content:
        return None

    match = re.search(r'\bTOTAL\s+PSS:\s*([\d,]+)', content, re.IGNORECASE)
    if match:
        return int(match.group(1).replace(',', ''))

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.lower().startswith('total,'):
            fields = [field.strip().replace(',', '') for field in line.split(',')]
            for field in fields[1:]:
                if field.isdigit():
                    return int(field)
        match = re.match(r'^TOTAL\s*:?[ \t]+([\d,]+)\b', line, re.IGNORECASE)
        if match:
            return int(match.group(1).replace(',', ''))
    return None

def get_process_ram(package, force=False):
    """Return total app-process memory in MB, preferring aggregate PSS."""
    package = str(package or '').strip()
    if not valid_pkg(package):
        return None

    now = time.time()
    refresh = max(10.0, float(config.get('app_ram_refresh_interval', 30)))
    cached = _process_ram_cache.get(package)
    if cached and not force and (now - cached[1]) < refresh:
        return cached[0]

    ram_kb = None
    for command in (
        f"su -c 'dumpsys meminfo {package}'",
        f'dumpsys meminfo {package}',
        f"su -c 'dumpsys meminfo {package} -c'",
    ):
        result = run_cmd(command, timeout=5)
        if result.returncode == 0 and result.stdout:
            ram_kb = _parse_process_ram_kb(result.stdout)
            if ram_kb is not None:
                break

    if ram_kb is None:
        # Kernel fallback: sum PSS for every process owned by this package.
        # VmRSS is used only on kernels without smaps_rollup.
        script = (
            f'for p in $(pidof {package} 2>/dev/null); do '
            'if [ -r /proc/$p/smaps_rollup ]; then '
            "awk '/^Pss:/{print $2; exit}' /proc/$p/smaps_rollup 2>/dev/null; "
            'else '
            "awk '/^VmRSS:/{print $2; exit}' /proc/$p/status 2>/dev/null; "
            'fi; done'
        )
        for command in (f'su -c {shlex.quote(script)}', script):
            result = run_cmd(command, timeout=5)
            values = [int(value) for value in result.stdout.split() if value.isdigit()]
            if values:
                ram_kb = sum(values)
                break

    ram_mb = max(1, round(ram_kb / 1024)) if ram_kb and ram_kb > 0 else None
    _process_ram_cache[package] = (ram_mb, now)
    return ram_mb

def format_process_ram(ram_mb):
    return f'{int(ram_mb)} MB' if isinstance(ram_mb, (int, float)) and ram_mb > 0 else 'N/A'

_device_name_cache = None

def get_device_name():
    global _device_name_cache
    if _device_name_cache is None:
        _device_name_cache = run_cmd('getprop ro.product.model', timeout=3).stdout.strip() or 'Unknown'
    return _device_name_cache

def format_uptime(seconds):
    h, rem = divmod(int(seconds), 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}h:{m:02d}m:{sec:02d}s"

def take_screenshot(output_path=None):
    """Capture as root (via run_cmd so su -> vu works on cloud phones), then copy
    the PNG into a Termux-owned file and clean up the temporary /sdcard copy."""
    output_path = output_path or os.path.join(os.path.expanduser('~'), '.rei_rejoin_screenshot.png')
    root_path = '/sdcard/rei_rejoin_webhook.png'
    try:
        command = f"su -c 'screencap -p {root_path} && base64 {root_path}; rc=$?; rm -f {root_path}; exit $rc'"
        result = run_cmd(command, timeout=15)
        image_data = base64.b64decode((result.stdout or '').encode('ascii', errors='ignore'), validate=False)
        if result.returncode == 0 and image_data.startswith(b'\x89PNG\r\n\x1a\n'):
            with open(output_path, 'wb') as image_file:
                image_file.write(image_data)
            return output_path
        print(f'[!] Screenshot capture did not produce a PNG (exit {result.returncode}).')
    except Exception as e:
        print(f'[!] Screenshot capture error: {e}')
    return None

def normalize_webhook_url(webhook_url):
    """Normalize pasted webhook links and reject malformed URLs."""
    url = str(webhook_url or '').strip().replace('https>://', 'https://').replace('http>://', 'http://').replace('https>', 'https:').replace('http>', 'http:')
    markdown_match = re.fullmatch(r'\[(https?://[^\]]+)\]\(https?://[^)]+\)', url)
    if markdown_match:
        url = markdown_match.group(1)
    parsed = urllib.parse.urlparse(url)
    return url if parsed.scheme in ('https', 'http') and parsed.netloc else ''

# ==============================================================================
# 3. DISCORD WEBHOOK SENDER
# ==============================================================================

def send_discord_webhook(webhook_url, statuses=None, start_time=None):
    webhook_url = normalize_webhook_url(webhook_url)
    if not webhook_url:
        print('[!] Invalid Discord webhook URL. Paste the full https://discord.com/api/webhooks/... URL.')
        return

    cpu = get_cpu_usage()
    used_ram, total_ram = get_ram_usage()
    device = get_device_name()
    uptime_sec = time.time() - (start_time or time.time())
    uptime = format_uptime(uptime_sec)

    app_lines = ''
    if statuses:
        parts = []
        for i, (pkg, info) in enumerate(statuses.items(), 1):
            status = info.get('status', 'Unknown')
            ram = format_process_ram(info.get('ram_mb'))
            parts.append(
                f'**{i}.** {status} | `{pkg}`\n'
                f'    App RAM: {ram}'
            )
        if parts:
            app_lines = '\n'.join(parts)

    description = (
        f'**Device:** {device}\n'
        f'**Monitor Uptime:** {uptime}\n'
        f'**CPU:** {cpu}% / 100%\n'
        f'**RAM:** {used_ram:.2f} / {total_ram:.2f} GB\n'
    )
    if app_lines:
        description += f'\n**Application Details:**\n{app_lines}'

    embed = {
        'title': 'REI REJOIN Core',
        'description': description,
        'color': 0x00CCCC,
        'footer': {'text': 'Roblox Account Manager CLI'},
    }

    payload = {'embeds': [embed]}
    screenshot_path = take_screenshot()
    has_shot = bool(screenshot_path and os.path.exists(screenshot_path))
    if has_shot:
        embed['image'] = {'url': 'attachment://screenshot.png'}
        payload['attachments'] = [{'id': 0, 'filename': 'screenshot.png'}]

    sent = _post_webhook_curl(webhook_url, payload, screenshot_path if has_shot else None)
    if not sent:
        sent = _post_webhook_urllib(webhook_url, payload, screenshot_path if has_shot else None)
    if sent:
        print('[+] Webhook sent with screenshot.' if has_shot else '[+] Webhook JSON sent.')

def _post_webhook_curl(webhook_url, payload, screenshot_path):
    """curl is the most reliable Discord transport on Termux. Prefer /system/bin/curl
    with LD_LIBRARY_PATH cleared when present so Termux's bundled libssl can't break it."""
    use_system_curl = os.access('/system/bin/curl', os.X_OK)
    curl_bin = '/system/bin/curl' if use_system_curl else 'curl'
    args = [curl_bin, '--noproxy', '*', '-sS', '-o', '/dev/null', '-w', '%{http_code}', '-X', 'POST',
            '-F', 'payload_json=' + json.dumps(payload)]
    if screenshot_path:
        args += ['-F', 'files[0]=@' + screenshot_path + ';type=image/png']
    args.append(webhook_url)
    try:
        run_kwargs = {'capture_output': True, 'text': True, 'timeout': 30}
        if use_system_curl:
            env = dict(os.environ)
            env.pop('LD_LIBRARY_PATH', None)
            run_kwargs['env'] = env
        result = subprocess.run(args, **run_kwargs)
        if result.returncode == 0 and result.stdout.strip().startswith('2'):
            return True
        print(f"[!] curl webhook send failed: {result.stderr.strip() or result.stdout.strip()}")
    except Exception as e:
        print(f"[!] curl webhook send error: {e}")
    return False

def _post_webhook_urllib(webhook_url, payload, screenshot_path):
    """Fallback transport: multipart when a screenshot exists, otherwise plain JSON."""
    # Ignore malformed Android/Termux proxy environment variables.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        if screenshot_path:
            boundary = '----ReiRejoinBoundary7MA4YWxkTrZu0gW'
            with open(screenshot_path, 'rb') as f:
                img_data = f.read()
            body = b'\r\n'.join([
                f'--{boundary}'.encode(),
                b'Content-Disposition: form-data; name="payload_json"',
                b'Content-Type: application/json',
                b'',
                json.dumps(payload).encode('utf-8'),
                f'--{boundary}'.encode(),
                b'Content-Disposition: form-data; name="files[0]"; filename="screenshot.png"',
                b'Content-Type: image/png',
                b'',
                img_data,
                f'--{boundary}--'.encode(),
                b'',
            ])
            content_type = f'multipart/form-data; boundary={boundary}'
        else:
            body, content_type = json.dumps(payload).encode('utf-8'), 'application/json'
        req = urllib.request.Request(webhook_url, data=body, headers={'Content-Type': content_type}, method='POST')
        opener.open(req, timeout=20).close()
        return True
    except Exception as e:
        print(f"[!] Webhook send error: {e}")
        return False

class WebhookThread(threading.Thread):
    def __init__(self, webhook_url, interval, get_status_fn, start_time):
        super().__init__(daemon=True)
        self.webhook_url = webhook_url
        self.interval = interval
        self.get_status_fn = get_status_fn
        self.start_time = start_time
        self.stop_event = threading.Event()

    def run(self):
        while not self.stop_event.is_set():
            try:
                send_discord_webhook(self.webhook_url, self.get_status_fn(), self.start_time)
            except Exception as e:
                print(f"[!] Webhook thread error: {e}")
            self.stop_event.wait(max(10, self.interval))

    def stop(self):
        self.stop_event.set()

class AppRamThread(threading.Thread):
    """Sample per-app RAM away from the dashboard and rejoin loops."""
    def __init__(self, packages, interval, set_ram_fn):
        super().__init__(daemon=True)
        self.packages = list(packages)
        self.interval = max(10.0, float(interval))
        self.set_ram_fn = set_ram_fn
        self.stop_event = threading.Event()

    def run(self):
        while not self.stop_event.is_set():
            cycle_started = time.monotonic()
            any_value = False
            for package in self.packages:
                if self.stop_event.is_set():
                    return
                ram_mb = get_process_ram(package, force=True)
                any_value = any_value or ram_mb is not None
                self.set_ram_fn(package, ram_mb)
                # Warm username cache away from the dashboard UI thread when the app is alive.
                if ram_mb is not None and not _roblox_username_cache.get(package, ('', 0))[0]:
                    get_roblox_username(package)
                if self.stop_event.wait(0.1):
                    return
            elapsed = time.monotonic() - cycle_started
            next_interval = self.interval if any_value else min(5.0, self.interval)
            self.stop_event.wait(max(1.0, next_interval - elapsed))

    def stop(self):
        self.stop_event.set()

class CacheClearThread(threading.Thread):
    """Optional cache-only maintenance, five hours after start and each completed sweep."""
    def __init__(self, packages, stop_event, log_fn):
        super().__init__(daemon=True)
        self.packages = list(dict.fromkeys(p for p in packages if valid_pkg(p)))
        self.stop_event = stop_event
        self.log_fn = log_fn

    def run(self):
        deadline = time.monotonic() + CACHE_CLEAR_INTERVAL_SECONDS
        while not self.stop_event.wait(max(0.0, deadline - time.monotonic())):
            self.clear_once()
            # Schedule from completion so slow operations never create catch-up bursts.
            deadline = time.monotonic() + CACHE_CLEAR_INTERVAL_SECONDS

    def clear_once(self):
        if self.stop_event.is_set():
            return
        try:
            if not supports_cache_only_clear():
                self.log_fn('Cache-only cleanup skipped: pm --cache-only support/root probe unavailable; app data untouched')
                return
        except Exception as exc:
            self.log_fn(f'Cache-only support probe failed: {exc}; app data untouched')
            return
        for package in self.packages:
            # Wait interruptibly; never overlap launches or screen-global sorting input.
            while not self.stop_event.is_set():
                if _APP_CONTROL_LOCK.acquire(timeout=0.5):
                    break
            else:
                return
            try:
                if self.stop_event.is_set():
                    return
                ok, detail = clear_app_cache_only(package)
                self.log_fn(f'[{package}] Cache-only 5h cleanup: {detail}')
            except Exception as exc:
                self.log_fn(f'[{package}] Cache-only cleanup error: {exc}')
            finally:
                _APP_CONTROL_LOCK.release()
            if self.stop_event.wait(0.1):
                return

def drop_system_caches():
    """Best-effort: free cached/buffered system RAM without touching any running process.
    Needs root; a failure here is never fatal, just skipped."""
    run_cmd("su -c 'sync; echo 3 > /proc/sys/vm/drop_caches'", timeout=10)

def cold_restart_package(package, packages, cfg):
    """Stop then cold-launch one package the exact same way every other cold start in this
    script does (landscape lock/hold first if enabled, slot placement if enabled, then the
    real join intent) -- used by MaintenanceThread so a scheduled restart lands sorted and
    in landscape too, not just _loop()'s own rejoin path."""
    if cfg.get('force_landscape', True):
        force_landscape(force=True)
        hold_landscape()
    if cfg.get('auto_sort', True):
        place_package(package, packages)
    apply_graphics(package, cfg)
    return launch_game(package, _resolve_package_game_id(package, cfg))

class MaintenanceThread(threading.Thread):
    """Optional periodic RAM/CPU cleanup (Option 5, 'maintenance_interval_hours', 0 =
    disabled): every configured interval, drop cached system RAM and cold-restart every
    selected clone (kill_single_pid(), never am force-stop, then a normal cold launch) so
    each app's own accumulated memory/CPU drift resets too -- explicit user request to keep
    a long farming session smooth, without ever rebooting the whole cloud phone (far more
    disruptive and not reliably recoverable across cloud phone platforms, see CLAUDE.md)."""
    def __init__(self, packages, cfg, stop_event, log_fn):
        super().__init__(daemon=True)
        self.packages = list(dict.fromkeys(p for p in packages if valid_pkg(p)))
        self.cfg = cfg
        self.interval = max(1.0, float(cfg.get('maintenance_interval_hours', DEFAULT_CONFIG['maintenance_interval_hours'])) * 3600)
        self.stop_event = stop_event
        self.log_fn = log_fn

    def run(self):
        deadline = time.monotonic() + self.interval
        while not self.stop_event.wait(max(0.0, deadline - time.monotonic())):
            self.run_once()
            # Schedule from completion so slow restarts never create catch-up bursts.
            deadline = time.monotonic() + self.interval

    def run_once(self):
        if self.stop_event.is_set():
            return
        self.log_fn(f'Scheduled maintenance: dropping system caches and restarting {len(self.packages)} app(s)')
        drop_system_caches()
        for package in self.packages:
            while not self.stop_event.is_set():
                if _APP_CONTROL_LOCK.acquire(timeout=0.5):
                    break
            else:
                return
            try:
                if self.stop_event.is_set():
                    return
                kill_single_pid(package)
                time.sleep(2)
                ok = cold_restart_package(package, self.packages, self.cfg)
                self.log_fn(f"[{package}] Scheduled restart: {'accepted' if ok else 'failed'}")
            except Exception as exc:
                self.log_fn(f'[{package}] Scheduled maintenance error: {exc}')
            finally:
                _APP_CONTROL_LOCK.release()
            if self.stop_event.wait(0.1):
                return


# ==============================================================================
# 4. AUTO REJOIN MONITORING LOOP & LIVE DASHBOARD
# ==============================================================================

class TerminalRejoinLoop:
    def __init__(self):
        self.running = False
        self.status = {}
        self.last_launch = {}
        self.thread = None
        self.start_time = None
        self.webhook_thread = None
        self.app_ram_thread = None
        self.cache_clear_thread = None
        self.maintenance_thread = None
        self.recent_logs = []
        self.stop_event = None
        self.state_lock = threading.RLock()

    def log(self, msg):
        ts = time.strftime('%H:%M:%S')
        entry = f"[{ts}] {msg}"
        with self.state_lock:
            self.recent_logs.append(entry)
            if len(self.recent_logs) > 15:
                self.recent_logs.pop(0)

    def set_status(self, pkg, status_str, **details):
        with self.state_lock:
            current = dict(self.status.get(pkg, {}))
            current.update({'status': status_str, 'time': time.time()})
            current.update(details)
            self.status[pkg] = current

    def get_status(self):
        with self.state_lock:
            return {pkg: dict(info) for pkg, info in self.status.items()}

    def set_app_ram(self, pkg, ram_mb):
        with self.state_lock:
            self.status.setdefault(pkg, {}).update(ram_mb=ram_mb, ram_time=time.time())

    def recent_log_lines(self, count):
        with self.state_lock:
            return self.recent_logs[-count:]

    def start(self, cfg):
        if (self.running or (self.thread and self.thread.is_alive())
                or (self.cache_clear_thread and self.cache_clear_thread.is_alive())
                or (self.maintenance_thread and self.maintenance_thread.is_alive())):
            print("[!] Auto rejoin is already running.")
            return False

        packages = get_target_packages(cfg)
        if not packages:
            self.log("No Roblox packages selected or detected! Please select packages in Option 2.")
            return False

        self.running = True
        self.start_time = time.time()
        self.stop_event = threading.Event()

        self.app_ram_thread = AppRamThread(
            packages,
            float(cfg.get('app_ram_refresh_interval', 30)),
            self.set_app_ram,
        )
        self.app_ram_thread.start()

        if cfg.get('webhook_enabled') and cfg.get('webhook_url'):
            self.webhook_thread = WebhookThread(
                cfg.get('webhook_url'),
                float(cfg.get('webhook_interval', 60)),
                self.get_status,
                self.start_time
            )
            self.webhook_thread.start()

        self.thread = threading.Thread(
            target=self._run_loop,
            args=(list(packages), dict(cfg), self.stop_event),
            daemon=True
        )
        self.thread.start()
        if cfg.get('auto_cache_clear_enabled', False):
            self.cache_clear_thread = CacheClearThread(packages, self.stop_event, self.log)
            self.cache_clear_thread.start()
            self.log('Cache-only cleanup enabled: selected apps every 5 hours; no app data wipe')
        hours = float(cfg.get('maintenance_interval_hours', 0) or 0)
        if hours > 0:
            self.maintenance_thread = MaintenanceThread(packages, dict(cfg), self.stop_event, self.log)
            self.maintenance_thread.start()
            self.log(f'Scheduled maintenance enabled: cache drop + app restart every {hours:g}h')
        return True

    def stop(self):
        self.running = False
        if self.stop_event:
            self.stop_event.set()
        if self.cache_clear_thread:
            if self.cache_clear_thread is not threading.current_thread():
                self.cache_clear_thread.join(timeout=16)
            if not self.cache_clear_thread.is_alive():
                self.cache_clear_thread = None
        if self.maintenance_thread:
            if self.maintenance_thread is not threading.current_thread():
                self.maintenance_thread.join(timeout=16)
            if not self.maintenance_thread.is_alive():
                self.maintenance_thread = None
        if self.webhook_thread:
            self.webhook_thread.stop()
            if self.webhook_thread is not threading.current_thread():
                self.webhook_thread.join(timeout=2)
            self.webhook_thread = None
        if self.app_ram_thread:
            self.app_ram_thread.stop()
            if self.app_ram_thread is not threading.current_thread():
                self.app_ram_thread.join(timeout=6)
            self.app_ram_thread = None
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=8)
        stop_hold_landscape()
        if config.get('rotation_backup') and get_running_packages(get_target_packages(config)) == set():
            restore_rotation()  # clones are confirmed gone (not a failed root probe): back to user's rotation
        self.log("Auto rejoin loop stopped.")

    def render_live_dashboard(self, cfg):
        """Live-updating terminal dashboard. Fixed pipe-bordered table layout —
        one setting per line and one cell per column, so nothing depends on
        packing two colored strings onto a shared line (that packing was the
        source of the earlier misalignment). The terminal width is re-measured
        on every refresh (not just once at startup), so rotating the device
        mid-session realigns the layout on the very next redraw instead of
        leaving it broken until the app is restarted."""
        GREEN  = "\033[92m"
        RED    = "\033[91m"
        YELLOW = "\033[93m"
        CYAN   = "\033[96m"
        BLUE   = "\033[94m"
        BOLD   = "\033[1m"
        RESET  = "\033[0m"
        STATUS_STYLES = {
            'Ingame': (GREEN, 'Ingame'), 'Rejoining': (RED, 'Rejoining'), 'Rejoining Game': (RED, 'Rejoining'),
            'Queued': (YELLOW, 'Queued'), 'Launching': (CYAN, 'Launching'), 'Retry Wait': (YELLOW, 'Wait'),
            'Launch Failed': (RED, 'Failed'), 'Unknown': (YELLOW, 'Unknown'), 'Home Page': (YELLOW, 'Home'),
        }

        pkgs = get_target_packages(cfg)  # resolved once; per-frame package scans spawn many shells
        frame_lines = []

        def strip(s):
            return re.sub(r'\033\[[0-9;]*m', '', s)

        def out(s=""):
            """print() relies on the terminal translating '\\n' to CRLF (moving
            the cursor back to column 0). On a pty/terminal where that
            translation isn't happening, '\\n' only moves down a row and each
            line starts wherever the previous one's cursor ended up, producing
            a diagonal staircase effect. Writing '\\r\\n' explicitly makes the
            column-0 return independent of the terminal's line-ending mode.

            Lines are collected and written as ONE frame (see draw_frame) so the
            screen is never half-drawn and nothing scrolls into the scrollback."""
            frame_lines.append(str(s))

        def draw_frame():
            """Home the cursor, repaint every line (clearing to end of line) and clear below.
            The dashboard runs on the alternate screen, which has no scrollback, but a frame
            taller than the terminal would still scroll it, so keep only the bottom rows that fit
            (the table and activity log, not the title banner)."""
            try:
                rows = os.get_terminal_size().lines or 24
            except OSError:
                rows = 24
            lines = frame_lines[-max(1, rows - 1):]
            sys.stdout.write("\033[H" + "".join(line + "\033[K\r\n" for line in lines) + "\033[J")
            sys.stdout.flush()

        def detect_width(fallback):
            """Probe the real terminal width fresh each call. Reserves one
            trailing column: a line that exactly fills the terminal defers its
            wrap, sticking the next print's first char onto the same row.
            Uses os.get_terminal_size() (a plain ioctl syscall) instead of
            shelling out to 'stty size'/'tput cols' — forking a shell every
            5s to re-probe width was expensive enough on constrained
            Termux/VPhone devices to cause noticeable slowdowns/crashes while
            the dashboard was open. Falls back to the subprocess probe only
            if the syscall isn't available (e.g. stdout isn't a real tty)."""
            try:
                val = os.get_terminal_size().columns
                if val > 10:
                    return max(30, val - 1)
            except Exception:
                pass
            for cmd in ['stty size', 'tput cols']:
                try:
                    r = run_cmd(cmd, timeout=1)
                    parts = r.stdout.strip().split()
                    val = parts[-1] if parts else ''
                    if val.isdigit() and int(val) > 10:
                        return max(30, int(val) - 1)
                except Exception:
                    pass
            return fallback

        def build_layout(target_w):
            """Derive column widths + row-building helpers for one frame from
            a target total width. For N pipe-bordered columns, total width =
            sum(width) + 3*N + 1, so the content budget to split across
            columns is target - (3*N + 1)."""
            N = 6
            budget = max(20, target_w - (3 * N + 1))
            no_w, user_w, stat_w, ram_w = 1, 4, 10, 5
            remaining = max(8, budget - no_w - user_w - stat_w - ram_w)
            pkg_w  = max(4, remaining * 2 // 5)
            game_w = max(4, remaining - pkg_w)
            # Short header labels so they never overflow a narrow column on their own.
            cols = [("N", no_w), ("Usr", user_w), ("Pkg", pkg_w), ("Stat", stat_w), ("RAM", ram_w), ("Game", game_w)]
            total_w = sum(w + 3 for _, w in cols) + 1  # " val " + trailing "|" per col, + leading "|"

            def cell(val, width):
                """' val ' padded so the VISIBLE length (ANSI codes excluded) is
                width+2, matching the separator's '-' * (width+2) segments
                exactly. Truncates as a safety net so a too-long value can
                never push the column (and every column after it) out of
                alignment."""
                s = str(val)
                vis = len(strip(s))
                if vis > width:
                    plain = strip(s)
                    s = (plain[:max(1, width - 1)] + '.') if width >= 1 else ''
                    vis = len(s)
                return f" {s}{' ' * max(0, width - vis)} "

            def pipe_row(cells_and_widths):
                return "|" + "|".join(cell(v, w) for v, w in cells_and_widths) + "|"

            def table_row(values):
                return pipe_row(zip(values, (w for _, w in cols)))

            sep = "-" * total_w
            table_sep = "|" + "|".join("-" * (w + 2) for _, w in cols) + "|"

            # Two stat columns sized to sum to total_w: for N cells, overhead
            # is 3*N+1 (each cell is width+2 chars, plus N+1 pipes).
            stat_w = total_w - (3 * 2 + 1)
            cpu_w  = stat_w // 2
            ram_w  = stat_w - cpu_w

            return cols, total_w, cell, pipe_row, table_row, sep, table_sep, cpu_w, ram_w

        input_fd = None
        saved_terminal_mode = None
        termios_module = None
        stdin_eof = False
        dashboard_started = time.monotonic()
        try:
            if os.name == 'posix':
                import termios
                import tty
                candidate_fd = sys.stdin.fileno()
                if os.isatty(candidate_fd):
                    saved_terminal_mode = termios.tcgetattr(candidate_fd)
                    tty.setcbreak(candidate_fd)
                    # Discard any leftover CR/LF from pressing Enter on "Select option: 8".
                    termios.tcflush(candidate_fd, termios.TCIFLUSH)
                    input_fd = candidate_fd
                    termios_module = termios

            # Alternate screen: no scrollback, so frames can't pile up in history; the menu comes back intact.
            sys.stdout.write("\033[?1049h\033[?25l")
            sys.stdout.flush()
            while self.running:
                frame_started = time.monotonic()
                frame_lines.clear()

                target_w = detect_width(cfg.get('dashboard_width', 40))
                COLS, TOTAL_W, cell, pipe_row, table_row, SEP, TABLE_SEP, cpu_w, ram_w = build_layout(target_w)

                w_st = f"{GREEN}Enable{RESET}"  if cfg.get('webhook_enabled')       else f"{RED}Disable{RESET}"
                c_st = f"{GREEN}Enable{RESET}"  if cfg.get('clear_cache')           else f"{RED}Disable{RESET}"
                cache_st = f"{GREEN}Enable{RESET}" if cfg.get('auto_cache_clear_enabled') else f"{RED}Disable{RESET}"
                game_mode = game_mode_label(cfg)

                cpu = get_cpu_usage()
                used_ram, total_ram = get_ram_usage()
                uptime = format_uptime(time.time() - (self.start_time or time.time()))

                # ── Header ────────────────────────────────────────
                title = "REI REJOIN"
                pad = max(0, (TOTAL_W - len(f">>> {title} <<<")) // 2)
                out(f"{BOLD}{CYAN}{' ' * pad}>>> {title} <<<{RESET}")
                out(f"{BLUE}Discord: discord.gg/5G3cStpbcx{RESET}")
                out(f"{BLUE}By seisen_{RESET}")
                out(f"{CYAN}GAME MODE: {game_mode}{RESET}")
                out(f"WEBHOOK: {w_st}")
                out(f"DATA ON REJOIN: {c_st}")
                out(f"CACHE ONLY (5H): {cache_st}")
                out(f"UPTIME: {uptime}")
                out(SEP)

                # ── Stats ──────────────────────────────────────────
                out(pipe_row([(f"Cpu usage: {cpu} %", cpu_w), (f"Ram usage: {used_ram:.2f} / {total_ram:.2f} GB", ram_w)]))
                
                if getattr(self, '_su_broken', False):
                    out(f"{RED}{BOLD}  [!] ROOT (SU) IS BROKEN/JAMMED! RESTART TERMUX OR REBOOT PHONE!{RESET}")
                
                out(SEP)

                # ── Table ──────────────────────────────────────────
                out(f"{BOLD}{table_row([label for label, _ in COLS])}{RESET}")
                out(TABLE_SEP)

                statuses = self.get_status()
                for idx, p in enumerate(pkgs, 1):
                    info_d = statuses.get(p, {})
                    st = info_d.get('status', 'Launching')
                    ram_mb = info_d.get('ram_mb')
                    ram_short = f"{int(ram_mb)}M" if isinstance(ram_mb, (int, float)) and ram_mb > 0 else "N/A"
                    color, label = STATUS_STYLES.get(st, ('', st[:9]))
                    out(table_row([idx, get_package_username(p, cfg, idx, allow_probe=False), p, f"{color}{label}{RESET}" if color else label,
                                   ram_short, _resolve_package_game_name(p, cfg)]))

                out(SEP)
                out(f"{BOLD}[Recent Activity Log]{RESET}")
                logs_to_show = self.recent_log_lines(3) or ["[i] Monitoring active packages..."]
                for l in logs_to_show:
                    out(f"  {l}")
                out(SEP)
                out(f"{BOLD}[Enter] Stop & Main Menu{RESET}")
                draw_frame()

                refresh_interval = max(0.5, float(cfg.get('dashboard_refresh_interval', 2)))
                deadline = frame_started + refresh_interval
                while self.running and time.monotonic() < deadline:
                    wait_time = min(0.1, max(0.0, deadline - time.monotonic()))
                    accept_stop_key = (time.monotonic() - dashboard_started) >= DASHBOARD_INPUT_GRACE_SECONDS
                    if input_fd is not None:
                        rlist, _, _ = select.select([input_fd], [], [], wait_time)
                        if rlist:
                            key = os.read(input_fd, 1)
                            if key in (b'\r', b'\n') and accept_stop_key:
                                self.stop()
                                break
                            # Ignore stray keys, terminal escape sequences, and any late
                            # double-Enter from selecting Option 8 during the startup grace window.
                    elif os.name == 'posix' and not stdin_eof:
                        rlist, _, _ = select.select([sys.stdin], [], [], wait_time)
                        if rlist:
                            line = sys.stdin.readline()
                            if line == '':
                                stdin_eof = True
                            elif line in ('\n', '\r', '\r\n') and accept_stop_key:
                                self.stop()
                                break
                    else:
                        time.sleep(wait_time)

        except KeyboardInterrupt:
            pass
        except Exception as e:
            self.log(f"[!] Dashboard error: {e}")
        finally:
            sys.stdout.write("\033[?25h\033[?1049l")  # show cursor, leave the alternate screen
            sys.stdout.flush()
            if input_fd is not None and saved_terminal_mode is not None:
                try:
                    termios_module.tcsetattr(input_fd, termios_module.TCSADRAIN, saved_terminal_mode)
                except Exception:
                    pass

    def _run_loop(self, packages, cfg, stop_event):
        """Thread entry: show a crash in the dashboard log instead of dying silently."""
        try:
            self._loop(packages, cfg, stop_event)
        except Exception as e:
            self.log(f"[!] Engine crashed: {e!r}")

    @staticmethod
    def _scan_logs_due(st, now, interval):
        """True at most once per interval per package (the log scan shells out as root)."""
        if now - st['log_at'] < interval:
            return False
        st['log_at'] = now
        return True

    def _loop(self, packages, cfg, stop_event):
        self._su_broken = not check_su_works()

        cooldown     = max(float(cfg.get('offline_wait', 15)), float(cfg.get('rejoin_cooldown', 10)))
        retry_limit  = int(cfg.get('retry_count', 3))
        retry_delay  = float(cfg.get('retry_delay', 30))
        grace        = float(cfg.get('launch_grace', 25))   # seconds after a launch before status checks begin
        home_enabled = cfg.get('home_rejoin_enabled', True)
        auto_sort    = cfg.get('auto_sort', True)
        poll         = min(float(cfg.get('check_interval', 2)), 5)
        auto_clear   = cfg.get('clear_cache', False)
        WINDOW_CHECK = 5    # seconds between activity dumps
        LOG_CHECK    = 8    # seconds between log scans while in a game
        FAST_CHECK   = 3    # ...and while not in a game, so a stuck home page is caught quickly
        # attempts: launches since last healthy; next: earliest next rejoin;
        # missed: consecutive checks with no live window; log_at: last log scan;
        # state: last Roblox log state; relinks: game links re-sent since the last healthy state
        state = {pkg: {'attempts': 0, 'next': 0.0, 'missed': 0, 'log_at': 0.0, 'state': 'loading', 'relinks': 0, 'slot_bad': False} for pkg in packages}
        last_window_check = 0.0
        next_launch_at = 0.0  # monotonic deadline shared by all initial/rejoin dispatches
        def launch(pkg, reason, prefer='component', cold=False):
            nonlocal next_launch_at
            with _APP_CONTROL_LOCK:
                if stop_event.is_set():
                    return
                delay = next_launch_at - time.monotonic()
                if delay > 0:
                    self.set_status(pkg, 'Queued', last_result=f"Next launch in {delay:.1f}s (5-second spacing)")
                    return False
                if cfg.get('force_landscape', True):
                    force_landscape(force=True)  # before the window starts, so its saved slot matches landscape
                    # Start the 0.2s re-assertion loop NOW, not after dispatch: a cold
                    # process can flip to portrait for a moment in its first second alive
                    # (before this was moved here, that flip landed in the gap between
                    # force_landscape()'s one-shot fix and hold_landscape() starting
                    # afterward), and a flip clamps the floating window to the portrait
                    # width, overwriting the correct slot place_package() just wrote
                    # (observed live: a slot's x=1248..1920 ends up saved as 528..1200).
                    hold_landscape()
                st = state[pkg]
                self.last_launch[pkg] = time.time()
                st['state'] = 'loading'
                if auto_sort and cold:  # a process about to START opens in its slot
                    place_package(pkg, packages)
                if cold:  # FastFlags apply only once, read at process start
                    apply_graphics(pkg, cfg)
                ok = launch_game(pkg, _resolve_package_game_id(pkg, cfg), prefer=prefer)
                # Cooldown/grace start after dispatch finishes, not before slow su calls.
                completed = time.time()
                next_launch_at = time.monotonic() + CLONE_LAUNCH_DELAY_SECONDS
                self.last_launch[pkg] = completed
                st.update(attempts=st['attempts'] + 1, next=completed + cooldown, missed=0, state='loading')
                result = 'accepted' if ok else ('dispatch unknown; checking state before retry' if ok is None else 'failed')
                self.set_status(pkg, 'Launching' if ok is not False else 'Launch Failed',
                                attempts=st['attempts'], next_retry=st['next'], last_result=f"{reason}: {result}")
                self.log(f"[{pkg}] {reason}: {result}; next launch after {CLONE_LAUNCH_DELAY_SECONDS}s")
                return True

        def retry_ready(pkg, now, reason):
            delay = next_launch_at - time.monotonic()
            if delay > 0:
                self.set_status(pkg, 'Queued', last_result=f"Next launch in {delay:.1f}s (5-second spacing)")
                return False
            st = state[pkg]
            if now < st['next']:
                self.set_status(pkg, 'Retry Wait', attempts=st['attempts'], next_retry=st['next'], last_result=reason)
                return False
            if st['attempts'] >= retry_limit:
                st.update(attempts=0, next=now + retry_delay)
                self.log(f"[{pkg}] Retry batch exhausted; waiting {int(retry_delay)}s")
                self.set_status(pkg, 'Retry Wait', attempts=retry_limit, next_retry=st['next'],
                                last_result='Retry batch exhausted')
                return False
            return True

        # Every Option 8 start is a fresh start (explicit user request): an already-running
        # package from before Termux was closed/reopened gets killed and cold-launched again,
        # never just monitored as-is -- that's the only way to guarantee its window gets
        # re-sorted and it rejoins clean. A failed process probe is unknown, never proof that
        # every selected app is closed, so it's deferred rather than guessed at.
        already_running = get_running_packages(packages)
        for i, pkg in enumerate(packages):
            if stop_event.is_set():
                break
            self.last_launch.pop(pkg, None)
            if already_running is None:
                state[pkg]['observed_at'] = time.time()
                self.set_status(pkg, 'Unknown', last_result='Process probe unavailable; launch deferred')
                continue
            if pkg in already_running:
                kill_single_pid(pkg)  # never am force-stop (see CLAUDE.md)
                time.sleep(2)
            dispatched = launch(pkg, 'Initial launch', cold=True)
            remaining = packages[i + 1:]
            if dispatched and remaining:
                if stop_event.wait(max(0.0, next_launch_at - time.monotonic())):
                    break

        if stop_event.wait(8):
            self._close_all(packages)
            return

        none_since = None
        while self.running and not stop_event.is_set():
            try:
                now = time.time()
                running = get_running_packages(packages)
                if running is None:  # probe failed; keep current state and retry next cycle
                    stop_event.wait(poll)
                    continue
                if cfg.get('force_landscape', True):
                    if running:
                        none_since = None
                        force_landscape()
                    else:  # none running for 20s (not just a rejoin gap): back to the user's rotation
                        none_since = none_since or now
                        if now - none_since >= 20:
                            restore_rotation()

                # A closed window can leave a cached PID. Confirm its absence
                # twice before relaunching; an unavailable dump never counts.
                if now - last_window_check >= WINDOW_CHECK:
                    last_window_check = now
                    windows = get_active_package_tasks(packages)
                    for pkg, st in state.items():
                        settled = now - self.last_launch.get(pkg, 0) >= grace
                        gone = windows is not None and pkg in running and settled and pkg not in windows
                        st['missed'] = st['missed'] + 1 if gone else 0
                        # A rotation flip can clamp the floating window to the wrong bounds
                        # moments into a cold process's life even with hold_landscape() running
                        # (observed to still happen occasionally). Catch that here instead of
                        # leaving the window stuck wrong until the user notices and relaunches
                        # it by hand -- retry_ready()'s existing attempts/cooldown/retry-delay
                        # machinery below throttles how often this can fire, same as every
                        # other rejoin reason, so this can't spin into a tight restart loop.
                        st['slot_bad'] = bool(auto_sort and settled and not gone
                                              and pkg in running and not window_slot_ok(pkg, packages))

                for pkg in packages:
                    if stop_event.is_set():
                        break
                    st = state[pkg]
                    window_closed = pkg in running and st['missed'] >= 2
                    slot_bad = pkg in running and not window_closed and st['slot_bad']

                    if pkg not in running or window_closed or slot_bad:
                        reason = ('Window closed' if window_closed else
                                  'Misplaced window; re-sorting' if slot_bad else
                                  'Process not running')
                        if retry_ready(pkg, now, reason):
                            self.set_status(pkg, 'Rejoining', attempts=st['attempts'] + 1)
                            if slot_bad:
                                kill_single_pid(pkg)  # must actually stop it first: place_package() only takes effect on the NEXT cold start
                                time.sleep(2)
                            if auto_clear:  # user opted in: wipes app data, which also stops the app
                                clear_app_cache(pkg)
                            launch(pkg, f"Rejoin attempt {st['attempts'] + 1}/{retry_limit} ({reason})", cold=(pkg not in running or slot_bad))
                        continue

                    # Process and window are alive.
                    since_launch = now - self.last_launch.get(pkg, st.get('observed_at', now))
                    if since_launch < grace:
                        self.set_status(pkg, 'Launching', attempts=0,
                                        last_result=f"Waiting for load ({int(grace - since_launch)}s)")
                    elif st['missed']:
                        self.set_status(pkg, 'Unknown', attempts=0, last_result='Window missing; confirming')
                    else:
                        if self._scan_logs_due(st, now, LOG_CHECK if st['state'] == 'ingame' else FAST_CHECK):
                            log_state = get_roblox_log_state(pkg)
                            if log_state is not None:  # unknown never changes anything
                                st['state'] = log_state
                                if log_state == 'ingame':
                                    st.update(relinks=0, attempts=0, next=0.0)
                            stuck_home = home_enabled and log_state == 'home'
                            if stuck_home or log_state == 'disconnected':
                                # Re-send the game link to the running app. It joins from the home page or
                                # a disconnect screen without restarting or force-stopping anything.
                                reason = 'Stuck on Home page' if stuck_home else 'Disconnected from server'
                                if not retry_ready(pkg, now, reason):
                                    continue
                                st['relinks'] += 1
                                self.log(f"[{pkg}] {reason} (per Roblox log); re-sending game link (#{st['relinks']})")
                                launch(pkg, reason, prefer='component' if st['relinks'] % 2 else 'package')
                                continue
                        if st['state'] == 'home':
                            self.set_status(pkg, 'Home Page', attempts=0, last_result='On Roblox home page')
                        elif st['state'] == 'ingame':
                            self.set_status(pkg, 'Ingame', attempts=0, last_result='Game join confirmed by log')
                        elif st['state'] == 'joining':
                            self.set_status(pkg, 'Launching', attempts=0, last_result='Joining the game server')
                        elif st['state'] == 'disconnected':
                            self.set_status(pkg, 'Rejoining', attempts=st['attempts'], last_result='Disconnected; rejoining')
                        else:
                            self.set_status(pkg, 'Launching', attempts=st['attempts'], last_result='Loading Roblox')
            except Exception as e:
                self.log(f"[!] Rejoin cycle error (continuing): {e}")

            stop_event.wait(poll)

        self._close_all(packages)

    def _close_all(self, packages):
        """Exiting Option 8 closes every package it was rejoining -- explicit user request,
        so nothing from the auto-rejoin loop is left running behind it. Single-process
        kill, never am force-stop (see CLAUDE.md)."""
        for pkg in packages:
            kill_single_pid(pkg)
            self.set_status(pkg, 'Stopped')

rejoin_engine = TerminalRejoinLoop()

# ==============================================================================
# 5. AUTOEXECUTE MANAGEMENT
# ==============================================================================

def list_autoexecute_files(folder_path):
    try:
        os.makedirs(folder_path, exist_ok=True)
        return sorted(os.listdir(folder_path))
    except Exception as e:
        print(f"[!] Error reading autoexecute folder: {e}")
        return []

def add_autoexecute_script(folder_path, filename, code):
    try:
        os.makedirs(folder_path, exist_ok=True)
        full_path = os.path.join(folder_path, filename)
        with open(full_path, 'w') as f:
            f.write(code)
        print(f"[+] Script saved to {full_path}")
        return True
    except Exception as e:
        print(f"[!] Failed to save script: {e}")
        return False

# ==============================================================================
# 6. INTERACTIVE CLI MENU & DAEMON MODE
# ==============================================================================

def print_banner():
    print("\n" + "=" * 60)
    print("        REI REJOIN ROBLOX ACCOUNT MANAGER - CLI CORE        ")
    print(f"      [{BUILD_VERSION}] - Updated: {BUILD_TIME}")
    print("=" * 60)

def show_status():
    print("\n--- [ SYSTEM & APP STATUS ] ---")
    device = get_device_name()
    cpu = get_cpu_usage()
    used_ram, total_ram = get_ram_usage()
    w, h = get_screen_size()
    print(f"Device: {device} | Screen Resolution: {w}x{h}")
    print(f"CPU: {cpu}% | RAM: {used_ram:.2f} / {total_ram:.2f} GB")
    print(f"Game Mode: {game_mode_label(config)}")

    roblox_pkgs = get_roblox_packages(force=True)
    running_now = get_running_packages(roblox_pkgs) or set()
    print(f"\nDetected Roblox & Executor Packages ({len(roblox_pkgs)}):")
    for pkg in roblox_pkgs:
        running = pkg in running_now
        status_str = "RUNNING" if running else "STOPPED"
        ram = format_process_ram(get_process_ram(pkg)) if running else 'N/A'
        selected = "*" if pkg in config.get('selected_packages', []) else " "
        pkg_gname = _resolve_package_game_name(pkg, config)
        print(f" [{selected}] {pkg:<22} {get_logged_in_name(pkg):<16} [{status_str:<7}] Game: {pkg_gname:<18} RAM: {ram}")
    print("=" * 60)

def pause():
    prompt("\nPress Enter to return to menu...")

def game_mode_label(cfg):
    return 'CUSTOM PER PACKAGE' if cfg.get('game_method') == 'each' else 'SAME GAME FOR ALL'

def set_selected_packages(packages):
    config['selected_packages'] = list(dict.fromkeys(packages))
    save_config()

def ask_int(label, key):
    """Prompt for an integer setting; blank or invalid input keeps the current value."""
    value = prompt(f"{label} [{config.get(key, DEFAULT_CONFIG.get(key))}]: ").strip()
    if value.isdigit():
        config[key] = int(value)

def ask_bool(label, key):
    value = prompt(f"{label} (y/n) [{config.get(key, False)}]: ").strip().lower()
    if value in ('y', 'n'):
        config[key] = (value == 'y')

def ask_choice(label, key, choices):
    """Prompt for one of `choices` (case-insensitive); blank or unmatched input keeps the current value."""
    current = config.get(key, DEFAULT_CONFIG.get(key))
    value = prompt(f"{label} ({'/'.join(choices)}) [{current}]: ").strip()
    matched = next((c for c in choices if c.lower() == value.lower()), None)
    if matched:
        config[key] = matched

def ask_json_dict(label, key):
    """Prompt for a raw {\"FFlagName\": \"Value\"} JSON object; blank keeps the current
    value, invalid JSON (or anything that isn't a JSON object) is rejected with a message
    and the current value kept."""
    print(f"{label} (current: {json.dumps(config.get(key, {}))})")
    value = prompt('Paste a JSON object (e.g. {"FFlagName": "True"}), or leave empty to keep current: ').strip()
    if not value:
        return
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, ValueError):
        print("[!] Invalid JSON; keeping current value.")
        return
    if isinstance(parsed, dict):
        config[key] = {str(k): str(v) for k, v in parsed.items()}
    else:
        print("[!] Must be a JSON object; keeping current value.")

def pick_game(header, allow_skip=False, id_width=15):
    """Show preset games and read a choice. Returns (name, id), or None when cancelled.
    Blank lines are ignored (some terminals send stray Enters), so only S cancels."""
    print(header)
    for idx, (gname, gid) in enumerate(PRESET_GAMES, 1):
        print(f"  {idx}. {gname} (ID: {gid})")
    print("  C. Custom Place ID or Private Server Link")
    print("  S. Cancel (keep current setting)")
    while True:
        choice = prompt("Choice: ").strip()
        if choice.upper() == 'S' or (not choice and allow_skip):
            return None
        if not choice:
            continue  # stray Enter: re-ask silently instead of an "Invalid choice ''" flood
        if choice.upper() == 'C':
            gid = prompt("  Enter Place ID / Link (S to go back): ").strip()
            if gid.upper() == 'S':
                continue
            if not gid:
                continue
            if not _build_launch_urls(gid):
                print("  [!] Invalid game setting. Enter a Place ID, Roblox game link, or private Server share link.")
                continue
            return (f"Game ({gid[:id_width]}...)" if len(gid) > id_width else f"Game ({gid})"), gid
        if choice.isdigit() and 1 <= int(choice) <= len(PRESET_GAMES):
            return PRESET_GAMES[int(choice) - 1]
        print(f"  [!] Invalid choice '{choice}'. Enter 1-{len(PRESET_GAMES)}, C, or S.")

def interactive_menu():
    load_config()

    while True:
        clear_terminal_screen()
        print_banner()
        print("1. View System & Package Status")
        print("2. Scan & Select Roblox Packages")
        print("3. Configure Game Setup (Place ID / Private Server Link)")
        print("4. Configure Webhook Settings")
        print("5. Configure Timing & Auto-rejoin Options")
        print("6. Dashboard Width Configuration")
        print("7. Autoexecute Script Manager")
        print("8. START Auto Rejoin Loop & Live Dashboard")
        print("9. STOP Auto Rejoin Loop")
        print("10. Test Launch Selected Package Now")
        print("11. Send Manual Discord Webhook Test")
        print("12. Save Top-Right Window Slots Now")
        print("13. Auto-Login Accounts From Cookie File (sets Option 2 + 3 automatically)")
        print("0. Exit CLI")
        choice = prompt("\nSelect option: ").strip()

        if choice == '1':
            show_status()
            pause()
        elif choice == '2':
            while True:
                roblox_pkgs = get_roblox_packages()

                print(f"\n--- [ DETECTED ROBLOX & CLONE APPS ({len(roblox_pkgs)}) ] ---")
                if not roblox_pkgs:
                    print("  [!] No standard Roblox/Executor packages detected.")
                    print("  -> Use option 'M' below to type a custom package name!")
                else:
                    for idx, p in enumerate(roblox_pkgs, 1):
                        sel = "✓ SELECTED" if p in config.get('selected_packages', []) else "  [   ]"
                        print(f"  {idx}. {p:<22} {get_logged_in_name(p):<18} {sel}")

                print("\nSelection Options:")
                print("  - Enter numbers (e.g. 1,2) to ADD packages to your selection")
                print("  - Type 'ALL' to select ALL detected Roblox packages")
                print("  - Type 'CLEAR' to deselect all packages")
                print("  - Type 'M' to enter custom package name manually")
                print("  - Type 'U' to set custom account names / usernames per package")
                print("  - Press Enter to keep current selection")
                indices = prompt("\nChoice: ").strip()

                cmd = indices.upper()
                selected = config.get('selected_packages', [])
                if cmd == 'ALL':
                    set_selected_packages(roblox_pkgs)
                elif cmd == 'CLEAR':
                    set_selected_packages([])
                elif cmd == 'U':
                    pkgs = selected or roblox_pkgs
                    print("\n[+] Configure custom account name / username for package:")
                    for p_i, p_name in enumerate(pkgs, 1):
                        print(f"  {p_i}. {p_name:<32} -> Current Name: {get_package_username(p_name, config, p_i)}")
                    uch = prompt("\nSelect Package Number: ").strip()
                    if uch.isdigit() and 1 <= int(uch) <= len(pkgs):
                        target_p = pkgs[int(uch) - 1]
                        new_u = prompt(f"Enter Account Username / Nickname for '{target_p}': ").strip()
                        if new_u:
                            config['package_account_names'][target_p] = new_u
                            save_config()
                            print(f"[+] Account name for {target_p} set to '{new_u}'")
                elif cmd == 'M':
                    custom_pkg = prompt("\nEnter exact Package Name (e.g. com.noka.client or free.nokaA): ").strip()
                    if valid_pkg(custom_pkg):
                        set_selected_packages(selected + [custom_pkg])
                    elif custom_pkg:
                        print("[!] Invalid package name.")
                elif indices:
                    chosen = list(selected)
                    for item in indices.split(','):
                        item = item.strip()
                        if '.' in item and valid_pkg(item):
                            chosen.append(item)
                        elif item.isdigit() and 0 <= int(item) - 1 < len(roblox_pkgs):
                            chosen.append(roblox_pkgs[int(item) - 1])
                    set_selected_packages(chosen)

                print("\n--- [ CURRENT SELECTED PACKAGES ] ---")
                if config.get('selected_packages'):
                    for p in config.get('selected_packages'):
                        print(f"  ✓ {p}")
                else:
                    print("  (None selected)")

                again = prompt("\nAdd/change another package now? (y/n, default n): ").strip().lower()
                if again != 'y':
                    break
            pause()

        elif choice == '3':
            while True:
                print("\n--- [ CONFIGURE GAME SETUP ] ---")
                print(f"Current Game Mode: {game_mode_label(config)}")
                print(f"Global Game Setting: {config.get('game_name', 'None')} ({config.get('game_id', 'N/A')})")
                print("\nSetup Options:")
                print("  1. Apply Same Game to ALL Packages")
                print("  2. Assign Custom Game PER Package (Roblox 1 -> Game A, Roblox 2 -> Game B)")
                gmode = prompt("\nSelect Mode (1 or 2, default 1): ").strip()

                if gmode == '2':
                    config['game_method'] = 'each'
                    pkgs = get_target_packages(config)
                    if not pkgs:
                        print("  [!] No Roblox packages detected or selected. Please select packages in Option 2 first!")
                    else:
                        print(f"\n[+] Configuring individual games for {len(pkgs)} package(s):")
                        for p_idx, pkg in enumerate(pkgs, 1):
                            print("\n" + "-" * 50)
                            print(f"[{p_idx}/{len(pkgs)}] Package: {pkg}")
                            print(f"Current Game: {_resolve_package_game_name(pkg, config)}")
                            picked = pick_game("Select Game for this package:", allow_skip=True, id_width=12)
                            if picked:
                                config['package_game_names'][pkg], config['package_games'][pkg] = picked
                    save_config()
                    print("\n[+] Per-Package Game Configurations Saved:")
                    for pkg in get_target_packages(config):
                        print(f"  ✓ {pkg:<30} -> {_resolve_package_game_name(pkg, config)}")
                else:
                    picked = pick_game("\nPreset Games (Applies to ALL packages):")
                    if picked:
                        config['game_method'] = 'all'
                        config['game_name'], config['game_id'] = picked
                        save_config()
                        print(f"\n[+] Active Game ID / Link Set for ALL packages: {config.get('game_name')} ({config.get('game_id')})")
                    else:
                        print("\n[i] Cancelled. Game setting unchanged.")

                again = prompt("\nConfigure another game/package now? (y/n, default n): ").strip().lower()
                if again != 'y':
                    break
            pause()

        elif choice == '4':
            print(f"\nCurrent Webhook: {config.get('webhook_url', 'None')}")
            wurl = prompt("Enter Discord Webhook URL (leave empty to keep current): ").strip()
            if wurl:
                config['webhook_url'] = normalize_webhook_url(wurl)
            wenable = prompt("Enable Webhook updates? (y/n): ").strip().lower() == 'y'
            config['webhook_enabled'] = wenable
            wint = prompt("Webhook interval in seconds [default 60]: ").strip()
            if wint.isdigit():
                config['webhook_interval'] = int(wint)
            save_config()
            print(f"\n[+] Webhook Enabled: {config.get('webhook_enabled')} | Interval: {config.get('webhook_interval')}s")
            pause()

        elif choice == '5':
            # (number, label, kind, config key, extra) -- a list menu (pick a number to edit
            # just that one setting) instead of walking through every setting one by one in
            # a fixed sequence (explicit user request).
            timing_settings = [
                ('1', 'Check Interval seconds', 'int', 'check_interval', None),
                ('2', 'Offline Wait seconds', 'int', 'offline_wait', None),
                ('3', 'Max Retries', 'int', 'retry_count', None),
                ('4', 'Open each Roblox window in its own small top-right slot?', 'bool', 'auto_sort', None),
                ('5', 'Force landscape while clones run (restored when they stop)?', 'bool', 'force_landscape', None),
                ('6', 'Retry Batch Delay seconds', 'int', 'retry_delay', None),
                ('7', 'Minimum Rejoin Cooldown seconds', 'int', 'rejoin_cooldown', None),
                ('8', 'Per-App RAM Refresh seconds', 'int', 'app_ram_refresh_interval', None),
                ('9', 'Scheduled maintenance every X hours (0 = disabled; drops system caches + restarts every app)', 'int', 'maintenance_interval_hours', None),
                ('10', 'Auto-clear CACHE ONLY every 5 hours while Auto Rejoin runs?', 'bool', 'auto_cache_clear_enabled', None),
                ('11', 'Clear ALL App Data on Rejoin (pm clear; may sign out accounts)?', 'bool', 'clear_cache', None),
                ('12', 'Launch Grace Period (hide Launching status after X seconds)', 'int', 'launch_grace', None),
                ('13', 'Graphics preset (written to each clone before every cold launch; Lowest = best FPS/least usage, for AFK farming)', 'choice', 'graphics_preset', ['Off', 'Lowest', 'Low', 'Medium', 'High']),
                ('14', 'Mute Roblox sound (sets MasterVolume = 0 before launch & in-game)', 'bool', 'mute_sound', None),
                ('15', 'Your own FastFlags (raw JSON, overrides the preset)', 'json', 'ff_custom', None),
            ]
            while True:
                print("\n--- [ TIMING & AUTO-REJOIN OPTIONS ] ---")
                print("(Sequential Launch: fixed 5 seconds between apps; no Ingame wait -- not configurable)")
                for num, label, _kind, key, _extra in timing_settings:
                    print(f"{num:>2}. {label}: {config.get(key, DEFAULT_CONFIG.get(key))}")
                print(" 0. Back")
                tch = prompt("Select setting to change: ").strip()
                if tch == '0':
                    break
                match = next((s for s in timing_settings if s[0] == tch), None)
                if not match:
                    print("[!] Invalid option.")
                    continue
                _num, label, kind, key, extra = match
                if kind == 'int':
                    ask_int(label, key)
                elif kind == 'bool':
                    ask_bool(label, key)
                elif kind == 'choice':
                    ask_choice(label, key, extra)
                elif kind == 'json':
                    ask_json_dict(label, key)
                save_config()
                print("[+] Updated.")
            pause()

        elif choice == '6':
            print("\n--- [ DASHBOARD WIDTH ] ---")
            print(f"Current Dashboard Table Width: {config.get('dashboard_width', 40)} columns")
            print("\nThe live dashboard draws a fixed-width table. Run 'stty size' in Termux")
            print("(second number = columns) to find your real width, then set a table width")
            print("a few columns narrower (e.g. columns=50 -> try 44).")
            wch = prompt(f"Dashboard table width in columns [{config.get('dashboard_width', 40)}]: ").strip()
            if wch.isdigit() and int(wch) >= 30:
                config['dashboard_width'] = int(wch)
                print(f"[+] Dashboard table width set to: {config['dashboard_width']} columns")
            elif wch:
                print("[!] Ignored — enter a number of 30 or higher.")
            save_config()
            pause()

        elif choice == '7':
            path = config.get('autoexecute_path', '/sdcard/Delta/Autoexecute')
            files = list_autoexecute_files(path)
            print(f"\nAutoexecute Directory ({path}):")
            for f in files:
                print(f" - {f}")
            print("\n1. Add New Script File")
            print("2. Back")
            ach = prompt("Select option: ").strip()
            if ach == '1':
                fname = prompt("Filename (e.g. script.lua): ").strip()
                print("Enter script content (end with EOF on a line by itself):")
                lines = []
                while True:
                    line = prompt()
                    if line.strip() == 'EOF':
                        break
                    lines.append(line)
                add_autoexecute_script(path, fname, '\n'.join(lines))
            pause()

        elif choice == '8':
            if rejoin_engine.start(config):
                rejoin_engine.render_live_dashboard(config)
                rejoin_engine.stop()
                try:
                    import termios
                    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
                    if os.name == 'posix':
                        os.system('stty sane 2>/dev/null')
                except Exception:
                    pass
                print("\n[+] Stopped Auto Rejoin and returned to Main Menu.")
                time.sleep(0.5)
            else:
                print("\n[!] Auto Rejoin could not start. Check package selection and see the activity log.")
                pause()

        elif choice == '9':
            rejoin_engine.stop()
            print("\n[+] Auto Rejoin Engine stopped.")
            pause()

        elif choice == '10':
            pkgs = get_target_packages(config)
            if not pkgs:
                print("[!] Please select packages first.")
            else:
                try:
                    launch_packages_in_order(pkgs, config)
                except KeyboardInterrupt:
                    print("\nLaunch queue stopped; no remaining apps launched.")
            pause()

        elif choice == '11':
            wurl = config.get('webhook_url')
            if not wurl:
                print("[!] No webhook URL set!")
            else:
                print("Sending test webhook...")
                send_discord_webhook(wurl, rejoin_engine.get_status(), time.time())
            pause()

        elif choice == '12':
            pkgs = get_target_packages(config)
            if not pkgs:
                print("[!] Please select packages first.")
            else:
                print(f"Saving top-right slots for {len(pkgs)} window(s)...")
                for pkg, ok in place_packages(pkgs).items():
                    print(f"  {'OK  ' if ok else 'FAIL'} {pkg}")
                print("A window opens in its slot the next time its app starts; windows that are already open keep their position.")
            pause()

        elif choice == '13':
            print("\n--- [ AUTO-LOGIN ACCOUNTS FROM COOKIE FILE ] ---")
            print("File format: blocks of '<Label>_Place_ID = <id>' (label optional) then 'Account_ID = <.ROBLOSECURITY cookie>'.")
            path = None
            if shutil.which('termux-storage-get') is None and shutil.which('pkg'):
                # This script is always freshly downloaded on every run, even when the
                # launcher script (start_reiya_visible.sh) that started it is an old cached
                # copy that predates this dependency -- installing it here too means an old
                # launcher doesn't leave someone stuck without it.
                print("Termux:API's CLI package isn't installed; installing it now...")
                subprocess.run(['pkg', 'install', '-y', 'termux-api'],
                               env={**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'}, timeout=120)
            if shutil.which('termux-storage-get'):
                print("Opening the file picker -- check your screen and pick the file...")
                picked = browse_for_cookie_file()
                if picked:
                    config['login_cookies_path'] = picked
                    save_config()
                    path = picked
                else:
                    print("[!] No file was picked (cancelled, timed out, or Termux:API isn't responding).")
            else:
                print("[!] Termux:API isn't installed, so the file picker isn't available ('pkg install termux-api'")
                print("    plus the Termux:API app from the same source as Termux itself -- Play Store, F-Droid, etc.).")
            if path:
                pkgs = get_target_packages(config) or get_roblox_packages()
                if not pkgs:
                    print("[!] No Roblox packages detected. Run Option 2 first.")
                else:
                    for r in auto_login_accounts(path, pkgs, config):
                        tag = 'OK' if r['ok'] else ('SKIP' if r['ok'] is None else 'FAIL')
                        print(f"  {tag:<4} {r['package'] or '(file)'}: {r['detail']}")
                    print("Joins automatically on next launch (Option 8).")
            pause()

        elif choice == '0':
            if rejoin_engine.running:
                rejoin_engine.stop()
            if os.name == 'posix':
                os.system('stty sane 2>/dev/null')
            print("Exiting REI REJOIN CLI. Goodbye!")
            sys.exit(0)

# ==============================================================================
# MAIN ENTRY POINT
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(description="REI REJOIN Roblox Account Manager - Global Termux Core Script")
    parser.add_argument("--daemon", action="store_true", help="Run auto-rejoin immediately in headless daemon mode")
    parser.add_argument("--scan", action="store_true", help="Scan installed Roblox packages and list them")
    args = parser.parse_args()

    load_config()
    if config.get('rotation_backup') and get_running_packages(get_target_packages(config)) == set():
        restore_rotation()  # a previous run was killed while forcing landscape

    if args.scan:
        show_status()
        return

    if args.daemon:
        print("[+] Starting in Daemon Mode...")
        rejoin_engine.start(config)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            rejoin_engine.stop()
            print("\n[+] Daemon stopped.")
        return

    interactive_menu()

if __name__ == '__main__':
    main()
