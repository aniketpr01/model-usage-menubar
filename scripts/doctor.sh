#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${MODELUSAGE_HOST:-127.0.0.1}"; PORT="${MODELUSAGE_PORT:-17321}"
present() { command -v "$1" >/dev/null 2>&1 && echo ready || echo missing; }
# Checks only that KEY=... exists in the file the service reads; never prints the value.
key_present() { local key="$1" file="$2"; [[ -f "$file" ]] && grep -qE "^[[:space:]]*(export[[:space:]]+)?${key}=" "$file" 2>/dev/null && echo ready || echo missing; }
claude_login() { if [[ -f "$HOME/.claude/.credentials.json" ]] || security find-generic-password -s 'Claude Code-credentials' >/dev/null 2>&1; then echo ready; else echo missing; fi; }
PYTHON="${MODELUSAGE_PYTHON:-python3}"
echo "ModelUsage doctor"
echo "codex (ChatGPT app or codex on PATH): $([[ -x /Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex || -x /Applications/ChatGPT.app/Contents/Resources/codex ]] && echo ready || present codex)"
echo "claude login: $(claude_login)"
echo "grok CLI: $(present grok)"
echo "agy CLI: $(present agy)"
echo "OPENROUTER_API_KEY (~/.env): $(key_present OPENROUTER_API_KEY "$HOME/.env")"
echo "ZAI_API_KEY (~/.env): $(key_present ZAI_API_KEY "$HOME/.env")"
echo "OMNIROUTE_API_KEY (~/.zshrc, optional): $(key_present OMNIROUTE_API_KEY "$HOME/.zshrc")"
# The first collection right after a (re)start can delay /health for a few seconds, so retry briefly.
endpoint=unavailable; for _ in 1 2 3 4 5; do curl -fsS --max-time 3 "http://${HOST}:${PORT}/health" >/dev/null 2>&1 && { endpoint=reachable; break; }; sleep 1; done
echo "endpoint http://${HOST}:${PORT}: $endpoint"
PYTHONPATH="$ROOT/service" "$PYTHON" - <<'PY'
from modelusage_service.config import load_config
cfg=load_config(); hidden=set(cfg["menubar"].get("hiddenColumns") or []); print("columns:", ", ".join(c["label"] for c in cfg["menubar"]["columns"] if c.get("enabled", True) and c["label"] not in hidden))
PY
