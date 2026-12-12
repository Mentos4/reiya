# Running REI REJOIN

## 1. Run / update REI REJOIN (repairs deps, fetches the latest version, auto-picks Option 8)

This is the one command to paste any time you open Termux — including right after a Termux
update breaks something like `curl`. It always re-checks and repairs `python`/`curl`/`expect`
first, so it keeps working even on a device where plain `curl` has started failing (e.g.
`CANNOT LINK EXECUTABLE "curl": cannot locate symbol "libssh2_session_callback_set2"` — a
Termux package mismatch, not a script bug), then downloads the newest `reiya_terminal.py`,
starts it, and sends `8` for you to land straight on the live auto-rejoin dashboard:

```bash
bash <(curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/start_reiya_visible.sh?t=$(date +%s)")
```

- One-time bypass: run `touch ~/.reiya_skip_autostart` first if you want this command to just
  do nothing that one time (e.g. you want a plain shell instead).
- To skip the dependency check and Option-8 automation and just see the menu, use section 2 or 3
  below instead.

## 2. From GitHub, menu only (no auto dependency repair, no auto-Option-8)

```bash
rm -f ~/reiya_terminal.py && curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/reiya_terminal.py?t=$(date +%s)" -o ~/reiya_terminal.py && python ~/reiya_terminal.py
```

## 3. Local (the file is already sitting in `~/reiya_terminal.py`)

```bash
python ~/reiya_terminal.py
```

Either way, once the menu appears, picking `8` starts the auto-rejoin loop and live dashboard.

## 4. Make section 1 fire automatically every time you open Termux

Run this **once** in Termux to hook section 1's command into `.bashrc`, so opening Termux runs
it for you — no typing anything:

```bash
touch "$HOME/.bashrc" "$HOME/.bash_profile"

if ! grep -qF '# REIYA_VISIBLE_AUTOSTART_BEGIN' "$HOME/.bashrc"; then
cat >> "$HOME/.bashrc" <<'BASHRC'

# REIYA_VISIBLE_AUTOSTART_BEGIN
if [[ $- == *i* ]] && [[ -z "${REIYA_VISIBLE_STARTED:-}" ]]; then
    export REIYA_VISIBLE_STARTED=1
    source <(curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/start_reiya_visible.sh?t=$(date +%s)")
fi
# REIYA_VISIBLE_AUTOSTART_END
BASHRC
fi

if ! grep -qF '# REIYA_SOURCE_BASHRC' "$HOME/.bash_profile"; then
cat >> "$HOME/.bash_profile" <<'PROFILE'

# REIYA_SOURCE_BASHRC
[[ -f "$HOME/.bashrc" ]] && source "$HOME/.bashrc"
PROFILE
fi

unset REIYA_VISIBLE_STARTED
source <(curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/start_reiya_visible.sh?t=$(date +%s)")
```

That last line also launches it immediately, right after setting up the hook — so this one paste both installs autostart for next time AND runs it right now, instead of silently finishing with no visible result.

What this does:
- Hooks section 1's command into `~/.bashrc` (guarded so it only fires once per Termux session).
- It fetches `start_reiya_visible.sh` itself fresh from GitHub every time, not a frozen local
  copy — so a future fix to the launcher (dependency repair logic, Option-8 automation, etc.)
  reaches you automatically too, the same way script updates already do.
- Uses `source`, so exiting REI REJOIN (Option 0, or Ctrl+C) gives you a normal shell back
  instead of closing the whole Termux session.
- One-time bypass: `touch ~/.reiya_skip_autostart` (same flag as section 1).

Each device has its own Termux home directory, so this (and `login_cookies.txt` / game config)
has to be set up separately on each cloud phone — nothing carries over between devices
automatically.
