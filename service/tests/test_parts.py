import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from modelusage_service.collectors import Collector, SourceError, provider_card, window


NOW = datetime(2026, 9, 10, 12, 0, tzinfo=timezone.utc)


class PartRetentionTests(unittest.TestCase):
    def test_grok_keeps_stale_billing_when_only_local_succeeds(self):
        collector = Collector(home=Path("/tmp/mud-parts"))
        good = {
            "status": "ok",
            "windows": [window(id="grok-included-allowance", label="Weekly included usage", kind="plan_allowance", unit="percent", used_percent=14, now=NOW)],
            "metrics": {"subscriptionTier": "SuperGrok"},
            "notes": [],
            "error": None,
            "sourceTimestamp": "2026-09-10T11:00:00Z",
        }
        collector._last_parts["grok"] = {"billing": good}
        collector._grok_billing = mock.Mock(side_effect=SourceError("billing down", retryable=True))  # type: ignore
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(
                returncode=0,
                stdout='{"sessionId":"s","session":{"totalTokens":9,"primaryModelId":"grok-4.6-build","costUsdTicks":0,"costIsPartial":true}}',
                stderr="",
            )
            # no session dirs in fake home
            card = collector._grok(NOW)
        self.assertEqual(card["primaryStatus"], "stale")
        self.assertEqual(card["status"], "stale")
        self.assertTrue(any(w["id"] == "grok-included-allowance" for w in card["windows"]))
        self.assertIn("billing down", card.get("error") or "")
        self.assertEqual(card["windows"][0].get("usedPercent"), 14)
        collector.close()

    def test_codex_usage_success_does_not_drop_failed_limits(self):
        collector = Collector(home=Path("/tmp/mud-parts"))
        prior = {
            "status": "ok",
            "windows": [window(id="codex-primary", label="Weekly plan", kind="plan_allowance", unit="percent", used_percent=38, now=NOW)],
            "metrics": {"planType": "pro"},
            "notes": [],
            "error": None,
            "sourceTimestamp": "2026-09-10T11:00:00Z",
        }
        collector._last_parts["codex"] = {"limits": prior}
        collector.codex.call = mock.Mock(side_effect=[SourceError("limits down", retryable=True), {"summary": {"lifetimeTokens": 12}}])  # type: ignore
        # account/read then rateLimits then usage — make first two fail last succeed
        def calls(method, params, timeout=12):
            if method == "account/read":
                return {"account": {"type": "chatgpt", "planType": "pro"}}
            if method == "account/rateLimits/read":
                raise SourceError("limits down", retryable=True)
            if method == "account/usage/read":
                return {"summary": {"lifetimeTokens": 99}}
            raise SourceError("unknown")

        collector.codex.call = calls  # type: ignore
        card = collector._codex(NOW)
        self.assertEqual(card["primaryStatus"], "stale")
        self.assertTrue(any(w["id"] == "codex-primary" for w in card["windows"]))
        self.assertEqual(card["metrics"].get("lifetimeTokens"), 99)
        self.assertIn("limits down", card.get("error") or "")
        collector.close()

    def test_gemini_catalog_ok_does_not_hide_quota_failure(self):
        home = Path("/tmp/mud-parts-gemini")
        collector = Collector(
            home=home,
            antigravity_probe=mock.Mock(side_effect=SourceError("quota 503", retryable=True)),
        )
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n", stderr="")
            card = collector._gemini({}, NOW)
        self.assertEqual(card["primaryStatus"], "unavailable")
        self.assertNotEqual(card["status"], "ok")
        self.assertEqual(card["windows"], [])
        self.assertIn("quota 503", card.get("error") or "")
        collector.close()


if __name__ == "__main__":
    unittest.main()
