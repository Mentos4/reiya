# REI REJOIN — Agent Guidelines & Repository Context

## Project Overview
- **Repository:** Mentos4/reiya (`d:\Apps\Layer\reiya_terminal.py`)
- **Project Name:** Strictly **REI REJOIN** (Do NOT rename to anything else).
- **Target Environment:** Android / Termux (VPhone / VM / rooted/userland devices) running Roblox clone packages (e.g., `free.nokaA`, `com.roblox.client`).

---

## 🚨 MANDATORY AGENT WORKFLOW
Whenever you modify, fix, or update any code in this repository:
1. **Commit and Push Immediately:** Always run git commit and `git push origin main` after completing edits.
2. **Provide Update Command:** Always end your turn by giving the user the exact Termux update command:
```bash
rm -f ~/reiya_terminal.py && curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/reiya_terminal.py?t=$(date +%s)" -o ~/reiya_terminal.py && python ~/reiya_terminal.py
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
- **Rotation:** the clones are App Cloner apps with their own `RotationLock` hook and the game sets its own orientation, so the phone flips portrait/landscape by itself, and killing a clone resets `user_rotation` to 0. A flip makes the floating window clamp to the new bounds and overwrite its saved slot (landscape slot x=1248..1920 becomes 528..1200 after a portrait flip). Hence: `force_landscape()` (config `force_landscape`, Option 5) saves the user's rotation settings (`rotation_backup`), locks landscape before every launch and while clones run, `hold_landscape()` re-asserts it every 0.2s for 20s after each launch, and `restore_rotation()` puts the saved values back once no clone has run for 20s / on stop / on next start. Needs root. Do NOT add auto-restart-when-out-of-slot: every restart re-triggers the flip and would restart games forever.
- Test as the real Termux user, not as root with a fake `su`.
