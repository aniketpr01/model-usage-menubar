#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MENUBAR_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

BUNDLE_ID="${BUNDLE_ID:-io.modelusage.bar}"
PLIST_LABEL="${PLIST_LABEL:-${BUNDLE_ID}}"
APP_NAME="${APP_NAME:-ModelUsageBar}"
DEST_DIR="${DEST_DIR:-${HOME}/Applications}"
DEST_APP="${DEST_DIR}/${APP_NAME}.app"
APP_SRC="${MENUBAR_DIR}/build/${APP_NAME}.app"
LAUNCH_AGENTS_DIR="${HOME}/Library/LaunchAgents"
PLIST_PATH="${LAUNCH_AGENTS_DIR}/${PLIST_LABEL}.plist"
UID_NUM="$(id -u)"

if [[ "${1:-}" == "--uninstall" ]]; then
    echo "Uninstalling ${PLIST_LABEL}..."
    launchctl bootout "gui/${UID_NUM}/${PLIST_LABEL}" 2>/dev/null || launchctl unload "${PLIST_PATH}" 2>/dev/null || true
    killall "${APP_NAME}" 2>/dev/null || true
    rm -f "${PLIST_PATH}"
    rm -rf "${DEST_APP}"
    echo "Uninstalled successfully."
    exit 0
fi

# Kill any existing instance before installing to ensure single instance
killall "${APP_NAME}" 2>/dev/null || true

if [[ ! -d "${APP_SRC}" ]]; then
    echo "App bundle not found at ${APP_SRC}. Building first..."
    "${MENUBAR_DIR}/scripts/build.sh"
fi

echo "Installing ${APP_NAME} to ${DEST_DIR}..."
mkdir -p "${DEST_DIR}"
rm -rf "${DEST_APP}"
cp -R "${APP_SRC}" "${DEST_APP}"

mkdir -p "${LAUNCH_AGENTS_DIR}"

echo "Creating LaunchAgent at ${PLIST_PATH}..."
cat << EOF > "${PLIST_PATH}"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${PLIST_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${DEST_APP}/Contents/MacOS/${APP_NAME}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
    <key>StandardOutPath</key>
    <string>/tmp/${PLIST_LABEL}.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/${PLIST_LABEL}.error.log</string>
</dict>
</plist>
EOF

chmod 644 "${PLIST_PATH}"

echo "Loading LaunchAgent..."
# Bootout previous service definition if loaded
launchctl bootout "gui/${UID_NUM}/${PLIST_LABEL}" 2>/dev/null || true

# Bootstrap or load with error checking (no silent swallowed errors)
if launchctl bootstrap "gui/${UID_NUM}" "${PLIST_PATH}"; then
    echo "Bootstrapped ${PLIST_LABEL} via launchctl bootstrap."
elif echo "launchctl bootstrap failed; retrying with launchctl load..." >&2 && launchctl load -w "${PLIST_PATH}"; then
    echo "Loaded ${PLIST_LABEL} via launchctl load."
else
    echo "Error: Failed to load LaunchAgent ${PLIST_LABEL}" >&2
    exit 1
fi

# Verify service is loaded
if launchctl print "gui/${UID_NUM}/${PLIST_LABEL}" >/dev/null 2>&1; then
    echo "LaunchAgent ${PLIST_LABEL} is loaded."
else
    echo "Error: LaunchAgent ${PLIST_LABEL} failed verification after load" >&2
    exit 1
fi

# Verify exactly one instance is running from the installed copy (RunAtLoad starts it)
INSTALLED_BIN="${DEST_APP}/Contents/MacOS/${APP_NAME}"
for _ in 1 2 3 4 5 6 7 8 9 10; do
    pgrep -f "${INSTALLED_BIN}" >/dev/null && break
    sleep 0.5
done
RUNNING="$(pgrep -f "${INSTALLED_BIN}" | wc -l | tr -d ' ')"
TOTAL="$(pgrep -x "${APP_NAME}" | wc -l | tr -d ' ')"
if [[ "${RUNNING}" != "1" || "${TOTAL}" != "1" ]]; then
    echo "Error: expected exactly one ${APP_NAME} running from ${DEST_APP} (installed: ${RUNNING}, total: ${TOTAL})" >&2
    exit 1
fi
echo "Installed ${PLIST_LABEL}; one instance running from ${DEST_APP}."
