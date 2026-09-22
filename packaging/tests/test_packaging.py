import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class PackagingTests(unittest.TestCase):
    def test_templates_render_all_tokens_and_expected_values(self):
        replacements = {"LABEL": "io.test.service", "PYTHON": "/usr/bin/python3", "ROOT": "/tmp/root", "PORT": "17399", "HOST": "127.0.0.1", "LOG_DIR": "/tmp/log", "APP_PATH": "/tmp/App.app", "HOME": "/tmp/home", "PATH": "/usr/bin:/bin"}
        for name in ("service.plist.template", "bar.plist.template"):
            text = (ROOT / "packaging/launchd" / name).read_text()
            for key, value in replacements.items(): text = text.replace(f"@{key}@", value)
            self.assertNotIn("@", text)
            parsed = plistlib.loads(text.encode())
            self.assertEqual(parsed["Label"], "io.test.service")
        self.assertEqual(parsed["ProgramArguments"][0], "/tmp/App.app/Contents/MacOS/ModelUsageBar")

    def test_installer_escapes_special_characters_when_rendering(self):
        esc = next(line for line in (ROOT / "install.sh").read_text().splitlines() if line.startswith("esc() {"))
        template = ROOT / "packaging/launchd/service.plist.template"
        odd = "/tmp/a b&c|d<e>"
        script = esc + "\n" + " ".join(
            f'-e "s|@{k}@|$(esc {v!r})|g"' for k, v in {"LABEL": "io.t.service", "PYTHON": odd, "ROOT": odd, "PORT": "1", "HOST": "127.0.0.1", "LOG_DIR": odd, "HOME": odd, "PATH": odd}.items()
        )
        result = subprocess.run(["bash", "-c", esc + f"\nsed {script.split(chr(10), 1)[1]} {str(template)!r}"], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        parsed = plistlib.loads(result.stdout.encode())
        self.assertEqual(parsed["ProgramArguments"][0], odd)
        self.assertEqual(parsed["WorkingDirectory"], odd + "/service")

    def test_install_dry_run_uses_temporary_home(self):
        with tempfile.TemporaryDirectory() as td:
            env = {**os.environ, "HOME": td}
            result = subprocess.run([str(ROOT / "install.sh"), "--dry-run", "--prefix", td, "--port", "17399"], env=env, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Dry run complete", result.stdout)
            self.assertFalse((Path(td) / "Applications").exists())

    def test_portability_literals_absent_from_runtime_files(self):
        user = "ani" + "ket"
        forbidden = ("/Users/" + user + ".p", user, "com." + user, "/opt/homebrew/bin/" + "python3")
        roots = [ROOT / "service", ROOT / "config", ROOT / "packaging", ROOT / "scripts", ROOT / "install.sh", ROOT / "uninstall.sh"]
        for root in roots:
            paths = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
            for path in paths:
                try: text = path.read_text()
                except UnicodeDecodeError: continue
                for literal in forbidden: self.assertNotIn(literal, text, f"{literal} in {path}")


if __name__ == "__main__": unittest.main()
