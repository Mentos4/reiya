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

# Previously auto-set `hide-soft-keyboard-on-startup = true` here (user request after "the
# keyboard ui... is so bad"), but it didn't actually stop the keyboard from popping up in
# practice (Termux only honors that property on a genuinely new session, not on resuming an
# already-open one), and the user asked to drop the feature entirely. Only remove the EXACT
# line this script itself added -- never a different value the user may have set by hand --
# so a device this already ran on goes back to Termux's normal auto-show behavior, and don't
# touch termux.properties again going forward.
PROP_FILE="$HOME/.termux/termux.properties"
if [ -f "$PROP_FILE" ] && grep -q '^hide-soft-keyboard-on-startup *= *true$' "$PROP_FILE"; then
    sed -i '/^hide-soft-keyboard-on-startup *= *true$/d' "$PROP_FILE"
    command -v termux-reload-settings >/dev/null 2>&1 && termux-reload-settings
fi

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
# A marker file is set only after an actual install ATTEMPT (not just a skip) so this never
# repeats the GitHub API lookup + multi-MB APK download + root install on every single run
# forever -- without it, a permanent signing-key mismatch made every run of this script slow
# (real bug found live: the user reported Termux feeling laggy on every run). `timeout` also
# bounds the root install call itself, since some cloud phones hang su/root calls made from
# inside Termux's own process indefinitely (observed live on another device) instead of
# failing fast.
TERMUX_API_MARKER="$HOME/.termux/.reiya_termux_api_attempted"
if pm list packages 2>/dev/null | grep -q com.termux.api; then
    : # already installed -- nothing to do, checked fresh every run (cheap, no network/root)
elif [ -f "$TERMUX_API_MARKER" ]; then
    : # not installed, but already tried once and it failed -- don't keep retrying the slow
      # network+root path every run; delete $TERMUX_API_MARKER to retry
else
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
        rm -f "$APK"
        if echo "$INSTALL_OUT" | grep -qi success; then
            echo "    Installed."
        else
            echo "    Could not auto-install it (signing-key mismatch with your Termux install is"
            echo "    the common cause) -- install 'Termux:API' manually from the same source as"
            echo "    Termux itself (Play Store, F-Droid, etc.) instead. This won't be retried"
            echo "    automatically again; delete $TERMUX_API_MARKER to retry."
        fi
        touch "$TERMUX_API_MARKER"
    fi
    # REL_URL empty (e.g. a transient GitHub API hiccup) means no real attempt was made --
    # don't set the marker, so a genuine network blip can still retry next run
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
