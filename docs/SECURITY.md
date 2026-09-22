# Security

The service is read-only and makes no inference calls. It binds to loopback by default, rejects non-loopback clients and foreign Host/Origin headers, and requires explicit network and host allowlists for LAN mode. Credentials stay in process memory or inside authenticated official CLIs; they are never placed in argv, output JSON, HTML, plists or logs.

Environment files are parsed as literal `KEY=value` data and never sourced. Missing counters remain unknown rather than zero. Antigravity TLS relaxation is restricted to literal loopback, child stderr is redacted and bounded, and last-good observations retain their original timestamps. Historical detail is in [the original design](history/DESIGN.md).
