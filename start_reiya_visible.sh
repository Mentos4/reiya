#!/data/data/com.termux/files/usr/bin/bash
# REI REJOIN -- one-command run: repairs Termux's own dependencies if broken,
# always fetches the latest pushed script, then auto-picks Option 8. Every step
# is idempotent, so it's safe (and meant) to run this exact same command again
# any time curl/python/etc. breaks, not just once at setup.

if [ -f "$HOME/.reiya_skip_autostart" ]; then
    rm -f "$HOME/.reiya_skip_autostart"
    return 0 2>/dev/null || exit 0
fi

clear
echo "========================================"
echo " REI REJOIN VISIBLE AUTO-LAUNCHER"
echo "========================================"

# Termux's on-screen keyboard auto-popping up over the dashboard on every launch was an
# explicit user complaint ("the keyboard ui... is so bad"). hide-soft-keyboard-on-startup
# is a real Termux property for exactly this -- it only stops the keyboard from
# auto-showing when a new session starts; tapping the terminal still brings it back
# whenever text entry (a config prompt, etc.) is actually needed.
PROP_FILE="$HOME/.termux/termux.properties"
mkdir -p "$HOME/.termux"
if [ -f "$PROP_FILE" ] && grep -q '^hide-soft-keyboard-on-startup' "$PROP_FILE"; then
    : # user already has their own explicit setting; leave it alone
elif [ -f "$PROP_FILE" ] && grep -q '^# *hide-soft-keyboard-on-startup' "$PROP_FILE"; then
    sed -i 's/^# *hide-soft-keyboard-on-startup.*/hide-soft-keyboard-on-startup = true/' "$PROP_FILE"
else
    echo "hide-soft-keyboard-on-startup = true" >> "$PROP_FILE"
fi
command -v termux-reload-settings >/dev/null 2>&1 && termux-reload-settings

echo "[1/4] Checking Termux dependencies..."
unset LD_LIBRARY_PATH
export DEBIAN_FRONTEND=noninteractive
# DEBIAN_FRONTEND=noninteractive alone does NOT silence dpkg's own conffile
# ("Y/I/N/O/D/Z") prompt -- an upgraded package (e.g. openssl) whose config file was
# also touched on-device hits this every time and hangs forever waiting on stdin that
# never comes in an automated/background run (observed live). These flags force the
# default ("keep what's on disk") instead of asking.
APT_OPTS="-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"

if ! command -v python >/dev/null 2>&1 || ! command -v expect >/dev/null 2>&1 || ! curl --version >/dev/null 2>&1 \
   || ! command -v termux-storage-get >/dev/null 2>&1; then
    apt update -y
    apt install $APT_OPTS -y python expect curl ca-certificates termux-api
fi

# termux-api above is only the CLI package (termux-storage-get etc.) -- Option 13's file
# Browse also needs the separate Termux:API Android app installed, which `pkg install`
# cannot do. Best-effort only: it needs the SAME signing key as whatever installed Termux
# itself (Play Store, F-Droid, ...), so it very likely fails here with
# INSTALL_FAILED_SHARED_USER_INCOMPATIBLE on a Play-Store Termux -- that's expected, not a
# bug, and Option 13 already explains the manual fallback when the app isn't present.
# A marker file after the FIRST attempt (success or fail) stops this from re-running the
# GitHub API lookup + multi-MB APK download + root install EVERY single run forever --
# without it, a permanent signing-key mismatch made every run of this script slow (real bug
# found live: the user reported Termux feeling laggy on every run). `timeout` also bounds the
# root install call itself, since some cloud phones hang su/root calls made from inside
# Termux's own process indefinitely (observed live on another device) instead of failing fast.
TERMUX_API_MARKER="$HOME/.termux/.reiya_termux_api_attempted"
if [ ! -f "$TERMUX_API_MARKER" ] && ! pm list packages 2>/dev/null | grep -q com.termux.api; then
    echo "    Installing the Termux:API app (needed for Option 13's file Browse)..."
    REL_URL=$(curl -sL --max-time 10 "https://api.github.com/repos/termux/termux-api/releases/latest" \
        | grep -o '"browser_download_url": *"[^"]*\.apk"' | head -1 | cut -d'"' -f4)
    if [ -n "$REL_URL" ]; then
        APK="$PREFIX/tmp/termux-api.apk"
        curl -sL --max-time 30 "$REL_URL" -o "$APK"
        if command -v timeout >/dev/null 2>&1; then
            INSTALL_OUT=$(timeout 20 su -c "pm install -r '$APK'" 2>&1)
        else
            INSTALL_OUT=$(su -c "pm install -r '$APK'" 2>&1)
        fi
        if echo "$INSTALL_OUT" | grep -qi success; then
            echo "    Installed."
        else
            echo "    Could not auto-install it (signing-key mismatch with your Termux install is"
            echo "    the common cause) -- install 'Termux:API' manually from the same source as"
            echo "    Termux itself (Play Store, F-Droid, etc.) instead. This won't be retried"
            echo "    automatically again; delete $TERMUX_API_MARKER to retry."
        fi
        rm -f "$APK"
    fi
    touch "$TERMUX_API_MARKER"
fi

if ! curl --version >/dev/null 2>&1; then
    echo "    curl is broken (library mismatch); reinstalling it..."
    apt install $APT_OPTS --reinstall -y openssl libcurl curl ca-certificates
    hash -r
    if ! curl --version >/dev/null 2>&1; then
        echo "    Still broken; running a full upgrade (last resort)..."
        apt full-upgrade $APT_OPTS -y
        hash -r
    fi
fi

echo "[2/4] Removing previous version..."
rm -f "$HOME/reiya_terminal.py"

echo "[3/4] Downloading latest REI REJOIN..."
curl -sL "https://raw.githubusercontent.com/Mentos4/reiya/main/reiya_terminal.py?t=$(date +%s)" -o "$HOME/reiya_terminal.py" || {
    echo "Download failed."
    return 1 2>/dev/null || exit 1
}

echo "[4/4] Starting REI REJOIN and selecting Option 8..."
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
