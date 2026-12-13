# REI REJOIN — Agent Guidelines & Repository Context

## Project Overview
- **Repository:** Mentos4/reiya (`d:\Apps\Layer\reiya_terminal.py`)
- **Project Name:** Strictly **REI REJOIN** (Do NOT rename to anything else).
- **Target Environment:** Android / Termux (VPhone / VM / rooted/userland devices) running Roblox clone packages (e.g., `free.nokaA`, `com.roblox.client`).

---

## 🚨 MANDATORY AGENT WORKFLOW
Whenever you modify, fix, or update any code in this repository:
1. **Commit and Push Immediately:** Always run git commit and `git push origin main` after completing edits.
2. **Provide Update Command:** Always end your turn by giving the user the exact Termux update command (repairs Termux's own `curl`/`python`/`expect` deps if broken, fetches the latest script, auto-picks Option 8 — see `run.md` section 1 and `start_reiya_visible.sh`):
```bash
bash <(curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/start_reiya_visible.sh?t=$(date +%s)")
```
3. **Include Date & Summary:** Document what changed in the response with the timestamp.

---

## 📐 Key Architecture & Code Rules

### 1. Process & App Status Detection
- **`get_running_packages(packages)`:** Checks pidof output. Only real PIDs count; `pidof` error text (e.g. `pidof: free.nokaA: not found`) must never be parsed as a running process.
- **`is_app_in_game(package)` (~L230):** Uses `dumpsys activity top` (NOT `dumpsys window windows` or `mCurrentFocus`, because `mCurrentFocus` always points to Termux when Termux is active in split screen).
  - Checks for `HOME_SIGNALS` (`nativemain`, `mainactivity`, `splashactivity`, `loginactivity`, etc.).
  - Checks for `GAME_SIGNALS` (`gameactivity`, `robloxactivity`, `renderview`).
  - If package is not found in the activity dump, fallback to `False` (safe rejoin).

### 2. Main Loop (`TerminalRejoinLoop._loop`) (~L790)
- **`LAUNCH_GRACE = 20`**: 20-second grace period after launching before status checks begin. Prevents false "Home Page" triggers while Roblox is loading.
- **`home_rejoin_enabled`**: Guard flag from cfg. If `False`, show `Home Page` status but do NOT re-send the game link.
- **RAM-limit auto-restart (`ram_limit_mb`, Option 5, 0 = disabled):** `AppRamThread` already samples each clone's RAM independently every `app_ram_refresh_interval` into `self.status[pkg]['ram_mb']`; `_loop()`'s `WINDOW_CHECK` cycle just reads that value and, if it exceeds the configured limit, treats it exactly like `slot_bad` -- `kill_single_pid()` (never `am force-stop`) then a cold relaunch, through the same `retry_ready()` throttle. Explicit user request.
- **Scheduled maintenance (`maintenance_interval_hours`, Option 5, 0 = disabled):** `MaintenanceThread` mirrors `CacheClearThread`'s pattern (own background thread, started/stopped alongside Option 8). Every configured interval it drops system page cache (`echo 3 > /proc/sys/vm/drop_caches`, root, best-effort) and cold-restarts every selected clone via `cold_restart_package()` (same landscape-lock/hold + `place_package()` + `launch_game()` sequence as every other cold start, `kill_single_pid()` first, never `am force-stop`). Explicit user request to keep a long farming session smooth without ever rebooting the whole cloud phone -- a full device reboot was explicitly rejected as too disruptive/not reliably recoverable across cloud phone platforms; do not add one.
- **Home Screen Rejoin:** NEVER force-stop the clone. Force-stopping a freeform clone window makes Android close other apps too (Termux included). Home/disconnect state comes from `get_roblox_log_state()` (newest Player log): one grep of session events replayed in order by `_classify_log_events()` -> home / ingame / joining / disconnected / loading. A `Client:Disconnect` within `TELEPORT_TEARDOWN_SECONDS` of a `Connection accepted` is the OLD connection closing after a teleport, NOT a leave (that misread was the permanent "Unknown" status). A log can still say ingame after the window closed, so the window check always wins. Recovery re-sends the game link to the running app via `launch_game(..., prefer=...)`, alternating between the `ActivityProtocolLaunch` component intent and `am start -p {package}` on successive attempts, because a running Roblox silently ignores one of the two (exit code 0 either way) depending on its state.

### 3. Launch Intents (`launch_game`) (~L320)
- Uses `am start -f 0x10000000` (`FLAG_ACTIVITY_NEW_TASK`).
- Do NOT use `0x14000000` (`CLEAR_TASK`) as it forces process termination on some Android builds.

### 4. Terminal Dashboard UI (`render_live_dashboard`) (~L692)
- **Use `out(s)`, never bare `print()`, for every line in this function.** `out()` writes `s + "\r\n"` explicitly instead of relying on the terminal to translate `print()`'s `"\n"` into CRLF. On some Android/Termux ptys that translation doesn't happen, so `"\n"` only moves the cursor down a row without returning it to column 0 — each subsequent line then starts wherever the previous line's cursor ended up, producing a diagonal "staircase" of increasingly indented lines that eventually wrap mid-word. This was the actual root cause behind several rounds of "the dashboard is still misaligned" reports that earlier width/rotation fixes didn't touch.
- **Alternate screen + single-write frames.** `render_live_dashboard` enters the alternate screen (`ESC[?1049h`) and leaves it in `finally`; `out()` only collects lines and `draw_frame()` repaints once (`ESC[H`, each line + `ESC[K`, then `ESC[J`), trimmed to the terminal height. Do NOT go back to `ESC[2J` on the main screen: unlike `clear`, it doesn't wipe scrollback, so frames taller than the terminal pile up in history.
- Pipe-bordered table layout (`| col | col |`), one setting per line — NOT two colored strings packed onto one shared line. The old half-width-per-line packing (`rpad` + string concatenation) was fragile with ANSI codes and was a separate source of misalignment; don't reintroduce it.
- `detect_width()` re-probes `stty size` / `tput cols` on EVERY refresh cycle (every 5s, inside the `while self.running` loop) — not once at startup. The script does NOT lock or force screen rotation (removed on request), so the terminal can rotate under it; re-detecting every frame means the next redraw realigns instead of staying broken until restart. `cfg['dashboard_width']` (default 40, Option 6 → 4) is only the fallback used if detection fails. `build_layout(target_w)` derives `COLS`/`cell`/`pipe_row`/`table_row`/etc. fresh from whatever width was just detected — these are NOT precomputed once outside the loop.
- Header labels are deliberately short (`No`/`User`/`Pkg`/`Stat`/`Game`) so they never overflow even the narrowest allowed column widths, and `cell()` truncates any value longer than its column as a safety net — this prevents one long value from pushing every column after it out of alignment.
- `cell(val, width)` pads to `width+2` visible chars (ANSI codes excluded via `strip()`) to exactly match `TABLE_SEP`'s `'-' * (width+2)` segments. `pipe_row(cells_and_widths)` composes one bordered row from `(value, width)` pairs — for N cells the total overhead is `3*N+1` chars (each cell is `width+2`, plus `N+1` pipes). Keep any new bordered row (e.g. the CPU/RAM stats line) consistent with this math or the pipes will drift out of alignment with the table below it.

---

## 🔒 Preserved Preferences & Constraints
- **Design & Branding:** Branding is `REI REJOIN`. Author credit: `seisen_`. Discord: `discord.gg/5G3cStpbcx`.
- **Features:** Keep Webhook, Sort Tab, Home Rejoin, Clear Cache. Do NOT remove core tabs or options.

### 5. Window Placement (Sort Tab)
- Noka clones draw their own floating window, so `am task resize` does NOT work, and the old gesture sorter (dragging the title bar / edge strips with `input swipe`) was REMOVED on request: do not reintroduce drag/resize logic.
- The clones are App Cloner apps; their floating window reads `app_cloner_current_window_{left,top,right,bottom}` from `/data/data/<pkg>/shared_prefs/<pkg>_preferences.xml` ONLY when the process starts. `set_window_prefs()` writes a slot there (via `run_cmd` + base64, so `su` -> `vu` mapping works on cloud phones; it re-reads the file to verify) before every cold launch (`place_package()` in the batch launch and in `_loop`), so the window opens already in place. Menu 12 / `place_packages()` just saves the slots; a window that is already open keeps its position until its next start.
- `window_slots(count, w, h, title_h)` packs windows against the TOP-RIGHT corner: window 1 in the corner, the next to its left, then a new row below. Slot size starts at 35% of the screen width (surface aspect 0.7) and shrinks until all windows fit without overlapping. `get_title_bar_height()` = 48dp from `wm density` (102px at 340dpi).
- `get_screen_size()` MUST go through `su -c 'wm size'` first: plain `wm size` fails for the Termux user and the old fallback (1280x720) silently produced a wrong grid.
- Config `auto_sort` (Option 5) toggles the pre-placement.
- **Rotation:** the clones are App Cloner apps with their own `RotationLock` hook and the game sets its own orientation, so the phone flips portrait/landscape by itself, and killing a clone resets `user_rotation` to 0. A flip makes the floating window clamp to the new bounds and overwrite its saved slot (landscape slot x=1248..1920 becomes 528..1200 after a portrait flip). Hence: `force_landscape()` (config `force_landscape`, Option 5) saves the user's rotation settings (`rotation_backup`), locks landscape before every launch and while clones run, `hold_landscape()` re-asserts it every 0.2s for 20s after each launch, and `restore_rotation()` puts the saved values back once no clone has run for 20s / on stop / on next start. Needs root.
- **Auto-restart-on-misplaced-window (Option 8 only, intentional, by explicit user request):** even with `hold_landscape()` starting before `place_package()`/`launch_game()`, a flip can still occasionally win the race and clamp the window to the wrong bounds. `_loop()` catches this every `WINDOW_CHECK` (5s) cycle via `window_slot_ok()` (re-reads the clone's current `app_cloner_current_window_*` prefs and compares against the slot `package_slot()` expects) and, if mismatched, treats it exactly like a closed window: `kill_single_pid()` (never `am force-stop`) then a cold relaunch so `place_package()` takes effect again. This goes through the SAME `retry_ready()` attempts/cooldown/`retry_delay` throttle as every other rejoin reason, so — despite an earlier version of this note forbidding exactly this as a risk of an endless restart loop — it cannot spin tighter than that existing backoff; it only ever retries, it never gives up on a package being correctly sorted.
- Test as the real Termux user, not as root with a fake `su`.

### 6. Cookie Account Import (Option 13)
- A clone's native Roblox login is NOT a browser session: dropping a `.ROBLOSECURITY` cookie into its embedded WebView cookie store (`inject_roblox_cookie()`, `/data/data/<pkg>/app_webview/Default/Cookies`, a Chromium SQLite db) gets it as far as `userDidLogin`, but Roblox then gates every real account API call behind its own one-time "new device" verification (repeated HTTP 401s on `users.roblox.com` right after login) until a human clears it once, from that clone's own Sign-In screen. After that one-time check, the SAME cookie logs in cleanly with no prompt, every time. Verified live.
- `auto_login_accounts()` is deliberately SILENT/background-only (explicit user request): it stops the clone (`kill_single_pid()`, never `am force-stop`), injects the cookie, and updates config, but never calls `launch_game()`. Login, and the one-time verification gate above, can only be confirmed clear the next time something actually starts that package (e.g. Option 8).
- Only effective while the clone's process is STOPPED: the app holds this file open (WAL) while running, and overwriting it live does not take effect and was observed to hang the whole app indefinitely on its splash screen (no crash, no new log line) — always stop first, inject, and leave it stopped (see above; no cold-launch here).
- `webview_store_exists()` checks `/data/data/<pkg>/app_webview/Default/Cookies` exists before blaming a failed inject on "never opened" vs. some other read/decode failure — that path is only created the first time the app's embedded browser view actually runs.
- `parse_login_cookies_file()` reads blank-line-separated blocks of `<Label>_Place_ID = <id>` then `Account_ID = <.ROBLOSECURITY cookie>`. Default path is Termux's own home dir (`~/login_cookies.txt`) — `/storage/emulated/0/...` needs `termux-setup-storage` run once first (scoped storage blocks a bare path read even with the permission granted; root/`vu` can't see `/storage/emulated/0` at all on this phone, a separate, unrelated gap).
- `/system/bin/curl` (not Python's urllib — see note below) does the cookie validation (`users.roblox.com/v1/users/authenticated`) and the username lookup's userId→name fallback. Must be called with `LD_LIBRARY_PATH=` cleared: left set to Termux's own lib path, the system curl binary resolves against Termux's bundled (incompatible) libssl and fails with `cannot locate symbol SSL_get_ex_new_index` — a second, unrelated cause of the same broken-HTTPS symptom below, hit only when curl is launched from inside a Termux process.
- **Known broken on this cloud phone's Termux build:** Python's own `_ssl` module can't load (`dlopen failed: cannot locate symbol "X509_STORE_get1_objects"` — a Termux package/libssl version mismatch), so every `urllib` HTTPS call silently fails. Use `_curl_get()` for any new HTTPS call in this script, never `urllib.request` directly.

### 7. Graphics FastFlags (Option 5, `fastflags_enabled`)
- `build_fastflags(cfg)` / `write_client_app_settings(package, fastflags)`: same override mechanism PC bootstrapper apps (Bloxstrap/Fishstrap-style) use — a `ClientAppSettings.json` dropped into Roblox's own settings folder (here: `/data/data/<pkg>/files/ClientSettings/ClientAppSettings.json`), read once at process start. Written directly via `su`+base64 (same pattern as `set_window_prefs()`), no companion app needed. Explicit user request: cut each clone's own graphics/RAM footprint so more clones fit on a RAM-limited cloud phone — same "save a lot of graphics memory" idea as their PC launcher's graphics tweaks.
- Called at every cold-launch site (`_loop()`'s `launch()` when `cold=True`, `cold_restart_package()`, `launch_packages_in_order()`) — same timing requirement as `place_package()`: the file must exist before the process starts, since Roblox only reads it then. An empty dict (feature disabled) deletes any previous override file instead of leaving stale flags behind.
- `ff_custom` is a raw FastFlag key/value passthrough (same role as "Your own FastFlags" in PC bootstrapper apps) and is always applied last, so it wins over the curated toggles on a repeated key.
- Confidence varies by flag — `FFlagDisablePostFx` and `DFIntTextureQualityOverride` are widely and consistently documented across public Roblox low-graphics FastFlag guides; `DFIntDebugFRMQualityLevelOverride` and the Vulkan/OpenGL preference flags are commonly cited but less universally confirmed across Roblox builds. A flag Roblox doesn't recognize on a given build is just ignored (no crash), so a wrong/stale entry degrades to a no-op, never breakage — this is why unverified curated flags were still shipped rather than withheld.
