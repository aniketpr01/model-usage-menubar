# Installing on a fresh Mac

1. **Prerequisites.** macOS 14 or newer. Xcode Command Line Tools (`xcode-select --install`) provide `swift`, `codesign` and `plutil`. Python 3.10 or newer is also needed. The CLT's `/usr/bin/python3` is 3.9 and is skipped, so install Python with, for example, `brew install python`. The installer looks for Python at `$MODELUSAGE_PYTHON`, then `python3` on `PATH`, then `/opt/homebrew/bin`, `/usr/local/bin` and `/usr/bin`. It records the absolute path it finds in the service plist.
2. **Get the code.** Clone or copy this folder anywhere. The service runs from this folder, so keep it in place after installing, or re-run the installer after moving it.
3. **Sign in to the sources you want.** Every source is optional, and missing ones show as unavailable, never as 0 %.
   - Codex: the ChatGPT desktop app at `/Applications/ChatGPT.app`, or set `providers.codex.options.codexBin`.
   - Claude Code: `claude` login. The credentials are read from the Keychain item `Claude Code-credentials` or from `~/.claude/.credentials.json`.
   - Grok: `grok` login (`~/.local/bin/grok` or on `PATH`).
   - Gemini / AGY Claude-GPT: the Antigravity desktop app, or `agy` (`~/.local/bin/agy` or on `PATH`).
   - OpenRouter and Z.ai: `OPENROUTER_API_KEY=…` and `ZAI_API_KEY=…` as literal lines in `~/.env`.
   - OmniRoute: `OMNIROUTE_API_KEY=…` in `~/.zshrc`, with the gateway on `127.0.0.1:20128`.
4. **Preview:** `./install.sh --dry-run` prints every action and changes nothing.
5. **Install:** `./install.sh` (or `make install`). It builds, signs and installs `~/Applications/ModelUsageBar.app`, and writes `~/Library/LaunchAgents/io.modelusage.service.plist` and `io.modelusage.bar.plist`. It bootstraps both, waits for `/health`, and runs the doctor. Re-running it is safe.
6. **Check:** `make doctor` shows which CLIs and keys are present, without printing secrets. The logs are in `~/Library/Logs/ModelUsage/`.
7. **Customise (optional):** see [CONFIGURATION.md](CONFIGURATION.md) and [ADDING_A_PROVIDER.md](ADDING_A_PROVIDER.md).

Installer options: `--no-service`, `--no-menubar`, `--prefix PATH` (the root for `Applications/`, `Library/LaunchAgents` and `Library/Logs`; default `$HOME`), `--label-prefix NAME` (default `io.modelusage`), `--port N` (default 17321; also set `menubar.endpoint`), `--dry-run` and `--help`. The environment variable `MODELUSAGE_PYTHON` forces a specific interpreter.

**Uninstall:** `./uninstall.sh [--dry-run] [--purge] [--prefix PATH] [--label-prefix NAME]` boots out both agents and moves the plists and the app aside as `*.removed-<timestamp>`. `--purge` also moves aside `~/Library/Application Support/ModelUsage` and the logs.

