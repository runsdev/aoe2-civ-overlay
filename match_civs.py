"""Read player names, colours, teams and civs from an .aoe2record header.

    python -X utf8 match_civs.py [file.aoe2record]     (default: newest replay)
"""
import re
import struct
import sys
import zlib
from pathlib import Path

from aoe_paths import PROFILE, civ_list

# colour i32, one byte, team twice, data checksum (4 bytes, zero in single player), version byte.
# The lookahead lets candidates overlap; read_players() keeps the ones whose strings parse.
PLAYER = re.compile(rb"(?s)(?=([\x00-\x07]\x00\x00\x00).([\x01-\x09])\2(....)(.))")
BLOCK = 12


def latest_replay():
    files = [p for p in (PROFILE / "savegame").glob("*.aoe2record")]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def header(path):
    with open(path, "rb") as f:
        size = struct.unpack("<I", f.read(4))[0]
        f.read(4)
        return zlib.decompress(f.read(size - 8), -15)


def _string(d, p):
    if d[p:p + 2] != b"\x60\x0a":
        raise ValueError
    n = struct.unpack_from("<H", d, p + 2)[0]
    if n > 200:
        raise ValueError
    return d[p + 4:p + 4 + n].decode("utf-8"), p + 4 + n


def read_players(path):
    d, civs, players = header(path)[:20000], civ_list(), []
    for m in PLAYER.finditer(d):
        try:
            _, civ, pool = struct.unpack_from("<III", d, m.start() + BLOCK)
            if civ >= len(civs) or pool > 200:
                continue
            p = m.start() + BLOCK + 12 + 4 * pool
            _, p = _string(d, p)
            _, p = _string(d, p + 1)
            _, p = _string(d, p)
            name, p = _string(d, p)
        except (ValueError, struct.error, UnicodeDecodeError):
            continue
        players.append({"name": name, "colour": m[1][0] + 1, "team": m[2][0] - 1,
                        "civ": civs[civ]["internal_name"], "tree": civs[civ]["tech_tree_name"]})
    return players


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else latest_replay()
    print(path.name)
    for p in read_players(path):
        print(f"  team {p['team']}  colour {p['colour']}  {p['civ']:<14} {p['name']}")
