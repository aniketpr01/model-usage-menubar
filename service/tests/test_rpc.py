import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path

from modelusage_service.rpc import JsonLineProcess, RpcError


FAKE = r'''
import json, sys, time
buf = b""
sys.stderr.write("x" * 200000)
sys.stderr.flush()
while True:
    chunk = sys.stdin.buffer.readline()
    if not chunk:
        break
    req = json.loads(chunk.decode())
    if req.get("method") == "ping":
        # Coalesce notification-like line + response in one write.
        out = json.dumps({"method": "noise"}) + "\n" + json.dumps({"id": req["id"], "result": {"ok": True}}) + "\n"
        sys.stdout.buffer.write(out.encode())
        sys.stdout.buffer.flush()
    elif req.get("method") == "slow":
        time.sleep(2)
        sys.stdout.buffer.write((json.dumps({"id": req["id"], "result": {}}) + "\n").encode())
        sys.stdout.buffer.flush()
'''


RESTART = r'''
import json, sys, time, os
tag = os.environ.get("CHILD_TAG", "old")
if tag == "old":
    time.sleep(0.4)
    sys.stdout.buffer.write((json.dumps({"id": "late", "result": {"from": "old"}}) + "\n").encode())
    sys.stdout.buffer.flush()
    time.sleep(0.2)
else:
    while True:
        chunk = sys.stdin.buffer.readline()
        if not chunk:
            break
        req = json.loads(chunk.decode())
        sys.stdout.buffer.write((json.dumps({"id": req["id"], "result": {"from": "new"}}) + "\n").encode())
        sys.stdout.buffer.flush()
'''


class RpcTests(unittest.TestCase):
    def test_coalesced_lines_and_large_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "child.py"
            script.write_text(textwrap.dedent(FAKE))
            proc = JsonLineProcess(["python3", str(script)], jsonrpc=False)
            try:
                proc.start()
                result = proc.call("ping", {}, timeout=5)
                self.assertEqual(result, {"ok": True})
            finally:
                proc.close()

    def test_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "child.py"
            script.write_text(textwrap.dedent(FAKE))
            proc = JsonLineProcess(["python3", str(script)], jsonrpc=False)
            try:
                proc.start()
                with self.assertRaises(RpcError) as ctx:
                    proc.call("slow", {}, timeout=0.2)
                self.assertIn("timed out", str(ctx.exception))
            finally:
                proc.close()

    def test_rapid_restart_does_not_mix_old_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "child.py"
            script.write_text(textwrap.dedent(RESTART))
            env = dict(**{k: v for k, v in __import__("os").environ.items()})
            env["CHILD_TAG"] = "old"
            proc = JsonLineProcess(["python3", str(script)], env=env, jsonrpc=False)
            proc.start()
            env["CHILD_TAG"] = "new"
            proc.env = env
            proc.start()
            try:
                result = proc.call("ping", {}, timeout=3)
                self.assertEqual(result, {"from": "new"})
            finally:
                proc.close()
            self.assertEqual(proc._threads, [])
            self.assertIsNone(proc._proc)


if __name__ == "__main__":
    unittest.main()
