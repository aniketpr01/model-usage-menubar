# Menu bar

`ModelUsageBar` is a status item (bundle id `io.modelusage.bar`, installed at `~/Applications/ModelUsageBar.app`). It polls `menubar.endpoint` + `/api/usage` every `pollSeconds` (60), and also at launch and on wake from sleep.

**Status item.** It shows one column per enabled `menubar.columns` entry, in config order: `OAI`, `CC`, `GRK`, `GEM` and `OR` by default. The Antigravity Claude/GPT pool appears as rows under GEM in the dropdown, not as its own column. Each column has two rows. The first row holds the label and the remaining value. The second row holds the time left until reset (OR has no second row). Percent values are coloured by `thresholds`: green at 30 % or more, orange at 10 % or more, red below 10 %. The colour follows the displayed integer. USD columns are not coloured. Stale or unreachable data is drawn at about 50 % opacity, and the last values are kept.

**Dropdown**, top to bottom:
1. `⚠️ Config error: …`, only when the user config is invalid. The bar then uses the bundled defaults.
2. One row per column: `title  NN% left · countdown · reset time`. When the column has a configured or auto-detected 5-hour window with usable percentage data, an indented `    5-hour  NN% left · countdown · reset time` sub-row appears immediately below it. CC and GEM have explicit default mappings; other providers are auto-detected if they later report a matching window (never the column's own window, and never one already listed in `menuExtraWindows`). The sub-row percentage uses the same green/orange/red thresholds as the status item. Reset times use `timeZone`, which is the system time zone by default.
3. One standalone row per `menuExtraWindows` entry. The default list is empty; this remains available for arbitrary extra windows such as the GLM `zai/rolling_5h` example.
4. `Updated … ago`, which shows stale or unreachable when that applies.
5. `Low-quota alerts`, a toggle with a check mark when on. The setting is stored in UserDefaults.
6. `Reload config`: re-reads the config files without a restart.
7. `Refresh now` (⌘R): `POST /api/usage/refresh`, a live re-collection.
8. `Open dashboard` (⌘D): opens the web page.
9. `Quit` (⌘Q). The LaunchAgent has `KeepAlive`, so use `./uninstall.sh` (or `launchctl bootout gui/$(id -u)/io.modelusage.bar`) to stop it permanently.

**Low-quota notifications.** An alert is posted when a percent column's displayed remaining value drops below `notifications.belowPercent` (10). It fires at most once per `provider:window:resetsAt` cycle. A reset time that moves by less than one hour counts as the same cycle, so rolling windows do not re-alert. The fired keys persist in UserDefaults, capped at the four newest cycles per window. An alert re-arms when the reset moves to a new cycle. Authorization is requested at first launch. If you deny it, alerts are skipped silently.
