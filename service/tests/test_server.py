import json
from datetime import timedelta
import threading
import unittest
from pathlib import Path
from unittest import mock
import urllib.error
import urllib.request

from modelusage_service.collectors import Collector, SourceError, loading_snapshot, snapshot_stale
from modelusage_service.core import json_safe, utc_now
from modelusage_service.server import (
    Handler,
    is_allowed_client,
    loopback_host,
    loopback_origin,
    main,
    parse_allow_hosts,
    parse_allow_networks,
    refresh_loop,
    serve,
)


class HostTests(unittest.TestCase):
    def test_loopback_host_and_origin(self):
        self.assertTrue(loopback_host("127.0.0.1:17321", 17321))
        self.assertTrue(loopback_host("localhost", 17321))
        self.assertFalse(loopback_host("example.com", 17321))
        self.assertFalse(loopback_host("127.0.0.1:9", 17321))
        self.assertTrue(loopback_origin(None, 17321))
        self.assertTrue(loopback_origin("http://127.0.0.1:17321", 17321))
        self.assertFalse(loopback_origin("http://evil.test", 17321))
        self.assertFalse(loopback_origin("http://127.0.0.1:notaport", 17321))


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.collector = Collector(home=Path("/tmp/does-not-exist-mud-tests"))
        payload = {
            "generatedAt": "2026-09-10T00:00:00Z",
            "refreshSeconds": 600,
            "providers": [
                {
                    "id": "codex",
                    "status": "ok",
                    "metrics": {"lifetimeTokens": 21934592286, "latestDailyTokens": 12},
                    "windows": [],
                    "access_token": "leak-me",
                    "OPENROUTER_API_KEY": "should-not-leak",
                }
            ],
        }
        self.collector.collect = lambda **kwargs: payload  # type: ignore[method-assign]
        self.collector.latest = lambda: json_safe(payload)  # type: ignore[method-assign]
        self.server = serve("127.0.0.1", 0, collector=self.collector)
        self.port = self.server.server_address[1]
        Handler.port = self.port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.stop_event.set()
        self.server.shutdown()
        self.server.server_close()
        self.collector.close()

    def test_rejects_foreign_host(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/health",
            headers={"Host": "evil.example"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

    def test_rejects_foreign_origin(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/health",
            headers={"Origin": "http://evil.test"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

    def test_health_redacts_nested_errors(self):
        self.collector.latest = lambda: {  # type: ignore[method-assign]
            "generatedAt": "2026-09-10T00:00:00Z",
            "stale": False,
            "providers": [{"id": "openrouter", "status": "error", "error": "Bearer sk-or-v1-sentinelleak"}],
        }
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=3) as resp:
            health = json.loads(resp.read())
        blob = json.dumps(health)
        self.assertNotIn("sk-or-v1-sentinelleak", blob)
        self.assertNotIn("Bearer ", blob)

    def test_health_and_usage_keep_token_counts_drop_secrets(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=3) as resp:
            health = json.loads(resp.read())
        self.assertEqual(health["status"], "ok")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/usage", timeout=3) as resp:
            usage = json.loads(resp.read())
        blob = json.dumps(usage)
        self.assertNotIn("should-not-leak", blob)
        self.assertNotIn("leak-me", blob)
        self.assertEqual(usage["refreshSeconds"], 600)
        self.assertEqual(usage["providers"][0]["metrics"]["lifetimeTokens"], 21934592286)

    def test_manual_refresh_returns_new_observation(self):
        before = self.collector.latest()["generatedAt"]
        def fresh(*, wait=False):
            self.assertTrue(wait)
            result = self.collector.latest()
            result["generatedAt"] = "2026-09-14T12:00:00Z"
            return result
        self.collector.collect = fresh
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage/refresh", method="POST")
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.loads(response.read())
        self.assertNotEqual(result["generatedAt"], before)
        self.assertEqual(result["generatedAt"], "2026-09-14T12:00:00Z")
        self.assertNotIn("leak-me", json.dumps(result))

    def test_manual_refresh_rejects_foreign_origin(self):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage/refresh", method="POST",
            headers={"Origin": "http://evil.test"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

    def test_manual_refresh_failure_is_json_and_redacted(self):
        def fail(**kwargs):
            raise RuntimeError("Bearer sk-or-v1-sentinelleak")
        self.collector.collect = fail
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage/refresh", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(ctx.exception.code, 503)
        self.assertNotIn("sentinelleak", ctx.exception.read().decode())

    def test_web_page_can_be_disabled_by_config(self):
        self.collector.web_page = False
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=3)
        self.assertEqual(ctx.exception.code, 404)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/usage", timeout=3) as resp:
            self.assertEqual(resp.status, 200)

    def test_html_page_js_refresh_and_escaping(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=3) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("Model usage dashboard", body)
        self.assertNotIn('http-equiv="refresh"', body)
        self.assertIn("setInterval(load, 30000)", body)
        self.assertIn("esc(c)", body)
        self.assertNotIn("esc(w.label)", body)
        self.assertIn("Absolute allowance unavailable", body)
        self.assertIn('w.unit === "usd"', body)
        self.assertIn("credits", body)
        self.assertIn("data-provider-id=", body)
        self.assertIn("captureUiState", body)
        self.assertIn("restoreUiState", body)
        self.assertIn("openIds", body)
        self.assertIn("setInterval(load, 30000)", body)


class ScheduleTests(unittest.TestCase):
    def test_default_loop_collects_once_then_waits_ten_minutes(self):
        collector = mock.Mock()
        stop = mock.Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = True
        with mock.patch("modelusage_service.server.time.monotonic", side_effect=[100, 102]):
            refresh_loop(collector, stop=stop)
        collector.collect.assert_called_once_with()
        stop.wait.assert_called_once_with(598)

    def test_snapshot_remains_fresh_between_scheduled_checks(self):
        now = utc_now()
        self.assertFalse(snapshot_stale(now - timedelta(seconds=599), now))
        self.assertTrue(snapshot_stale(now - timedelta(seconds=691), now))


class FailureTests(unittest.TestCase):
    def test_source_failure_does_not_invent_quota(self):
        collector = Collector(home=Path("/tmp/does-not-exist-mud-tests"))
        collector.fetch = mock.Mock(side_effect=SourceError("HTTP 503", retryable=True))
        collector.codex.call = mock.Mock(side_effect=SourceError("down", retryable=True))  # type: ignore[method-assign]
        collector._grok_billing = mock.Mock(side_effect=SourceError("billing down", retryable=True))  # type: ignore[method-assign]
        with mock.patch("modelusage_service.collectors.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=1, stdout="", stderr="no")
            snap = collector.collect()
        by_id = {p["id"]: p for p in snap["providers"]}
        for pid in ("openrouter", "zai", "codex"):
            self.assertIn(by_id[pid]["status"], {"error", "unavailable", "stale"})
            self.assertEqual(by_id[pid]["windows"], [])
        collector.close()

    def test_latest_before_collect_is_loading_not_zeros(self):
        collector = Collector(home=Path("/tmp/does-not-exist-mud-tests"))
        snap = collector.latest()
        self.assertTrue(snap.get("loading"))
        self.assertEqual(snap["refreshSeconds"], 600)
        self.assertTrue(all(p["status"] == "loading" for p in snap["providers"]))
        self.assertTrue(all(p["windows"] == [] for p in snap["providers"]))
        collector.close()

    def test_manual_refresh_waits_for_existing_collection(self):
        collector = Collector(home=Path("/tmp/does-not-exist-mud-tests"))
        result = []
        started = threading.Event()
        done = threading.Event()
        collector._collect_lock.acquire()
        def manual():
            started.set()
            try:
                result.append(collector.collect(wait=True))
            except Exception as exc:
                result.append(exc)
            finally:
                done.set()
        worker = threading.Thread(target=manual)
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            self.assertFalse(done.wait(.1), "refresh returned before the active check finished")
            collector._snapshot = {"providers": [], "generatedAt": "2026-09-14T12:00:00Z"}
            collector._generated_at = utc_now()
        finally:
            collector._collect_lock.release()
            worker.join(2)
            collector.close()
        self.assertTrue(done.is_set())
        self.assertEqual(result[0]["generatedAt"], "2026-09-14T12:00:00Z")


class LanModeTests(unittest.TestCase):
    def test_default_loopback_unchanged(self):
        # Default loopback allowed
        self.assertTrue(loopback_host("127.0.0.1:17321", 17321))
        self.assertTrue(loopback_host("localhost:17321", 17321))
        self.assertTrue(loopback_host("localhost", 17321))
        # Non-loopback rejected by default
        self.assertFalse(loopback_host("192.168.0.21:17321", 17321))
        self.assertFalse(loopback_host("example.com:17321", 17321))
        # Origin defaults
        self.assertTrue(loopback_origin("http://127.0.0.1:17321", 17321))
        self.assertTrue(loopback_origin("http://localhost:17321", 17321))
        self.assertFalse(loopback_origin("http://192.168.0.21:17321", 17321))
        self.assertFalse(loopback_origin("http://evil.example", 17321))

    def test_lan_allowed_host_and_origin(self):
        allowed_hosts = {"192.168.0.21", "192.168.0.11"}
        # Allowed explicit LAN hosts (both WiFi and Ethernet)
        self.assertTrue(loopback_host("192.168.0.21:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_host("192.168.0.11:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_host("192.168.0.21", 17321, allowed_hosts))
        # Loopback always preserved
        self.assertTrue(loopback_host("127.0.0.1:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_host("localhost:17321", 17321, allowed_hosts))
        # Arbitrary and outside hosts denied
        self.assertFalse(loopback_host("192.168.0.99:17321", 17321, allowed_hosts))
        self.assertFalse(loopback_host("evil.example:17321", 17321, allowed_hosts))
        self.assertFalse(loopback_host("192.168.0.21:9999", 17321, allowed_hosts))
        self.assertFalse(loopback_host("", 17321, allowed_hosts))
        self.assertFalse(loopback_host(None, 17321, allowed_hosts))

        # Origin validation
        self.assertTrue(loopback_origin(None, 17321, allowed_hosts))
        self.assertTrue(loopback_origin("http://192.168.0.21:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_origin("http://192.168.0.11:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_origin("http://127.0.0.1:17321", 17321, allowed_hosts))
        self.assertTrue(loopback_origin("http://localhost:17321", 17321, allowed_hosts))
        self.assertFalse(loopback_origin("http://192.168.0.99:17321", 17321, allowed_hosts))
        self.assertFalse(loopback_origin("http://evil.example", 17321, allowed_hosts))
        self.assertFalse(loopback_origin("http://192.168.0.21:9999", 17321, allowed_hosts))
        self.assertFalse(loopback_origin("javascript:alert(1)", 17321, allowed_hosts))

    def test_client_ip_filtering(self):
        lan_nets = parse_allow_networks(["192.168.0.0/24"])
        # Loopback always allowed
        self.assertTrue(is_allowed_client("127.0.0.1", lan_nets))
        self.assertTrue(is_allowed_client("::1", lan_nets))
        # Within configured LAN subnet
        self.assertTrue(is_allowed_client("192.168.0.21", lan_nets))
        self.assertTrue(is_allowed_client("192.168.0.11", lan_nets))
        self.assertTrue(is_allowed_client("192.168.0.100", lan_nets))
        # Outside network peers strictly denied
        self.assertFalse(is_allowed_client("192.168.1.50", lan_nets))
        self.assertFalse(is_allowed_client("10.0.0.1", lan_nets))
        self.assertFalse(is_allowed_client("172.16.0.5", lan_nets))
        self.assertFalse(is_allowed_client("8.8.8.8", lan_nets))
        # Malformed / empty values
        self.assertFalse(is_allowed_client(None, lan_nets))
        self.assertFalse(is_allowed_client("", lan_nets))
        self.assertFalse(is_allowed_client("not-an-ip", lan_nets))

    def test_malformed_values(self):
        with self.assertRaises(ValueError):
            parse_allow_networks(["invalid-cidr"])
        with self.assertRaises(ValueError):
            parse_allow_networks(["999.999.999.999/24"])
        with self.assertRaises(ValueError):
            parse_allow_hosts(["http://has-scheme"])
        with self.assertRaises(ValueError):
            parse_allow_hosts(["host with space"])
        with self.assertRaises(ValueError):
            parse_allow_hosts(["host:notaport"])

    def test_main_cli_arguments_and_safety(self):
        # Refuses non-loopback without allowlist
        with self.assertRaises(SystemExit):
            main(["--host", "0.0.0.0"])
        # Rejects malformed network
        with self.assertRaises(SystemExit):
            main(["--host", "0.0.0.0", "--allow-network", "bad-cidr"])
        # Rejects malformed host
        with self.assertRaises(SystemExit):
            main(["--host", "0.0.0.0", "--allow-host", "bad host"])


class LanServerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.collector = Collector(home=Path("/tmp/does-not-exist-mud-tests"))
        payload = {
            "generatedAt": "2026-09-10T00:00:00Z",
            "refreshSeconds": 600,
            "providers": [
                {
                    "id": "codex",
                    "status": "ok",
                    "metrics": {"lifetimeTokens": 100},
                    "windows": [],
                }
            ],
        }
        self.collector.collect = lambda **kwargs: payload  # type: ignore[method-assign]
        self.collector.latest = lambda: json_safe(payload)  # type: ignore[method-assign]
        self.server = serve(
            "127.0.0.1",
            0,
            collector=self.collector,
            allow_networks=["192.168.0.0/24"],
            allow_hosts=["192.168.0.21", "192.168.0.11"],
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.stop_event.set()
        self.server.shutdown()
        self.server.server_close()
        self.collector.close()

    def test_lan_allowed_host_access(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/health",
            headers={"Host": f"192.168.0.21:{self.port}"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["bind"], f"127.0.0.1:{self.port}")

    def test_lan_allowed_ethernet_host_access(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/health",
            headers={"Host": f"192.168.0.11:{self.port}"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
        self.assertEqual(data["status"], "ok")

    def test_outside_host_denied(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/health",
            headers={"Host": f"192.168.0.99:{self.port}"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

    def test_lan_allowed_origin_refresh(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage/refresh",
            method="POST",
            headers={
                "Host": f"192.168.0.21:{self.port}",
                "Origin": f"http://192.168.0.21:{self.port}",
            },
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
        self.assertEqual(data["bind"], f"127.0.0.1:{self.port}")

    def test_lan_forbidden_origin_refresh(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage/refresh",
            method="POST",
            headers={
                "Host": f"192.168.0.21:{self.port}",
                "Origin": "http://evil.example",
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

    def test_api_usage_bind_metadata_accurate(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/usage",
            headers={"Host": f"192.168.0.21:{self.port}"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
        self.assertEqual(data["bind"], f"127.0.0.1:{self.port}")

    def test_outside_peer_denied_by_handler_check(self):
        # Test Handler._check with simulated foreign IP outside allowed_networks
        handler = Handler.__new__(Handler)
        handler.server = self.server
        handler.headers = {"Host": f"192.168.0.21:{self.port}"}
        handler.client_address = ("10.0.0.50", 55555)
        forbidden_reasons = []
        handler._forbidden = lambda reason: forbidden_reasons.append(reason)
        allowed = handler._check()
        self.assertFalse(allowed)
        self.assertIn("forbidden client IP", forbidden_reasons)

    def test_no_class_global_leak(self):
        c1 = Collector(home=Path("/tmp/c1"))
        c2 = Collector(home=Path("/tmp/c2"))
        s1 = serve("127.0.0.1", 0, collector=c1, allow_hosts=["host1.lan"])
        s2 = serve("127.0.0.1", 0, collector=c2, allow_hosts=["host2.lan"])
        try:
            self.assertIn("host1.lan", s1.allowed_hosts)
            self.assertNotIn("host2.lan", s1.allowed_hosts)
            self.assertIn("host2.lan", s2.allowed_hosts)
            self.assertNotIn("host1.lan", s2.allowed_hosts)
            self.assertIs(s1.collector, c1)
            self.assertIs(s2.collector, c2)
        finally:
            s1.stop_event.set()
            s2.stop_event.set()
            s1.server_close()
            s2.server_close()
            c1.close()
            c2.close()


if __name__ == "__main__":
    unittest.main()

