#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MENUBAR_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUILD_DIR="${MENUBAR_DIR}/build"

BUNDLE_ID="${BUNDLE_ID:-io.modelusage.bar}"
APP_NAME="${APP_NAME:-ModelUsageBar}"
VERSION="${VERSION:-1.0.0}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --bundle-id)
            [[ $# -ge 2 ]] || { echo "Error: --bundle-id requires a value" >&2; exit 2; }
            BUNDLE_ID="$2"
            shift 2
            ;;
        --app-name)
            [[ $# -ge 2 ]] || { echo "Error: --app-name requires a value" >&2; exit 2; }
            APP_NAME="$2"
            shift 2
            ;;
        --version)
            [[ $# -ge 2 ]] || { echo "Error: --version requires a value" >&2; exit 2; }
            VERSION="$2"
            shift 2
            ;;
        --help|-h)
            echo "Usage: $0 [--bundle-id ID] [--app-name NAME] [--version VERSION]"
            exit 0
            ;;
        *)
            echo "Error: unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

APP_BUNDLE="${BUILD_DIR}/${APP_NAME}.app"
CONTENTS_DIR="${APP_BUNDLE}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RESOURCES_DIR="${CONTENTS_DIR}/Resources"

echo "Building ${APP_NAME} (release)..."
cd "${MENUBAR_DIR}"
swift build -c release

BIN_DIR="$(swift build -c release --show-bin-path)"
RELEASE_BIN="${BIN_DIR}/ModelUsageBar"

if [[ ! -f "${RELEASE_BIN}" ]]; then
    echo "Error: Binary not found at ${RELEASE_BIN}" >&2
    exit 1
fi

echo "Assembling ${APP_BUNDLE}..."
rm -rf "${APP_BUNDLE}"
mkdir -p "${MACOS_DIR}" "${RESOURCES_DIR}"

cp "${RELEASE_BIN}" "${MACOS_DIR}/${APP_NAME}"
chmod +x "${MACOS_DIR}/${APP_NAME}"

# Render Info.plist from template
TEMPLATE_FILE="${MENUBAR_DIR}/../packaging/Info.plist.template"
if [[ -f "${TEMPLATE_FILE}" ]]; then
    sed -e "s|@BUNDLE_ID@|${BUNDLE_ID}|g" \
        -e "s|@APP_NAME@|${APP_NAME}|g" \
        -e "s|@VERSION@|${VERSION}|g" \
        "${TEMPLATE_FILE}" > "${CONTENTS_DIR}/Info.plist"
else
    echo "Error: Template not found at ${TEMPLATE_FILE}" >&2
    exit 1
fi

# Bundle defaults.json
if [[ -f "${MENUBAR_DIR}/../config/defaults.json" ]]; then
    echo "Bundling ../config/defaults.json..."
    cp "${MENUBAR_DIR}/../config/defaults.json" "${RESOURCES_DIR}/defaults.json"
elif [[ -f "${MENUBAR_DIR}/Tests/ModelUsageBarTests/Fixtures/config_defaults.json" ]]; then
    echo "Bundling fixture config_defaults.json..."
    cp "${MENUBAR_DIR}/Tests/ModelUsageBarTests/Fixtures/config_defaults.json" "${RESOURCES_DIR}/defaults.json"
else
    echo "Warning: No defaults.json found to bundle" >&2
fi

echo "Signing ${APP_BUNDLE}..."
codesign -s - --force "${APP_BUNDLE}"

echo "Build successful: ${APP_BUNDLE}"
