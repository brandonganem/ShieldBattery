# ShieldBattery on Linux: contribution plan

**Goal:** Two players, one on Linux and one on Windows, can finish a private
Brood War match, see the same result and watch each other's replays. Start with
the official Windows releases of ShieldBattery and StarCraft: Remastered in one
Proton environment. A native Linux launcher is a separate decision, not a
prerequisite for playing.

**Status, 16 December 2026:** Proposed community test plan. No cross-platform
matches have been verified for this plan. The source baseline is
[b33f33aad](https://github.com/ShieldBattery/ShieldBattery/tree/b33f33aadafc28c3647fe256371736e70fd848de)
(app version 12.5.4). Record the actual installed versions for each run.

## Starting evidence

- The [FAQ](../client/home/faq.tsx) describes community Wine integration, not
  official Linux support. In [#672](https://github.com/ShieldBattery/ShieldBattery/issues/672#issuecomment-831580580),
  a maintainer identified recurring manual testing as a constraint. Keep the
  Linux test matrix contributor-owned and outside required release checks.
- Upstream already accounts for Wine in the [installer](../tools/nsis/check-app-running.nsh),
  [updater](../app/app.ts), [replay associations](../app/file-association.ts),
  [mouse input](../game/src/forge/raw_mouse.rs) and [graphics initialization](../game/src/dxgi.rs).
  Exercise those paths before proposing changes.
- A [community report](https://github.com/bwv988/omarchy-shieldbattery/tree/7c70b5d02cc0c0b8a64dfbaebafac7843233fbde)
  documents login, game detection and replay playback on Omarchy with
  ShieldBattery 12.3.6 and GE-Proton 11-12. It does not establish online play.
  [#1725](https://github.com/ShieldBattery/ShieldBattery/issues/1725) reports a
  relay timeout, but does not isolate Wine as the cause.

## 1. Establish a reproducible baseline

Use one x86-64 Linux gaming PC, one Windows PC, two players with separate
accounts and the same game patch. Start with the default 64-bit game. Use a
private lobby, not ranked matchmaking, for the first runs.

### Linux test commands

These are experimental instructions for an x86-64 Linux desktop with Python
3.9+ and [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher)
on `PATH`. Use a dedicated prefix, not a Steam-managed compatibility directory.
If you have an existing UMU setup, reuse its prefix and Proton settings and
skip the installers for applications you already have.

For a fresh test, download the Windows installers from
[Blizzard](https://www.blizzard.com/download/) and
[ShieldBattery](https://shieldbattery.net/download). Run the following in a
Linux terminal from the repository root, substituting the filenames you
downloaded. UMU can download the runtime and GE-Proton on first use.

```sh
export WINEPREFIX="$HOME/Games/shieldbattery-test"
export PROTONPATH=GE-Proton
umu-run "$HOME/Downloads/Battle.net-Setup.exe"
```

Install StarCraft through Battle.net, start it once and exit both applications.
Then install ShieldBattery in the same terminal and quit it before relaunching:

```sh
umu-run "$HOME/Downloads/ShieldBattery.latest.exe"
python3 tools/linux/shieldbattery.py check
python3 tools/linux/shieldbattery.py launch
```

Repeat the two `export` lines in a new terminal. `GE-Proton` tracks the
latest release. For repeatable runs, record the actual version and set
`PROTONPATH` to that installed version's directory (containing `proton`)
on both runs. A runner name is passed to UMU to resolve at launch; `check`
can verify local paths but not whether a named runner is available.

`check` does not start UMU or modify the prefix. For an existing prefix it
prints a Markdown worksheet, including any missing prerequisites, and exits
nonzero if a check fails. To save it, redirect
`check` output to a new file, e.g. `> "$HOME/shieldbattery-run-01.md"`.
Fill in the manual results below; finding files does **not** establish that
the client is compatible or that a match worked.

Both commands accept `--prefix DIRECTORY` instead of `WINEPREFIX`. Use the
directory containing `drive_c`. **Always set `PROTONPATH`**, even with
`--prefix`, so UMU doesn't switch runners by default.
The tool expects the default per-user install
under `steamuser/AppData/Local/Programs/shieldbattery-app` and looks for
StarCraft under either Program Files directory. For a custom game location,
add `--starcraft "/path/to/StarCraft"` to both commands. This only selects
the files to check; select that installation in ShieldBattery too if automatic
detection fails. `launch` runs the installed client with `umu-run`, preserving
the runner settings and returning its exit status.

To test the tool without the game or Proton, run
`python3 -B -m unittest discover -s tools/linux` on x86-64 Linux. These tests
use a temporary prefix and a stand-in for UMU.

### Playtest checklist

1. **Isolate the game.** Create a clean Wine prefix (an isolated Windows
   environment) with `umu-launcher` and GE-Proton. Install Battle.net and
   StarCraft: Remastered from Blizzard and start the game normally. If that
   fails, diagnose the runner or game before introducing ShieldBattery.
2. **Install and restart.** Install the official Windows ShieldBattery client
   into the same prefix. Test login, [automatic discovery](../app/find-install-path.ts),
   manual game selection and settings persistence after a restart. Record
   any manual steps needed to use the same prefix on subsequent launches.
3. **Check local play.** Play a known replay, then finish a game against the
   computer. Check box selection, minimap dragging, hotkeys, sound, switching
   focus and return to the launcher. Confirm that the replay has a usable
   filename and reopens from the library. Test desktop `.rep` association
   separately so a broken file handler isn't mistaken for failed playback.
4. **Play twice, swapping hosts.** Restart both clients between games. Include
   a map the guest must download. Play at least one match across separate
   internet connections for at least 10 minutes, including unit production
   and combat. A short LAN game alone is not enough.
5. **Compare outcomes.** Check that both accounts show the same completed
   game and correct winner after server reconciliation. Exchange the locally
   saved replays and play each on the opposite OS through the final outcome.
   Check both clients' logs for disconnects, desyncs and stalls. Record any
   recurring stalls, even if the match finished.

**Pass:** Both matches complete without disconnects, reported desyncs or
manual process cleanup. Results agree, both replay directions work and the
clients can start another game. A failed or missing check is not a pass.
Replay playback is a compatibility check, not proof of simulation determinism.

If online play fails, repeat with a Windows control on the affected connection
using the same builds and map where possible. Record what changed. If no
control is available, leave the cause unresolved.

### Evidence for each run

| Record | Details |
| --- | --- |
| Environment | Date, distribution, desktop, Wayland or X11, GPU and driver, Windows control version |
| Runtime | Launcher and Proton versions, Wine version from logs if available, game and app builds, x64 or x86, SD or HD, actual renderer and translation layer if known |
| Match | Host OS, map, network setup, duration, outcome on each account, replay direction, relevant log warnings |
| Verdict | Pass, fail or untested per check; first failing step, exact error and any workaround |

Keep raw logs private. Share only sanitized excerpts. Have a second tester
repeat the written setup from scratch before presenting it as reproducible.

Track **updating from the previous official release**, ranked matchmaking,
32-bit launches, HD mode, SteamOS, other GPUs and additional desktop sessions
separately. For the update check, use a disposable prefix and confirm the app
restarts on the expected version with settings intact. Mark unavailable
configurations untested; don't generalize from the baseline.

## 2. Choose the first upstream contribution

Bring the results to maintainers before preparing a guide or FAQ change.
Agree on where instructions belong, who retests them and how to flag stale
advice. Date each tested configuration. When a client or runner changes,
retain the previous result as historical until the combination is retested.

| Finding | Smallest useful contribution |
| --- | --- |
| Cross-play passes twice and a second tester reproduces it | Publish the tested setup in the agreed location and propose a short FAQ link. |
| Only some configurations work | Document the working combination and its limits. Report other failures separately rather than claiming general Linux support. |
| A ShieldBattery defect blocks play | Submit one focused fix with reproduction steps, a regression test where practical and a Windows comparison. If the game DLL changes, verify both x86 and x64. |
| The game or runner fails independently | Keep runner-specific guidance in the fork and report the problem to the relevant project. Don't change ShieldBattery without a reproduction implicating it. |

## 3. Remove desktop friction independently

[Issue #1920](https://github.com/ShieldBattery/ShieldBattery/issues/1920)
describes browser links that don't reach the app on SteamOS. A small,
cross-platform option is **Open game link** in the Replay Library, modeled on
the [lobby join dialog](../client/lobbies/join-code-dialog.tsx).

Accept a ShieldBattery HTTPS game link from a recognized origin, a supported
app deep link or the short ID shown in a game URL. Reuse the existing
[game path parser](../common/games/game-url.ts) and
[timestamp navigation](../client/games/ipc-handlers.ts). Reject malformed
input and unrelated origins inline. Let the normal results page handle
missing games and unavailable replays. Check timestamped links, cancellation
and error handling on Windows and Linux.

Consider a shortcut or installer helper only after the manual setup is
repeatable. Keep it optional, reuse a user-selected prefix and preserve
existing games and settings. Don't redistribute the game.

## 4. Decide whether a native launcher is justified

**Default: defer.** If Proton meets the goal and remaining problems are
desktop integrations, address those directly. Only start a native prototype
for a recurring launcher problem that smaller fixes cannot resolve.

First confirm that maintainers want to own Linux production integration,
release signing, distribution and ongoing QA. The [public build plugin](../build-plugins/security-impl.ts)
uses stubs when the separate production implementation is absent. A local
Electron prototype cannot establish that production sign-in and game
verification work across the Linux/Wine boundary.

If maintainers agree, inventory Windows dependencies in game launch,
installation discovery, replay paths, native SQLite, Discord, file
associations and updates. Start with a local replay from Linux Electron,
keeping the Windows game and DLL in Wine. Demonstrate path translation,
communication, clean shutdown and recovery from launch failures. Repeat the
cross-play checks on a maintainer-supported build before packaging.
