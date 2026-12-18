from __future__ import annotations

import io
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import desktop, diagnostics, installer, starcraft
else:
    import desktop
    import diagnostics
    import installer
    import starcraft


SCRIPT = Path(__file__).resolve().with_name("shieldbattery.py")
PRETTY_ID = "aB0123456789_-abcdefgh"
GAME_LINK = f"shieldbattery://games/{PRETTY_ID}"


def pe(build=13515, plus=False):
    """Make a version resource in a PE section at a non-identity RVA."""
    image = bytearray(0x400)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, 0x80)
    image[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", image, 0x86, 1)
    optional_size = 240 if plus else 224
    struct.pack_into("<H", image, 0x94, optional_size)
    struct.pack_into("<H", image, 0x98, 0x20B if plus else 0x10B)
    directories = 0x98 + (112 if plus else 96)
    struct.pack_into("<I", image, directories - 4, 16)
    struct.pack_into("<II", image, directories + 16, 0x3020, 0x100)
    section = 0x98 + optional_size
    image[section:section + 5] = b".rsrc"
    struct.pack_into("<4I", image, section + 8, 0x200, 0x3000, 0x200, 0x200)
    for offset, name, entry in ((0, 16, 0x80000020), (0x20, 1, 0x80000040), (0x40, 1033, 0x60)):
        struct.pack_into("<HII", image, 0x220 + offset + 14, 1, name, entry)
    struct.pack_into("<II", image, 0x280, 0x30A0, 92)
    struct.pack_into("<HHH", image, 0x2A0, 92, 52, 0)
    image[0x2A6:0x2C4] = "VS_VERSION_INFO".encode("utf-16-le")
    struct.pack_into("<4I", image, 0x2C8, 0xFEEF04BD, 0x10000, (1 << 16) | 23, (10 << 16) | build)
    return image


def varint(number):
    data = bytearray()
    while number > 127:
        data.append((number & 127) | 128)
        number >>= 7
    return bytes(data + bytes([number]))


def field(number, value):
    return varint((number << 3) | 2) + varint(len(value)) + value


def product_db(path, key=1, product=b"s1"):
    return field(1, field(key, product) + field(3, field(1, path.encode())))


class FormatTest(unittest.TestCase):
    def test_pe32_and_pe32_plus(self):
        for plus in (False, True):
            for build in (11025, 11026, 13515):
                with self.subTest(plus=plus, build=build):
                    with patch.object(Path, "open", return_value=io.BytesIO(pe(build, plus))):
                        self.assertEqual(starcraft.read_file_version(Path("game")), (1, 23, 10, build))

    def test_corrupt_pe_returns_unknown(self):
        fixtures = [b"", b"not a PE", b"MZ", pe()[:0x179], pe()[:0x2D0]]
        for offset in (0x80, 0x98, 0xF4, 0x108, 0x230, 0x234, 0x280, 0x2C8):
            data = pe()
            struct.pack_into("<I", data, offset, 0)
            fixtures.append(data)
        for data in fixtures:
            with patch.object(Path, "open", return_value=io.BytesIO(data)):
                self.assertIsNone(starcraft.read_file_version(Path("bad")))

    def test_product_db_ignores_other_games_and_unknown_fields(self):
        unknown = b"\x20\x80\x01\x29abcdefgh\x35abcd" + field(200, b"x" * 200)
        unrelated = product_db("not StarCraft", product=b"s2")
        path = r"C:\Program Files (x86)\StarCraft"
        self.assertIsNone(starcraft.parse_product_db(unrelated))
        for key in (1, 2):
            data = unrelated + unknown + product_db(path, key)
            self.assertEqual(starcraft.parse_product_db(data), path)

    def test_malformed_product_db(self):
        for data in (b"", b"\x80" * 11, b"\x00", b"\x0a\xff", b"\x09", b"\x0b",
                     b"\x0a\x03abc", field(1, field(1, b"s1") + field(3, field(1, b"\xff")))):
            self.assertIsNone(starcraft.parse_product_db(data))


class DiagnosticsTest(unittest.TestCase):
    def summarize(self, lines, game=False):
        with patch.object(diagnostics, "log_lines", return_value=lines):
            return diagnostics.summarize_log(Path("test.log"), game, str)

    def test_app_gpu_and_version_are_not_overwritten_by_debug_messages(self):
        prefix = "[2026-12-17T19:41:19.652Z]\t"
        version = prefix + "<system>\tVersion: 12.5.5"
        gpu = prefix + "<info>\tGPUs: vendor 0x10de device 0x2206 driver 35.0.19.9999"
        log = self.summarize([
            version, gpu,
            prefix + '<debug>\tPreferring the high-performance GPU for StarCraft (was "")',
            prefix + "<debug>\tDriver version: 35.0.19.9999",
        ])
        self.assertEqual(log["gpu"], gpu)
        self.assertEqual(log["version"], version)

    def test_renderer_keeps_last_ten_signals_without_startup_or_file_probes(self):
        prefix = "[2026-12-17][19:41:23.385][<redacted>:0]"
        signals = [prefix + "[INFO] " + message for message in (
            "DXGI: under Wine, the DLL makes no DXGI factory until the game has made one",
            "The game made its first DXGI factory (CreateDXGIFactory2)",
            "Machine: GPU 0: NVIDIA GeForce RTX 3080 10GB",
            "Game swap chain: rendering on NVIDIA GeForce RTX 3080 10GB",
            "Swap-chain statistics unavailable",
            "Renderer: software",
            "DX9 enabled",
            "D3D9 initialized",
            "DXVK enabled",
        )]
        log = self.summarize([
            "INFO Renderer: old", "INFO Renderer: current", *signals,
            prefix + "[DEBUG] Startup (ms since process creation): injected 272.5, d3d9.dll@387.7",
            prefix + "[DEBUG] CreateFileW for 'dxvk.conf' with params 80000000 3 3 1 failed with code 2",
        ], game=True)
        self.assertEqual(log["renderer"], ["INFO Renderer: current", *signals])

    def test_recent_keeps_warning_and_error_headers_not_stack_traces(self):
        app = "[2026-12-17T19:41:21.443Z]\t"
        game = "[2026-12-17][19:41:23.385][<redacted>:0]"
        for is_game, warning, error, info in (
            (False, app + "<warning>\tUnhandled rejection in Renderer:",
             app + "<error>\tRequest failed", app + "<info>\tError handling enabled"),
            (True, game + "[WARN] Request retry", game + "[ERROR] Request failed",
             game + "[INFO] No error reported"),
        ):
            with self.subTest(game=is_game):
                log = self.summarize([
                    warning, "Error", "at x (shieldbattery://app/dist/fetch.js:1:8554)",
                    error, "Error: network failure", info,
                ], game=is_game)
                self.assertEqual(log["recent"], [warning, error])

    def test_stall_reports_count_each_headline_once(self):
        prefix = "[2026-12-17][19:41:23.385][<redacted>:0][INFO] "
        headlines = [
            "Main thread made no progress for 10 s. Stack of main thread 0x674: game.exe",
            "Main thread made no progress for 5 s (stacks not logged again after 3 stalls)",
            "Main thread still made no progress after 30 s; its stack is unchanged: 0x674",
            "The stall watch itself last ran 4.5 s ago: the whole process was held up",
            "The async thread's main task made no progress for 5 s.",
            "The async runtime's worker tasks made no progress for 5 s.",
            "The async thread's main task and The async runtime's worker tasks made no "
            "progress for 5 s. (stacks not logged again after 3 such stalls)",
        ]
        log = self.summarize([
            prefix + "Watching main thread 0x674 for stalls",
            *(prefix + message for message in headlines),
            prefix + "Stack of thread 0x123: game.exe",
            prefix + "Main thread made progress again after about 31 s without any",
            prefix + "The async thread's main task made progress again after about 6 s without any",
            "[stall_watch.rs:305][WARN] Main thread made no progress for 10 s.",
            "WARN stall_watch: timed out",
        ], game=True)
        self.assertEqual(log["stall_watch_warnings"], len(headlines) + 2)

    def test_short_usernames_preserve_paths_and_log_text(self):
        for user in ("wine", "home", "ed", "read"):
            with self.subTest(user=user), patch.dict(os.environ, {"USER": user, "LOGNAME": user}):
                home = Path.cwd() / user
                prefix = home / "Games" / "prefix"
                with patch.object(Path, "home", return_value=home):
                    redact = diagnostics.redactor(prefix)
                text = "failed started Fedora Wine 10.0 under Wine"
                line = f"ERROR {prefix} {home} {user} {text}"
                expected = f"ERROR $WINEPREFIX $HOME $USER {text}"
                self.assertEqual(redact(line), expected)
                self.assertEqual(redact(expected), expected)
                with patch.object(diagnostics, "log_lines", return_value=[line]):
                    log = diagnostics.summarize_log(Path("game.log"), True, redact)
                self.assertEqual(log["status"], "read")
                self.assertEqual(log["wine"], expected)
                self.assertEqual(log["recent"], [expected])


@unittest.skipUnless(
    sys.platform == "linux" and platform.machine() == "x86_64", "requires x86-64 Linux"
)
class LinuxLauncherTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.prefix = self.root / "Games (test) & more"
        self.drive = self.prefix / "drive_c"
        self.programs = self.drive / "users/steamuser/AppData/Local/Programs"
        self.client = self.programs / "shieldbattery-app/ShieldBattery.exe"
        self.client.parent.mkdir(parents=True)
        self.client.touch()
        self.game = self.drive / "Program Files (x86)/StarCraft"
        for name in ("x86/StarCraft.exe", "x86/ClientSDK.dll", "x86_64/starcraft.exe"):
            path = self.game / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pe(plus="x86_64" in name) if name.endswith(".exe") else b"")

        self.runner = self.root / "umu-run"
        self.runner.write_text(f"#!{sys.executable}\n" + """
import json, os, pathlib, sys
keys = ("WINEPREFIX", "PROTONPATH", "PROTON_VERB", "GAMEID", "STORE", "MANGOHUD",
        "PROTON_ENABLE_WAYLAND", "MODE")
with open("invocations", "a") as file:
    print(json.dumps({"env": {k: os.getenv(k) for k in keys}, "args": sys.argv[1:]}), file=file)
if os.getenv("INSTALL_CLIENT") and sys.argv[1].endswith("setup.exe"):
    client = pathlib.Path(os.environ["WINEPREFIX"]) / "drive_c/users/steamuser/AppData/Local/Programs/shieldbattery-app/ShieldBattery.exe"
    client.parent.mkdir(parents=True, exist_ok=True)
    client.touch()
sys.exit(int(os.getenv("STATUS", "0")))
""")
        self.runner.chmod(0o755)
        self.invoked = self.root / "invocations"
        self.proton = self.root / "custom runners/GE-Proton"
        self.proton.mkdir(parents=True)
        (self.proton / "proton").touch()
        self.setup = self.root / "setup.exe"
        self.setup.write_bytes(b"MZmock")
        self.data = self.root / "data"
        self.home = self.root / "home"
        self.config = self.root / "config/shieldbattery-linux/config.json"
        self.env = {
            "HOME": str(self.home),
            "USER": "sampletester",
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_DATA_HOME": str(self.data),
            "PATH": str(self.root),
            "WINEPREFIX": str(self.prefix),
            "PROTONPATH": str(self.proton),
            "GAMEID": "umu-test",
            "WAYLAND_DISPLAY": "wayland-0",
            "XDG_SESSION_TYPE": "wayland",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def invoke(self, *args, status=0, wrapper=None):
        result = subprocess.run(
            [wrapper, *args] if wrapper else [sys.executable, "-B", "-W", "error", SCRIPT, *args],
            cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def runs(self):
        return [json.loads(line) for line in self.invoked.read_text().splitlines()]

    def tool(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def write_db(self, path):
        db = self.drive / "programdata/BATTLE.net/Agent/product.DB"
        db.parent.mkdir(exist_ok=True, parents=True)
        db.write_bytes(product_db(path, 2))

    def test_check_is_read_only_and_does_not_disclose_local_paths(self):
        result = self.invoke("check")
        self.assertIn("Desktop session: wayland", result.stdout)
        self.assertIn("| Linux host | Untested |", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertIn("1.23.10.13515", result.stdout)
        self.assertFalse(self.invoked.exists())
        self.assertFalse(self.config.exists())

    def test_product_db_discovery_and_config_and_cli_precedence(self):
        game = self.game.rename(self.drive / "Custom game")
        for path in (r"C:\CUSTOM GAME", "C:/Custom game", "Z:" + str(game)):
            self.write_db(path)
            report = json.loads(self.invoke("check", "--json").stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["starcraft"], {
                "source": "product.db", "x86": "1.23.10.13515", "x86_64": "1.23.10.13515",
            })
        self.invoke("configure", "--starcraft", self.root / "wrong")
        self.assertIn("config", self.invoke("check", status=1).stdout)
        self.assertIn("--starcraft", self.invoke("check", "--starcraft", game).stdout)

    def test_unknown_and_old_build_block_launch(self):
        for name, data, detected in (("x86/StarCraft.exe", pe(11025), "11025"),
                                     ("x86_64/starcraft.exe", b"MZ", "unknown")):
            game = self.game / name
            game.write_bytes(data)
            result = self.invoke("check", status=1)
            self.assertIn(detected, result.stdout)
            self.assertIn("11026", result.stderr)
            self.assertIn("battlenet", result.stderr)
            self.invoke("launch", status=1)
            game.write_bytes(pe(11026))
        self.assertFalse(self.invoked.exists())
        self.invoke("check")

    def test_mixed_case_paths_named_runner_and_staging_scan(self):
        self.env["PROTONPATH"] = "GE-Proton"
        actual = self.programs / "custom-location/sHiELdbAttery-STAGING.exe"
        actual.parent.mkdir()
        actual.touch()
        self.invoke("launch", "--channel", "staging")
        self.assertEqual(self.runs()[0]["args"], [str(actual)])
        self.assertEqual(self.runs()[0]["env"]["PROTONPATH"], "GE-Proton")

    def test_permission_errors_and_case_collisions(self):
        second = self.drive / "Program Files/StarCraft"
        second.parent.mkdir()
        self.game.rename(second)
        self.game.mkdir()
        original = Path.iterdir

        def listing(path):
            if path == self.game:
                raise PermissionError("denied")
            return original(path)

        with patch.object(Path, "iterdir", listing), redirect_stderr(io.StringIO()) as err:
            game = starcraft.find_game(self.drive, None, "")
            self.assertEqual(game.path, second)
            self.assertIn("Cannot inspect", err.getvalue())
            self.assertTrue(starcraft.find_game(self.drive, self.game, "config").missing)
        with patch.object(Path, "iterdir", return_value=[Path("Test"), Path("TEST")]):
            with redirect_stderr(io.StringIO()):
                self.assertIsNone(starcraft.wine_path(self.drive, Path("Test")))

    def test_runner_display_and_missing_prefix(self):
        del self.env["WINEPREFIX"]
        self.assertIn("WINEPREFIX", self.invoke("launch", status=1).stderr)
        missing = self.root / "missing"
        self.assertIn("drive_c", self.invoke("launch", "--prefix", missing, status=1).stderr)
        self.assertFalse(missing.exists())
        self.env["WINEPREFIX"] = str(self.prefix)
        del self.env["PROTONPATH"]
        self.invoke("launch", status=1)
        for value in ("", "  ", str(self.root), str(missing), "--bogus"):
            self.env["PROTONPATH"] = value
            self.assertIn("Missing: PROTONPATH", self.invoke("check", status=1).stderr)
        self.env["PROTONPATH"] = "GE-Proton"
        del self.env["WAYLAND_DISPLAY"]
        self.runner.unlink()
        result = self.invoke("check", "--json", status=1)
        self.assertFalse(json.loads(result.stdout)["ok"])
        self.assertIn("Missing: umu-run", result.stderr)
        self.assertIn("DISPLAY", result.stderr)
        self.assertFalse(self.invoked.exists())

    def test_incomplete_installation_blocks_launch_without_explicit_skip(self):
        (self.game / "x86/ClientSDK.dll").unlink()
        self.assertIn("--starcraft", self.invoke("launch", status=1).stderr)
        self.invoke("launch", "--skip-game-check", "--dry-run")
        self.client.unlink()
        self.assertIn("ShieldBattery.exe", self.invoke("launch", "--skip-game-check", status=1).stderr)
        self.assertFalse(self.invoked.exists())

    def test_config_precedence(self):
        config = self.root / "custom settings.json"
        self.invoke("--config", config, "configure", "--prefix", self.prefix.name, "--proton",
                    "GE-Proton", "--game-id", "umu-saved", "--gamemode", "--wayland")
        saved = json.loads(config.read_text())
        self.assertEqual(saved["prefix"], str(self.prefix))
        self.assertTrue(saved["gamemode"])
        self.assertFalse(self.config.exists())
        self.env["WINEPREFIX"] = str(self.root / "different")
        resolved = json.loads(self.invoke("configure", "--config", config, "--show").stdout)
        self.assertEqual(resolved["prefix"], self.env["WINEPREFIX"])
        self.assertEqual(resolved["proton"], str(self.proton))
        self.assertEqual(resolved["game_id"], "umu-test")
        for key in ("WINEPREFIX", "PROTONPATH", "GAMEID"):
            del self.env[key]
        self.assertEqual(json.loads(self.invoke("--config", config, "configure", "--show").stdout), saved)
        self.invoke("--config", config, "launch", "--no-gamemode")
        self.assertEqual(self.runs()[0]["env"]["GAMEID"], "umu-saved")
        config.write_text('{"wayland":"false"}')
        self.invoke("--config", config, "check", status=1)

    def test_launch_environment_passthrough_and_exit_code(self):
        self.env["WINEPREFIX"] = str(self.root / "wrong")
        self.env["STORE"] = "test"
        self.env["STATUS"] = "17"
        self.invoke("launch", "--prefix", self.prefix, "--gamemode", status=1)
        self.tool("gamemoderun", 'export MODE=enabled\nexec "$@"')
        self.invoke("launch", "--prefix", self.prefix, "--gamemode", "--mangohud", "--wayland",
                    "--", "--foo", "a & b", status=17)
        run = self.runs()[0]
        self.assertEqual(run["args"], [str(self.client), "--foo", "a & b"])
        self.assertEqual(run["env"], {
            "WINEPREFIX": str(self.prefix), "PROTONPATH": str(self.proton), "GAMEID": "umu-test",
            "STORE": "none", "PROTON_VERB": "run", "MANGOHUD": "1", "PROTON_ENABLE_WAYLAND": "1",
            "MODE": "enabled",
        })

    def test_battlenet_uses_same_prefix_without_game(self):
        self.client.unlink()
        self.invoke("battlenet", status=1)
        exe = self.drive / "Program Files/Battle.NET/battle.net.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        result = self.invoke("battlenet", "--dry-run")
        self.assertIn(str(exe), result.stdout)
        self.assertFalse(self.invoked.exists())
        self.invoke("battlenet")
        self.invoke("battlenet", "--battlenet-exe", self.setup)
        self.assertEqual(self.runs()[0]["args"], [str(exe)])
        self.assertEqual(self.runs()[0]["env"]["WINEPREFIX"], str(self.prefix))
        self.assertIsNone(self.runs()[0]["env"]["PROTON_VERB"])
        self.assertEqual(self.runs()[1]["args"], [str(self.setup)])

    def test_install_into_fresh_prefix_and_verify_result(self):
        prefix = self.root / "new"
        self.env["WINEPREFIX"] = str(prefix)
        del self.env["GAMEID"]
        self.invoke("install", "--installer", self.setup, status=1)
        self.assertFalse(self.config.exists())
        self.env["INSTALL_CLIENT"] = "1"
        self.invoke("install", "--installer", self.setup)
        self.assertTrue((prefix / self.client.relative_to(self.prefix)).is_file())
        self.assertEqual(json.loads(self.config.read_text())["game_id"], "umu-shieldbattery")
        self.assertEqual(self.runs()[1]["args"], [str(self.setup), "/S"])

    def test_install_order_interactive_and_existing_files(self):
        battle = self.root / "Battle.net.exe"
        battle.write_bytes(b"MZmock")
        self.invoke("install", "--battlenet-installer", battle, "--installer", self.setup,
                    "--interactive", "--no-save-config")
        self.assertEqual([run["args"] for run in self.runs()], [[str(battle)], [str(self.setup)]])
        self.assertTrue(all(run["env"]["WINEPREFIX"] == str(self.prefix) for run in self.runs()))
        self.assertTrue(all(run["env"]["PROTON_VERB"] is None for run in self.runs()))
        self.assertFalse(self.config.exists())
        self.assertEqual((self.game / "x86/StarCraft.exe").read_bytes(), pe())

    def test_battlenet_failure_stops_installation(self):
        self.env["STATUS"] = "19"
        battle = self.root / "Battle.net.exe"
        battle.write_bytes(b"MZmock")
        self.invoke("install", "--battlenet-installer", battle, "--installer", self.setup, status=19)
        self.assertEqual([run["args"] for run in self.runs()], [[str(battle)]])
        self.assertFalse(self.config.exists())

    def test_install_dry_run_and_invalid_sources_do_not_change_prefix(self):
        prefix = self.root / "new"
        self.env["WINEPREFIX"] = str(prefix)
        self.assertIn("https://shieldbattery.net/", self.invoke("install", "--dry-run").stdout)
        self.invoke("install", "--installer", self.setup, "--dry-run")
        self.setup.write_bytes(b"html")
        self.assertIn("MZ", self.invoke("install", "--installer", self.setup, status=1).stderr)
        self.invoke("install", "--installer-url", "http://example.com/setup.exe", status=1)
        self.assertFalse(prefix.exists())
        self.assertFalse(self.config.exists())
        self.assertFalse(self.invoked.exists())

    def test_https_download_checks_size_redirects_and_header(self):
        url = "https://example.com/setup.exe"
        with self.assertRaises(ValueError):
            installer.HttpsRedirectHandler().redirect_request(None, None, 301, "", {}, "http://bad")
        for index, data in enumerate((b"html", b"MZ12345", b"MZok")):
            response = io.BytesIO(data)
            response.headers = {}
            destination = self.root / f"{index}.exe"
            with patch("urllib.request.build_opener") as build, patch.object(installer, "MAX_INSTALLER_SIZE", 5):
                build.return_value.open.return_value = response
                if data == b"MZok":
                    installer.download(url, destination)
                    self.assertEqual(destination.read_bytes(), data)
                else:
                    with self.assertRaises(ValueError):
                        installer.download(url, destination)

    def test_open_links_and_replays(self):
        self.env["PROTON_VERB"] = "waitforexitandrun"
        inside = self.drive / "my game.ReP"
        outside = self.root / "game two.rep"
        inside.touch()
        outside.touch()
        staging = f"shieldbattery-staging://lobbies/{PRETTY_ID}/duel"
        local = f"SHIELDBATTERY-LOCAL://games/{PRETTY_ID}"
        links = [GAME_LINK, staging, local, f"https://shieldbattery.net/games/{PRETTY_ID}?t=12:34",
                 f"https://staging.shieldbattery.net/lobbies/{PRETTY_ID}/duel"]
        self.invoke("open", *links, inside, outside, outside.as_uri())
        external = "Z:" + str(outside).replace("/", "\\")
        self.assertEqual(self.runs()[0]["args"], [
            str(self.client), GAME_LINK, staging, local, GAME_LINK + "?t=12:34", staging,
            r"C:\my game.ReP", external, external,
        ])
        self.invoke("open")
        self.assertEqual(self.runs()[1]["args"], [str(self.client)])
        self.assertEqual([run["env"]["PROTON_VERB"] for run in self.runs()], ["run", "run"])

    def test_open_rejects_untrusted_or_invalid_targets(self):
        for target in (str(self.setup), "missing.rep", "file://remote/game.rep", "file:///%00.rep",
                       "https://example.com/games/" + PRETTY_ID, "http://shieldbattery.net/games/" + PRETTY_ID,
                       "shieldbattery://games/bad", "shieldbattery://", "shieldbattery-evil://games/" + PRETTY_ID,
                       f"shieldbattery:games/{PRETTY_ID}", f"shieldbattery:lobbies/{PRETTY_ID}/x.rep",
                       "shieldbattery://settings/" + PRETTY_ID, GAME_LINK + "?t=" + "1" * 512):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    desktop.open_target(target, self.drive)
        self.invoke("open", GAME_LINK, "missing.rep", status=1)
        self.assertFalse(self.invoked.exists())

    def test_open_treats_arguments_after_separator_as_targets(self):
        for target in ("--proton=/tmp/evil", "--config=/tmp/evil.json"):
            with self.subTest(target=target):
                result = self.invoke("open", "--", target, status=1)
                self.assertIn("expected an existing .rep file", result.stderr)
        self.invoke("check", "--", GAME_LINK, status=2)
        self.assertFalse(self.invoked.exists())

        replay = self.root / "-match.rep"
        replay.touch()
        self.invoke("open", "--", replay.name)
        self.invoke("open", GAME_LINK, "--", replay.name)
        external = "Z:" + str(replay).replace("/", "\\")
        self.assertEqual(self.runs()[0]["args"], [str(self.client), external])
        self.assertEqual(self.runs()[1]["args"], [str(self.client), GAME_LINK, external])

    def test_desktop_install_wrapper_and_uninstall(self):
        for name in ("update-desktop-database", "update-mime-database", "xdg-mime"):
            self.tool(name, 'echo "${0##*/} $*" >> tools')
        bin_dir = self.root / "bin with space"
        wrapper = bin_dir / "shieldbattery-linux"
        entry = self.data / "applications/net.shieldbattery.client.desktop"
        mime = self.data / "mime/packages/net.shieldbattery.replay.xml"
        icon = self.data / "icons/hicolor/256x256/apps/net.shieldbattery.client.png"
        config = self.root / "test's config"
        self.invoke("desktop-install", "--config", config, "--bin-dir", bin_dir)
        self.assertTrue(os.access(wrapper, os.X_OK))
        self.assertIn(f'Exec="{wrapper}" open -- %u', entry.read_text())
        self.assertIn("MimeType=x-scheme-handler/shieldbattery;x-scheme-handler/shieldbattery-staging;"
                      "application/x-starcraft-replay;", entry.read_text())
        self.assertIn('<glob pattern="*.rep"/>', mime.read_text())
        if desktop.ICON.is_file():
            self.assertEqual(icon.read_bytes(), desktop.ICON.read_bytes())
        tools = (self.root / "tools").read_text()
        self.assertIn("update-desktop-database", tools)
        self.assertIn("update-mime-database", tools)
        self.assertIn("xdg-mime default net.shieldbattery.client.desktop", tools)
        for key in ("WINEPREFIX", "PROTONPATH", "GAMEID"):
            del self.env[key]
        self.env["PATH"] += os.pathsep + str(Path(sys.executable).parent)
        self.invoke("open", "--", GAME_LINK, wrapper=wrapper)
        self.assertEqual(self.runs()[0]["args"], [str(self.client), GAME_LINK])
        for _ in range(2):
            self.invoke("desktop-uninstall", "--bin-dir", bin_dir)
        self.assertTrue(config.is_file())
        for path in (entry, mime, wrapper, icon):
            self.assertFalse(path.exists())

    def test_uninstall_preserves_unrelated_files_and_modified_icon(self):
        self.tool("xdg-mime", "echo unexpected > tools")
        self.invoke("desktop-install", "--no-register-mime")
        self.assertFalse((self.root / "tools").exists())
        wrapper = self.home / ".local/bin/shieldbattery-linux"
        wrapper.write_text("replacement launcher")
        icon = self.data / "icons/hicolor/256x256/apps/net.shieldbattery.client.png"
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(b"custom icon")
        self.invoke("desktop-uninstall")
        self.assertEqual(wrapper.read_text(), "replacement launcher")
        self.assertEqual(icon.read_bytes(), b"custom icon")

    def test_doctor_redacts_sensitive_paths_and_limits_recent_logs(self):
        logs = self.drive / "users/steamuser/AppData/Roaming/SHIELDBATTERY/Logs"
        logs.mkdir(parents=True)
        (logs / "APP.0.log").write_text(
            "[time]\t<info>\tSystem: win32 Wine 10.0\n[time]\t<info>\tGPUs: NVIDIA\n"
            "[time]\t<warning>\tSkipping the update publisher check under Wine\n" +
            "".join(f"[time]\t<error>\tfailure {i}: {self.home} sampletester\n" for i in range(12))
        )
        (logs / "game.0.log").write_text(
            "[SESSION_START] version=previous\n[SESSION_START] version=current game_id=1\n"
            "INFO Wine 10.0, reporting Windows 10\nINFO Renderer: DX9 (DXVK)\n"
            "DEBUG Forge: Game started\nDEBUG Forge: Game started\n"
            f"WARN stall_watch: timed out {self.prefix}\nERROR failure SAMPLETESTER\n"
        )
        result = self.invoke("doctor", "--json")
        for sensitive in (str(self.home), str(self.prefix), "sampletester"):
            self.assertNotIn(sensitive.lower(), result.stdout.lower())
        data = json.loads(result.stdout)
        self.assertIn("$WINEPREFIX", data["starcraft"]["path"])
        app = data["app.0.log"]
        self.assertIn("win32", app["system"])
        self.assertIn("NVIDIA", app["gpu"])
        self.assertEqual(len(app["updater_warnings"]), 1)
        self.assertEqual(len(app["recent"]), 10)
        self.assertIn("failure 2:", app["recent"][0])
        game = data["game.0.log"]
        self.assertIn("version=current", game["session_start"])
        self.assertIn("Wine 10.0", game["wine"])
        self.assertIn("DXVK", game["renderer"][0])
        self.assertEqual(game["game_starts"], 2)
        self.assertEqual(game["stall_watch_warnings"], 1)
        self.assertEqual(len(game["recent"]), 2)
        self.assertIn("stall_watch_warnings: 1", self.invoke("doctor").stdout)

    def test_end_to_end(self):
        self.client.unlink()
        self.env["INSTALL_CLIENT"] = "1"
        self.invoke("install", "--installer", self.setup)
        del self.env["WINEPREFIX"], self.env["PROTONPATH"]
        self.invoke("check")
        self.invoke("desktop-install", "--no-register-mime")
        replay = self.drive / "match.rep"
        replay.touch()
        command = self.invoke("open", "--dry-run", replay, GAME_LINK).stdout
        self.assertIn("PROTON_VERB=run", command)
        self.assertIn(GAME_LINK, command)
        self.assertIn(r"C:\match.rep", command)
        self.invoke("doctor")
        self.invoke("desktop-uninstall")
        self.assertEqual(len(self.runs()), 1)
        self.assertTrue(self.client.exists())
        self.assertTrue(replay.exists())
