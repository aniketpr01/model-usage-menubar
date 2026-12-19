# Configuration

One JSON file configures both the service and the menu bar. Layers, lowest to highest precedence:

1. `config/defaults.json` in the repository. The menu bar bundles a copy into `ModelUsageBar.app/Contents/Resources/defaults.json` at build time.
2. The user override: `$MODELUSAGE_CONFIG` if set, otherwise `~/Library/Application Support/ModelUsage/config.json`. It is optional. The menu bar also accepts `--config <path>`.
3. Service only: the environment variables `MODELUSAGE_HOST`, `MODELUSAGE_PORT`, `MODELUSAGE_REFRESH_SECONDS` and `MODELUSAGE_STALE_AFTER_SECONDS`.
4. Service only: the command-line flags `--host`, `--port`, `--allow-network` and `--allow-host`.

Objects deep-merge. Arrays (`menubar.columns`, `menubar.menuExtraWindows`, `allowNetworks`, `allowHosts`, `envFiles`) replace the default array wholesale. To add one column, copy the whole `columns` array, as `config/config.example.json` does.

> The installed LaunchAgent starts the service with `--host 127.0.0.1 --port <install --port>`. Those flags override `service.host` and `service.port` from the JSON. To change the port, re-run `./install.sh --port N`. Then set `menubar.endpoint` to `http://127.0.0.1:N` in the user config, because the installer does not change it.

Invalid configuration never stops either process:
- **Service:** unreadable JSON, a non-object root, or invalid values (see Validation) are logged to `~/Library/Logs/ModelUsage/service.err.log` as `Config error in <path>: …; using defaults`, and the service runs on the defaults.
- **Menu bar:** it falls back to the bundled defaults and shows a `⚠️ Config error: …` row at the top of the dropdown. After you fix the file, choose **Reload config**.

Apply changes to the service with `launchctl kickstart -k gui/$(id -u)/io.modelusage.service`. Apply changes to the menu bar with **Reload config**.

## `service` section

| Key | Default | Meaning |
|---|---|---|
| `host` | `"127.0.0.1"` | Bind address (the LaunchAgent overrides it; see the note above). Non-loopback binds need an allowlist. |
| `port` | `17321` | HTTP port (the LaunchAgent overrides it). |
| `refreshSeconds` | `600` | Background collection interval. |
| `staleAfterSeconds` | `690` | Snapshot age after which `/api/usage` reports `stale: true`. |
| `allowNetworks` | `[]` | Client CIDRs allowed in LAN mode (for example `"192.168.0.0/24"`). Empty means loopback only. |
| `allowHosts` | `[]` | Host/Origin names allowed in LAN mode. |
| `webPage` | `true` | Serve the HTML dashboard at `/`. `false` returns 404 there; the JSON API is unaffected. |
| `providers.<id>.enabled` | `true` | `false` removes the provider from collection and from `/api/usage`. A provider module missing from the map is enabled. |
| `providers.<id>.options` | see below | Provider-specific settings. |

Provider options (all optional; `~/` means the user's home):

| Provider | Option | Default | Meaning |
|---|---|---|---|
| `codex` | `codexBin` | ChatGPT app's `Resources/codex-cli/bin/codex` (then the legacy app path or `codex` on `PATH`) | `codex` binary used for `codex app-server`. |
| `grok` | `grokBin` | `~/.local/bin/grok`, else `grok` on `PATH` | Grok CLI. |
| `gemini` | `agyBin` | `~/.local/bin/agy`, else `agy` on `PATH` | Antigravity CLI for `agy --print /quota`. |
| `omniroute` | `baseUrl` | `http://127.0.0.1:20128` | Local OmniRoute gateway. |
| `openrouter`, `zai` | `envFiles` | `["~/.env"]` | Files with literal `KEY=value` lines for `OPENROUTER_API_KEY` / `ZAI_API_KEY`. They are never sourced. |
| `omniroute` | `envFiles` | `["~/.zshrc"]` | Files from which only `OMNIROUTE_API_KEY=` is read. |

Validation (service): `host` must be a non-empty string. `port` must be an integer from 1 to 65535. `refreshSeconds` and `staleAfterSeconds` must be positive numbers. `allowNetworks` and `allowHosts` must be arrays, and `providers` must be an object.

## `menubar` section

| Key | Default | Meaning |
|---|---|---|
| `endpoint` | `"http://127.0.0.1:17321"` | Service base URL (http or https). |
| `pollSeconds` | `60` | Poll interval for `/api/usage`. |
| `timeZone` | `"system"` | Zone for reset times. `"system"` or an IANA id such as `"Asia/Kolkata"`. |
| `columns` | OAI, CC, GRK, GEM, OR | Ordered status-bar columns (see below). |
| `hiddenColumns` | none | Column labels to hide, e.g. `["OAI", "OR"]`, without restating the whole `columns` array. At least one column must stay visible. |
| `menuExtraWindows` | `[]` | Arbitrary standalone dropdown-only rows. |
| `thresholds` | `{"green": 30, "orange": 10}` | Remaining ≥ green is green, ≥ orange is orange, otherwise red. |
| `notifications` | `{"enabled": true, "belowPercent": 10}` | Low-quota alert when a percent column's displayed remaining is below `belowPercent`. |
| `layout` | `{"gap": 10, "paddingX": 3, "slotGap": 3, "internalPadding": 1, "labelFontSize": 8.5, "valueFontSize": 9, "countdownFontSize": 8}` | Status-item geometry in points. Optional `style` is `"text"` (default) or `"bars"`. |

Each `columns` entry is:

```json
{ "label": "OAI", "provider": "codex", "window": "codex-primary",
  "metric": "remainingPercent", "field": "remainingPercent", "title": "OpenAI Codex",
  "fiveHourWindow": null, "enabled": true }
```

- `label`, `provider` and `window` are required. `provider` is a provider card `id` and `window` is a window `id` in `/api/usage`.
- `metric` is `remainingPercent` (a coloured percent with a reset countdown) or `usd` (a dollar amount, with no colour or countdown).
- `title` is the dropdown name. `enabled: false` hides the column. An optional integer `order` sorts the columns.
- Optional `fiveHourWindow` names a window id to show as an indented `5-hour` sub-row directly below that column in the dropdown. The defaults map CC to `claude-five-hour` and GEM to `agy-gemini-5h`; the other default columns omit it. When it is omitted, the menu bar auto-detects a provider window whose id contains `5h` or `five-hour`, or whose label contains `5-hour` or `Five Hour`. Auto-detection skips the column's own `window` and any window of the same provider that is already a `menuExtraWindows` row, so the GLM example shows its 5-hour credits once. Missing or null window values simply omit the sub-row.
- Optional `details` lists extra dropdown sub-rows under the column, as `{"window": "...", "title": "..."}`. A window id ending in `*` matches every window with that prefix, so `claude-weekly-scoped-*` picks up Fable and any later per-model weekly cap. `title` defaults to the window's label. Percent windows show `NN% left · countdown · reset`; USD windows show `$x left`, `$x used` or `$x of $y used`; token windows show `272.1k tokens · ~$0.18`. Windows missing from the response are skipped. The defaults give CC its scoped weekly caps and extra usage, GRK its prepaid, on-demand and local per-model CLI usage, and GEM its Claude/GPT pool.
- `field` is informational. The value always comes from `remainingPercent` for percent metrics and from `remaining` for `usd`.

With `layout.style: "bars"`, a column that has a 5-hour window shows `CC 82% 3h 58m` (the 5-hour value and countdown) above two 4pt bars: 5-hour on top, the column's own window (weekly) below. Each bar is coloured by `thresholds`. Columns without a 5-hour window keep the two-row text layout. Bars read better from a distance with larger fonts, e.g. `"labelFontSize": 10, "valueFontSize": 11, "countdownFontSize": 9.5`.

Each `menuExtraWindows` entry is `{"provider", "window", "label"}`. `label` is the full standalone row name. An optional `title` takes precedence over it. These rows are separate from the per-column 5-hour sub-rows; the shipped example demonstrates `zai/rolling_5h`.

Validation (menu bar): the endpoint must be an http(s) URL. `pollSeconds` must be > 0. `timeZone` must be valid. Thresholds must satisfy `0 ≤ orange ≤ green ≤ 100`, and `belowPercent` must be in 0–100. `columns` must be non-empty, and each column needs a label, provider, window and a supported metric. Each `details` entry needs a window id or prefix. `hiddenColumns` must leave at least one column. `layout.style` must be `text` or `bars`. Layout values must be finite and ≥ 0, with font sizes > 0.

See [`config/defaults.json`](../config/defaults.json) for the full defaults and [`config/config.example.json`](../config/config.example.json) for the GLM example.
