"""Run database: groups save snapshots into runs and derives the encounter view."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time

import romdata
from saveparse import Save, g4_progress, guess_hack, load_save, location_name, all_locations
import dex
import gamedata
import newrun

APP_DIR = os.path.join(os.path.expanduser("~"), ".drayano-nuzlocke")
DB_PATH = os.path.join(APP_DIR, "db.json")
LIVE_TTL = 15
GYM_MUSIC = {1065}  # HGSS gym theme: every map that plays it is a gym  # seconds a live emulator read stays valid
GRAVE_RE = re.compile(r"dead|grave|rip|fallen|ded\b|morgue|cemetery|heaven|faint", re.I)


def _default_db():
    docs = os.path.normpath(os.path.join(os.path.expanduser("~"), "Documents"))
    # watch each "Pokemon - ..." game folder explicitly, plus Documents to catch new ones
    games = sorted(os.path.join(docs, d) for d in os.listdir(docs)
                   if d.lower().startswith("pok") and os.path.isdir(os.path.join(docs, d))) if os.path.isdir(docs) else []
    return {"version": 1, "settings": {"watch_dirs": games + [docs], "grave_box": 18}, "files": {},
            "snapshots": {}, "runs": {}}


class Store:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.rev = 0
        self.live = {}
        self._prog_cache = {}  # run id -> {"party": [mon dicts], "playtime": s, "time": t} read from emulator RAM
        self._here_seen = {}  # run id -> (area, since when) for the area the player is standing in
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.db = json.load(f)
        else:
            self.db = _default_db()
        if self.db.get("version", 1) < 2:
            self._backfill_battle_info()
            self.db["version"] = 2
            self.save()

    BATTLE_KEYS = ("item", "ability", "nature", "moves", "evs", "ivs", "stats")

    def _backfill_battle_info(self):
        """v2 added moves/items/etc. to parsed mons; fill them into older snapshots from the saves on disk."""
        cache = {}
        for snap in self.db["snapshots"].values():
            if all("moves" in m for m in snap["mons"]):
                continue
            for p in snap.get("paths", []):
                if p not in cache:
                    try:
                        sav = load_save(p) if os.path.exists(p) else None
                    except Exception:
                        sav = None
                    cache[p] = {m.key: m.to_dict() for m in sav.all_mons()} if sav else {}
                for m in snap["mons"]:
                    src = cache[p].get(m["key"])
                    if src and "moves" not in m:
                        m.update({k: src[k] for k in self.BATTLE_KEYS})

    # ------------------------------------------------------------ persist
    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.db, f)
            os.replace(tmp, self.path)
            self.rev += 1

    # ------------------------------------------------------------ ingest
    def ingest_file(self, path: str, force: bool = False) -> str | None:
        """Parse a save file and attach it to a run. Returns run id or None."""
        path = os.path.abspath(path)
        try:
            st = os.stat(path)
        except OSError:
            return None
        rec = self.db["files"].get(path)
        if rec and not force and rec.get("mtime") == st.st_mtime and rec.get("size") == st.st_size:
            return rec.get("run")
        try:
            sav = load_save(path)
        except Exception:
            sav = None
        with self.lock:
            if sav is None:
                self._set_file(path, st, None)
                return None
            run_id = self._add_snapshot(path, st.st_mtime, sav)
            self._set_file(path, st, run_id)
            return run_id

    def _set_file(self, path, st, run_id):
        rec = self.db["files"].setdefault(path, {})
        rec.update({"mtime": st.st_mtime, "size": st.st_size, "run": run_id})

    def _is_restart(self, path, snap) -> bool:
        """The live save is byte-for-byte a save from a 'start' folder, but its run already went further."""
        if not is_live_save(path):
            return False
        from_start = any(os.path.basename(os.path.dirname(p)).lower().startswith(newrun.START_NAMES)
                         for p in snap.get("paths", []) if p != path)
        later = any(o["run"] == snap["run"] and o["playtime"] > snap["playtime"] + 60
                    for o in self.db["snapshots"].values())
        return from_start and later

    def _add_snapshot(self, path: str, mtime: float, sav: Save) -> str:
        mons = [m.to_dict() for m in sav.all_mons()]
        sig = hashlib.sha1(json.dumps([sav.run_key, sav.playtime, sorted(m["key"] for m in mons),
                                       [(m["key"], m["where"], m["box"], m["hp"], m["level"])
                                        for m in mons]]).encode()).hexdigest()[:16]
        snaps = self.db["snapshots"]
        pin = self.db["files"].get(path, {}).get("pin")  # set by "New run" on the live save
        if not pin and sig in snaps and self._is_restart(path, snaps[sig]):
            pin = "new"  # start save copied in by hand: same as pressing "New run"
            self.db["runs"].get(snaps[sig]["run"], {}).pop("attempt", None)  # its number now belongs to the new run
        if pin == "new":  # restored start save: always a fresh snapshot for a fresh run
            sig = hashlib.sha1(f"{sig}-new-{time.time()}".encode()).hexdigest()[:16]
        elif pin and sig in snaps and snaps[sig]["run"] != pin:
            sig = hashlib.sha1(f"{sig}-{pin}".encode()).hexdigest()[:16]  # same save, pinned run
        if sig in snaps:
            snaps[sig]["paths"] = sorted(set(snaps[sig].get("paths", [])) | {path})
            return snaps[sig]["run"]
        snap = {"id": sig, "run": None, "paths": [path], "mtime": mtime, "added": time.time(),
                "gen": sav.gen, "game": sav.game, "hack": guess_hack(path, sav),
                "trainer": sav.trainer, "tid": sav.tid, "sid": sav.sid,
                "playtime": sav.playtime, "badges": sav.badges,
                "box_names": sav.box_names, "mons": mons}
        run_id = None
        if pin == "new":
            run_id = self._create_run(snap)
            self.db["files"].setdefault(path, {})["pin"] = run_id
        elif pin in self.db["runs"] and (self.db["runs"][pin]["game"], self.db["runs"][pin]["tid"]) == \
                (snap["game"], snap["tid"]) and not self._conflicts(snap, None, self._run_union(pin)):
            run_id = pin
        if run_id is None:
            run_id = self._assign_run(snap)
        snap["run"] = run_id
        snaps[sig] = snap
        run = self.db["runs"][run_id]
        seen = run.setdefault("seen", {})
        for m in mons:
            if m["key"] not in seen or sav.playtime < seen[m["key"]]:
                seen[m["key"]] = sav.playtime
        if snap["hack"] and run.get("hack") in (None, "", "HeartGold", "SoulSilver", "Platinum") \
                and snap["hack"] not in ("HeartGold", "SoulSilver", "Platinum"):
            run["hack"] = snap["hack"]
        run["updated"] = time.time()
        self._prune(run_id)
        return run_id

    @staticmethod
    def _loc_sets(snap):
        out = {}
        for m in snap["mons"]:
            if m["is_egg"]:
                continue
            out.setdefault(_loc_key(m, snap["gen"]), set()).add(m["key"])
        return out

    def _conflicts(self, a, b, lb=None) -> bool:
        """Different runs if routes mostly gave different Pokémon.

        Restarts usually load the same base save (same TID, same starter/gifts), so a
        handful of matching routes is normal across runs; one-off mismatches happen
        within a run (release + recatch), so we compare matches against conflicts.
        """
        la = self._loc_sets(a)
        lb = lb if lb is not None else self._loc_sets(b)
        match = conf = 0
        for loc, ka in la.items():
            kb = lb.get(loc)
            if kb:
                if ka & kb:
                    match += 1
                else:
                    conf += 1
        if conf == 0:
            return False
        return not (match >= 4 and match >= 3 * conf)

    def _assign_run(self, snap) -> str:
        keys = {m["key"] for m in snap["mons"]}
        best, best_score = None, -1
        for run_id, run in self.db["runs"].items():
            if (run["game"], run["tid"], run["sid"]) != (snap["game"], snap["tid"], snap["sid"]):
                continue
            if self._conflicts(snap, None, self._run_union(run_id)):
                continue
            overlap = len(keys & set(run.get("seen", {})))
            score = (overlap, run.get("updated", 0))
            if best is None or score > best_score:
                best, best_score = run_id, score
        if best:
            return best
        return self._create_run(snap)

    def _run_union(self, run_id):
        union = {}
        for s in self.db["snapshots"].values():
            if s["run"] == run_id:
                for loc, ks in self._loc_sets(s).items():
                    union.setdefault(loc, set()).update(ks)
        return union

    def _create_run(self, snap) -> str:
        run_id = hashlib.sha1(f"{snap['tid']}-{snap['sid']}-{snap['id']}-{time.time()}".encode()).hexdigest()[:10]
        self.db["runs"][run_id] = {"id": run_id, "game": snap["game"], "gen": snap["gen"],
                                   "hack": snap["hack"], "tid": snap["tid"], "sid": snap["sid"],
                                   "trainer": snap["trainer"], "name": "", "created": time.time(),
                                   "updated": time.time(), "hidden": False, "seen": {},
                                   "overrides": {}, "primary": {}, "manual": []}
        return run_id

    def _prune(self, run_id):
        """Drop snapshots fully contained in a later snapshot of the same run (keeps db small)."""
        rs = sorted((s for s in self.db["snapshots"].values() if s["run"] == run_id),
                    key=lambda s: s["playtime"])
        later = set()
        for i, s in enumerate(reversed(rs)):
            keys = {m["key"] for m in s["mons"]}
            if 0 < i < len(rs) - 1 and keys <= later:
                del self.db["snapshots"][s["id"]]
            later |= keys

    def ingest_many(self, paths, force: bool = False) -> int:
        """Parse many files, then add them oldest-playtime first so runs cluster cleanly."""
        parsed, dirty = [], False
        for p in paths:
            p = os.path.abspath(p)
            try:
                st = os.stat(p)
                rec = self.db["files"].get(p)
                if not force and rec and rec.get("mtime") == st.st_mtime and rec.get("size") == st.st_size:
                    continue
                with open(p, "rb") as fh:
                    digest = hashlib.sha1(fh.read()).hexdigest()
                if rec and rec.get("sha") == digest and rec.get("size") == st.st_size:
                    if rec.get("mtime") != st.st_mtime:  # touched but identical: just note the new mtime
                        rec["mtime"] = st.st_mtime
                    continue
                sav = load_save(p)
            except Exception:
                continue
            if sav is None:
                self._set_file(p, st, None)
                self.db["files"][p]["sha"] = digest
                dirty = True
                continue
            parsed.append((sav.playtime, p, st, sav, digest))
        parsed.sort(key=lambda t: t[0])
        with self.lock:
            for _, p, st, sav, digest in parsed:
                rid = self._add_snapshot(p, st.st_mtime, sav)
                self._set_file(p, st, rid)
                self.db["files"][p]["sha"] = digest
            if parsed or dirty:
                self.save()
        return len(parsed)

    # ------------------------------------------------------------ new run
    def new_run_plan(self, run_id):
        with self.lock:
            v = self.run_view(run_id, light=True)
        if not v or not v["live_file"]:
            return {"error": "Only the current run (the save next to the ROM) can be restarted."}
        return newrun.plan(v["live_file"], v["attempt"])

    def new_run(self, run_id):
        p = self.new_run_plan(run_id)
        if "error" in p:
            return p
        with self.lock:
            newrun.execute(p)
            rec = self.db["files"].setdefault(p["live"], {})
            rec.update({"mtime": 0, "size": 0, "run": None})
            if p["start"]:
                rec["pin"] = "new"  # the restored start save begins a brand-new run
            else:
                rec.pop("pin", None)  # a new game gets a new Trainer ID -> new run anyway
            self.save()
        if p["start"]:
            self.ingest_file(p["live"], force=True)
        self.ingest_many([p["archive"]])
        with self.lock:
            self.save()
        return p

    # ------------------------------------------------------------ edits
    def set_live(self, run_id, party, playtime, boxes=None, progress=None):
        """Record the party (and PC, when readable) from emulator RAM; bump rev only on visible changes."""
        with self.lock:
            old = self.live.get(run_id)
            sig = [(m["key"], m["level"], m["hp"], m["max_hp"], m["species"], m["moves"], m["item"]) for m in party]
            sig += [(m["key"], m["box"], m["slot"], m["level"], m["species"]) for m in boxes or []]
            sig.append(json.dumps(progress, sort_keys=True))
            changed = not old or old["sig"] != sig or time.time() - old["time"] > LIVE_TTL
            self.live[run_id] = {"party": party, "boxes": boxes, "progress": progress, "playtime": playtime,
                                 "time": time.time(), "sig": sig}
            if changed:
                self.rev += 1
                # remember every Pokémon seen in the running game, so one caught and released (or
                # traded away) between saves still counts as that area's encounter
                run = self.db["runs"].get(run_id)
                if run is not None:
                    seen = run.setdefault("live_mons", {})
                    new = [m for m in [*party, *(boxes or [])] if m["key"] not in seen and not m.get("is_egg")]
                    for m in new:
                        seen[m["key"]] = m
                    if new:
                        self.save()

    def live_targets(self):
        """(run id, gen, live save path) for every current run."""
        out = []
        for p, rec in self.db["files"].items():
            rid = rec.get("run")
            if rid in self.db["runs"] and os.path.exists(p) and is_live_save(p):
                out.append((rid, self.db["runs"][rid]["gen"], p))
        return out

    def set_override(self, run_id, mon_key, status):
        with self.lock:
            ov = self.db["runs"][run_id]["overrides"]
            if status in (None, "", "auto"):
                ov.pop(mon_key, None)
            else:
                ov[mon_key] = status
            self.save()

    def set_primary(self, run_id, loc, mon_key):
        with self.lock:
            self.db["runs"][run_id]["primary"][loc] = mon_key
            self.save()

    def add_manual(self, run_id, loc, status, note=""):
        with self.lock:
            run = self.db["runs"][run_id]
            latest = self._latest(run_id)
            run["manual"].append({"id": hashlib.sha1(f"{loc}{time.time()}".encode()).hexdigest()[:8],
                                  "loc": loc, "status": status, "note": note,
                                  "playtime": latest["playtime"] if latest else 0})
            self.save()

    def remove_manual(self, run_id, mid):
        with self.lock:
            run = self.db["runs"][run_id]
            run["manual"] = [m for m in run["manual"] if m["id"] != mid]
            self.save()

    def update_run(self, run_id, **fields):
        with self.lock:
            run = self.db["runs"][run_id]
            for k in ("name", "hack", "hidden", "hack_id", "badges_override", "caps_beaten"):
                if k in fields:
                    run[k] = fields[k]
            self.save()

    # ------------------------------------------------------------ views
    def _latest(self, run_id):
        rs = [s for s in self.db["snapshots"].values() if s["run"] == run_id]
        return max(rs, key=lambda s: (s["playtime"], s["mtime"])) if rs else None

    def summary(self):
        with self.lock:
            out = []
            for run in self.db["runs"].values():
                v = self.run_view(run["id"], light=True)
                if v:
                    out.append(v)
            out.sort(key=lambda r: (r["active"], r["won"], r["last_played"]), reverse=True)
            return out

    def _rom_path(self, run_id):
        """The ROM next to this run's live save, if any."""
        for p, rec in self.db["files"].items():
            if rec.get("run") == run_id and is_live_save(p):
                d = os.path.dirname(p)
                try:
                    roms = [f for f in os.listdir(d) if f.lower().endswith(".nds")]
                except OSError:
                    continue
                if roms:
                    stem = os.path.splitext(os.path.basename(p))[0].lower()
                    roms.sort(key=lambda f: os.path.splitext(f)[0].lower() != stem)
                    return os.path.join(d, roms[0])
        return None

    def _dex(self, run_id):
        """Hack dex, corrected with the ROM's own types/stats/moves when the ROM is available."""
        run = self.db["runs"][run_id]
        dx = dex.get(run.get("hack_id") or gamedata.HACK_IDS.get(run["hack"]), run["game"])
        rp = self._rom_path(run_id)
        if not dx or not rp:
            return dx
        rom = romdata.load(rp)
        return dex.with_rom(dx, rom, f"{dx.get('source')}|{rp}|{os.path.getmtime(rp)}")

    def _progress(self, run_id, latest_path=None):
        """{badges, beaten trainer ids} from the running game, else from the newest save on disk."""
        live = self.live.get(run_id)
        if live and live.get("progress") and time.time() - live["time"] < LIVE_TTL:
            return live["progress"]
        if not latest_path or not os.path.exists(latest_path):
            return None
        key = (latest_path, os.path.getmtime(latest_path))
        if self._prog_cache.get(run_id, (None,))[0] != key:
            try:
                with open(latest_path, "rb") as f:
                    prog = g4_progress(f.read()[:0x80000])
            except Exception:
                prog = None
            self._prog_cache[run_id] = (key, prog)
        return self._prog_cache[run_id][1]

    def trainers(self, run_id, lo=0, hi=999, query="", cap_index=None, loc=None):
        """Every trainer whose strongest mon is in (lo, hi], or matching a search, with battle details."""
        run = self.db["runs"].get(run_id)
        if not run:
            return []
        dx = self._dex(run_id)
        if not dx:
            return []
        snaps = [s for s in self.db["snapshots"].values() if s["run"] == run_id]
        latest = max(snaps, key=lambda s: (s["playtime"], s["mtime"])) if snaps else None
        prog = self._progress(run_id, latest["paths"][0] if latest else None)
        beaten = set(prog["beaten"]) if prog else set()
        q = (query or "").strip().lower()
        want = (loc or "").strip().lower()
        # where each trainer stands (from the ROM's map events), in story order
        rp = self._rom_path(run_id)
        rom = romdata.load(rp) if rp else None
        tmaps, maps = (rom or {}).get("trainer_maps") or {}, (rom or {}).get("maps") or []
        names = {t["id"]: t["name"] for t in dx.get("trainers", [])}
        gym_maps = {m for tid, ms in tmaps.items() if names.get(int(tid), "").startswith("Leader") for m in ms}
        gym_maps |= {i for i, m in enumerate(maps) if len(m) > 3 and m[3] in GYM_MUSIC}
        gd = gamedata.get(run.get("hack_id") or gamedata.HACK_IDS.get(run["hack"])) or {}
        order = {}
        for i, r in enumerate(gd.get("routes", [])):
            order.setdefault(gamedata.route_loc_key(r).lower(), i)
        # story window: areas after the previous fight's location, up to this fight's location
        window, cap_level = None, None
        caps_raw = gd.get("level_caps", [])
        if cap_index is not None and 0 <= cap_index < len(caps_raw) and tmaps:
            c = caps_raw[cap_index]
            hi_o = order.get((c.get("location") or "").lower())
            prev = [order.get((p.get("location") or "").lower()) for p in caps_raw[:cap_index]]
            prev = [p for p in prev if p is not None]
            if hi_o is not None:
                lo_o = prev[-1] if prev else -1
                window = (lo_o, hi_o) if lo_o < hi_o else (hi_o - 1, hi_o)
                cap_level = c.get("level")
        out = []
        for t in dx.get("trainers", []):
            ms = tmaps.get(str(t["id"])) or []
            if ms and not t.get("loc"):
                loc = location_name(run["gen"], maps[ms[0]][1])
                t = {**t, "loc": loc + (" Gym" if ms[0] in gym_maps else "")}
            t = {**t, "gym": bool(ms) and ms[0] in gym_maps,
                 "order": order.get((t.get("loc") or "").replace(" Gym", "").lower(), 9999)}
            if want:
                if (t.get("loc") or "").replace(" Gym", "").lower() != want:
                    continue
            elif q:
                if q not in f"{t['name']} {t['loc']}".lower() and not any(q in m["species"].lower() for m in t["mons"]):
                    continue
            elif window:
                if not window[0] < t["order"] <= window[1] or t["ace"] > cap_level + 4 or t["name"].startswith("Leader"):
                    continue  # outside the story window, a later revisit, or the leader (that's the cap itself)
            elif not lo < t["ace"] <= hi:
                continue
            out.append({**t, "beaten": t["id"] in beaten, "mons": [dex.annotate_foe({**m, "id": gamedata.species_id(m["species"])}, dx)
                                      for m in t["mons"]]})
            if len(out) >= 150:
                break
        out.sort(key=lambda t: (t["order"], not t["gym"], t["ace"]))
        return out

    def run_view(self, run_id, light=False):
        run = self.db["runs"].get(run_id)
        if not run:
            return None
        rs = sorted((s for s in self.db["snapshots"].values() if s["run"] == run_id),
                    key=lambda s: (s["playtime"], s["mtime"]))
        if not rs:
            return None
        latest = rs[-1]
        if any("moves" not in m or (m["where"] == "party" and "stats" not in m) for m in latest["mons"])                 and os.path.exists(latest["paths"][0]):
            try:  # snapshot predates battle info: read it from the save on disk
                fresh = {m.key: m.to_dict() for m in load_save(latest["paths"][0]).all_mons()}
                for m in latest["mons"]:
                    if m["key"] in fresh:
                        m.update({k: fresh[m["key"]].get(k) for k in self.BATTLE_KEYS})
            except Exception:
                pass
        gen = run["gen"]
        mons = {}
        for s in rs:
            for m in s["mons"]:
                mons[m["key"]] = dict(m)
        for k, m in (run.get("live_mons") or {}).items():  # seen in the running game, maybe never saved
            mons.setdefault(k, dict(m))
        cur = {m["key"]: m for m in latest["mons"]}
        live = self.live.get(run_id)
        is_live = bool(live) and time.time() - live["time"] < LIVE_TTL
        if is_live:  # party read from the running game beats the last in-game save
            lkeys = {m["key"] for m in live["party"]}
            cur = {}
            for m in live.get("boxes") or []:  # PC read live too: it replaces the saved boxes outright
                cur[m["key"]] = m
                mons.setdefault(m["key"], dict(m))
            for m in latest["mons"] if live.get("boxes") is None else []:
                if m["key"] in lkeys:
                    continue
                if m["where"] == "party":  # left the party since the last save -> must be in the PC
                    m = dict(m, where="box", box=None, slot=None, box_name="PC (since last save)")
                cur[m["key"]] = m
            for m in live["party"]:
                cur[m["key"]] = m
                mons.setdefault(m["key"], dict(m))
        seen = run.get("seen", {})
        grave_box = int(self.db["settings"].get("grave_box", 18)) - 1
        if gen == 3:
            grave_box = min(grave_box, len(latest["box_names"]) - 1)
        for k, m in mons.items():
            c = cur.get(k)
            if c:
                m.update(c)
                if c["where"] == "party":
                    auto = "dead" if c["hp"] == 0 else "team"
                else:
                    in_grave = c.get("box") == grave_box or GRAVE_RE.search(c.get("box_name") or "")
                    auto = "dead" if in_grave else "boxed"
            else:
                auto = "gone"
                m["where"] = "gone"
            m["auto"] = auto
            m["status"] = run["overrides"].get(k, auto)
            m["first_seen"] = seen.get(k, live["playtime"] if is_live else 0)
            m["loc"] = _loc_key(m, gen)
            m["is_trade"] = bool(m["ot_name"]) and m["ot_name"] != run["trainer"]
        # encounters: one primary mon per location
        groups = {}
        for m in mons.values():
            if m["is_egg"] or m["status"] == "ignored":
                continue
            groups.setdefault(m["loc"], []).append(m)
        encounters = []
        for loc, ms in groups.items():
            ms.sort(key=lambda m: (m["first_seen"], m["met_date"], m["box"] if m["box"] is not None else -1,
                                   m["slot"] or 0))
            prim_key = run["primary"].get(loc)
            prim = next((m for m in ms if m["key"] == prim_key), ms[0])
            encounters.append({"loc": loc, "mon": prim, "extras": [m for m in ms if m is not prim],
                               "order": prim["first_seen"], "manual": None,
                               "status": _enc_status(prim["status"])})
        for man in run["manual"]:
            encounters.append({"loc": man["loc"], "mon": None, "extras": [], "order": man["playtime"],
                               "manual": man, "status": man["status"]})
        encounters.sort(key=lambda e: e["order"])
        # ---- per-hack data: route order, possible encounters, level caps
        hack_id = run.get("hack_id") or gamedata.HACK_IDS.get(run["hack"])
        dx = self._dex(run_id)
        gd = gamedata.get(hack_id)
        prog = self._progress(run_id, latest["paths"][0])
        save_badges = prog["badges"] if prog else latest["badges"]  # live badges when the game is running
        badges = run.get("badges_override")
        badges = save_badges if badges is None else badges
        marked = set(run.get("caps_beaten") or [])
        rows = encounters
        if gd and not light:
            by_loc = {}
            for e in encounters:
                by_loc.setdefault(e["loc"], []).append(e)
            rows, used = [], set()
            for story, r in enumerate(gd.get("routes", [])):
                key = gamedata.route_loc_key(r)
                info = {"name": r.get("name") or key, "url": r.get("url", ""), "story": story,
                        "possible": gamedata.encounters_with_ids(r)}
                if key == "Safari Zone" and run["game"] == "HGSS" and not info["possible"]:
                    info["possible"] = gamedata.safari_encounters((prog or {}).get("safari"))
                if key in by_loc and key not in used:
                    used.add(key)
                    for e in by_loc[key]:
                        rows.append({**e, **info})
                elif key not in used:
                    rows.append({"loc": key, "mon": None, "extras": [], "manual": None,
                                 "status": "none", "order": None, **info})
            rows += [e for e in encounters if e["loc"] not in used]
        if not light:
            self._mark_dupes(run_id, encounters, rows)
        here = self._here(run_id, prog, gen, rows) if not light else None
        # furthest point in the story the player has been: areas with a catch, and areas they've stood
        # in for a few seconds (a single read mid-warp can name a random map, so it has to hold)
        order = {gamedata.route_loc_key(r).lower(): i for i, r in reversed(list(enumerate(gd.get("routes", []))))} if gd else {}
        caught_at = [order.get((r.get("loc") or "").lower(), -1) for r in rows
                     if r.get("mon") and not (r.get("loc") or "").endswith("(Egg)")]
        caught_max = -1
        for o in sorted(caught_at):
            if o - caught_max > 15 and caught_max >= 0:
                break  # listed far from where it really is (gifts, Cliff Edge Gate...): not story progress
            caught_max = o
        # some places sit far from their real spot in the area list (e.g. Cliff Edge Gate, between
        # Cianwood and Route 47, is listed with the postgame): only steps a little past your catches count
        horizon = caught_max + 6
        if run.get("reached_area", -1) > horizon:
            run["reached_area"] = caught_max  # undo an earlier jump
        if here:
            seen = self._here_seen.get(run_id)
            now = time.time()
            here_o = order.get(here["loc"].lower(), -1)
            if not seen or seen[0] != here["loc"]:
                self._here_seen[run_id] = (here["loc"], now)
            elif now - seen[1] >= 8 and run.get("reached_area", -1) < here_o <= horizon:
                run["reached_area"] = here_o
                self.save()
        reached = max(run.get("reached_area", -1), caught_max)
        caps, next_cap = [], None
        if gd:
            for c in gd.get("level_caps", []):
                c = dict(c)
                c["teams"] = [{**t, "mons": [dex.annotate_foe({**m, "id": gamedata.species_id(m.get("species", ""))}, dx)
                                             for m in t.get("mons", [])]} for t in c.get("teams", [])]
                if c.get("kind") == "gym" and c.get("badge") is not None:
                    c["state"] = "beaten" if c["badge"] <= badges else "todo"
                else:  # rivals/admins don't set trainer flags: marked by hand, or worked out below
                    c["state"] = "beaten" if f"{c['name']}|{c['level']}" in marked else "todo"
                c["key"] = f"{c['name']}|{c['level']}"
                c["order"] = order.get((c.get("location") or "").lower())
                if c["order"] is None and caps:
                    c["order"] = caps[-1]["order"]  # e.g. Lyra/Ethan in the Goldenrod Tunnel: Goldenrod
                caps.append(c)
            # bosses before the last gym whose badge you have count as beaten
            last = max((i for i, c in enumerate(caps) if c.get("kind") == "gym" and c["state"] == "beaten"), default=-1)
            gate = next((i for i, c in enumerate(caps) if c.get("kind") == "gym" and c["state"] == "todo"), len(caps))
            for i, c in enumerate(caps):
                if i < last:
                    c["state"] = "beaten"
                # a rival/boss before the next gym is behind you once you're two areas past where it happens
                # (not later ones: the list isn't strictly in map order, e.g. the Kimono Girls come after Pryce)
                elif i < gate and c["state"] == "todo" and c["order"] is not None and c["order"] < reached - 1:
                    c["state"] = "beaten"
            # the next fight is the first one not yet beaten, whatever kind it is
            nxt = next((c for c in caps if c["state"] == "todo"), None)
            if nxt:
                nxt["state"] = "next"
                next_cap = {"name": nxt["name"], "level": nxt["level"], "kind": nxt.get("kind"),
                            "location": nxt.get("location"), "order": nxt.get("order")}
        alive = [e for e in encounters if e["status"] == "alive"]
        dead = [e for e in encounters if e["status"] == "dead"]
        dates = sorted(m["met_date"] for m in mons.values() if m["met_date"])
        # start date: first day with 3+ catches (the base save often carries older-dated gifts)
        from collections import Counter
        # ...and ignore Pokémon that sibling runs also have (inherited from the shared base save)
        shared = set()
        for other in self.db["runs"].values():
            if other["id"] != run_id and (other["tid"], other["sid"]) == (run["tid"], run["sid"]):
                shared |= set(other.get("seen", {}))
        per_day = Counter(m["met_date"] for m in mons.values()
                          if m["met_date"] and not m["is_egg"] and m["key"] not in shared)
        if not per_day:
            per_day = Counter(m["met_date"] for m in mons.values() if m["met_date"] and not m["is_egg"])
        busy = sorted(d for d, n in per_day.items() if n >= 3)
        played = busy or sorted(per_day)
        files = sorted({p for s in rs for p in s["paths"]})
        live_files = [p for p in files
                      if self.db["files"].get(p, {}).get("run") == run_id and os.path.exists(p)
                      and is_live_save(p)]
        won_files = [p for p in files if self.db["files"].get(p, {}).get("run") == run_id
                     and os.path.exists(p) and newrun.is_won_path(p)]
        if live_files:  # remember the attempt number so it still shows once the run is over
            run["attempt"] = newrun.attempt_number(live_files[0])
        view = {
            "id": run_id, "active": bool(live_files), "won": bool(won_files),
            "attempt": run.get("attempt"), "live_file": live_files[0] if live_files else "", "name": run["name"] or f"{run['hack']} · {run['trainer']}",
            "custom_name": run["name"], "hack": run["hack"], "game": run["game"], "gen": gen,
            "trainer": run["trainer"], "tid": run["tid"], "hidden": run.get("hidden", False),
            "badges": badges, "save_badges": save_badges, "caps_beaten": sorted(marked),
            "playtime": max(latest["playtime"], live["playtime"]) if is_live else latest["playtime"],
            "live": is_live, "save_playtime": latest["playtime"],
            "hack_id": hack_id or "", "next_cap": next_cap, "reached": reached,
            "started": played[0] if played else "", "last_date": dates[-1] if dates else "",
            "last_played": max(s["mtime"] for s in rs),
            "encounters_count": len(encounters), "alive_count": len(alive), "dead_count": len(dead),
            "snapshots": len(rs), "files": files,
            "team": sorted([m for m in mons.values() if m["where"] == "party"], key=lambda m: m["slot"]),
        }
        if not light:
            for m in view["team"]:
                dex.annotate_own(m, dx)
        if light:
            view.pop("files")
            return view
        view.update({
            "encounters": rows,
            "level_caps": caps,
            "docs": gd.get("docs", []) if gd else [],
            "hack_options": gamedata.hacks_for(run["game"]),
            "box": [e["mon"] for e in alive if e["mon"] and e["mon"]["where"] != "party"],
            "grave": [e for e in dead],
            "locations": all_locations(gen),
            "box_names": latest["box_names"],
        })
        for m in view["box"]:
            dex.annotate_own(m, dx)
        view["here"] = here
        items = _items(view.get("hack_id") or run.get("hack_id") or gamedata.HACK_IDS.get(run["hack"]))
        if items:
            view["items"] = [{**a, "order": order.get(a["at"].lower(), 10 ** 6),
                              "passed": order.get(a["at"].lower(), 10 ** 6) < reached} for a in items["areas"]]
            view["items_general"] = items.get("general", [])
            if here:
                here["items"] = [i for a in items["areas"] if a["area"].lower() == here["loc"].lower() for i in a["items"]]
        return view

    def _family(self, run_id):
        """species id -> id of the base of its evolution line, read from the ROM (empty if unknown)."""
        rp = self._rom_path(run_id)
        rom = romdata.load(rp) if rp else None
        return (rom or {}).get("family") or []

    def _mark_dupes(self, run_id, encounters, rows):
        """Dupes clause: an encounter whose evolution line you already caught doesn't count - catch again.
        Marks each such encounter with `dupe_of`, and each possible wild species you already have with `dupe`."""
        fam = self._family(run_id)
        if not fam:
            return
        root = lambda sp: fam[sp] if isinstance(sp, int) and 0 <= sp < len(fam) else sp
        first = {}
        # catch order: met date, then met level (rises through the story), then when the tracker first saw it
        when = lambda e: (e["mon"].get("met_date") or "", e["mon"].get("met_level") or 0, e["order"])
        for e in sorted((e for e in encounters if e.get("mon")), key=when):
            if e["status"] == "ignored":
                continue
            r = root(e["mon"]["species"])
            if r in first:
                prev = first[r]
                e["dupe_of"] = {"loc": prev["loc"], "species": prev["mon"]["species_name"]}
            else:
                first[r] = e
        owned = {r: e["mon"]["species_name"] for r, e in first.items()}
        for e in encounters:  # extra catches (gifts, second Pokémon from an area) are yours too
            for x in e.get("extras") or []:
                owned.setdefault(root(x["species"]), x["species_name"])
        for row in rows:
            for p in row.get("possible") or []:
                for s in p["species"]:
                    if s.get("id") and root(s["id"]) in owned:
                        s["dupe"] = owned[root(s["id"])]

    def _here(self, run_id, prog, gen, rows):
        """Where the player is standing right now, and that area's encounters."""
        if not prog or prog.get("map") is None:
            return None
        rp = self._rom_path(run_id)
        rom = romdata.load(rp) if rp else None
        maps = (rom or {}).get("maps") or []
        if not 0 <= prog["map"] < len(maps):
            return None
        wild, loc = maps[prog["map"]][:2]
        name = location_name(gen, loc)
        return {"map": prog["map"], "loc": name, "wild": wild != 0xFF,
                "rows": [r for r in rows if r.get("loc") == name]}


ITEM_FILES = {"sacred_gold": "sgss", "storm_silver": "sgss", "blaze_black_volt_white": "bbvw",
              "renegade_platinum": "rp", "blaze_black2_volt_white2": "bb2", "blaze_black2_volt_white2_redux": "bb2redux"}
_item_cache = {}


def _items(hack_id):
    """Where to pick up the important items (TMs, evolution items, HMs/key items) for a hack."""
    name = ITEM_FILES.get(hack_id or "")
    if not name:
        return None
    if name not in _item_cache:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "items", name + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                _item_cache[name] = json.load(f)
        except OSError:
            _item_cache[name] = None
    return _item_cache[name]


def is_live_save(path: str) -> bool:
    """A save is the 'live' one if it sits next to a ROM (.nds) - that's what the emulator writes."""
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    if any(os.path.exists(os.path.join(folder, stem + ext)) for ext in (".nds", ".gba")):
        return True
    try:
        return any(f.lower().endswith((".nds", ".gba")) for f in os.listdir(folder))
    except OSError:
        return False


def _enc_status(s):
    return {"team": "alive", "boxed": "alive", "alive": "alive", "dead": "dead",
            "gone": "dead"}.get(s, s)


def _loc_key(m, gen) -> str:
    if m.get("egg_location"):
        return f"{location_name(gen, m['egg_location'])} (Egg)"
    return m["met_location_name"]
