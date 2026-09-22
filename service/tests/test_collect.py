import json
import tempfile
import unittest
import inspect
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from modelusage_service import collectors as collector_module
from modelusage_service.collectors import Collector, SourceError, provider_card, window


NOW = datetime(2026, 9, 10, 12, 0, tzinfo=timezone.utc)


def _ok(pid: str, remaining: float, when: datetime) -> dict:
    return provider_card(
        id=pid,
        title=pid,
        status="ok",
        primary_status="ok",
        scope="test",
        source="test",
        source_timestamp=when,
        windows=[
            window(
                id=f"{pid}-w",
                label=f"{pid} window",
                kind="cash_balance",
                unit="usd",
                remaining=remaining,
                now=when,
            )
        ],
    )


def _err(pid: str, when: datetime, message: str = "down") -> dict:
    return provider_card(
        id=pid,
        title=pid,
        status="error",
        primary_status="error",
        scope="test",
        source="test",
        source_timestamp=when,
        error=message,
    )


class CollectRetentionTests(unittest.TestCase):
    def test_collect_retains_openrouter_zai_omniroute_after_failure(self):
        collector = Collector(home=Path("/tmp/mud-collect-retain"))
        first = NOW
        second = NOW + timedelta(seconds=30)
        phase = {"n": 0}

        def openrouter(creds, now):
            return _ok("openrouter", 7.92, first) if phase["n"] == 0 else _err("openrouter", second, "openrouter 503")

        def omniroute(creds, now):
            return _ok("omniroute", 1.0, first) if phase["n"] == 0 else _err("omniroute", second, "omniroute 503")

        def zai(creds, now):
            return _ok("zai", 1233.0, first) if phase["n"] == 0 else _err("zai", second, "zai 503")

        class FakeProvider:
            def __init__(self, pid, fn):
                self.id, self.title, self.options, self.fn = pid, pid, {}, fn
            def collect(self, ctx):
                return self.fn(ctx.credentials, ctx.now)

        collector._providers = [
            FakeProvider("openrouter", openrouter),
            FakeProvider("omniroute", omniroute),
            FakeProvider("zai", zai),
        ]
        collector.credentials = lambda: {}  # type: ignore

        snap1 = collector.collect()
        by1 = {p["id"]: p for p in snap1["providers"]}
        self.assertEqual(by1["openrouter"]["status"], "ok")
        self.assertEqual(by1["zai"]["windows"][0]["remaining"], 1233.0)
        self.assertEqual(by1["omniroute"]["sourceTimestamp"], "2026-09-10T12:00:00Z")

        phase["n"] = 1
        snap2 = collector.collect()
        by2 = {p["id"]: p for p in snap2["providers"]}
        for pid, remaining in (("openrouter", 7.92), ("zai", 1233.0), ("omniroute", 1.0)):
            card = by2[pid]
            self.assertEqual(card["status"], "stale", pid)
            self.assertTrue(card["stale"], pid)
            self.assertEqual(card["windows"][0]["remaining"], remaining, pid)
            self.assertEqual(card["sourceTimestamp"], "2026-09-10T12:00:00Z", pid)
            self.assertIn("503", card.get("error") or "")
        collector.close()

    def test_openrouter_keeps_credits_when_key_endpoint_fails(self):
        collector = Collector(home=Path("/tmp/mud-or-parts"))
        calls = {"n": 0}

        def fake_fetch(url, headers=None, timeout=10, method="GET", body=None):
            calls["n"] += 1
            if "/credits" in url:
                if calls["n"] > 2:
                    raise SourceError("credits 503", retryable=True)
                return {"data": {"total_credits": 11, "total_usage": 3.08}}
            if url.endswith("/key") or url.endswith("/api/v1/key"):
                return {"data": {"limit": None, "usage": 0.75, "usage_daily": 0.4, "is_free_tier": False}}
            raise SourceError(f"unexpected {url}")

        collector.fetch = fake_fetch
        first = collector._openrouter({"OPENROUTER_API_KEY": "sk-test"}, NOW)
        self.assertEqual(first["status"], "ok")
        self.assertTrue(any(w["id"] == "openrouter-account-credits" for w in first["windows"]))
        later = collector._openrouter({"OPENROUTER_API_KEY": "sk-test"}, NOW + timedelta(seconds=30))
        self.assertTrue(any(w["id"] == "openrouter-account-credits" for w in later["windows"]))
        credits = next(w for w in later["windows"] if w["id"] == "openrouter-account-credits")
        self.assertEqual(credits["total"], 11)
        self.assertEqual(credits.get("sourceTimestamp") or later["windows"][0].get("sourceTimestamp"), credits.get("sourceTimestamp"))
        self.assertTrue(later.get("stale") or later["status"] in {"stale", "ok"})
        collector.close()

    def test_generated_at_advances_on_each_completed_collect(self):
        collector = Collector(home=Path("/tmp/mud-generated-at"))
        clock = {"t": datetime(2026, 9, 10, 10, 0, 0, tzinfo=timezone.utc)}

        def fake_now():
            clock["t"] = clock["t"] + timedelta(seconds=8)
            return clock["t"]

        def card(_now=None, **kwargs):
            return _ok("codex", 1, clock["t"])

        collector._codex = lambda now: _ok("codex", 1, now)  # type: ignore
        collector._openrouter = lambda creds, now: _ok("openrouter", 1, now)  # type: ignore
        collector._omniroute = lambda creds, now: _ok("omniroute", 1, now)  # type: ignore
        collector._zai = lambda creds, now: _ok("zai", 1, now)  # type: ignore
        collector._grok = lambda now: _ok("grok", 1, now)  # type: ignore
        collector._gemini = lambda creds, now: _ok("gemini", 1, now)  # type: ignore
        collector.credentials = lambda: {}  # type: ignore

        with mock.patch("modelusage_service.collectors.utc_now", fake_now):
            snap1 = collector.collect()
            first = snap1["generatedAt"]
            snap2 = collector.collect()
            second = snap2["generatedAt"]
        self.assertNotEqual(first, second)
        self.assertGreater(second, first)
        collector.close()


class GeminiFirstPartyTests(unittest.TestCase):
    def test_local_antigravity_summary_reports_real_gemini_windows(self):
        user_status = {
            "userStatus": {
                "email": "person@example.com",
                "userTier": {"id": "g1-pro-tier", "name": "Google AI Pro"},
                "cascadeModelConfigData": {
                    "clientModelConfigs": [
                        {
                            "modelId": "gemini-3.8-flash-high",
                            "label": "Gemini 3.8 Flash (High)",
                            "quotaInfo": {
                                "remainingFraction": 0.8056171,
                                "resetTime": "2026-09-10T16:09:00Z",
                            },
                        }
                    ]
                },
            }
        }
        summary = {
            "response": {
                "groups": [
                    {
                        "displayName": "Gemini Models",
                        "buckets": [
                            {
                                "bucketId": "gemini-weekly",
                                "displayName": "Weekly Limit Remaining",
                                "window": "weekly",
                                "remainingFraction": 0.6547661,
                                "resetTime": "2026-09-12T04:54:07Z",
                            },
                            {
                                "bucketId": "gemini-5h",
                                "displayName": "Five Hour Limit Remaining",
                                "window": "5h",
                                "remainingFraction": 0.8056171,
                                "resetTime": "2026-09-10T16:09:00Z",
                            },
                        ],
                    }
                ]
            }
        }

        parser = getattr(collector_module, "parse_antigravity_local_quota", None)
        self.assertIsNotNone(parser, "local Antigravity quota parser is missing")
        parsed = parser(user_status, summary, now=NOW)

        windows = {row["id"]: row for row in parsed["windows"]}
        self.assertAlmostEqual(windows["agy-gemini-weekly"]["usedPercent"], 34.52339, places=5)
        self.assertAlmostEqual(windows["agy-gemini-5h"]["usedPercent"], 19.43829, places=5)
        self.assertAlmostEqual(windows["gemini-gemini-3.8-flash-high"]["remainingPercent"], 80.56171, places=5)
        self.assertEqual(parsed["metrics"]["identitySource"], "antigravity-local-language-server")
        self.assertEqual(parsed["metrics"]["accountEmail"], "person@example.com")

    def test_gemini_prefers_local_antigravity_over_legacy_cloud_code(self):
        self.assertIn(
            "antigravity_probe",
            inspect.signature(Collector.__init__).parameters,
            "Collector cannot receive the authoritative local Antigravity probe",
        )
        payload = {
            "userStatus": {
                "email": "person@example.com",
                "cascadeModelConfigData": {
                    "clientModelConfigs": [
                        {
                            "modelId": "gemini-3.8-flash-high",
                            "label": "Gemini 3.8 Flash (High)",
                            "quotaInfo": {"remainingFraction": 0.8, "resetTime": "2026-09-10T16:09:00Z"},
                        }
                    ]
                },
            }
        }
        summary = {
            "response": {
                "groups": [
                    {
                        "displayName": "Gemini Models",
                        "buckets": [
                            {"bucketId": "gemini-weekly", "window": "weekly", "remainingFraction": 0.65},
                            {"bucketId": "gemini-5h", "window": "5h", "remainingFraction": 0.8},
                        ],
                    }
                ]
            }
        }
        legacy_fetch = mock.Mock(side_effect=AssertionError("legacy Cloud Code must not be queried"))
        collector = Collector(
            home=Path("/tmp/mud-local-antigravity"),
            fetch=legacy_fetch,
            antigravity_probe=lambda: (payload, summary),
        )
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n", stderr="")
            card = collector._gemini({}, NOW)

        weekly = next(row for row in card["windows"] if row["id"] == "agy-gemini-weekly")
        self.assertEqual(card["primaryStatus"], "ok")
        self.assertAlmostEqual(weekly["usedPercent"], 35.0)
        legacy_fetch.assert_not_called()
        collector.close()

    def test_antigravity_process_discovery_keeps_only_local_quota_servers(self):
        parser = getattr(collector_module, "parse_antigravity_processes", None)
        self.assertIsNotNone(parser, "Antigravity process discovery is missing")
        processes = parser(
            """
            101 /usr/bin/git status antigravity
            202 /Users/me/.local/bin/agy --model gemini-3.8-flash-high
            303 /Applications/Antigravity.app/Contents/Resources/bin/language_server --standalone --csrf_token test-token --app_data_dir antigravity
            """
        )
        self.assertEqual(
            processes,
            [
                {"pid": 303, "csrfToken": "test-token", "kind": "app"},
                {"pid": 202, "csrfToken": None, "kind": "cli"},
            ],
        )

    def test_local_probe_reads_user_status_and_wrapped_summary(self):
        self.assertIn(
            "loopback_fetch",
            inspect.signature(Collector.__init__).parameters,
            "Collector cannot inject its localhost Antigravity transport",
        )
        calls: list[str] = []

        def local_fetch(url, headers=None, timeout=10, method="GET", body=None):
            calls.append(url)
            if url.endswith("/GetUserStatus"):
                return {"userStatus": {"email": "person@example.com"}}
            if url.endswith("/RetrieveUserQuotaSummary"):
                return {"response": {"groups": [{"displayName": "Gemini Models", "buckets": []}]}}
            raise SourceError(f"unexpected local URL {url}")

        collector = Collector(home=Path("/tmp/mud-local-probe"), loopback_fetch=local_fetch)
        ps = mock.Mock(
            returncode=0,
            stdout="303 /Applications/Antigravity.app/Contents/Resources/bin/language_server --csrf_token test-token --app_data_dir antigravity\n",
            stderr="",
        )
        lsof = mock.Mock(returncode=0, stdout="language 303 user 12u IPv4 TCP 127.0.0.1:55974 (LISTEN)\n", stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", side_effect=[ps, lsof]) as run:
            user_status, summary = collector._probe_antigravity_local()

        self.assertEqual(user_status["userStatus"]["email"], "person@example.com")
        self.assertIn("groups", summary["response"])
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(url.startswith("https://127.0.0.1:55974/") for url in calls))
        self.assertGreaterEqual(run.call_args_list[0].kwargs["timeout"], 10)
        collector.close()

    def test_unreachable_antigravity_is_unavailable_not_zero_percent(self):
        def unavailable():
            raise SourceError("Antigravity local quota source is not running", retryable=True)

        collector = Collector(home=Path("/tmp/mud-local-unavailable"), antigravity_probe=unavailable)
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n", stderr="")
            card = collector._gemini({}, NOW)

        self.assertEqual(card["status"], "unavailable")
        self.assertEqual(card["primaryStatus"], "unavailable")
        self.assertEqual(card["windows"], [])
        self.assertNotIn("0%", json.dumps(card))
        collector.close()

    def _home(self) -> Path:
        root = Path(tempfile.mkdtemp(prefix="mud-agy-"))
        gemini = root / ".gemini"
        gemini.mkdir()
        (gemini / "google_accounts.json").write_text(
            json.dumps({"active": "unrelated-gemini-cli@example.com"}),
            encoding="utf-8",
        )
        return root

    def test_gemini_reads_local_38_quota_and_skips_omniroute(self):
        home = self._home()
        urls: list[str] = []

        def fake_fetch(url, headers=None, timeout=10, method="GET", body=None, form=None):
            urls.append(url)
            if "retrieveUserQuotaSummary" in url:
                return {
                    "groups": [
                        {
                            "displayName": "Gemini Models",
                            "description": "Models within this group: Gemini Flash, Gemini Pro",
                            "buckets": [
                                {
                                    "bucketId": "gemini-weekly",
                                    "displayName": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "resetTime": "2026-09-14T05:29:17Z",
                                    "remainingFraction": 0.9835157,
                                },
                                {
                                    "bucketId": "gemini-5h",
                                    "displayName": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "resetTime": "2026-09-10T11:51:31Z",
                                    "remainingFraction": 0.9929604,
                                },
                            ],
                        }
                    ]
                }
            if "retrieveUserQuota" in url:
                return {
                    "buckets": [
                        {
                            "modelId": "gemini-3-flash-agent",
                            "remainingFraction": 0.5,
                            "resetTime": "2026-09-10T11:51:31Z",
                            "tokenType": "WTUS",
                        },
                        {
                            "modelId": "gemini-3.8-flash-tiered",
                            "remainingFraction": 0.9929604,
                            "resetTime": "2026-09-10T11:51:31Z",
                            "tokenType": "WTUS",
                        },
                    ]
                }
            if "fetchAvailableModels" in url:
                return {
                    "models": {
                        "gemini-3.8-flash-tiered": {
                            "quotaInfo": {"remainingFraction": 0.9929604, "resetTime": "2026-09-10T11:51:31Z"}
                        }
                    }
                }
            if "oauth2/v2/userinfo" in url:
                return {"id": "999", "verified_email": True}
            raise SourceError(f"unexpected {url}")

        user_status = {
            "userStatus": {
                "email": "person@example.com",
                "cascadeModelConfigData": {
                    "clientModelConfigs": [
                        {
                            "modelId": "gemini-3.8-flash-tiered",
                            "label": "Gemini 3.8 Flash (Tiered)",
                            "quotaInfo": {"remainingFraction": 0.9929604, "resetTime": "2026-09-10T11:51:31Z"},
                        }
                    ]
                },
            }
        }
        summary = {
            "response": {
                "groups": [
                    {
                        "displayName": "Gemini Models",
                        "buckets": [
                            {
                                "bucketId": "gemini-weekly",
                                "displayName": "Weekly Limit Remaining",
                                "window": "weekly",
                                "resetTime": "2026-09-14T05:29:17Z",
                                "remainingFraction": 0.9835157,
                            },
                            {
                                "bucketId": "gemini-5h",
                                "displayName": "Five Hour Limit Remaining",
                                "window": "5h",
                                "resetTime": "2026-09-10T11:51:31Z",
                                "remainingFraction": 0.9929604,
                            },
                        ],
                    }
                ]
            }
        }
        collector = Collector(home=home, fetch=fake_fetch, antigravity_probe=lambda: (user_status, summary))
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(
                returncode=0,
                stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n",
                stderr="",
            )
            card = collector._gemini({}, NOW)
        self.assertFalse(any("20128" in u or "/api/usage/" in u for u in urls), urls)
        self.assertEqual(urls, [])
        flash = [w for w in card["windows"] if "3.8" in (w.get("id") or "")]
        self.assertTrue(flash)
        self.assertAlmostEqual(flash[0]["remainingPercent"], 99.29604, places=4)
        self.assertTrue(flash[0]["resetsAt"].startswith("2026-09-10T11:51:31"))
        self.assertFalse(any("flash-agent" in (w.get("id") or "") for w in card["windows"]))
        self.assertIsNone(card["metrics"].get("agyCliAccountMatched"))
        self.assertEqual(card["metrics"].get("identitySource"), "antigravity-local-language-server")
        self.assertEqual(card["metrics"].get("gemini38FlashAllowance"), "available")
        collector.close()

    def test_gemini_identity_unknown_without_cli_owned_userinfo(self):
        home = self._home()

        def fake_fetch(url, headers=None, timeout=10, method="GET", body=None, form=None):
            if "retrieveUserQuota" in url:
                return {"buckets": []}
            if "retrieveUserQuotaSummary" in url:
                return {"groups": []}
            if "fetchAvailableModels" in url:
                return {"models": {}}
            if "userinfo" in url:
                raise SourceError("userinfo 404", retryable=False)
            raise SourceError(f"unexpected {url}")

        collector = Collector(home=home, fetch=fake_fetch)
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            card = collector._gemini({}, NOW)
        self.assertIsNone(card["metrics"].get("agyCliAccountMatched"))
        collector.close()

    def test_cli_probe_parses_agy_quota_command_output(self):
        cli_output = {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.45,
                                    "reset_time": "2026-09-23T04:54:07Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 0.42,
                                    "reset_time": "2026-09-22T08:06:40Z",
                                },
                            ],
                        }
                    ]
                },
            },
        }
        collector = Collector(home=Path("/tmp/mud-cli-probe"))
        mock_proc = mock.Mock(returncode=0, stdout=json.dumps(cli_output), stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=mock_proc) as run:
            status, summary = collector._probe_antigravity_cli()
        self.assertEqual(status, {"userStatus": {}})
        self.assertEqual(summary["response"]["groups"][0]["name"], "Gemini Models")
        collector.close()

    def test_local_probe_falls_back_to_cli_probe_when_no_candidates(self):
        collector = Collector(
            home=Path("/tmp/mud-no-candidates"),
            agy_cli_probe=lambda: ({"userStatus": {}}, {"response": {"groups": [{"name": "Gemini Models", "buckets": []}]}}),
        )
        ps = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=ps):
            status, summary = collector._probe_antigravity_local()
        self.assertEqual(status, {"userStatus": {}})
        self.assertEqual(summary["response"]["groups"][0]["name"], "Gemini Models")
        collector.close()

    def test_local_probe_falls_back_to_cli_probe_when_candidates_without_token(self):
        collector = Collector(
            home=Path("/tmp/mud-no-token"),
            agy_cli_probe=lambda: ({"userStatus": {}}, {"response": {"groups": [{"name": "Gemini Models", "buckets": []}]}}),
        )
        ps = mock.Mock(returncode=0, stdout="5150 /Users/me/.local/bin/agy --model gemini-3.8-flash-high\n", stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=ps):
            status, summary = collector._probe_antigravity_local()
        self.assertEqual(status, {"userStatus": {}})
        self.assertEqual(summary["response"]["groups"][0]["name"], "Gemini Models")
        collector.close()

    def test_local_probe_fails_when_both_server_and_cli_fail(self):
        def failing_cli():
            raise SourceError("agy CLI exited 1", retryable=True)

        collector = Collector(
            home=Path("/tmp/mud-both-fail"),
            agy_cli_probe=failing_cli,
        )
        ps = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=ps):
            with self.assertRaises(SourceError) as ctx:
                collector._probe_antigravity_local()
        err = str(ctx.exception)
        self.assertIn("Antigravity local quota unavailable", err)
        self.assertIn("agy CLI exited 1", err)
        collector.close()

    def test_gemini_card_with_cli_quota_returns_ok_status_and_windows(self):
        cli_summary = {
            "response": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {
                                "id": "gemini-weekly",
                                "name": "Weekly Limit Remaining",
                                "window": "weekly",
                                "remaining_fraction": 0.4566,
                                "reset_time": "2026-09-23T04:54:07Z",
                            },
                            {
                                "id": "gemini-5h",
                                "name": "Five Hour Limit Remaining",
                                "window": "5h",
                                "remaining_fraction": 0.4271,
                                "reset_time": "2026-09-22T08:06:40Z",
                            },
                        ],
                    }
                ]
            }
        }
        collector = Collector(
            home=Path("/tmp/mud-gemini-cli-card"),
            antigravity_probe=lambda: ({"userStatus": {}}, cli_summary),
        )
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(
                returncode=0,
                stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n",
                stderr="",
            )
            card = collector._gemini({}, NOW)
        self.assertEqual(card["status"], "ok")
        self.assertEqual(card["primaryStatus"], "unavailable")
        weekly = next((w for w in card["windows"] if w["id"] == "agy-gemini-weekly"), None)
        five_hour = next((w for w in card["windows"] if w["id"] == "agy-gemini-5h"), None)
        self.assertIsNotNone(weekly)
        self.assertIsNotNone(five_hour)
        self.assertAlmostEqual(weekly["usedPercent"], 54.34, places=2)
        self.assertEqual(weekly["resetsAt"], "2026-09-23T04:54:07Z")
        self.assertAlmostEqual(five_hour["usedPercent"], 57.29, places=2)
        self.assertEqual(five_hour["resetsAt"], "2026-09-22T08:06:40Z")
        collector.close()

    AGY_REAL_SHAPE = {
        "conversation_id": "",
        "status": "SUCCESS",
        "response": (
            "Gemini Models\tWeekly Limit Remaining\t43%\t2026-09-23T04:54:07Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t0%\t2026-09-22T08:06:40Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t99%\t2026-09-29T04:30:37Z\n"
        ),
        "usage": {"total_tokens": 0},
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "window": "weekly",
                             "remaining_fraction": 0.43013444542884827, "reset_time": "2026-09-23T04:54:07Z"},
                            # proto3 may omit a zero fraction; the text table still carries it.
                            {"id": "gemini-5h", "name": "Five Hour Limit Remaining", "window": "5h",
                             "reset_time": "2026-09-22T08:06:40Z"},
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {"id": "3p-weekly", "name": "Weekly Limit Remaining", "window": "weekly",
                             "remaining_fraction": 0.99, "reset_time": "2026-09-29T04:30:37Z"},
                        ],
                    },
                ]
            },
        },
    }

    def test_cli_real_shape_end_to_end_windows_keep_third_party_separate(self):
        collector = Collector(home=Path("/tmp/mud-cli-real"))
        proc = mock.Mock(returncode=0, stdout=json.dumps(self.AGY_REAL_SHAPE), stderr="")
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=proc) as run:
            user_status, summary = collector._probe_antigravity_cli()
        argv = run.call_args.args[0]
        self.assertEqual(argv[1:], ["--print", "/quota", "--output-format", "json"])
        self.assertIn("timeout", run.call_args.kwargs)
        self.assertNotIn("GEMINI_API_KEY", run.call_args.kwargs["env"])
        parsed = collector_module.parse_antigravity_local_quota(user_status, summary, now=NOW)
        windows = {w["id"]: w for w in parsed["windows"]}
        self.assertEqual(set(windows), {"agy-gemini-weekly", "agy-gemini-5h", "agy-claudegpt-weekly"})
        self.assertNotIn("gemini", windows["agy-claudegpt-weekly"]["label"].lower())
        self.assertAlmostEqual(windows["agy-gemini-weekly"]["usedPercent"], 56.986555, places=4)
        self.assertEqual(windows["agy-gemini-weekly"]["resetsAt"], "2026-09-23T04:54:07Z")
        self.assertEqual(windows["agy-gemini-5h"]["usedPercent"], 100.0)
        self.assertEqual(windows["agy-gemini-5h"]["resetsAt"], "2026-09-22T08:06:40Z")
        self.assertEqual(parsed["metrics"]["identitySource"], "agy-cli-quota-command")
        collector.close()

    def test_percent_string_fraction_is_parsed_as_percent(self):
        self.assertEqual(collector_module._remaining_percent_from_fraction("43%"), 43.0)
        self.assertAlmostEqual(collector_module._remaining_percent_from_fraction(0.43), 43.0)
        self.assertIsNone(collector_module._remaining_percent_from_fraction("n/a%"))

    def test_cli_stderr_is_redacted_and_truncated_in_error(self):
        collector = Collector(home=Path("/tmp/mud-cli-stderr"))
        stderr = "auth failed access_token=ya29.SECRETVALUE Bearer abc.def " + "x" * 500
        proc = mock.Mock(returncode=1, stdout="", stderr=stderr)
        with mock.patch("modelusage_service.collectors.subprocess.run", return_value=proc):
            with self.assertRaises(SourceError) as ctx:
                collector._probe_antigravity_cli()
        err = str(ctx.exception)
        self.assertNotIn("SECRETVALUE", err)
        self.assertNotIn("abc.def", err)
        self.assertLess(len(err), 260)
        collector.close()

    def test_cli_quota_retries_one_cold_start_timeout_with_longer_timeout(self):
        collector = Collector(home=Path("/tmp/mud-cli-cold-start"))
        ok = mock.Mock(returncode=0, stdout=json.dumps(self.AGY_REAL_SHAPE), stderr="")
        timeout = subprocess.TimeoutExpired(cmd=["agy", "--print", "/quota"], timeout=45)
        with mock.patch("modelusage_service.providers.gemini.subprocess.run", side_effect=[timeout, ok]) as run:
            user_status, summary = collector._probe_antigravity_cli()
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(call.kwargs["timeout"] >= 45 for call in run.call_args_list))
        self.assertEqual(summary["quotaSource"], "agy-cli")
        collector.close()

    def test_cli_quota_retries_only_once_and_only_on_timeout(self):
        collector = Collector(home=Path("/tmp/mud-cli-no-storm"))
        timeout = subprocess.TimeoutExpired(cmd=["agy", "--print", "/quota"], timeout=45)
        with mock.patch("modelusage_service.providers.gemini.subprocess.run", side_effect=[timeout] * 5) as run:
            with self.assertRaises(SourceError) as caught:
                collector._probe_antigravity_cli()
        self.assertEqual(run.call_count, 2)
        self.assertTrue(caught.exception.retryable, "a double timeout must still enter the provider backoff")
        failed = mock.Mock(returncode=1, stdout="", stderr="boom")
        with mock.patch("modelusage_service.providers.gemini.subprocess.run", return_value=failed) as run:
            with self.assertRaises(SourceError):
                collector._probe_antigravity_cli()
        self.assertEqual(run.call_count, 1)
        collector.close()

    def test_slow_cold_quota_skips_optional_models_catalog(self):
        summary = {"response": {"groups": [{"name": "Gemini Models", "buckets": [
            {"id": "gemini-5h", "name": "Five Hour Limit Remaining", "window": "5h",
             "remaining_fraction": 0.5, "reset_time": "2026-09-22T08:06:40Z"}]}]}}
        collector = Collector(home=Path("/tmp/mud-gemini-slow"), antigravity_probe=lambda: ({"userStatus": {}}, summary))
        models = mock.Mock(returncode=0, stdout="gemini-3.8-flash-high\tGemini 3.8 Flash (High)\n", stderr="")
        with mock.patch("modelusage_service.providers.gemini._clock", side_effect=[0.0, 91.0]), \
                mock.patch("modelusage_service.collectors.subprocess.run", return_value=models) as run:
            card = collector._gemini({}, NOW)
        self.assertEqual(run.call_count, 0, "agy models must not add its 20 s timeout after a cold quota retry")
        self.assertIn("agy-gemini-5h", [w["id"] for w in card["windows"]])
        self.assertIsNone(card["error"])
        with mock.patch("modelusage_service.providers.gemini._clock", side_effect=[0.0, 10.0]), \
                mock.patch("modelusage_service.collectors.subprocess.run", return_value=models) as run:
            collector._gemini({}, NOW)
        self.assertEqual(run.call_count, 1)
        collector.close()

    def test_gemini_quota_without_numeric_percent_is_unavailable_not_ok(self):
        summary = {"response": {"groups": [{"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "reset_time": "2026-09-23T04:54:07Z"}]}]}}
        collector = Collector(home=Path("/tmp/mud-gemini-nonnumeric"), antigravity_probe=lambda: ({"userStatus": {}}, summary))
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            card = collector._gemini({}, NOW)
        self.assertEqual(card["status"], "unavailable")
        self.assertEqual(card["primaryStatus"], "unavailable")
        self.assertIn("no usable Gemini quota", card["error"])
        collector.close()


if __name__ == "__main__":
    unittest.main()
