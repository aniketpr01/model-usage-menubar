# Adding a provider

## A. The service already collects it (config only), e.g. GLM

Z.ai (`zai`) is collected by default, but it has no column. To add one:

1. `mkdir -p ~/Library/Application\ Support/ModelUsage`
2. `cp config/config.example.json ~/Library/Application\ Support/ModelUsage/config.json`. The example copies the six default columns and appends `{"label": "GLM", "provider": "zai", "window": "weekly", "metric": "remainingPercent", ...}`, because arrays replace the defaults wholesale.
3. In the menu, choose **Reload config**. A seventh column, `GLM`, appears.

To find ids for other columns, run `curl -s http://127.0.0.1:17321/api/usage | python3 -m json.tool`. `provider` is a card's `id` and `window` is one of its `windows[].id`.

## B. A new source (one plugin file)

1. Create `service/modelusage_service/providers/<name>.py`:

```python
from modelusage_service.core import provider_card, window
from modelusage_service.providers.base import Provider, ProviderContext, SourceError


class ExampleProvider(Provider):
    id, title = "example", "Example"

    def collect(self, ctx: ProviderContext):
        # self.options = service.providers.example.options; ctx.credentials = parsed env files; ctx.now = UTC now
        return provider_card(
            id=self.id, title=self.title, status="ok", scope="example_account",
            source="Example read-only API", source_timestamp=ctx.now,
            windows=[window(id="example-weekly", label="Weekly", kind="plan_allowance", unit="percent",
                            used_percent=25.0, remaining_percent=75.0, resets_at=None, now=ctx.now)],
        )
```

   Discovery is automatic. Every non-abstract `Provider` subclass in the `providers/` package is registered, and it is enabled unless the config has `"service": {"providers": {"example": {"enabled": false}}}`. Raise or catch `SourceError` for source failures. For those, return a card with `status="error"` or `"unavailable"`. Never return invented zeros.
2. Restart the service: `launchctl kickstart -k gui/$(id -u)/io.modelusage.service`. The card appears in `/api/usage`.
3. To show it in the bar, add a column `{"label": "EX", "provider": "example", "window": "example-weekly", "metric": "remainingPercent", "title": "Example"}` to your user config's `menubar.columns` (the full array), then choose **Reload config**.
4. Add tests under `service/tests/`: parsing, error handling, and a stable card/window-id check. Then run `make test`.
