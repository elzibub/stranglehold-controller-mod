# Technical notes

How the controller mod works, and what was found in the PC build of Stranglehold along the way. Addresses are virtual addresses in the GOG `Retail-Stranglehold.exe` (image base `0x400000`, PE timestamp `0x473A4551`).

## What the PC build still contains

The PC version was built from the same code and data as the Xbox 360 and PS3 versions. Most of the gamepad path is still in it.

| Piece | State in the PC build |
|---|---|
| UE3 gamepad key names (`XboxTypeS_A` … `XboxTypeS_RightY`) | Present. Registered as FName globals at startup. |
| Code that polls the pad and emits those keys | **Removed.** There is no XInput import, and nothing reads the key globals. |
| Midway `MwyInput` handler (`InputMux`) | Present. It accepts controller IDs 0–3 and −1 (−1 is the PC keyboard/mouse). |
| Console control scripts (`ControllerConfigs.*` in `Startup_<lang>.xxx`) | **All present.** This includes `XBoxConfig`/`XBoxActions`, three alternative layouts, the PS3 configs, and the UI/menu configs. |
| PC control scripts (`PCControllerConfigs.*`) | `Targeting` and `VehicleActions` already read the gamepad keys. The others use keyboard/mouse and `rmiN` slots that the player can rebind. |
| Button glyph art | Present: `Generic_Elements-Nav_A/B/X/Y`, `Xbox_LB/RB/LT/RT/Back/Start`, the PS3 shapes, `SB_Dpad`, and a controller diagram (`Menu_Elements-Controller_*`). |
| Rumble | `UXnaForceFeedbackManager` and the `SetControllerVibration` natives exist. Rumble is not wired up yet. |

## How the mod works

1. **`dll/` builds `DFEngine.dll` (called "shpad").**
   - The game imports the real `DFEngine.dll` (an ad-engine DLL that ships with the game) by name. The install renames the original to `DFEngine_orig.dll`, and shpad forwards `CreateDFEngine` to it. Because of that, no Wine/Proton DLL override is needed.
   - On load, shpad redirects the single `call UWindowsViewport::ProcessInput` in `UWindowsClient::Tick` (exe VA `0x6EF336`) to a wrapper. The wrapper runs the original function, then polls XInput.
   - It sends `XboxTypeS_*` events to the viewport client's own `InputKey`/`InputAxis` virtuals. That is the same route the keyboard and mouse use, with controller ID −1.
   - Every address is generated from the exe by `tools/gen_offsets.py`. The hook checks the exe's timestamp and the bytes at the call site before patching.
2. **`tools/patch_startup.py` turns the console scripts on.** It makes 59 edits per language package. Every edit keeps the original size and is written in place. Only the touched 128 KiB LZO blocks are recompressed.
   - Constraint: the handler loads each config *name* only once per set, and a config registers its own name before its includes. So the patch reuses console configs with unique names, or reuses individual statement objects.
   - The patch fills commented-out slots in the PC scripts and redundant `Includes[]` entries with console configs and statements. It also retargets the UI key ops from pad 0 to controller −1.

Profile loads call `LoadProfileControllerConfig` with `"PCConfig"`, which wipes anything added through the ini. That is why the change lives in `PCConfig` itself.

3. **`tools/patch_ui.py` makes two one-byte menu-data edits** in `ui_shell.xxx` and `ui_ingame.xxx` (see "Menu prompt bar" below). These packages are uncompressed, so the bytes are written in place.

## Button-prompt glyphs

Prompt text in the `*.eng` localization uses tokens such as `%FIRE%`, `%OFFENSIVE%`, and `%LEFTANALOG%`. `UWooControllerTokenManager::ReplaceTokens` (`0x6BD7D0`) resolves them in three steps:
- action → controller input, using `WooEngineInfo.ControllerLayouts` (the active `ControllerSettings` entry);
- input → `ButtonMappings[i]`, a key in `ControllerSettings.[Controls]`;
- that key → its localized string.

The PC build maps inputs to `PC*Name` keys, which hold plain text. The console builds used the `XBox*Name` keys, which are single characters. `Body_font_01` draws those characters as Xbox icons:

| Character | Icon |
|---|---|
| `¢` `£` `¥` `§` | A, B, X, Y |
| `ª` `«` | Start, Back |
| `¶` `»` | L3, R3 |
| `^` `<` `>` `*` | LB, LT, RB, RT |

The header fonts do not contain these icons.

shpad hooks two points inside `ReplaceTokens`:
- the call to `GetActionButtonName` at `0x6BD9FF`;
- the inline `LocalizedButtonMappings[i]` read at `0x6BDA21`.

In pad mode, both return the localized `XBox*Name` strings, using an action→input table that matches the layout this mod enables. That table differs from Configuration 1 in two places: crouch is on L3, and Y is reload. To track the last-used device, shpad watches the viewport client's `InputKey`/`InputAxis` for real keyboard and mouse events. Set `Glyphs=` in `shpad.ini` to choose the behaviour.

A few PC strings hard-code key names instead of using tokens (`Press_Start` = "Press ENTER", `tips_PressAContinue` = "Press SPACEBAR to Continue"). In pad mode, shpad wraps all six `ReplaceTokens` call sites and rewrites, as whole words only:
- the PC Start word (`PCStartButtonName`) → the Start icon;
- the PC accept word (`PCL2Name`) → the A icon.

Tools: `ue3font.py` dumps font character maps, and `ue3tex.py` decodes DXT textures to PNG.

## Stick camera

The third-person camera family (`0x5D7A20`) asks engine-info vtable slot `+0xF0` whether to use the mouse:
- non-zero → it calls `UpdateYawAndPitchFromMouseInput` (`Desire_AbsCameraOrbit*`);
- zero → it calls `UpdateYawAndPitchFromInput` (`Desire_CameraOrbit*`, the right stick).

On PC that slot is a shared stub that returns 1; the console builds returned 0. shpad redirects the slot for `UWooEngineInfo` and `UStrangleholdEngineInfo` so it returns 0 while the pad is the last device used. Configure this with `StickCamera=` in `shpad.ini`.

## Standoff reticle

`UStrangleholdPlanFSMAction_MexicanStandoffReticuleUpdate` (`0x609020`) still has the console behaviour: it moves the reticle by `Desire_CameraOrbitX/Y` (the right stick), scaled by the cooked speeds (0.5 screens per second). The PC build adds a tail that then sets the reticle to the mouse cursor (`Desire_ScreenMouseX/Y`) every frame, moved or not, which undoes the stick.

shpad redirects that last `SetPosition` call (`0x6092B9`) and drops it while the stick camera is in use, so it follows `StickCamera=` too. Moving the mouse hands the reticle back to the cursor.

## Menu layout data (WooScreenSet)

Every `ui_*.xxx` package holds one `WooScreenSet` object. Its `RawData` field is a chunked binary format. In the file, the four-character tags are stored byte-reversed: `SSET` appears as `TESS`, `SDAT` as `TADS`, and so on.

- **Set header (`SSET`).** A list of page names, then one `SDAT` chunk per page. For example, `ui_shell` has 33 pages, including `m_MainMenu`, `m_Settings`, and the PC-only `m_pc*Options` pages.
- **Page header (`SDAT`).** A pointer to the graphics root, a pointer to the animation table, and a pointer to the string table. The string table is indexed, and records refer to strings by index.
- **Graphics records:**
  - `OBJ`: an element. Type 3 is a container and type 2 an interactive element. It has a position and a table of event handlers.
  - `GROP`: a group.
  - `POLY`: a textured quad. It names its texture by string index and has an initial visibility flag.
  - `TEXT`: a text key plus a font.
- **Event handlers.** Each handler is `{eventId, instructionCount, ?}` followed by instructions of the form `{-1, opcode, branchInfo, args}`. The opcodes map to C++ action classes, recovered from the factory jump table at `0x9B8EA0` and RTTI: `Visible`, `If`, `Else`, `SetFocus`, `SetForward` (navigation), `Enable`, and so on. Opcodes 11000 and above are actions registered by the game itself.

- **Conditions.** An argument of kind 4 is an index into the page string table. That string is a small compiled bytecode program run by `0x9C1C30`/`0x9C0CE0`:
  - statement bytes `0x40 | target`;
  - operand tokens `0x40 | arg` (arguments) and `0x80 | op` (operators);
  - literal tokens `0xC0`–`0xC3` (1-, 2- and 4-byte ints, and a float).

  The platform checks were compiled into constants. `'@À'` (`40 C0 00`) is literally `0`, and `'@À\x01'` is `1`. So on PC every "is PS3?" check is false and every "is PC?" check is true. The If/Else branches are fixed; nothing about them can be switched at runtime.
- **Button markers.** Every prompt element carries an empty handler whose event ID names its button. When you click the prompt with the mouse, that button is what gets sent:

  | Marker | Button |
  |---|---|
  | 2102 | B |
  | 2105 | A |
  | 2112 | X |
  | 2113 | Y |
  | 2110 | Start |
  | 2109 | Back |
  | 2114 / 2115 / 2116 / 2117 | LB / RB / LT / RT |

- **Menu input events.** These come from the signal table in the exe:

  | Signal | Event |
  |---|---|
  | A / Accept | 1010 |
  | B / Cancel | 1035 (`UI_ButtonCancel`; raw B is 1014) |
  | Y | 1011 |
  | X | 1015 |
  | Start | 1013 |
  | Back | 1012 |
  | D-pad up / down / left / right | 1006 / 1007 / 1008 / 1009 |

- **Texture lookup.** A quad's texture is found as `<package>.<name>` (`0x6D8450`). If that fails, the lookup walks the screen set's fallback chain. The pad icons live in `ui_common`, and the Xbox shoulder, trigger, Back and Start icons live in `ui_shell`.

The main menu's "Exit Game" is a PC-only prompt. It sits at the Accept slot and carries the **Y** marker. On PC, Y (event 1011) on the main menu opens the "Exit Game?" confirmation, because the console's storage-device branch was compiled out. Accepting "yes" runs game action 11077, which is `GEngine->Exec("Quit")`.

## Menu prompt bar

The data was never the problem. Every prompt's init script picks the Xbox icon on PC. The icons were missing because of a **PC-only draw filter** (`0x6DC8A3`, inside the POLY draw `0x6DC770`). Before drawing a quad, it `_stricmp`s the texture name against 13 pad-button icons and skips the draw on a match:
- `Nav_A/B/X/Y`;
- `Xbox_Back/Start/LB/RB/LT/RT/LA/RA`;
- the icon backing.

shpad repoints that loop's `mov esi, [IAT _stricmp]` at its own compare, which never matches while pad glyphs are active. The `Glyphs=` setting controls this together with the text prompts.

Two PC-only prompts had placeholder icons that disagree with their marker. `patch_ui.py` fixes them:
- main menu **Exit Game**: icon A → **Y**;
- pause-menu options **Save and Exit** (Start marker): the A icon is hidden. The Start icon isn't reachable from `ui_ingame`'s lookup chain, so the prompt shows text only, next to the B "Cancel and Exit" prompt. Start does save and exit there.

## Ideas and open ends

- **Text-only PC prompts.** The options pages' "Apply" (Start) and the pause menu's "Save and Exit" have no icon quad. Adding one would mean growing the screen-set data, not a same-size edit.
- **Stick camera speed** comes from the profile's Horizontal and Vertical Speed. The defaults are 171°/s and 95°/s, adjustable from 10 to 270. Those settings are only exposed in the in-game pause menu's options (`ui_ingame`).
- **Rumble.** Route `SetControllerVibration` / the ForceFeedback manager to `XInputSetState`.
- **Alternative layouts.** `XBoxActionsAlt1-3` are present. They could be offered by pointing `PCConfig` at a different donor.

## Tools

All in `tools/`. The patchers need `python-lzo`; the exe tools also need `pefile` and `capstone` (`pip install -r requirements-dev.txt`).

- `gen_offsets.py <Retail-Stranglehold.exe> > dll/offsets.h`: derives every address and byte signature the DLL uses, asserting the code it expects at each site. Don't edit `offsets.h` by hand.
- `patch_startup.py [--check] <Startup_xxx.xxx> [out.xxx]`: the control-script edits. Detects an already-patched package.
- `ue3pkg.py`, `ue3props.py`, `lzochunks.py`: read UE3 v375/licensee-25 packages, including fully compressed ones.
- `mwyconfigs.py <Startup_eng.xxx> <dir>`: decompile every control script to text.
- `exe.py`: RTTI, relocation cross-references, and disassembly helpers for the exe.
- `coalesced.py`: unpack `Coalesced.ini` / `Coalesced.<lang>`.
- `screenset.py <ui_xxx.xxx> [page] [--tree] [--strings]`: dump menu pages, elements, scripts and strings.
  - `--map-trace <shpad.log> <ui_*.xxx...>` maps a `TraceScreens=1` log back to element names.
- `patch_ui.py <ui_xxx.xxx> <out.xxx>`: the menu-data icon fixes. It is idempotent and verifies the old values.
- `ue3font.py`, `ue3tex.py`: dump a font's character map; decode a DXT texture to PNG.
- `make_release.py`: builds the DLL and writes a release zip to `dist/`.

`install.py` drives `patch_startup.py` and `patch_ui.py`, always patching from the pristine copies it keeps in `<game>/shpad-backup`.
