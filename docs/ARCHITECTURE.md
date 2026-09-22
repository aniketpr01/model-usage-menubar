# Architecture

`modelusage_service` loads layered JSON configuration, discovers enabled provider modules, collects concurrently, retains last-good component observations, and serves JSON/HTML on an allowlisted HTTP server. `ModelUsageBar` reads the same defaults and optional user override, polls `/api/usage`, maps configured provider/window pairs to ordered columns, renders extra windows in its menu, and deduplicates low-quota notifications by provider, window and reset timestamp.

The default deployment uses two user LaunchAgents: `io.modelusage.service` runs Python from `service/`; `io.modelusage.bar` runs `~/Applications/ModelUsageBar.app`. The API is the boundary between them, and provider cards preserve stable IDs and window IDs.
