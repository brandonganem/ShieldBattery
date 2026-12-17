import os
import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().with_name("shieldbattery.py")


@unittest.skipUnless(
    sys.platform == "linux" and platform.machine() == "x86_64", "requires x86-64 Linux"
)
class LinuxLauncherTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.prefix = self.root / "Games (test) & more"
        drive = self.prefix / "drive_c"
        programs = drive / "users/steamuser/AppData/Local/Programs"
        self.client = programs / "shieldbattery-app/ShieldBattery.exe"
        self.client.parent.mkdir(parents=True)
        self.client.touch()
        self.game = drive / "Program Files (x86)/StarCraft"
        for name in ("x86/StarCraft.exe", "x86/ClientSDK.dll", "x86_64/starcraft.exe"):
            path = self.game / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

        self.runner = self.root / "umu-run"
        self.runner.write_text(
            '#!/bin/sh\nprintf "%s\\n" "$WINEPREFIX" "$PROTONPATH" "$GAMEID" "$#" "$@" > invoked\n'
            "exit 17\n"
        )
        self.runner.chmod(0o755)
        self.invoked = self.root / "invoked"
        self.proton = self.root / "custom runners/GE-Proton"
        self.proton.mkdir(parents=True)
        (self.proton / "proton").touch()
        self.env = {
            "PATH": str(self.root),
            "WINEPREFIX": str(self.prefix),
            "PROTONPATH": str(self.proton),
            "GAMEID": "umu-test",
            "WAYLAND_DISPLAY": "wayland-0",
            "XDG_SESSION_TYPE": "wayland",
        }

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            cwd=self.root,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=5,
        )

    def test_check_does_not_run_umu_or_disclose_local_paths(self):
        result = self.invoke("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Desktop session: wayland", result.stdout)
        self.assertIn("| Linux host | Untested |", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn(self.env["PROTONPATH"], result.stdout)
        self.assertFalse(self.invoked.exists())

    def test_launch_uses_selected_prefix_and_propagates_umu_status(self):
        self.env["WINEPREFIX"] = str(self.root / "wrong")
        result = self.invoke("launch", "--prefix", self.prefix.name)
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertEqual(
            self.invoked.read_text().splitlines(),
            [str(self.prefix), self.env["PROTONPATH"], "umu-test", "1", str(self.client)],
        )

    def test_missing_or_invalid_runner_selection_blocks_launch(self):
        del self.env["PROTONPATH"]
        self.assertEqual(self.invoke("launch").returncode, 1)
        for value in ("", "  ", str(self.root), str(self.root / "missing")):
            with self.subTest(value=value):
                self.env["PROTONPATH"] = value
                self.assertIn("Missing: PROTONPATH", self.invoke("check").stderr)
                self.assertEqual(self.invoke("launch").returncode, 1)
        self.assertFalse(self.invoked.exists())

    def test_mixed_case_paths_and_named_runner(self):
        self.env["PROTONPATH"] = "GE-Proton"
        (self.game / "x86").rename(self.game / "X86")
        self.game.rename(self.game.with_name("Starcraft"))
        actual = self.client.rename(self.client.with_name("shieldbattery.exe"))
        result = self.invoke("launch")
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertEqual(
            self.invoked.read_text().splitlines(),
            [str(self.prefix), "GE-Proton", "umu-test", "1", str(actual)],
        )

    def test_inaccessible_first_candidate_does_not_hide_second_installation(self):
        if os.geteuid() == 0:
            self.skipTest("root can read directories without user permissions")
        second = self.prefix / "drive_c/Program Files/StarCraft"
        second.parent.mkdir()
        self.game.rename(second)
        self.game.mkdir(mode=0)
        self.addCleanup(self.game.chmod, 0o700)
        result = self.invoke("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("## Manual checks", result.stdout)
        self.assertIn("Cannot inspect", result.stderr)
        result = self.invoke("check", "--starcraft", self.game)
        self.assertEqual(result.returncode, 1)
        self.assertIn("## Manual checks", result.stdout)

    def test_missing_prefix_is_not_created(self):
        del self.env["WINEPREFIX"]
        self.assertIn("WINEPREFIX", self.invoke("launch").stderr)
        missing = self.root / "missing"
        result = self.invoke("launch", "--prefix", missing)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("drive_c", result.stderr)
        self.assertFalse(missing.exists())
        self.assertFalse(self.invoked.exists())

    def test_incomplete_installation_blocks_launch(self):
        (self.game / "x86/ClientSDK.dll").unlink()
        self.client.unlink()
        result = self.invoke("launch")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ShieldBattery.exe", result.stderr)
        self.assertIn("--starcraft", result.stderr)
        self.assertFalse(self.invoked.exists())

    def test_custom_game_directory_and_missing_runner(self):
        game = self.game.rename(self.root / "SC custom")
        self.assertEqual(self.invoke("check").returncode, 1)
        self.assertEqual(self.invoke("check", "--starcraft", game).returncode, 0)
        self.runner.unlink()
        result = self.invoke("check", "--starcraft", game)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing: umu-run", result.stderr)
