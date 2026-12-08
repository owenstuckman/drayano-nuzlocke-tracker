# Drayano Nuzlocke Tracker

A desktop app that auto-tracks Nuzlocke runs for Drayano's ROM hacks by reading the
emulator's save files:

| Hack | Base | Save parsing |
|---|---|---|
| Sacred Gold / Storm Silver | HGSS (Gen 4) | tested on real saves |
| Renegade Platinum | Platinum (Gen 4) | tested on real saves |
| Blaze Black / Volt White | BW (Gen 5) | implemented, untested |
| Blaze Black 2 / Volt White 2 (+ Redux) | B2W2 (Gen 5) | implemented, untested |
| Flora Sky | Emerald (Gen 3) | implemented, untested |

Each hack has a data file in `app/data/games/` with route order, wild encounters,
level caps and doc links.

No Electron, no Tauri: it's Python + [pywebview](https://pywebview.flowrl.com/), which uses
Windows' built-in Edge WebView2 for the window.

## Run it

Build the app and create the **Nuzlocke Tracker** desktop shortcut:

```powershell
.\build_exe.ps1
```

This uses PyInstaller to bundle everything into `dist\NuzlockeTracker\NuzlockeTracker.exe`.
A real `.exe` is needed for the taskbar to show the app's own icon; Microsoft Store Python
would otherwise show the Python logo. Re-run the script after changing the code, and use
`NuzlockeTracker.exe --selftest` to check that a build renders your runs.

For development, run from source with `.\start.bat` (installs `pywebview` the first time)
or `python app/main.py`.
Browser mode (no native window): `python app/devserver.py`, then open http://127.0.0.1:8765.

## How it works

- **Auto-import:** watches each `Documents\Pokemon - ...` game folder, plus `Documents` itself
  so new games are picked up (the `GitHub` folder is skipped). It scans these for `.sav` / `.dsv`
  files every 30 s, then polls those files every 2 s. When the emulator saves, the UI updates.
- **Save parsing** (`app/saveparse.py`): picks the newest valid save block (CRC-checked),
  then decrypts the party and PC boxes. For each Pokémon it reads species, nickname, level,
  HP, met location, met level, met date, OT, and shiny status.
- **Runs** (`app/store.py`): restarts often reload the same base save, so many runs share a
  Trainer ID. Saves are grouped into runs by comparing which Pokémon (by PID) came from each
  route. Importing old backups slots them into the right run.
- **Current vs failed:** a run is *current* if the save sitting next to the `.nds` ROM belongs
  to it. Every other run is shown as **failed**.
- **Encounters:** the first Pokémon caught on each route. Others caught there are listed as
  extras; click one to make it the encounter. Status is automatic:
  - in the party with 0 HP → dead
  - in a box named like `DEAD` / `GRAVE` / `RIP` → dead
  - no longer in the save (released) → dead

  You can override any status. Routes where you caught nothing can be added as *Missed* or *Failed*.
- **Graveyard box:** box 18 counts as the graveyard by default; change it under
  *Watched folders*. Gen 3 has only 14 boxes, so it uses the last box instead.
- **Routes:** every route for the hack is listed in game order. Routes you haven't visited
  show their possible encounters and a link to route info. Mark a route Missed / Failed / Dead
  from its row.
- **Level caps:** gym leaders, rivals, the Elite Four and the Champion. The next cap is highlighted
  from your badge count. Team members over the cap show their level in red.
- **Enemy teams:** click any battle in the caps strip to see the trainer's full team (moves, items,
  abilities, natures), with tabs for starter-dependent or Normal/Challenge variants. "Mark beaten"
  on a gym sets the badge count yourself (Gen 5 saves don't expose badges yet).
- **Copy teams:** "Copy my team", "Copy enemy team" and "Copy both" put Showdown-format text on the
  clipboard, ready to paste into a damage calc or Pokémon Showdown.
- **Data** lives in `~/.drayano-nuzlocke/db.json`. Name tables come from PKHeX
  (`app/data`). Sprites come from PokeAPI.

## Roadmap

1. Verify Gen 5 and Gen 3 parsing against real saves.
2. Read Gen 5 badges from the save.
3. Read the HGSS/Pt "last location" so you can see the current route even before a catch.
