# ModelUsageBar

A native macOS menu-bar app (AppKit, Swift, no third-party dependencies, no Xcode project). It shows the configured columns (default: `OAI`, `CC`, `GRK`, `GEM`, `AGC`, `OR`) from the local service at `http://127.0.0.1:17321/api/usage`. See [../docs/MENUBAR.md](../docs/MENUBAR.md) for behaviour and [../docs/CONFIGURATION.md](../docs/CONFIGURATION.md) for the `menubar` config section.

## Requirements
- macOS 14.0+
- Swift 6 toolchain (Xcode Command Line Tools)

## Test and build
```bash
cd menubar && swift test          # unit tests
./menubar/scripts/build.sh        # signed bundle at menubar/build/ModelUsageBar.app
```
`build.sh` accepts `--bundle-id` (default `io.modelusage.bar`), `--app-name` (default `ModelUsageBar`) and `--version`. It bundles `config/defaults.json` into the app resources.

## Install
Use the repository installer. It builds the app, copies it to `~/Applications` and registers the `io.modelusage.bar` LaunchAgent:
```bash
./install.sh            # from the repository root
./uninstall.sh          # remove it again
```
`menubar/scripts/install-login-item.sh` is a legacy developer helper. Do not use it together with `install.sh`, because both write the same LaunchAgent label.
