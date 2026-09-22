"""HTTP server for the usage dashboard supporting loopback and explicit LAN modes."""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from modelusage_service.collectors import Collector, REFRESH_SECONDS
from modelusage_service.config import load_config
from modelusage_service.core import isoformat, json_safe, redact_text, utc_now

PAGE = Path(__file__).with_name("page.html")


def parse_allow_networks(
    networks: Sequence[str | ipaddress.IPv4Network | ipaddress.IPv6Network] | None,
) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    if not networks:
        return []
    result: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in networks:
        if isinstance(item, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            result.append(item)
            continue
        for part in str(item).split(","):
            part = part.strip()
            if not part:
                continue
            try:
                net = ipaddress.ip_network(part, strict=False)
                result.append(net)
            except ValueError as e:
                raise ValueError(f"Invalid network CIDR '{part}': {e}") from e
    return result


def parse_allow_hosts(hosts: Sequence[str] | None) -> set[str]:
    if not hosts:
        return set()
    result = set()
    for item in hosts:
        for part in str(item).split(","):
            part = part.strip().lower()
            if not part:
                continue
            if "/" in part or " " in part:
                raise ValueError(f"Invalid allowed host '{part}'")
            hostname, _, portpart = part.partition(":")
            if portpart and not portpart.isdigit():
                raise ValueError(f"Invalid port in allowed host '{part}'")
            result.add(hostname)
    return result


def is_allowed_client(
    client_ip: str | None,
    allowed_networks: Sequence[ipaddress.IPv4Network | ipaddress.IPv6Network] | None = None,
) -> bool:
    if not client_ip:
        return False
    try:
        ip = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    if allowed_networks:
        for net in allowed_networks:
            if ip in net:
                return True
    return False


def loopback_host(
    host_header: str | None,
    port: int,
    allowed_hosts: set[str] | Sequence[str] | None = None,
) -> bool:
    if not host_header:
        return False
    host = host_header.strip().lower()
    if host.startswith("[") and "]" in host:
        return False
    hostname, _, portpart = host.partition(":")
    allowed = {"127.0.0.1", "localhost"}
    if allowed_hosts:
        allowed.update(h.strip().lower() for h in allowed_hosts if h.strip())
    if hostname not in allowed:
        return False
    if portpart and portpart != str(port):
        return False
    return True


def loopback_origin(
    origin: str | None,
    port: int,
    allowed_hosts: set[str] | Sequence[str] | None = None,
) -> bool:
    if not origin:
        return True
    try:
        parsed = urlparse(origin)
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        allowed = {"127.0.0.1", "localhost"}
        if allowed_hosts:
            allowed.update(h.strip().lower() for h in allowed_hosts if h.strip())
        if host not in allowed:
            return False
        if parsed.port not in (None, port):
            return False
        return True
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    collector: Collector | None = None
    port: int = 17321
    server_host: str = "127.0.0.1"
    allowed_networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    allowed_hosts: set[str] = set()

    @property
    def current_collector(self) -> Collector:
        col = getattr(self.server, "collector", None) or self.collector
        if col is None:
            raise RuntimeError("Collector not configured")
        return col

    @property
    def current_port(self) -> int:
        return getattr(self.server, "port", None) or self.port

    @property
    def current_server_host(self) -> str:
        return getattr(self.server, "server_host", None) or self.server_host

    @property
    def current_allowed_networks(self) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        return getattr(self.server, "allowed_networks", None) or self.allowed_networks

    @property
    def current_allowed_hosts(self) -> set[str]:
        return getattr(self.server, "allowed_hosts", None) or self.allowed_hosts

    def log_message(self, fmt: str, *args: object) -> None:
        message = redact_text(fmt % args)
        line = f"{self.log_date_time_string()} {message}\n"
        try:
            sys.stderr.write(line)
        except Exception:
            pass

    def _forbidden(self, reason: str) -> None:
        self._json(403, {"error": reason})

    def _check(self) -> bool:
        client_ip = self.client_address[0] if self.client_address else None
        if not is_allowed_client(client_ip, self.current_allowed_networks):
            self._forbidden("forbidden client IP")
            return False
        if not loopback_host(self.headers.get("Host"), self.current_port, self.current_allowed_hosts):
            self._forbidden("invalid Host")
            return False
        if not loopback_origin(self.headers.get("Origin"), self.current_port, self.current_allowed_hosts):
            self._forbidden("invalid Origin")
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        if not self._check():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html") and getattr(self.current_collector, "web_page", True):
            body = PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'none'",
            )
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/health", "/api/health"):
            snap = self.current_collector.latest()
            payload = {
                "status": "ok",
                "bind": f"{self.current_server_host}:{self.current_port}",
                "generatedAt": snap.get("generatedAt"),
                "stale": snap.get("stale"),
                "serverTime": isoformat(utc_now()),
                "providers": [
                    {"id": p.get("id"), "status": p.get("status"), "error": p.get("error")}
                    for p in snap.get("providers") or []
                ],
            }
            self._json(200, payload)
            return
        if path == "/api/usage":
            latest = self.current_collector.latest()
            if isinstance(latest, dict):
                latest = dict(latest)
                latest["bind"] = f"{self.current_server_host}:{self.current_port}"
            self._json(200, latest)
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._check():
            return
        if urlparse(self.path).path == "/api/usage/refresh":
            try:
                snapshot = self.current_collector.collect(wait=True)
            except Exception:
                self._json(503, {"error": "Live usage check failed; please retry."})
                return
            if isinstance(snapshot, dict):
                snapshot = dict(snapshot)
                snapshot["bind"] = f"{self.current_server_host}:{self.current_port}"
            self._json(200, snapshot)
            return
        self._json(405, {"error": "method not allowed"})

    def _json(self, code: int, payload: object) -> None:
        body = json.dumps(json_safe(payload), indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


class QuietHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        collector: Collector | None = None,
        server_host: str = "127.0.0.1",
        port: int = 17321,
        allowed_networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] | None = None,
        allowed_hosts: set[str] | None = None,
    ) -> None:
        super().__init__(server_address, RequestHandlerClass)
        self.collector = collector
        self.server_host = server_host
        self.port = self.server_address[1] if self.server_address[1] != 0 else port
        self.allowed_networks = allowed_networks or []
        self.allowed_hosts = allowed_hosts or set()
        self.stop_event: threading.Event | None = None


def refresh_loop(collector: Collector, stop: threading.Event, interval: float = REFRESH_SECONDS) -> None:
    while not stop.is_set():
        started = time.monotonic()
        try:
            collector.collect()
        except Exception:
            pass
        wait = max(0.0, interval - (time.monotonic() - started))
        if stop.wait(wait):
            break


def serve(
    host: str = "127.0.0.1",
    port: int = 17321,
    collector: Collector | None = None,
    allow_networks: Sequence[str | ipaddress.IPv4Network | ipaddress.IPv6Network] | None = None,
    allow_hosts: Sequence[str] | None = None,
) -> QuietHTTPServer:
    collector = collector or Collector()
    stop = threading.Event()

    threading.Thread(
        target=refresh_loop,
        args=(collector, stop, getattr(collector, "refresh_seconds", REFRESH_SECONDS)),
        name="usage-refresh",
        daemon=True,
    ).start()
    parsed_networks = parse_allow_networks(allow_networks)
    parsed_hosts = parse_allow_hosts(allow_hosts)

    server = QuietHTTPServer(
        (host, port),
        Handler,
        collector=collector,
        server_host=host,
        port=port,
        allowed_networks=parsed_networks,
        allowed_hosts=parsed_hosts,
    )
    # Set class-level fallbacks for backward compatibility
    Handler.collector = collector
    Handler.port = server.port
    Handler.server_host = host
    Handler.allowed_networks = parsed_networks
    Handler.allowed_hosts = parsed_hosts

    server.stop_event = stop
    server.collector = collector
    return server


def main(argv: list[str] | None = None) -> None:
    cfg = load_config()
    service = cfg.get("service", {})

    default_host = service.get("host", "127.0.0.1")
    default_port = service.get("port", 17321)

    parser = argparse.ArgumentParser(description="Local model-usage dashboard")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument(
        "--allow-network",
        action="append",
        dest="allow_networks",
        default=[],
        help="Allowed client IP network/CIDR (e.g. 192.168.0.0/24)",
    )
    parser.add_argument(
        "--allow-host",
        action="append",
        dest="allow_hosts",
        default=[],
        help="Allowed Host header / Origin hostname (e.g. 192.168.0.21)",
    )
    args = parser.parse_args(argv)

    try:
        net_args = list(args.allow_networks or service.get("allowNetworks", []))
        host_args = list(args.allow_hosts or service.get("allowHosts", []))
        parsed_networks = parse_allow_networks(net_args)
        parsed_hosts = parse_allow_hosts(host_args)
    except ValueError as err:
        raise SystemExit(f"Configuration error: {err}")

    is_loopback_bind = args.host in {"127.0.0.1", "localhost"}
    if not is_loopback_bind and not parsed_networks and not parsed_hosts:
        raise SystemExit("Refusing to bind a non-loopback host without explicit allowlist")

    collector = Collector(config=cfg)
    server = serve(
        args.host,
        args.port,
        collector=collector,
        allow_networks=parsed_networks,
        allow_hosts=parsed_hosts,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        if server.collector:
            server.collector.close()
        if server.stop_event:
            server.stop_event.set()


if __name__ == "__main__":
    main()
