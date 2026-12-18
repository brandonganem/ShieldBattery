#!/usr/bin/env python3
"""Install, check and run the Windows ShieldBattery client in a shared UMU prefix."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Optional

if __package__:
    from . import desktop, diagnostics, installer
    from .starcraft import GAME_FILES, MIN_STARCRAFT_BUILD, PROGRAM_FILES, find_game, wine_file, wine_path
else:
    import desktop
    import diagnostics
    import installer
    from starcraft import GAME_FILES, MIN_STARCRAFT_BUILD, PROGRAM_FILES, find_game, wine_file, wine_path


PROGRAMS = Path("users/steamuser/AppData/Local/Programs")
CLIENTS = {
    "prod": ("shieldbattery-app", "ShieldBattery.exe"),
    "staging": ("ShieldBattery-Staging", "ShieldBattery-Staging.exe"),
}
TOGGLES = ("gamemode", "mangohud", "wayland")
ENVIRONMENT = {"prefix": "WINEPREFIX", "proton": "PROTONPATH", "game_id": "GAMEID"}


def absolute(value: str) -> Path:
    return Path(os.path.abspath(Path(value).expanduser()))


@dataclass
class Settings:
    prefix: Optional[Path] = None
    proton: str = ""
    starcraft: Optional[Path] = None
    game_id: str = "umu-shieldbattery"
    channel: str = "prod"
    gamemode: bool = False
    mangohud: bool = False
    wayland: bool = False

    def valid_proton(self) -> bool:
        if "/" in self.proton:
            return (Path(self.proton) / "proton").is_file()
        return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", self.proton))

    def serialize(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str) + "\n"

    def save(self, path: Path) -> None:
        desktop.atomic_write(path, self.serialize().encode())
        print(f"Saved {path}")


def settings_for(args: argparse.Namespace) -> Settings:
    try:
        saved = json.loads(args.config.read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = {}
    names = vars(Settings()).keys()
    if not isinstance(saved, dict) or saved.keys() - names:
        raise ValueError(f"invalid settings in {args.config}")
    for name, variable in ENVIRONMENT.items():
        if variable in os.environ:
            saved[name] = os.environ[variable]
    for name in names:
        value = getattr(args, name, None)
        if value is not None:
            saved[name] = value
    for name, value in saved.items():
        if name in TOGGLES:
            valid = isinstance(value, bool)
        else:
            valid = (value is None and name in ("prefix", "starcraft")) or (
                isinstance(value, str) and "\0" not in value
            )
        if not valid:
            raise ValueError(f"invalid value for {name} in {args.config}")
    for name in ("prefix", "starcraft"):
        saved[name] = absolute(saved[name]) if saved.get(name) else None
    settings = Settings(**saved)
    if settings.channel not in CLIENTS or not settings.game_id.strip():
        raise ValueError("expected channel prod or staging and a non-empty game_id")
    # An empty PROTONPATH lets UMU silently switch an existing prefix to another runner.
    settings.proton = settings.proton.strip()
    if "/" in settings.proton or settings.proton.startswith((".", "~")):
        settings.proton = str(absolute(settings.proton))
    return settings


def find_client(drive: Path, channel: str) -> Optional[Path]:
    directory, name = CLIENTS[channel]
    programs = wine_path(drive, PROGRAMS)
    if not programs:
        return None
    client = wine_file(programs, Path(directory, name))
    if client:
        return client
    try:
        matches = []
        for folder in programs.iterdir():
            if folder.is_dir() and (path := wine_file(folder, Path(name))):
                matches.append(path)
        if len(matches) == 1:
            return matches[0]
    except OSError:
        pass
    return None


def find_battlenet(drive: Path, explicit: Optional[Path]) -> Optional[Path]:
    if explicit:
        return explicit if explicit.is_file() else None
    for folder in PROGRAM_FILES:
        file = wine_file(drive, Path(folder, "Battle.net/Battle.net.exe"))
        if file:
            return file
    return None


def run_umu(
    settings: Settings,
    exe: Path,
    args: list[str],
    dry_run: bool,
    action: str,
) -> int:
    env = {
        "WINEPREFIX": str(settings.prefix),
        "PROTONPATH": settings.proton,
        "GAMEID": settings.game_id,
        "STORE": "none",
    }
    command = ["umu-run", str(exe), *args]
    if action in ("launch", "open"):
        # UMU's default waits for wineserver to exit, blocking handoff to the running client.
        env["PROTON_VERB"] = "run"
    installing = action == "install"
    if not installing:
        if settings.gamemode:
            command.insert(0, "gamemoderun")
        if settings.mangohud:
            env["MANGOHUD"] = "1"
        if settings.wayland:
            env["PROTON_ENABLE_WAYLAND"] = "1"
    if dry_run:
        assignments = " ".join(f"{key}={shlex.quote(value)}" for key, value in env.items())
        print(f"{assignments} {shlex.join(command)}")
        return 0
    environment = {**os.environ, **env}
    if installing:
        return subprocess.run(command, env=environment).returncode
    os.execvpe(command[0], command, environment)


def install(args: argparse.Namespace, settings: Settings) -> int:
    if args.battlenet_installer:
        installer.validate_installer(args.battlenet_installer)
    with ExitStack() as stack:
        exe = args.installer
        if exe:
            installer.validate_installer(exe)
        else:
            host = "shieldbattery.net" if settings.channel == "prod" else "staging.shieldbattery.net"
            url = args.installer_url
            if url is None:
                url = f"https://{host}/published_artifacts/win/ShieldBattery.latest.exe"
            installer.validate_url(url)
            if args.dry_run:
                print(f"Would download {url}")
                exe = Path("<private directory>/ShieldBattery.latest.exe")
            else:
                directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="shieldbattery-"))
                exe = Path(directory) / "ShieldBattery.latest.exe"
                installer.download(url, exe)
        if not args.dry_run:
            settings.prefix.mkdir(parents=True, exist_ok=True)
        if args.battlenet_installer:
            status = run_umu(settings, args.battlenet_installer, [], args.dry_run, args.action)
            if status:
                return status
        flags = [] if args.interactive else ["/S"]
        status = run_umu(settings, exe, flags, args.dry_run, args.action)
        if status or args.dry_run:
            return status
    if not find_client(settings.prefix / "drive_c", settings.channel):
        raise ValueError(f"{CLIENTS[settings.channel][1]} not found after installation")
    if args.save_config:
        settings.save(args.config)
    return 0


def execute(args: argparse.Namespace, extra: list[str]) -> int:
    action = args.action
    if action == "desktop-uninstall":
        desktop.integrate(args.bin_dir, Path(__file__).resolve(), args.config, False, False)
        return 0
    settings = settings_for(args)
    if action == "configure" and args.show:
        print(settings.serialize(), end="")
        return 0

    checks = {}

    def require(label: str, passed: bool, hint: str) -> None:
        checks[label] = passed
        if not passed:
            print(f"Missing: {label}. {hint}", file=sys.stderr)

    prefix = settings.prefix
    require("prefix", bool(prefix), "Set WINEPREFIX or pass --prefix DIRECTORY.")
    require("PROTONPATH selection", settings.valid_proton(),
            "Set PROTONPATH or --proton to a runner name or directory containing proton.")
    if action == "configure":
        if not all(checks.values()):
            return 1
        settings.save(args.config)
        return 0
    drive = prefix / "drive_c" if prefix else None
    if action != "install":
        require("drive_c", bool(drive and drive.is_dir()), "Select the shared UMU prefix.")
    if action == "desktop-install":
        if not all(checks.values()):
            return 1
        settings.save(args.config)
        desktop.integrate(args.bin_dir, Path(__file__).resolve(), args.config, True, args.register_mime)
        return 0

    require("umu-run on PATH", bool(shutil.which("umu-run")), "Install umu-launcher.")
    require("graphical session (DISPLAY or WAYLAND_DISPLAY)",
            bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
            "Run from an X11 or Wayland desktop.")
    if action == "install":
        return install(args, settings) if all(checks.values()) else 1
    if action in ("launch", "open", "battlenet") and settings.gamemode:
        require("gamemoderun", bool(shutil.which("gamemoderun")), "Install GameMode or disable it.")
    if action == "battlenet":
        exe = find_battlenet(drive, args.battlenet_exe) if drive else None
        require("Battle.net.exe", bool(exe), "Install Battle.net or pass --battlenet-exe PATH.")
        return run_umu(settings, exe, [], args.dry_run, action) if all(checks.values()) else 1

    client = find_client(drive, settings.channel) if drive else None
    require(CLIENTS[settings.channel][1], bool(client), "Run install or check --channel.")
    if not getattr(args, "skip_game_check", False):
        source = "--starcraft" if args.starcraft else "config"
        game = find_game(drive, settings.starcraft, source)
        for name in GAME_FILES:
            require(name, name not in game.missing, "Run battlenet or pass --starcraft DIRECTORY.")
        for arch in ("x86", "x86_64"):
            version = game.versions.get(arch)
            build = version[3] if version else None
            require(
                f"StarCraft {arch} build >= {MIN_STARCRAFT_BUILD}",
                build is not None and build >= MIN_STARCRAFT_BUILD,
                f"Detected build {build if build is not None else 'unknown'}. "
                "Update StarCraft via Battle.net (battlenet).",
            )
        if action in ("check", "doctor"):
            info = {
                desktop.DESKTOP_FILE: desktop.desktop_file().is_file(),
                "gamemoderun": bool(shutil.which("gamemoderun")),
                "mangohud": bool(shutil.which("mangohud")),
                "saved config": args.config.is_file(),
            }
            diagnostics.report(
                checks, info, game, prefix, settings.channel, action == "doctor", args.json
            )
            return 0 if all(checks.values()) else 1
    if not all(checks.values()):
        return 1
    if action == "open":
        extra = [desktop.open_target(target, drive) for target in args.targets]
    return run_umu(settings, client, extra, args.dry_run, action)


def parser_for_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    config = desktop.xdg_home("XDG_CONFIG_HOME", ".config") / "shieldbattery-linux/config.json"
    parser.add_argument("--config", type=absolute, default=config, help="settings file")
    commands = parser.add_subparsers(dest="action", required=True)
    actions = {
        "configure": "save settings or show resolved values",
        "check": "print a read-only preflight worksheet",
        "doctor": "include system information and sanitized log excerpts",
        "install": "install the Windows client and optionally Battle.net",
        "launch": "run the client; use -- to pass extra arguments",
        "battlenet": "run Battle.net to install or update StarCraft",
        "open": "open replay files or ShieldBattery game/lobby links",
        "desktop-install": "install the per-user desktop launcher and associations",
        "desktop-uninstall": "remove the desktop launcher and associations",
    }
    for action, description in actions.items():
        sub = commands.add_parser(action, help=description, description=description, allow_abbrev=False)
        sub.add_argument("--config", type=absolute, default=argparse.SUPPRESS, help="settings file")
        if action.startswith("desktop-"):
            sub.add_argument("--bin-dir", type=absolute, default=Path.home() / ".local/bin")
            if action == "desktop-uninstall":
                continue
            sub.add_argument("--no-register-mime", action="store_false", dest="register_mime")
        sub.add_argument("--prefix", help="shared UMU prefix (WINEPREFIX)")
        sub.add_argument("--proton", help="runner name or local directory (PROTONPATH)")
        sub.add_argument("--game-id", help="UMU game identifier (GAMEID)")
        sub.add_argument("--channel", choices=CLIENTS)
        sub.add_argument("--starcraft", help="custom StarCraft directory to check")
        if action in ("check", "doctor"):
            sub.add_argument("--json", action="store_true", help="print machine-readable results")
            continue
        for option in TOGGLES:
            sub.add_argument("--" + option, action=argparse.BooleanOptionalAction)
        if action == "configure":
            sub.add_argument("--show", action="store_true", help="show settings without saving")
        if action in ("install", "launch", "open", "battlenet"):
            sub.add_argument("--dry-run", action="store_true", help="print commands without running")
        if action == "install":
            source = sub.add_mutually_exclusive_group()
            source.add_argument("--installer", type=absolute, help="local ShieldBattery .exe")
            source.add_argument("--installer-url", help="trusted HTTPS installer URL")
            sub.add_argument("--battlenet-installer", type=absolute, help="run this .exe first")
            sub.add_argument("--interactive", action="store_true", help="omit NSIS /S")
            sub.add_argument("--save-config", action=argparse.BooleanOptionalAction, default=True)
        if action in ("launch", "open"):
            sub.add_argument("--skip-game-check", action="store_true",
                             help="open the client before installing StarCraft")
        if action == "open":
            sub.add_argument("targets", nargs="*", help="game/lobby links or .rep files")
        if action == "battlenet":
            sub.add_argument("--battlenet-exe", type=absolute)
    return parser


def main() -> int:
    parser = parser_for_cli()
    argv = sys.argv[1:]
    extra = []
    if "--" in argv:
        index = argv.index("--")
        extra = argv[index + 1:]
        argv = argv[:index]
    args = parser.parse_args(argv)
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("use an x86-64 Linux desktop")
    if args.action == "open":
        args.targets.extend(extra)
        extra = []
    elif extra and args.action != "launch":
        parser.error("only launch and open accept extra arguments after --")
    return execute(args, extra)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, HTTPException) as error:
        sys.exit(f"ShieldBattery: {error}")
