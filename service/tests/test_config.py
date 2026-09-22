import json
import tempfile
import unittest
from pathlib import Path

from modelusage_service.config import ConfigError, deep_merge, load_config, validate_config
from modelusage_service.providers import get_enabled_providers


class ConfigTests(unittest.TestCase):
    def test_layers_replace_arrays_and_env_overrides_scalars(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            defaults = root / "defaults.json"
            user = root / "config.json"
            defaults.write_text(json.dumps({"service": {"host": "127.0.0.1", "port": 1, "refreshSeconds": 600, "staleAfterSeconds": 690, "allowNetworks": [], "allowHosts": ["old"], "providers": {"codex": {"enabled": True, "options": {"a": 1}}}}, "menubar": {"columns": [{"label": "old"}]}}))
            user.write_text(json.dumps({"service": {"allowHosts": ["new"], "providers": {"codex": {"options": {"b": 2}}}}, "menubar": {"columns": [{"label": "new"}]}}))
            cfg = load_config(user, defaults, {"MODELUSAGE_HOST": "localhost", "MODELUSAGE_PORT": "17399"}, raise_on_error=True)
        self.assertEqual(cfg["service"]["host"], "localhost")
        self.assertEqual(cfg["service"]["port"], 17399)
        self.assertEqual(cfg["service"]["allowHosts"], ["new"])
        self.assertEqual(cfg["service"]["providers"]["codex"]["options"], {"a": 1, "b": 2})
        self.assertEqual(cfg["menubar"]["columns"], [{"label": "new"}])

    def test_invalid_service_values_are_rejected(self):
        with self.assertRaises(ConfigError):
            validate_config({"service": {"host": "", "port": 70000, "providers": []}})

    def test_invalid_user_config_falls_back_to_defaults_without_raising(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad_json = root / "bad.json"
            bad_json.write_text("{not json")
            bad_values = root / "values.json"
            bad_values.write_text(json.dumps({"service": {"port": "abc", "providers": {"codex": {"enabled": False}}}}))
            for path in (bad_json, bad_values):
                cfg = load_config(env={"MODELUSAGE_CONFIG": str(path)})
                self.assertEqual(cfg["service"]["port"], 17321)
                self.assertTrue(cfg["service"]["providers"]["codex"]["enabled"])
                with self.assertRaises(ConfigError):
                    load_config(env={"MODELUSAGE_CONFIG": str(path)}, raise_on_error=True)
        cfg = load_config(env={"MODELUSAGE_CONFIG": "/nonexistent/x.json", "MODELUSAGE_PORT": "nope"})
        self.assertEqual(cfg["service"]["port"], 17321)

    def test_user_config_via_env_disables_provider_in_registry(self):
        with tempfile.TemporaryDirectory() as td:
            user = Path(td) / "config.json"
            user.write_text(json.dumps({"service": {"providers": {"omniroute": {"enabled": False}}}}))
            cfg = load_config(env={"MODELUSAGE_CONFIG": str(user)}, raise_on_error=True)
        ids = [provider.id for provider in get_enabled_providers(cfg)]
        self.assertNotIn("omniroute", ids)
        self.assertIn("codex", ids)

    def test_disabled_provider_absent_from_snapshot_and_defaults_stay_integers(self):
        from modelusage_service.collectors import Collector

        cfg = load_config(env={"MODELUSAGE_CONFIG": "/nonexistent/x.json"})
        cfg["service"]["providers"]["omniroute"] = {"enabled": False}
        collector = Collector(home=Path("/tmp/mud-config-snapshot"), config=cfg)
        try:
            snap = collector.latest()
        finally:
            collector.close()
        ids = [p["id"] for p in snap["providers"]]
        self.assertNotIn("omniroute", ids)
        self.assertEqual(ids, ["codex", "claude", "openrouter", "zai", "grok", "gemini"])
        self.assertIsInstance(snap["refreshSeconds"], int)
        self.assertIsInstance(snap["staleAfterSeconds"], int)

    def test_env_files_option_selects_credential_files(self):
        from modelusage_service.collectors import Collector

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".env").write_text("ZAI_API_KEY=default-file\n")
            (home / "keys.env").write_text("ZAI_API_KEY=custom-file\nOPENROUTER_API_KEY=or-custom\n")
            cfg = load_config(env={"MODELUSAGE_CONFIG": "/nonexistent/x.json"})
            collector = Collector(home=home, config=cfg)
            try:
                self.assertEqual(collector.credentials().get("ZAI_API_KEY"), "default-file")
                cfg["service"]["providers"]["zai"]["options"]["envFiles"] = ["~/keys.env"]
                cfg["service"]["providers"]["openrouter"]["options"]["envFiles"] = ["~/keys.env"]
                creds = collector.credentials()
            finally:
                collector.close()
        self.assertEqual(creds.get("ZAI_API_KEY"), "custom-file")
        self.assertEqual(creds.get("OPENROUTER_API_KEY"), "or-custom")

    def test_registry_disables_provider_and_passes_options(self):
        cfg = {"service": {"providers": {"codex": {"enabled": False}, "gemini": {"enabled": True, "options": {"agyBin": "/tmp/agy"}}}}}
        providers = get_enabled_providers(cfg)
        by_id = {provider.id: provider for provider in providers}
        self.assertNotIn("codex", by_id)
        self.assertEqual(by_id["gemini"].options["agyBin"], "/tmp/agy")


if __name__ == "__main__":
    unittest.main()
