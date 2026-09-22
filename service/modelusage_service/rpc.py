"""JSON-line child process helper (binary stdout reader + stderr drain)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from typing import Any, Mapping, TextIO


class RpcError(Exception):
    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class JsonLineProcess:
    def __init__(
        self,
        argv: list[str],
        *,
        env: Mapping[str, str] | None = None,
        jsonrpc: bool = False,
    ):
        self.argv = argv
        self.env = dict(env) if env is not None else None
        self.jsonrpc = jsonrpc
        self._proc: subprocess.Popen[bytes] | None = None
        self._out: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._lock = threading.Lock()
        self._next_id = 1
        self._threads: list[threading.Thread] = []
        self._generation = 0

    def start(self) -> None:
        self.close()
        out: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._out = out
        self._generation += 1
        self._proc = subprocess.Popen(
            self.argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env,
            bufsize=0,
        )
        assert self._proc.stdout and self._proc.stderr
        t_out = threading.Thread(
            target=self._read_stdout,
            args=(self._proc.stdout, out),
            name=f"rpc-stdout-{self._generation}",
            daemon=True,
        )
        t_err = threading.Thread(
            target=self._read_stderr,
            args=(self._proc.stderr,),
            name=f"rpc-stderr-{self._generation}",
            daemon=True,
        )
        t_out.start()
        t_err.start()
        self._threads = [t_out, t_err]

    def close(self) -> None:
        proc = self._proc
        threads = list(self._threads)
        self._proc = None
        self._threads = []
        if proc is None and not threads:
            return
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            for stream in (proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
        for thread in threads:
            thread.join(timeout=1.5)

    def _read_stdout(self, stream: Any, dest: queue.Queue[dict[str, Any] | None]) -> None:
        buf = b""
        try:
            while True:
                try:
                    fd = stream.fileno()
                except Exception:
                    break
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line.decode("utf-8"))
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        dest.put(obj)
        except Exception:
            pass
        finally:
            dest.put(None)
            try:
                stream.close()
            except Exception:
                pass

    def _read_stderr(self, stream: Any) -> None:
        try:
            while True:
                try:
                    fd = stream.fileno()
                except Exception:
                    break
                if not os.read(fd, 65536):
                    break
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def notify(self, method: str, params: Any = None) -> None:
        payload: dict[str, Any] = {"method": method}
        if self.jsonrpc:
            payload["jsonrpc"] = "2.0"
        if params is not None:
            payload["params"] = params
        self._write(payload)

    def call(self, method: str, params: Any = None, timeout: float = 12) -> Any:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                raise RpcError("child process is not running", retryable=True)
            req_id = self._next_id
            self._next_id += 1
            payload: dict[str, Any] = {"id": req_id, "method": method, "params": params}
            if self.jsonrpc:
                payload["jsonrpc"] = "2.0"
            out = self._out
            self._write(payload)
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RpcError(f"{method} timed out", retryable=True)
                try:
                    obj = out.get(timeout=remaining)
                except queue.Empty:
                    raise RpcError(f"{method} timed out", retryable=True)
                if obj is None:
                    raise RpcError("child process exited during RPC", retryable=True)
                if obj.get("id") != req_id:
                    continue
                if "error" in obj:
                    err = obj["error"]
                    message = err.get("message") if isinstance(err, dict) else str(err)
                    raise RpcError(f"{method}: {message}", retryable=False)
                return obj.get("result")

    def _write(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RpcError("child stdin closed", retryable=True)
        proc.stdin.write(json.dumps(payload).encode("utf-8") + b"\n")
        proc.stdin.flush()
