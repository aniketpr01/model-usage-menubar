import json
import unittest

from modelusage_service.core import json_safe, redact, redact_text


class RedactTests(unittest.TestCase):
    def test_redacts_secret_keys_and_bearer_values(self):
        payload = {
            "OPENROUTER_API_KEY": "sk-or-v1-secretvalue",
            "nested": {"authorization": "Bearer abcdef", "ok": True},
            "message": "called with Bearer supersecret-token",
            "usage": 3,
        }
        cleaned = json_safe(payload)
        blob = json.dumps(cleaned)
        self.assertNotIn("sk-or-v1-secretvalue", blob)
        self.assertNotIn("supersecret-token", blob)
        self.assertNotIn("Bearer abcdef", blob)
        self.assertEqual(cleaned["usage"], 3)
        self.assertIn("<redacted", cleaned["OPENROUTER_API_KEY"])

    def test_usage_token_counts_are_not_redacted(self):
        cleaned = json_safe(
            {
                "promptTokens": 1000,
                "totalTokens": 1250,
                "lifetimeTokens": 21934592286,
                "cachedReadTokens": 640,
            }
        )
        self.assertEqual(cleaned["promptTokens"], 1000)
        self.assertEqual(cleaned["lifetimeTokens"], 21934592286)

    def test_redact_text_does_not_need_key_name(self):
        self.assertIn("<redacted>", redact_text("Authorization: Bearer abc.def"))
        self.assertEqual(redact({"requests": 4})["requests"], 4)


if __name__ == "__main__":
    unittest.main()
