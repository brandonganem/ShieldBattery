# ShieldBattery on Linux

This experimental launcher runs the **Windows** client, Battle.net and StarCraft: Remastered
in one UMU/Proton prefix. It does not redistribute StarCraft or provide a native client.
Passing preflight is not proof of online compatibility: see the
[Linux/Windows playtest checklist](../../docs/linux-support-plan.md#playtest-checklist).

## Quickstart

Use an x86-64 Linux desktop with Python 3.9+, [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher)
(`umu-run` on `PATH`), a working graphics driver and enough disk space for the game and runtime.
The script needs no pip packages. Run as your desktop user, not root. Keep this checkout in a
stable location: the desktop shortcut runs the script from here.

Download [Battle.net for Windows](https://www.blizzard.com/download/) and run from the repository
root, adjusting the installer filename as needed:

```sh
sb() { python3 tools/linux/shieldbattery.py "$@"; }
sb install --prefix "$HOME/Games/shieldbattery" --proton GE-Proton \
  --battlenet-installer "$HOME/Downloads/Battle.net-Setup.exe"
sb battlenet
```

Use a dedicated prefix, not a Steam-managed directory. UMU may download Proton and its runtime.
Battle.net setup is interactive. Quit Battle.net to let setup continue if needed. Install or
update StarCraft through Battle.net, run it once, then quit the game and Battle.net.
ShieldBattery installation is silent by default (`--interactive` for the wizard). If you
already have Battle.net, omit `--battlenet-installer`. For an existing installation of both
apps, skip setup and use `sb configure --prefix /path/to/prefix --proton GE-Proton`.

```sh
sb check
sb desktop-install
sb launch
sb open -- "$HOME/Downloads/match.rep"
sb open 'https://shieldbattery.net/games/aB0123456789_-abcdefgh?t=12:34'
sb doctor --json
sb desktop-uninstall
```

The `sb` function is just shorthand for this shell session. You can run
`python3 /path/to/repo/tools/linux/shieldbattery.py --help` from anywhere.

## Settings and launch options

- `install` downloads the latest official Windows installer over HTTPS for `--channel prod`
  (default) or `--channel staging`. Alternatively supply `--installer /path/to/setup.exe` or
  `--installer-url https://…`. Use only sources you trust: the size and Windows `MZ` header
  checks **do not authenticate** an executable. `--dry-run` prints commands without downloading,
  creating a prefix or running installers. Setup does not wipe the prefix.
- `install` (unless `--no-save-config`), `desktop-install` and `configure` save settings to
  `$XDG_CONFIG_HOME/shieldbattery-linux/config.json` (default `~/.config/shieldbattery-linux/config.json`).
  Pass `--config PATH` for a different file. `configure --show` shows effective settings, including
  local paths. **Flags override environment variables, which override saved settings.**
- `--prefix` (`WINEPREFIX`) names the directory containing `drive_c`. `--proton` (`PROTONPATH`)
  must explicitly select a runner by name or directory containing `proton`. `GE-Proton` follows
  the latest release; pin a local directory for repeatable tests. A name is resolved by UMU, not
  by `check`. `--game-id` (`GAMEID`) defaults to `umu-shieldbattery`; the runner sets `STORE=none`.
- `launch` and `open` set `PROTON_VERB=run` so ShieldBattery can forward replays and links to
  an existing client instead of waiting for it to quit. `install` and `battlenet` leave the
  Proton verb unchanged. Pin a Proton directory to keep both launches on the same Wine build.
  If `GE-Proton` updates while the client is running, quit ShieldBattery from the tray and
  close other apps in that prefix before retrying. Different Wine versions may be incompatible.
- Use `configure --starcraft "/path/to/StarCraft"` for a custom Linux game directory; pass
  `--starcraft ""` to clear it. Otherwise discovery tries Battle.net's `product.db` (C: and Z:),
  then both Program Files directories. This selects files to **check**, not a client setting.
  If needed, select the same folder inside ShieldBattery.
- `--gamemode` requires `gamemoderun`; `--mangohud` sets `MANGOHUD=1`; `--wayland` opts into
  `PROTON_ENABLE_WAYLAND=1`. Use `configure` to persist these or `--no-gamemode`, `--no-mangohud`
  and `--no-wayland` to turn them off. `launch --dry-run` shows selected variables and arguments.
  Use `launch -- --extra-flag` to pass arguments directly to the client.

## Desktop integration

`desktop-install` creates `~/.local/bin/shieldbattery-linux` (override with `--bin-dir`), a menu
entry, replay MIME definition and icon (if present) under `$XDG_DATA_HOME` (default
`~/.local/share`). Install `desktop-file-utils`, `shared-mime-info` and `xdg-utils` for automatic
registration. `--no-register-mime` skips setting defaults. Rerun after moving this checkout.
`desktop-uninstall` removes the generated files, not the prefix or settings. Use the same
`--bin-dir` for removal. If you changed file defaults, reselect your preferred handler as needed.

Use `sb open -- -match.rep` for a filename starting with a dash. Everything after `--` is
treated as a target, not a launcher option.

`open` accepts existing `.rep` paths, local `file://` URLs, `shieldbattery://`,
`shieldbattery-staging://` and `shieldbattery-local://` game/lobby links, and their HTTPS
counterparts on `shieldbattery.net` or `staging.shieldbattery.net`. Use the matching installed
channel: the client ignores links for other channels. The desktop handles production/staging
protocols and replays, **not** ordinary HTTPS browsing. With no targets it launches the client.
Replay paths inside `drive_c` use C:, others use Wine's default Z: mapping of `/`.

## Troubleshooting and tests

- `check` and `doctor` never start UMU. Exit status 1 means a required check failed; look at
  stderr. Use `--json` for structured output, or save the Markdown worksheet with
  `sb check > run.md`. Desktop tools and saved settings are informational.
- Missing game files, unknown versions or builds below **11026**: use `battlenet` to install,
  repair or update both architectures. Pass `--battlenet-exe PATH` for a nonstandard launcher.
  Use `launch --skip-game-check` only to open the client before game setup.
- If the client is missing, verify the prefix, channel and per-user installation under
  `steamuser/AppData/Local/Programs`. For runner failures, check `umu-run` on `PATH`, the
  configured Proton directory and `DISPLAY` or `WAYLAND_DISPLAY`.
- If ShieldBattery fails to initialize while Battle.net is closing, wait for Battle.net to
  exit fully before retrying. A zero exit status doesn't mean the client window loaded.
- UMU can stay running after a successful handoff. Check the existing client window or look
  for `Another instance was launched, handing off to this one` in `app.0.log` before retrying.
- `doctor` summarizes the current `app.0.log` and `game.0.log`, masking the home directory,
  prefix and username. Review the report before sharing: other identifiers or private
  information may remain. Keep raw logs private.

Run offline tests from the repository root:

```sh
python3 -B -W error -m unittest discover -s tools/linux -v
```

The Linux tests use temporary fixtures and stand-ins for desktop tools and UMU. They do not
download installers, launch the game or verify live cross-play.
