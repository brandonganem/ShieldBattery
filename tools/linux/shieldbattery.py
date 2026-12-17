"""Check a shared Proton prefix or run the installed Windows ShieldBattery client."""

import argparse
import os
import platform
import shutil
import sys
from datetime import date
from pathlib import Path
from typing import Optional


CLIENT = Path("users/steamuser/AppData/Local/Programs/shieldbattery-app/ShieldBattery.exe")
GAME_FILES = ("x86/StarCraft.exe", "x86/ClientSdk.dll", "x86_64/StarCraft.exe")


def wine_file(root: Path, relative: Path) -> Optional[Path]:
    """Match Wine's case-insensitive lookup but return the actual Linux path for UMU."""
    try:
        for part in relative.parts:
            exact = root / part
            if exact.exists():
                root = exact
                continue
            if not root.is_dir():
                return None
            matches = [item for item in root.iterdir() if item.name.casefold() == part.casefold()]
            if not matches:
                return None
            if len(matches) > 1:
                raise OSError(f"Ambiguous filename in prefix: {part}")
            root = matches[0]
        return root if root.is_file() else None
    except OSError as error:
        print(f"Cannot inspect {relative}: {error}", file=sys.stderr)
        return None


def print_report(checks: dict[str, bool]) -> None:
    session = os.environ.get("XDG_SESSION_TYPE")
    if session not in ("wayland", "x11"):
        session = "unknown"
    print(f"# ShieldBattery Linux run: {date.today()}\n")
    print(f"Desktop session: {session}\n")
    for label, passed in checks.items():
        print(f"- {label}: {'found' if passed else 'missing'}")
    print("""
## Manual checks

Record the distribution, desktop, GPU/driver, Windows version, UMU/Proton/Wine
versions, client and game builds, x86/x64, SD/HD and renderer. For each match,
note the map, network, duration, winner on both clients and any stalls.

| Check | Result | Notes |
| --- | --- | --- |
| Base game without ShieldBattery | Untested | |
| Login, game detection and restart | Untested | |
| Replay, input and game against computer | Untested | |
| Linux host | Untested | |
| Windows host after restarting both clients | Untested | |
| Map download and 10+ minutes across networks | Untested | |
| Linux replay on Windows | Untested | |
| Windows replay on Linux | Untested | |
| No disconnects or desyncs, clean relaunch | Untested | |""")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "launch"))
    parser.add_argument(
        "--prefix", default=os.environ.get("WINEPREFIX"),
        help="existing UMU prefix containing drive_c (default: WINEPREFIX)",
    )
    parser.add_argument("--starcraft", type=Path, help="nonstandard StarCraft folder to check")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("use an x86-64 Linux desktop")
    if not args.prefix:
        parser.error("set WINEPREFIX or pass --prefix pointing at your existing UMU prefix")

    prefix = Path(args.prefix).expanduser().absolute()
    drive = prefix / "drive_c"
    if not drive.is_dir():
        parser.error("prefix has no drive_c; select the prefix used to install StarCraft")

    # Without PROTONPATH, UMU can switch an existing GE-Proton prefix to UMU-Proton.
    proton = os.environ.get("PROTONPATH", "").strip()
    if "/" in proton or proton.startswith((".", "~")):
        proton_dir = Path(proton).expanduser().absolute()
        proton = str(proton_dir) if (proton_dir / "proton").is_file() else ""
        selection = "local directory"
    else:
        selection = "GE-Proton (latest)" if proton == "GE-Proton" else "named runner"

    client = wine_file(drive, CLIENT)
    if args.starcraft:
        root = args.starcraft.expanduser()
        candidates = [Path()]
    else:
        root = drive
        candidates = [Path("Program Files (x86)/StarCraft"), Path("Program Files/StarCraft")]
    game_found = any(
        all(wine_file(root, directory / name) for name in GAME_FILES)
        for directory in candidates
    )
    checks = {
        "umu-run on PATH": shutil.which("umu-run") is not None,
        f"PROTONPATH selection ({selection})": bool(proton),
        "Graphical session (DISPLAY or WAYLAND_DISPLAY)": bool(
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        ),
        "ShieldBattery.exe in steamuser's local Programs": client is not None,
        "StarCraft x86 and x64 files": game_found,
    }
    if args.action == "check":
        print_report(checks)
    if not all(checks.values()):
        for label, passed in checks.items():
            if not passed:
                print(f"Missing: {label}", file=sys.stderr)
        if not game_found:
            print("For a custom installation, pass --starcraft DIRECTORY.", file=sys.stderr)
        if not proton:
            print("Set PROTONPATH to the runner name or directory for this prefix.", file=sys.stderr)
        return 1
    if args.action == "launch":
        env = {**os.environ, "WINEPREFIX": str(prefix), "PROTONPATH": proton}
        os.execvpe("umu-run", ["umu-run", str(client)], env)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        sys.exit(f"ShieldBattery: {error}")
