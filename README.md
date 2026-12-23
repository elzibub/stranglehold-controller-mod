# Stranglehold Controller Mod

Native controller support for the PC version of *Stranglehold* (2007), GOG release.

Out of the box, the PC version only supports mouse and keyboard. The Xbox 360 controls are still inside the PC game, just switched off: the console control scripts, menu logic and button artwork all shipped with it. This mod turns them back on and adds the missing piece, reading the controller through XInput.

## Features

- **Console controls everywhere.** The Xbox 360 layout works in gameplay, standoffs, turret sections, vehicles and menus. Keyboard and mouse keep working alongside it.
- **Right-stick camera** using the game's own console camera code.
- **Controller button prompts.** Tutorial and hint text, menu prompt bars and the title screen show controller buttons. Touch the mouse or keyboard and the prompts switch back to keys.
- **Quit without a keyboard.** Press Y on the main menu (Exit Game), or hold Back + Start for 2 seconds.
- **No DLL overrides needed.** The mod loads through a DLL the game already ships with. It works the same on Windows and under Wine/Proton.

It has been played through on Linux (Proton) with a Steam Controller. Windows should behave the same, since it's the same exe and DLL, but it hasn't been tested there yet. Reports are welcome.

## Requirements

- **The GOG version of Stranglehold.** The mod is built against its `Binaries/Retail-Stranglehold.exe`:
  - SHA-256 `59b9f06a30560ed1a635ea80c027972bd5203a98dd45b2bfbdb31ac85b2758d6`, PE timestamp `0x473A4551` (2007-11-14).
  - Other versions (the retail disc, the old Steam release) are not supported. Both the installer and the DLL check the exe and refuse to touch one they don't know.
- **An XInput controller.** Any Xbox controller works, as does anything Steam Input or a driver presents as one.
- **Python 3 with `python-lzo`**, needed only to run the installer.

## Install

Close the game first. The installer copies every file it changes into `<Stranglehold>/shpad-backup` before changing it.

### From a release download

The release zip includes the built `DFEngine.dll`. Unzip it anywhere, then follow the steps for your system.

**Windows**

```bat
py -m pip install -r requirements.txt
py install.py "C:\GOG Games\Stranglehold"
```

**Linux (Lutris, Heroic, Bottles, plain Wine/Proton)**

Point the installer at the game folder, wherever it is installed. For a Lutris install that is usually `~/Games/gog/stranglehold/drive_c/GOG Games/Stranglehold`.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python install.py "/path/to/drive_c/GOG Games/Stranglehold"
```

### From source

Building the DLL needs `clang`, `lld` and `llvm` (for `llvm-dlltool`); no Windows SDK or MinGW is required. On Linux, `install.py` builds the DLL automatically when `dll/build/DFEngine.dll` is missing. You can also build it yourself with `dll/build.sh`.

### Making a release

Push a version tag, and GitHub Actions builds the zip and publishes the release:

```sh
git tag v0.2 && git push origin v0.2
```

Versions starting `v0.` or containing a hyphen (`v1.0-rc1`) are marked as pre-releases.

### Updating

Run `install.py` again with a newer version. It always patches from the pristine backups, and it keeps your `shpad.ini`, adding any settings the new version introduced.

### Uninstalling

```sh
python install.py --uninstall "/path/to/Stranglehold"
```

This puts back the original `DFEngine.dll` and game data and removes `shpad.ini` and `shpad.log`. The `shpad-backup` folder is left in place; delete it once you're happy. GOG Galaxy's *Verify / Repair* also restores the original files.

## Controls

This is the Xbox 360 layout.

| Input | Action |
|---|---|
| Left stick | Move. Click: crouch |
| Right stick | Camera; aim during Precision Aim |
| RT | Shoot |
| LT | Offensive interaction (dive) |
| LB | Defensive interaction |
| RB | Tequila Time |
| A / X | Switch weapon / swap weapon |
| Y | Reload |
| B | Grenade |
| D-pad | Tequila Bombs: up Precision Aim, right Barrage, down Spin, left Health |
| Start / Back | Pause / select |
| Menus | D-pad or stick to move, A to accept, B to go back |

- **Standoffs:** left stick dodges, right stick aims, RT shoots.
- **Turret:** RT shoots, RB triggers Tequila Time.
- **Cutscenes:** A or Start.
- **Vehicles** keep the original PC vehicle controls: A or the left stick for throttle, X to brake, B for the handbrake.

Camera speed comes from **Horizontal Speed** and **Vertical Speed** in the in-game pause menu's options. The defaults feel slow on a stick, so try raising them.

## Settings

`Binaries/shpad.ini` is created on install. Each setting is described in the file itself.

| Setting | Default | Meaning |
|---|---|---|
| `Enabled` | 1 | 0 turns the mod off without uninstalling it |
| `Pad` | -1 | XInput slot: -1 = every connected controller (merged), 0–3 = one specific slot |
| `LeftDeadZone`, `RightDeadZone` | 7849, 8689 | Stick dead zones, 0–32000 |
| `TriggerThreshold` | 30 | How far a trigger must travel to count as pressed, 1–254 |
| `InvertLookY` | 0 | 1 inverts the camera's vertical axis |
| `FocusOnly` | 1 | Ignore the controller while the game window is in the background |
| `Glyphs` | 1 | Button prompts: 0 = keyboard/mouse only, 1 = follow the last device used, 2 = always controller |
| `StickCamera` | 1 | Camera and standoff aiming: 0 = mouse only, 1 = right stick while the controller is in use, 2 = always stick |
| `QuitCombo` | 1 | Hold Back + Start for 2 seconds to quit |
| `Log` | 1 | Write `Binaries/shpad.log` |
| `ControllerId` | -1 | Advanced: the controller id input is sent as (-1 = the keyboard/mouse path) |
| `TraceScreens` | 0 | Diagnostics: log menu-script activity |

## Steam Input, Steam Controller and Steam Deck

- **Use the plain Gamepad template.** Steam's community layouts for Stranglehold emulate a keyboard and mouse. With those, the game sees key presses instead of a controller, so you get keyboard prompts and no stick camera.
- **Launching through Lutris or another launcher from a Steam shortcut:** close the launcher before you start the game. If it is already running, the shortcut hands the game to that instance, and Steam can't tell the game has focus. It then keeps the desktop layout active (A = Enter, B = Escape, D-pad = arrow keys) on top of the gamepad.

## Troubleshooting

Look at `Binaries/shpad.log` first. It records:
- whether each hook was installed;
- which XInput DLL was loaded;
- controller connects and disconnects;
- the first input it sent.

- **No log file at all.** The mod isn't loading. Check that `Binaries/DFEngine.dll` is the mod (about 24 KB) and that `DFEngine_orig.dll` sits next to it.
- **The log says the exe doesn't match.** You have a different version of the game, which isn't supported.
- **Menus react but you see keyboard prompts, or the camera doesn't move.** Something is sending keyboard and mouse input, usually a Steam Input layout. See the section above.

## Known limitations

- No rumble yet.
- Only the default Xbox 360 layout. Keyboard and mouse rebinding still work.
- A few PC-only prompts have no icon slot, so they show text only: "Apply" on the options pages, and "Save and Exit" in the pause menu's options (press Start for both).

## How it works

Briefly:

1. **`dll/` builds `DFEngine.dll`.** The game loads an ad-engine DLL of that name. The mod takes its place and forwards to the renamed original.
   - It hooks the viewport's input processing to poll XInput, then feeds Unreal's own gamepad key events into the game.
   - It also patches a handful of PC-only checks for the camera, button prompts and menu icons.
   - Every address comes from `tools/gen_offsets.py`, and each site's bytes are verified before patching.
2. **`tools/patch_startup.py` switches the console control scripts back on** inside the `Startup_<lang>.xxx` packages. It uses same-size, in-place edits.
3. **`tools/patch_ui.py` fixes two menu prompt icons** in `ui_shell.xxx` and `ui_ingame.xxx`.

[docs/TECHNICAL.md](docs/TECHNICAL.md) has the full notes: what the PC build still contains, the control-script and menu-data formats, and the reverse-engineering tools.

## License

The mod's code and documentation are released under the [MIT License](LICENSE). This covers only this project. Stranglehold and its files belong to their rights holders.

## Disclaimer

This is an unofficial fan project, not affiliated with or endorsed by the game's developers, publishers or rights holders, or by GOG. It contains no game files. The installer patches your own copy and keeps backups of everything it changes.
