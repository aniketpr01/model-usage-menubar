#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=0; INSTALL_SERVICE=1; INSTALL_MENUBAR=1; PREFIX="$HOME"; LABEL_PREFIX="io.modelusage"; PORT=17321; HOST=127.0.0.1
usage() { cat <<'EOF'
Usage: ./install.sh [options]
  --dry-run             Print actions without changing the system
  --no-menubar          Skip the menu bar app
  --no-service          Skip the collector service
  --prefix PATH         Install root (default: $HOME)
  --label-prefix NAME   LaunchAgent prefix (default: io.modelusage)
  --port PORT           Service port (default: 17321)
  --help                Show this help
EOF
}
while (($#)); do case "$1" in
  --dry-run) DRY_RUN=1; shift;; --no-menubar) INSTALL_MENUBAR=0; shift;; --no-service) INSTALL_SERVICE=0; shift;;
  --prefix) [[ $# -ge 2 ]] || { echo "--prefix requires a path" >&2; exit 2; }; PREFIX="$2"; shift 2;;
  --label-prefix) [[ $# -ge 2 ]] || { echo "--label-prefix requires a value" >&2; exit 2; }; LABEL_PREFIX="$2"; shift 2;;
  --port) [[ $# -ge 2 && "$2" =~ ^[0-9]+$ && "$2" -le 65535 && "$2" -ge 1 ]] || { echo "invalid --port" >&2; exit 2; }; PORT="$2"; shift 2;;
  --help|-h) usage; exit 0;; *) echo "unknown option: $1" >&2; usage >&2; exit 2;; esac; done
run() { if ((DRY_RUN)); then printf 'DRY-RUN:'; printf ' %q' "$@"; echo; else "$@"; fi; }
unload_label() { local label="$1"; launchctl bootout "$GUI/$label" >/dev/null 2>&1 || true; for _ in {1..30}; do launchctl print "$GUI/$label" >/dev/null 2>&1 || return 0; sleep 0.1; done; return 0; }
[[ "$(uname -s)" == Darwin ]] || { echo "macOS is required" >&2; exit 1; }
OS_MAJOR="$(sw_vers -productVersion | cut -d. -f1)"; ((OS_MAJOR >= 14)) || { echo "macOS 14 or newer is required" >&2; exit 1; }
# Keep the stable absolute path (e.g. a Homebrew bin symlink), not a versioned Cellar realpath that breaks on upgrade.
find_python() { local p v; for p in "${MODELUSAGE_PYTHON:-}" "$(command -v python3 2>/dev/null || true)" "/opt/homebrew/bin/"python3 /usr/local/bin/python3 /usr/bin/python3; do [[ -n "$p" && -x "$p" ]] || continue; v="$(PYTHONDONTWRITEBYTECODE=1 "$p" -c 'import sys; print(int(sys.version_info >= (3,10)))' 2>/dev/null || true)"; [[ "$v" == 1 ]] && { [[ "$p" == /* ]] && echo "$p" || "$p" -c 'import sys; print(sys.executable)'; return; }; done; return 1; }
PYTHON="$(find_python)" || { echo "Python 3.10+ not found" >&2; exit 1; }
command -v swift >/dev/null || { echo "Swift/Xcode Command Line Tools are required" >&2; exit 1; }
APP_DIR="$PREFIX/Applications"; APP_PATH="$APP_DIR/ModelUsageBar.app"; AGENT_DIR="$PREFIX/Library/LaunchAgents"; LOG_DIR="$PREFIX/Library/Logs/ModelUsage"
SERVICE_LABEL="${LABEL_PREFIX}.service"; BAR_LABEL="${LABEL_PREFIX}.bar"; SERVICE_PLIST="$AGENT_DIR/${SERVICE_LABEL}.plist"; BAR_PLIST="$AGENT_DIR/${BAR_LABEL}.plist"; GUI="gui/$(id -u)"; VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
echo "Python: $PYTHON"; echo "Install prefix: $PREFIX"; echo "Labels: $SERVICE_LABEL, $BAR_LABEL"; echo "Endpoint: http://$HOST:$PORT"
run mkdir -p "$APP_DIR" "$AGENT_DIR" "$LOG_DIR"
# Escape a value for an XML text node, then for the right-hand side of a sed s|||.
esc() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/[\\|&]/\\&/g'; }
render() { local src="$1" dst="$2" label="$3"; if ((DRY_RUN)); then echo "DRY-RUN: render $src -> $dst"; return; fi; sed -e "s|@LABEL@|$(esc "$label")|g" -e "s|@PYTHON@|$(esc "$PYTHON")|g" -e "s|@ROOT@|$(esc "$ROOT")|g" -e "s|@PORT@|$(esc "$PORT")|g" -e "s|@HOST@|$(esc "$HOST")|g" -e "s|@LOG_DIR@|$(esc "$LOG_DIR")|g" -e "s|@APP_PATH@|$(esc "$APP_PATH")|g" -e "s|@HOME@|$(esc "$HOME")|g" -e "s|@PATH@|$(esc "$PATH")|g" "$src" > "$dst"; if grep -q '@[A-Z_]*@' "$dst"; then echo "unreplaced template token in $dst" >&2; exit 1; fi; plutil -lint "$dst" >/dev/null || { echo "rendered plist is invalid: $dst" >&2; exit 1; }; }
if ((INSTALL_SERVICE)); then render "$ROOT/packaging/launchd/service.plist.template" "$SERVICE_PLIST" "$SERVICE_LABEL"; if ((!DRY_RUN)); then unload_label "$SERVICE_LABEL"; run launchctl bootstrap "$GUI" "$SERVICE_PLIST"; run launchctl kickstart -k "$GUI/$SERVICE_LABEL"; fi; fi
if ((INSTALL_MENUBAR)); then run "$ROOT/menubar/scripts/build.sh" --bundle-id "$BAR_LABEL" --version "$VERSION"; if ((!DRY_RUN)); then unload_label "$BAR_LABEL"; run ditto "$ROOT/menubar/build/ModelUsageBar.app" "$APP_PATH"; run codesign -s - --force "$APP_PATH"; fi; render "$ROOT/packaging/launchd/bar.plist.template" "$BAR_PLIST" "$BAR_LABEL"; if ((!DRY_RUN)); then run launchctl bootstrap "$GUI" "$BAR_PLIST"; run launchctl kickstart -k "$GUI/$BAR_LABEL"; fi; fi
if ((INSTALL_SERVICE && !DRY_RUN)); then for _ in {1..30}; do curl -fsS --max-time 2 "http://$HOST:$PORT/health" >/dev/null 2>&1 && break; sleep 1; done; curl -fsS --max-time 3 "http://$HOST:$PORT/health" >/dev/null || { echo "service health check failed" >&2; exit 1; }; fi
if ((DRY_RUN)); then echo "DRY-RUN: $ROOT/scripts/doctor.sh"; else MODELUSAGE_HOST="$HOST" MODELUSAGE_PORT="$PORT" MODELUSAGE_PYTHON="$PYTHON" "$ROOT/scripts/doctor.sh"; fi
echo "$([[ $DRY_RUN == 1 ]] && echo 'Dry run complete' || echo 'Installation complete')"
