# Troubleshooting

Run `make doctor`, check `curl http://127.0.0.1:17321/health`, and inspect `~/Library/Logs/ModelUsage/`. Use `launchctl print gui/$(id -u)/io.modelusage.service` and the `.bar` label to inspect agents.

Unavailable provider: sign in with its official CLI/app or add the documented key, then choose Refresh now in the menu (or Fetch live usage on the web page). Config error: validate the user JSON (`python3 -m json.tool < ~/Library/Application\ Support/ModelUsage/config.json`); column arrays replace the defaults; the service logs `Config error in …` to `service.err.log`. Port conflict: install with `--port` and make the menu endpoint match. Missing menu: verify the app bundle and bar agent, then reinstall idempotently.
