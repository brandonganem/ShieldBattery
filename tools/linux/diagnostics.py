"""Collect a shareable preflight worksheet and selected ShieldBattery log excerpts."""

from __future__ import annotations

import getpass
import json
import os
import platform
import re
import shutil
from collections import deque
from datetime import date
from pathlib import Path
from typing import Callable, Iterator, Optional

if __package__:
    from .starcraft import Game, wine_file
else:
    from starcraft import Game, wine_file


WORKSHEET = """## Manual checks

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
| No disconnects or desyncs, clean relaunch | Untested | |"""


# Release builds omit the stall_watch source filename and log stall reports at INFO.
STALL_HEADLINES = (
    "main thread made no progress for ",
    "main thread still made no progress after ",
    "the stall watch itself last ran ",
    "the async thread's main task made no progress for ",
    "the async runtime's worker tasks made no progress for ",
)


def redactor(prefix: Optional[Path]) -> Callable[[str], str]:
    patterns = []
    paths = ((prefix, "WINEPREFIX"), (Path.home(), "HOME"))
    for path, name in sorted(paths, key=lambda item: len(str(item[0])), reverse=True):
        if path and path != Path("/"):
            variants = {
                value.replace("/", separator)
                for value in (str(path), os.path.realpath(path))
                for separator in ("/", "\\", "\\\\")
            }
            choices = "|".join(map(re.escape, sorted(variants, key=len, reverse=True)))
            patterns.append(f"(?P<{name}>{choices})")

    # Preserve existing placeholders and the standalone product name, not path components.
    patterns.append(r"(?-i:\$(?:WINEPREFIX|HOME|USER)\b|(?<!\S)Wine(?=\s|$))")
    users = {os.environ.get("USER")}
    try:
        users.add(getpass.getuser())
    except (KeyError, OSError, ImportError):
        pass
    names = "|".join(map(re.escape, sorted(filter(None, users), key=len, reverse=True)))
    if names:
        patterns.append(rf"(?<![A-Za-z0-9])(?P<USER>{names})(?![A-Za-z0-9])")
    pattern = re.compile("|".join(patterns), re.I)

    def replace(match: re.Match[str]) -> str:
        return "$" + match.lastgroup if match.lastgroup else match[0]

    def redact(value: str) -> str:
        value = pattern.sub(replace, value)
        return "".join(c if c.isprintable() else " " for c in value)

    return redact


def distribution() -> str:
    try:
        with Path("/etc/os-release").open(encoding="utf-8") as file:
            for line in file:
                if line.startswith("PRETTY_NAME="):
                    return line.partition("=")[2].strip().strip("\"'")
    except (OSError, UnicodeError):
        pass
    return "unknown"


def log_lines(path: Path) -> Iterator[str]:
    # A damaged log may contain very long unterminated lines. Don't print partial paths.
    with path.open("rb") as file:
        while line := file.readline(65536):
            if len(line) == 65536:
                while line and not line.endswith(b"\n"):
                    line = file.readline(65536)
                continue
            yield line.decode("utf-8", errors="replace").strip()


def summarize_log(path: Optional[Path], game: bool, redact: Callable[[str], str]) -> dict:
    if not path:
        return {"status": "not found"}
    result = {}
    recent = deque(maxlen=10)
    updates = deque(maxlen=10)
    renderer = deque(maxlen=10)
    starts = stalls = 0
    try:
        for line in log_lines(path):
            lower = line.lower()
            error = "<error>" in lower or "[error]" in lower or line.startswith("ERROR ")
            warning = "<warning>" in lower or "[warn]" in lower or line.startswith(("WARN ", "WARNING "))
            if error or warning:
                recent.append(line)
            if game:
                if "[session_start]" in lower:
                    result["session_start"] = line
                if re.search(r"\bwine(?:\s+version|[: =-]+(?:wine-)?\d)", lower):
                    result["wine"] = line
                if (
                    "startup (ms since process creation)" not in lower
                    and "createfilew for" not in lower
                    and re.search(r"renderer|dx9|d3d9|dxvk|dxgi|swap[ -]?chain|machine: gpu", lower)
                ):
                    renderer.append(line)
                if "forge: game started" in lower:
                    starts += 1
                if (warning and "stall_watch" in lower) or any(h in lower for h in STALL_HEADLINES):
                    stalls += 1
            else:
                if re.search(r"<system>\s+version:", lower):
                    result["version"] = line
                if "system:" in lower:
                    result["system"] = line
                if re.search(r"\bwine\b", lower) and not warning:
                    result["wine"] = line
                if re.search(r"\bgpus?:", lower):
                    result["gpu"] = line
                if (warning or error) and "updat" in lower:
                    updates.append(line)
    except OSError:
        return {"status": "unreadable"}
    for key, value in result.items():
        result[key] = redact(value)[:1024]
    result["status"] = "read"
    if game:
        result["game_starts"] = starts
        result["stall_watch_warnings"] = stalls
        result["renderer"] = [redact(line)[:1024] for line in renderer]
    else:
        result["updater_warnings"] = [redact(line)[:1024] for line in updates]
    result["recent"] = [redact(line)[:1024] for line in recent]
    return result


def report(
    checks: dict[str, bool],
    info: dict[str, bool],
    game: Game,
    prefix: Optional[Path],
    channel: str,
    doctor: bool,
    as_json: bool,
) -> None:
    session = os.environ.get("XDG_SESSION_TYPE")
    if session not in ("wayland", "x11"):
        session = "unknown"
    redact = redactor(prefix)
    starcraft = {"source": game.source}
    for arch in ("x86", "x86_64"):
        version = game.versions.get(arch)
        starcraft[arch] = ".".join(map(str, version)) if version else "unknown"
    data = {
        "ok": all(checks.values()),
        "checks": checks,
        "info": info,
        "system": {"session": session, "channel": channel},
        "starcraft": starcraft,
    }
    if doctor:
        starcraft["path"] = redact(str(game.path)) if game.path else "unknown"
        data["system"].update({
            "distro": redact(distribution()),
            "kernel": platform.release(),
            "umu-run": redact(shutil.which("umu-run") or "not found"),
        })
        app = "ShieldBattery" if channel == "prod" else "ShieldBattery-Staging"
        logs = Path("users/steamuser/AppData/Roaming", app, "logs")
        for name in ("app", "game"):
            filename = f"{name}.0.log"
            path = wine_file(prefix / "drive_c", logs / filename) if prefix else None
            data[filename] = summarize_log(path, name == "game", redact)
    if as_json:
        print(json.dumps(data, indent=2))
        return
    print(f"# ShieldBattery Linux run: {date.today()}\n")
    for group, values in data.items():
        if group == "ok":
            continue
        print(f"## {group.capitalize() if group.isalpha() else group}\n")
        for key, value in values.items():
            if key == "session":
                key = "Desktop session"
            if isinstance(value, bool):
                value = "yes" if value else "no"
            if isinstance(value, list):
                print(f"- {key}:")
                for line in value:
                    print(f"  - {line}")
            else:
                print(f"- {key}: {value}")
        print()
    print(WORKSHEET)
