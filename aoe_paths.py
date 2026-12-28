"""Shared paths and game lookups for the Twitch tech tree overlay.

The game and the player profile are looked up, so this runs on any PC with the Steam version.
Set AOE2_GAME or AOE2_PROFILE to point somewhere else.
"""
import json
import os
import re
import winreg
from pathlib import Path


def _find_game():
    if os.environ.get("AOE2_GAME"):
        return Path(os.environ["AOE2_GAME"])
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
        steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    listing = (steam / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8")
    libraries = [steam] + [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', listing)]
    for library in libraries:
        game = library / "steamapps/common/AoE2DE"
        if (game / "AoE2DE_s.exe").is_file():
            return game
    raise SystemExit("AoE2 DE wasn't found in any Steam library. Set AOE2_GAME to its folder.")


def _find_profile():
    if os.environ.get("AOE2_PROFILE"):
        return Path(os.environ["AOE2_PROFILE"])
    root = Path.home() / "Games/Age of Empires 2 DE"
    used = [p for p in root.glob("[0-9]*") if len(p.name) > 5 and (p / "savegame").is_dir()]
    if not used:
        raise SystemExit(f"No player profile in {root}. Set AOE2_PROFILE to its folder.")
    return max(used, key=lambda p: (p / "savegame").stat().st_mtime)


GAME, PROFILE = _find_game(), _find_profile()
DAT = GAME / "resources/_common/dat"
TEXTURES = GAME / "widgetui/textures"


def civ_list():
    d = json.loads((DAT / "civilizations.json").read_text(encoding="utf-8-sig"))
    return d["civilization_list"] if "civilization_list" in d else d


def emblem_sets():
    """Emblem art to look for, likeliest first: what the game shows now, the standard set, other installed mods.

    Each is internal_name -> PNG. Capture Age always draws the standard set.
    """
    status = PROFILE / "mods/mod-status.json"
    mods = json.loads(status.read_text(encoding="utf-8-sig"))["Mods"] if status.exists() else []
    folder = {True: [], False: []}
    for m in sorted(mods, key=lambda m: m["Priority"]):
        art = PROFILE / "mods" / m["Path"].replace("//", "/") / "widgetui/textures/menu/civs"
        if art.is_dir():
            folder[m["Enabled"]].append(art)
    standard = TEXTURES / "menu/civs"
    sets = []
    for roots in [folder[True] + [standard], [standard]] + [[r, standard] for r in folder[False]]:
        files = {}
        for c in civ_list():
            name = Path(c.get("emblem_image_path") or "").name
            hit = next((r / name for r in roots if name and (r / name).is_file()), None)
            if hit:
                files[c["internal_name"]] = hit
        if files not in sets:
            sets.append(files)
    return sets


def standard_emblems():
    return next(s for s in emblem_sets() if all(TEXTURES in p.parents for p in s.values()))
