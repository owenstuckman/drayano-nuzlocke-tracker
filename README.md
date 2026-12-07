# Drayano Nuzlocke Tracker

A desktop app that auto-tracks Nuzlocke runs for Drayano's ROM hacks by reading the
emulator's save files: **Sacred Gold / Storm Silver** (HGSS), **Renegade Platinum** (Pt),
and best-effort **Blaze Black / Volt White (2 / Redux)** (Gen 5), plus their vanilla games.

No Electron, no Tauri: it's Python + [pywebview](https://pywebview.flowrl.com/), which uses
Windows' built-in Edge WebView2 for the window.

## Run it

```powershell
.\start.bat
```

(installs `pywebview` the first time). Or run `python app/main.py`.
Browser mode (no native window): `python app/devserver.py`, then open http://127.0.0.1:8765.

## How it works

- **Auto-import:** scans `Documents` (and any extra folders you add) for `.sav` / `.dsv`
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
- **Data** lives in `~/.drayano-nuzlocke/db.json`. Name tables come from PKHeX
  (`app/data`). Sprites come from PokeAPI.

## Roadmap

1. Per-hack route lists, so un-visited routes show as empty rows (like nuzlocke-redux).
2. Gym leader / rival level caps per hack.
3. Verify Gen 5 parsing against real Blaze Black 2 / Volt White 2 saves.
4. Read the HGSS/Pt "last location" so you can see the current route even before a catch.
