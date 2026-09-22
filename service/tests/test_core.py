import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile

from modelusage_service.core import (
    cents_to_dollars,
    countdown_seconds,
    finite_number,
    format_countdown,
    json_safe,
    load_env_file,
    parse_cent,
    parse_timestamp,
    percent_remaining,
    percent_used,
    remaining_amount,
    remaining_from_used_percent,
    snapshot_is_stale,
    sum_known,
    usd_from_ticks,
    window,
)


class NumberTests(unittest.TestCase):
    def test_null_empty_boolean_unknown(self):
        self.assertIsNone(finite_number(None))
        self.assertIsNone(finite_number(""))
        self.assertIsNone(finite_number("  "))
        self.assertIsNone(finite_number("n/a"))
        self.assertIsNone(finite_number(True))
        self.assertIsNone(finite_number(False))

    def test_used_counters_are_not_coerced_to_zero(self):
        win = window(id="u", label="u", kind="local_partial", unit="tokens", used=None, total=100)
        self.assertIsNone(win["used"])
        self.assertIsNone(win["usedPercent"])
        self.assertIsNone(win["remaining"])

    def test_percentages_require_positive_total(self):
        self.assertIsNone(percent_used(10, None))
        self.assertIsNone(percent_used(10, 0))
        self.assertIsNone(percent_remaining(None, 100))
        self.assertEqual(percent_used(20, 100), 20.0)
        self.assertEqual(percent_remaining(20, 100), 80.0)
        self.assertEqual(percent_used(100, 100), 100.0)
        self.assertEqual(percent_remaining(100, 100), 0.0)

    def test_placeholder_100_with_null_total_does_not_invent_remaining_amount(self):
        self.assertIsNone(remaining_amount(0, None))
        self.assertIsNone(percent_remaining(0, None))

    def test_used_percent_only_window(self):
        win = window(id="p", label="p", kind="plan_allowance", unit="percent", used_percent=37)
        self.assertEqual(win["usedPercent"], 37)
        self.assertEqual(win["remainingPercent"], 63)
        self.assertIsNone(win["total"])

    def test_cent_empty_object_is_zero_absent_is_unknown(self):
        self.assertEqual(parse_cent({}), 0.0)
        self.assertEqual(parse_cent({"val": 0}), 0.0)
        self.assertEqual(parse_cent({"val": 1250}), 1250.0)
        self.assertIsNone(parse_cent(None))
        self.assertIsNone(parse_cent(False))
        self.assertEqual(cents_to_dollars({"val": 1250}), 12.5)
        self.assertEqual(cents_to_dollars({}), 0.0)
        self.assertIsNone(cents_to_dollars(None))

    def test_sum_known_does_not_fill_missing_with_zero(self):
        total, partial = sum_known([1, None, 3])
        self.assertEqual(total, 4)
        self.assertTrue(partial)
        none, none_partial = sum_known([None, "", False])
        self.assertIsNone(none)
        self.assertFalse(none_partial)

    def test_remaining_from_used_percent(self):
        self.assertEqual(remaining_from_used_percent(37), 63)
        self.assertIsNone(remaining_from_used_percent(None))

    def test_reset_timestamp_seconds_and_millis(self):
        sec = parse_timestamp(1789038696)
        ms = parse_timestamp(1789038696447)
        self.assertIsNotNone(sec)
        self.assertIsNotNone(ms)
        self.assertAlmostEqual(sec.timestamp(), 1789038696, delta=1)
        self.assertAlmostEqual(ms.timestamp(), 1789038696.447, delta=0.01)

    def test_countdown(self):
        now = datetime(2026, 9, 10, tzinfo=timezone.utc)
        later = now + timedelta(hours=2, minutes=15)
        seconds = countdown_seconds(later, now=now)
        self.assertEqual(seconds, 2 * 3600 + 15 * 60)
        self.assertEqual(format_countdown(seconds), "2h 15m")

    def test_stale_snapshot(self):
        now = datetime(2026, 9, 10, tzinfo=timezone.utc)
        self.assertTrue(snapshot_is_stale(now - timedelta(seconds=91), now=now, stale_after=90))
        self.assertFalse(snapshot_is_stale(now - timedelta(seconds=10), now=now, stale_after=90))

    def test_usd_ticks(self):
        self.assertEqual(usd_from_ticks(167103200), 0.01671032)

    def test_env_parser_does_not_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text('OPENROUTER_API_KEY="abc"\n# comment\nexport ZAI_API_KEY=xyz\nEVIL=$(whoami)\n')
            env = load_env_file(path)
            self.assertEqual(env["OPENROUTER_API_KEY"], "abc")
            self.assertEqual(env["ZAI_API_KEY"], "xyz")
            self.assertEqual(env["EVIL"], "$(whoami)")

    def test_json_safe_keeps_token_counts_and_refresh_seconds(self):
        cleaned = json_safe(
            {
                "refreshSeconds": 30,
                "promptTokens": 1000,
                "lifetimeTokens": 21934592286,
                "access_token": "secret-token-value",
                "OPENROUTER_API_KEY": "sk-or-v1-notreal",
            }
        )
        self.assertEqual(cleaned["refreshSeconds"], 30)
        self.assertEqual(cleaned["promptTokens"], 1000)
        self.assertEqual(cleaned["lifetimeTokens"], 21934592286)
        blob = str(cleaned)
        self.assertNotIn("secret-token-value", blob)
        self.assertNotIn("sk-or-v1-notreal", blob)


if __name__ == "__main__":
    unittest.main()
