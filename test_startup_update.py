import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from startup_update import refresh_startup, version_tuple


class StartupUpdateTests(unittest.TestCase):
    def test_versions(self):
        self.assertGreater(version_tuple("1.10.0"), version_tuple("1.9.9"))
        self.assertEqual(version_tuple("invalid"), (0,))

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcut integration")
    def test_existing_startup_updates_installed_copy(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            local, roaming, bundle = root / "local", root / "roaming", root / "bundle"
            bundle.mkdir()
            (bundle / "version.txt").write_text("1.2.0", encoding="utf-8")
            source = root / "new.exe"
            source.write_bytes(b"new")
            installed = local / "Programs" / "osupad"
            installed.mkdir(parents=True)
            (installed / "osupad.exe").write_bytes(b"old")
            (installed / "version.txt").write_text("1.0.0", encoding="utf-8")
            startup = roaming / "Microsoft/Windows/Start Menu/Programs/Startup"
            startup.mkdir(parents=True)
            (startup / "osupad.lnk").touch()
            with patch.dict(os.environ, {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}), \
                 patch.object(sys, "frozen", True, create=True), \
                 patch.object(sys, "_MEIPASS", str(bundle), create=True), \
                 patch.object(sys, "executable", str(source)), \
                 patch("startup_update.subprocess.Popen") as launch:
                refresh_startup()
                command = launch.call_args.args[0]
            result = subprocess.run(command, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = installed / "startup-update.log"
            self.assertFalse(log.exists(), log.read_text(encoding="utf-8-sig") if log.exists() else "")
            self.assertEqual((installed / "osupad.exe").read_bytes(), b"new")
            self.assertEqual((installed / "version.txt").read_text().strip(), "1.2.0")
            self.assertTrue((startup / "osu! keypad.lnk").exists())
            self.assertFalse((startup / "osupad.lnk").exists())

    def test_source_run_does_not_change_startup(self):
        with patch.object(sys, "frozen", False, create=True), patch("startup_update.subprocess.Popen") as launch:
            refresh_startup()
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
