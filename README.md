# ModelUsage

**See every AI coding plan's remaining quota at a glance, right in your macOS menu bar.**

ModelUsage is a small, local-only macOS menu-bar app plus a background collector. Each column shows how much of a
subscription or credit balance is **left** and when it **resets**: OpenAI Codex, Claude Code, Grok, Gemini
(Antigravity / `agy`), Antigravity's Claude/GPT pool, OpenRouter credits, and anything else you plug in.

![ModelUsage in the macOS menu bar](docs/images/menubar.png)

- **Read-only and zero inference.** It never sends a prompt, never spends tokens, and never changes your logins.
- **Local only.** A loopback HTTP service on `127.0.0.1` collects the data, and the menu bar reads from it. Credentials stay in memory and never reach JSON, HTML, logs or process arguments.
- **Pluggable.** Columns are plain JSON config, and a new data source is one Python file.

---

## Features

| | |
|---|---|
| **Two-row status item** | Row 1 is the provider and its **remaining %**. Row 2 is the countdown to the next reset (`6d 19h`, `21h 37m`, `42m`, `now`). Columns size to their content with even spacing. |
| **Colour-coded** | Green at ≥ 30% left, orange at 10–29%, red under 10%. The thresholds are configurable. Stale data is dimmed, not hidden. |
| **Dropdown details** | Each provider shows remaining %, countdown and exact reset time (local timezone). Where a provider reports one, a **5-hour window** sub-row appears under it (e.g. Claude, Gemini, AGY Claude/GPT). |
| **Low-quota alerts** | A macOS notification when any column drops below 10% left (configurable). It fires once per reset cycle, and you can toggle it from the menu. |
| **Actions** | Refresh now (⌘R) forces a live collection. Open dashboard (⌘D) opens the built-in web page. Reload config re-reads your config without a restart. |
| **Config-driven** | Columns, order, labels, endpoint, poll interval, thresholds, fonts, spacing and timezone all live in one JSON file, layered over the defaults. |
| **Provider plugins** | Every provider is one module in `service/modelusage_service/providers/`. Modules are discovered automatically and can be enabled or disabled per provider. |
| **Portable install** | `./install.sh` builds, signs (ad-hoc), installs two LaunchAgents, health-checks, and runs a readiness doctor. No user-specific paths, and every name is overridable. |
| **Web dashboard + JSON API** | `http://127.0.0.1:17321/` shows a detailed page, and `/api/usage` returns the normalized JSON behind the bar. |

Dropdown (illustrative values):

```
OpenAI Codex      95% left   ·  6d 19h   ·  resets Tue 29 Sep, 08:09
Claude Code       60% left   ·  1d 9h    ·  resets Wed 23 Sep, 22:29
    5-hour         7% left   ·  1h 20m   ·  resets 13:20
Grok              73% left   ·  5d 16h   ·  resets Mon 28 Sep, 05:36
Gemini            39% left   ·  21h 37m  ·  resets Wed 23 Sep, 10:24
    5-hour        27% left   ·  2h 1m    ·  resets 13:36
AGY Claude/GPT    66% left   ·  6d 21h   ·  resets Tue 29 Sep, 10:00
    5-hour        97% left   ·  3h 5m    ·  resets 15:00
OpenRouter        $5.59 left ·  $5.41 of $11.00 used
─────────────
Updated 2m ago
Refresh now ⌘R · Open dashboard ⌘D · Reload config · Low-quota alerts ✓ · Quit ⌘Q
```

## Supported providers

| Column | Provider (`id`) | Where the numbers come from (read-only) | What you need |
|---|---|---|---|
| `OAI` | OpenAI Codex (`codex`) | Codex app-server account / rate-limit methods | Signed in to Codex / ChatGPT |
| `CC` | Claude Code (`claude`) | Anthropic OAuth usage endpoint with your existing Claude Code login | `claude` logged in |
| `GRK` | Grok (`grok`) | Grok CLI billing (ACP) | `grok` logged in |
| `GEM` | Gemini models via Antigravity (`gemini`) | Antigravity LanguageServer on localhost, else `agy --print /quota` (0 tokens) | Antigravity app or `agy` logged in |
| — | Antigravity Claude/GPT pool (`gemini`) | Same source as `GEM`; shown as rows in the GEM dropdown | same as above |
| `OR` | OpenRouter credits (`openrouter`) | OpenRouter credits API | `OPENROUTER_API_KEY` in `~/.env` |
| — | GLM / Z.ai Coding Plan (`zai`) | Z.ai quota API (collected; add a column via config) | `ZAI_API_KEY` in `~/.env` |
| — | OmniRoute (`omniroute`) | Local OmniRoute gateway APIs | OmniRoute running |

Missing prerequisites never break the bar. That column just shows `–`, and `make doctor` tells you what's missing.
Details: [docs/PROVIDERS.md](docs/PROVIDERS.md).

## Requirements

- macOS 14 (Sonoma) or later
- Xcode Command Line Tools (`xcode-select --install`), for `swift`
- Python 3.10+ (Homebrew or python.org; the CLT's Python 3.9 is too old). The service is **stdlib only**, so there is no `pip install`.
- Logins for whichever providers you use (see the table above)

## Installation

```bash
git clone https://github.com/aniketpr01/model-usage-menubar.git
cd model-usage-menubar
./install.sh --dry-run   # preview every action; changes nothing
./install.sh             # build, install, start, health-check, run the doctor
```

The installer:

1. checks macOS, `swift` and a Python ≥ 3.10 (override with `MODELUSAGE_PYTHON=/path/to/python3`);
2. builds `ModelUsageBar.app`, signs it ad-hoc and installs it to `~/Applications`;
3. renders and loads two LaunchAgents, `io.modelusage.service` (the collector) and `io.modelusage.bar` (the menu bar), both started at login;
4. waits for `http://127.0.0.1:17321/health` and prints a per-provider readiness report (it never prints secrets).

Re-running it is safe (idempotent). Options:

| Flag | Default | Purpose |
|---|---|---|
| `--dry-run` | off | Print actions only |
| `--no-service` / `--no-menubar` | both installed | Install only one half |
| `--prefix PATH` | `$HOME` | Root for `Applications/`, `Library/LaunchAgents`, `Library/Logs` |
| `--label-prefix NAME` | `io.modelusage` | LaunchAgent labels / bundle id prefix |
| `--port N` | `17321` | Service port (also set `menubar.endpoint`) |

Uninstall with `./uninstall.sh`. Add `--purge` to also move aside your config and logs.

Make targets: `make build`, `make test` (Python, Swift and packaging suites), `make install`, `make uninstall`, `make doctor`, `make clean`.

## Configuration

Defaults live in [`config/defaults.json`](config/defaults.json). Override anything in
`~/Library/Application Support/ModelUsage/config.json`: objects deep-merge over the defaults, and arrays such as
`menubar.columns` replace them wholesale. Then choose **Reload config** in the menu. Restart the service only for
`service.*` changes.

```jsonc
{
  "menubar": {
    "pollSeconds": 60,
    "thresholds": { "green": 30, "orange": 10 },
    "notifications": { "enabled": true, "belowPercent": 10 },
    "columns": [
      { "label": "OAI", "provider": "codex",  "window": "codex-primary", "metric": "remainingPercent", "title": "OpenAI Codex" },
      { "label": "CC",  "provider": "claude", "window": "claude-weekly", "metric": "remainingPercent", "title": "Claude Code",
        "fiveHourWindow": "claude-five-hour" },
      // ...
      { "label": "GLM", "provider": "zai", "window": "weekly", "metric": "remainingPercent", "title": "GLM Coding Plan" }
    ]
  },
  "service": {
    "port": 17321,
    "refreshSeconds": 600,
    "providers": { "omniroute": { "enabled": false } }
  }
}
```

- `metric` is `remainingPercent` (a percent column) or `usd` (a dollar balance, e.g. OpenRouter).
- `fiveHourWindow` is optional. If you leave it out, a window that looks like a 5-hour window is detected automatically.
- `menuExtraWindows` adds any other window as a dropdown-only row.
- Environment overrides: `MODELUSAGE_CONFIG` (config path), `MODELUSAGE_HOST`, `MODELUSAGE_PORT`, `MODELUSAGE_REFRESH_SECONDS`, `MODELUSAGE_STALE_AFTER_SECONDS` and `MODELUSAGE_PYTHON` (installer).

To see which ids are available: `curl -s http://127.0.0.1:17321/api/usage | python3 -m json.tool`.
The full schema is in [docs/CONFIGURATION.md](docs/CONFIGURATION.md), and the menu bar details are in [docs/MENUBAR.md](docs/MENUBAR.md).

## Adding a provider

- **The data is already collected** (e.g. GLM via `zai`): add a column to your config. [`config/config.example.json`](config/config.example.json) does exactly this.
- **A new source**: drop one file into `service/modelusage_service/providers/` that subclasses `Provider` and returns a normalized card. It is discovered automatically. Then add a column.

A step-by-step walk-through with a code skeleton and tests is in [docs/ADDING_A_PROVIDER.md](docs/ADDING_A_PROVIDER.md).

## How it works

```
 provider CLIs / local apps / read-only APIs
                 │  (logins you already have; no inference calls)
                 ▼
 io.modelusage.service   Python stdlib · 127.0.0.1:17321
   providers/*.py → normalized cards → /api/usage, /health, web page
                 │  cached snapshot, refreshed every 10 min (Refresh now forces one)
                 ▼
 io.modelusage.bar       Swift / AppKit NSStatusItem
   polls the snapshot every 60 s · renders columns from config · alerts
```

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

```
install.sh · uninstall.sh · Makefile · VERSION
config/      defaults.json, config.example.json
service/     modelusage_service/ (server, config, providers/), tests/
menubar/     Swift package: ModelUsageCore (model, config, alerts), ModelUsageBar (app), tests, build script
packaging/   LaunchAgent + Info.plist templates, packaging tests
scripts/     doctor.sh (readiness check)
docs/        architecture, configuration, providers, porting, security, troubleshooting
```

## Security & privacy

- Everything is read-only, and the service binds to loopback by default. LAN access is opt-in with explicit allow lists.
- API keys are read from env files with a literal `KEY=value` parser; the files are never `source`d. OAuth tokens are used in memory only and never refreshed or written back.
- Tokens and keys never appear in `/api/usage`, the web page, logs, error strings or LaunchAgent arguments.

See [docs/SECURITY.md](docs/SECURITY.md).

## Troubleshooting

- **A column shows `–`**: run `make doctor`, and see whether that provider's login or key is missing.
- **Nothing updates**: run `curl http://127.0.0.1:17321/health`, and check the logs in `~/Library/Logs/ModelUsage/`.
- **Moving to a new Mac**: follow [docs/PORTING.md](docs/PORTING.md).

More in [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Contributing

Issues and PRs are welcome. Please run `make test` and keep the service stdlib-only. New providers must stay
read-only and must never return invented zeros: report `unavailable` instead.

## License

[MIT](LICENSE) © 2026 Aniket Prajapati

*Not affiliated with OpenAI, Anthropic, xAI, Google or OpenRouter. All product names are trademarks of their respective owners.*
