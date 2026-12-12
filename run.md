# Running REI REJOIN

## 1. From GitHub (always fetches the latest pushed version)

```bash
rm -f ~/reiya_terminal.py && curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/reiya_terminal.py?t=$(date +%s)" -o ~/reiya_terminal.py && python ~/reiya_terminal.py
```

## 2. Local (the file is already sitting in `~/reiya_terminal.py`)

```bash
python ~/reiya_terminal.py
```

Either way, once the menu appears, picking `8` starts the auto-rejoin loop and live dashboard.

## 3. Auto-Run Straight to Option 8 on Termux Open

Run this **once** in Termux to make it download the latest script and jump straight into Option 8 (the live auto-rejoin dashboard) every time you open Termux — no typing `8` yourself:

```bash
unset LD_LIBRARY_PATH
export DEBIAN_FRONTEND=noninteractive

apt update && apt install -y python expect curl ca-certificates

if ! curl --version >/dev/null 2>&1; then
    apt install --reinstall -y openssl libcurl curl ca-certificates
    if ! curl --version >/dev/null 2>&1; then
        apt full-upgrade -y
    fi
fi

hash -r

cat > "$HOME/start_reiya_visible.sh" <<'LAUNCHER'
#!/data/data/com.termux/files/usr/bin/bash

if [ -f "$HOME/.reiya_skip_autostart" ]; then
    rm -f "$HOME/.reiya_skip_autostart"
    return 0 2>/dev/null || exit 0
fi

clear
echo "========================================"
echo " REI REJOIN VISIBLE AUTO-LAUNCHER"
echo "========================================"

echo "[1/3] Removing previous version..."
rm -f "$HOME/reiya_terminal.py"

echo "[2/3] Downloading latest REI REJOIN..."
curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/reiya_terminal.py?t=$(date +%s)" -o "$HOME/reiya_terminal.py" || {
    echo "Download failed."
    return 1 2>/dev/null || exit 1
}

echo "[3/3] Starting REI REJOIN and selecting Option 8..."
export REIYA_SCRIPT="$HOME/reiya_terminal.py"

expect -c '
set timeout 90
log_user 1

spawn python $env(REIYA_SCRIPT)

expect {
    -re {Select option:[[:space:]]*$} {
        send -- "8\r"
    }
    timeout {
        puts "\nFailed: REI REJOIN menu did not appear."
        exit 1
    }
    eof {
        puts "\nFailed: REI REJOIN closed before Option 8."
        exit 1
    }
}

set timeout 180
expect {
    -re {\[Enter\] Stop & Main Menu} {
        set timeout -1
        interact
    }
    timeout {
        puts "\nDashboard did not appear within 180 seconds."
        interact
    }
    eof {
        puts "\nREI REJOIN closed after selecting Option 8."
        exit 1
    }
}
'
LAUNCHER

chmod +x "$HOME/start_reiya_visible.sh"

touch "$HOME/.bashrc" "$HOME/.bash_profile"

if ! grep -qF '# REIYA_VISIBLE_AUTOSTART_BEGIN' "$HOME/.bashrc"; then
cat >> "$HOME/.bashrc" <<'BASHRC'

# REIYA_VISIBLE_AUTOSTART_BEGIN
if [[ $- == *i* ]] &&
   [[ -z "${REIYA_VISIBLE_STARTED:-}" ]] &&
   [[ -x "$HOME/start_reiya_visible.sh" ]]; then
    export REIYA_VISIBLE_STARTED=1
    source "$HOME/start_reiya_visible.sh"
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
source "$HOME/start_reiya_visible.sh"
```

What this does:
- Installs `python`, `expect` (used to script the "press 8" step), and `curl`.
- Writes `~/start_reiya_visible.sh`: downloads the latest script fresh, launches it, waits for the menu, sends `8`, waits for the live dashboard to appear, then hands the keyboard back to you (`interact`) for the actual live session.
- Hooks it into `~/.bashrc` (guarded so it only fires once per Termux session) so opening Termux runs it automatically.
- Uses `source` instead of `exec`, so exiting REI REJOIN (Option 0, or Ctrl+C) gives you a normal shell back instead of closing the whole Termux session.
- One-time bypass: run `touch ~/.reiya_skip_autostart` before opening Termux if you want a plain shell once without the auto-launch firing.
- Only escalates to a full `apt full-upgrade -y` if a targeted reinstall of `openssl`/`curl`/`ca-certificates` doesn't fix a broken `curl`.

Each device has its own Termux home directory, so this (and `login_cookies.txt` / game config) has to be set up separately on each cloud phone — nothing carries over between devices automatically.
