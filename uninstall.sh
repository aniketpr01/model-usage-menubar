#!/usr/bin/env bash
set -euo pipefail
DRY_RUN=0; PURGE=0; PREFIX="$HOME"; LABEL_PREFIX="io.modelusage"
usage(){ echo "Usage: ./uninstall.sh [--dry-run] [--purge] [--prefix PATH] [--label-prefix NAME] [--help]"; }
while (($#)); do case "$1" in --dry-run) DRY_RUN=1; shift;; --purge) PURGE=1; shift;; --prefix) [[ $# -ge 2 ]] || { echo "--prefix requires a path" >&2; exit 2; }; PREFIX="$2"; shift 2;; --label-prefix) [[ $# -ge 2 ]] || { echo "--label-prefix requires a value" >&2; exit 2; }; LABEL_PREFIX="$2"; shift 2;; --help|-h) usage; exit 0;; *) echo "unknown option: $1" >&2; usage >&2; exit 2;; esac; done
run(){ if ((DRY_RUN)); then printf 'DRY-RUN:'; printf ' %q' "$@"; echo; else "$@"; fi; }
GUI="gui/$(id -u)"; AGENTS="$PREFIX/Library/LaunchAgents"; APP="$PREFIX/Applications/ModelUsageBar.app"
for suffix in service bar; do label="${LABEL_PREFIX}.${suffix}"; launchctl print "$GUI/$label" >/dev/null 2>&1 && run launchctl bootout "$GUI/$label" || true; plist="$AGENTS/$label.plist"; [[ -e "$plist" ]] && run mv "$plist" "$plist.removed-$(date +%Y%m%d-%H%M%S)"; done
[[ -e "$APP" ]] && run mv "$APP" "$APP.removed-$(date +%Y%m%d-%H%M%S)"
if ((PURGE)); then for path in "$HOME/Library/Application Support/ModelUsage" "$PREFIX/Library/Logs/ModelUsage"; do [[ -e "$path" ]] && run mv "$path" "$path.removed-$(date +%Y%m%d-%H%M%S)"; done; fi
echo "Uninstalled; config and logs $([[ $PURGE == 1 ]] && echo 'moved aside' || echo 'kept')"
