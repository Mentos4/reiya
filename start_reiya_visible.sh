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

echo "[1/4] Checking Termux dependencies..."
unset LD_LIBRARY_PATH
export DEBIAN_FRONTEND=noninteractive

if ! command -v python >/dev/null 2>&1 || ! command -v expect >/dev/null 2>&1 || ! curl --version >/dev/null 2>&1; then
    apt update -y
    apt install -y python expect curl ca-certificates
fi

if ! curl --version >/dev/null 2>&1; then
    echo "    curl is broken (library mismatch); reinstalling it..."
    apt install --reinstall -y openssl libcurl curl ca-certificates
    hash -r
    if ! curl --version >/dev/null 2>&1; then
        echo "    Still broken; running a full upgrade (last resort)..."
        apt full-upgrade -y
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
