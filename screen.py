"""Work out where every civ emblem is, in the game's score or in Capture Age.

locate()  searches a picture; follow() rechecks only the places found before; to_state() is what the overlay reads.
Positions in the state are shares of the picture.
"""
from collections import Counter

from aoe_paths import civ_list, emblem_sets, standard_emblems
from find_emblems import THRESHOLD, find, still_there

TOP = (0.0, 0.0, 1.0, 0.10)     # Capture Age's player bar: left, top, right, bottom
SIDE = (0.85, 0.40, 1.0, 0.90)  # the emblems of the score list, in the game and in Capture Age
KNOWN = 0.75                    # score that is enough where a certain civ is expected: defeated rows are faded
STRONG = 0.92                   # average score at which a header needs no second opinion from the score list
# Emblem widths at the default interface scale, as shares of the picture height.
TEAM_BAR, DUEL_BAR, CA_SCORE, GAME_SCORE = 40 / 1437, 53 / 1437, 40 / 1437, 33 / 1437


def _search(image, files, region, usual, line, any_scale=False, threshold=THRESHOLD):
    w, h = image.size
    box = tuple(round(v * s) for v, s in zip(region, (w, h, w, h)))
    near = round(usual * h)
    sizes = range(max(14, near // 2), near * 2, 3) if any_scale else (near - 2, near, near + 2)
    hits = find(image, files, box, sizes=sizes, line=line, struck=line == "x", threshold=threshold)
    hits = sorted(sorted(hits, key=lambda k: -k["score"])[:8], key=lambda k: k["x" if line == "y" else "y"])  # 8 players at most
    return hits if len(hits) > 1 else []


def _gaps(hits, axis):
    return [(b[axis] - a[axis]) / a["size"] for a, b in zip(hits, hits[1:])]


def _civs(hits):
    return Counter(k["civ"] for k in hits)


def _is_score(hits, width):
    """Menus show emblems too. In a score list they touch, near the right edge; teams may stand a little apart."""
    gaps = _gaps(hits, "y")
    return bool(gaps) and hits[0]["x"] + hits[0]["size"] > 0.9 * width and 0.9 <= min(gaps) <= 1.7 \
        and max(gaps) <= 2.5 and sum(g > 1.7 for g in gaps) <= 1


def _is_duel(hits, width):
    """Capture Age's 1v1 header: two emblems at the same distance from the middle."""
    return len(hits) == 2 and abs(hits[0]["x"] + hits[1]["x"] + hits[0]["size"] - width) < 0.02 * width


def _is_bar(hits, width):
    """Capture Age's team header: equal cells for any team sizes, with one wide gap between the teams."""
    if len(hits) < 3:
        return _is_duel(hits, width)
    gaps = _gaps(hits, "x")
    cells = [g / min(gaps) for g in gaps]
    return min(gaps) > 2 and sum(c > 3.2 or abs(c - round(c)) > 0.1 for c in cells) <= 1


def _strength(hits):
    return sum(k["score"] for k in hits) / len(hits) if hits else 0


def _capture_age(image, files, sure, any_scale):
    """sure: the picture is known to be Capture Age, so a score list without the header counts too."""
    w, h = image.size
    bars = []
    for usual in ((TEAM_BAR,) if any_scale else (TEAM_BAR, DUEL_BAR)):
        bars.append(_search(image, files, TOP, usual, "y", any_scale))
        if _is_bar(bars[-1], w) and _strength(bars[-1]) >= STRONG:
            break
    for bar in sorted(bars, key=lambda b: (_is_bar(b, w), _strength(b)), reverse=True):
        if not _is_bar(bar, w):
            continue
        some = {c: files[c] for c in _civs(bar)}
        scale = bar[0]["size"] / h / (DUEL_BAR if _is_duel(bar, w) else TEAM_BAR)
        score = _search(image, some, SIDE, CA_SCORE * scale, "x", threshold=KNOWN)
        if not _is_score(score, w):
            score = []
        if _strength(bar) >= STRONG or _civs(score) == _civs(bar):
            return {"source": "captureage", "files": some, "lists": {"bar": bar, "score": score}}
    if not sure:
        return None
    score = _search(image, files, SIDE, CA_SCORE, "x")
    bar = next((b for b in bars if b and _civs(b) == _civs(score)), [])  # an unfamiliar header with the same civs
    if bar or _is_score(score, w):
        return {"source": "captureage", "files": files, "lists": {"bar": bar, "score": score}}
    return None


def locate(image, source=None, civs=None, any_scale=False):
    """{source, files, lists: {"bar": hits, "score": hits}} or None. Leave source or civs out when unknown."""
    def only(files):
        return {c: p for c, p in files.items() if civs is None or c in civs}

    if source != "game":
        found = _capture_age(image, only(standard_emblems()), source == "captureage", any_scale)
        if found or source:
            return found
    for art in emblem_sets():
        files = only(art)
        score = _search(image, files, SIDE, GAME_SCORE, "x", any_scale)
        if _is_score(score, image.width):
            return {"source": "game", "files": files, "lists": {"bar": [], "score": score}}
    return None


def _unmoved(image, hits, files, struck):
    """True if every emblem is where it was. Some look alike with a line through them, so it has to beat the others too."""
    for k in hits:
        score, contrast = still_there(image, k, files[k["civ"]], struck)
        if score < THRESHOLD or contrast <= 0.65 or \
                any(still_there(image, k, files[c], struck)[0] >= score for c in _civs(hits) if c != k["civ"]):
            return False
    return True


def follow(image, found):
    """Look again only along the known row and column. None when most emblems are gone.

    A few may be covered or unreadable: those keep their place, and "whole" is False. In the score, where players swap
    places, an unreadable row is only shown when a single civ is left for it or it is the civ that was there.
    """
    if all(_unmoved(image, hits, found["files"], name == "score") for name, hits in found["lists"].items()):
        return {**found, "lists": {name: [{**k, "sure": True} for k in hits] for name, hits in found["lists"].items()}, "whole": True}
    lists, seen, total = {}, 0, 0
    w, h, pad = image.width, image.height, 5
    for name, hits in found["lists"].items():
        lists[name] = []
        if not hits:
            continue
        axis = "x" if name == "bar" else "y"
        size, x, y = hits[0]["size"], hits[0]["x"], hits[0]["y"]
        box = (0, max(0, int(y) - pad), w, int(y + size) + pad) if name == "bar" else \
            (int(x) - pad, int(SIDE[1] * h), min(w, int(x + size) + pad), int(SIDE[3] * h))
        files = found["files"] if len(found["files"]) <= 8 else {c: found["files"][c] for c in _civs(hits)}
        now = find(image, files, box, sizes=(round(size),), line="y" if name == "bar" else "x", workers=1,
                   threshold=KNOWN, contrast=0.5, struck=name == "score")
        now = [n for n in now if n["score"] >= THRESHOLD and n["contrast"] > 0.65
               or any(abs(k[axis] - n[axis]) <= size / 2 for k in hits)]
        seen, total = seen + len(now), total + len(hits)
        empty = [k for k in hits if all(abs(k[axis] - n[axis]) > size / 2 for n in now)]
        left = list((_civs(hits) - _civs(now)).elements())
        for k in empty[:len(left)] if name == "score" else empty:
            if name == "score":
                sure = len(left) == 1 or k["civ"] in left
                civ = k["civ"] if k["civ"] in left else left[0]
                left.remove(civ)
                k = {**k, "civ": civ, "sure": sure}
            now.append(k)
        lists[name] = sorted(now, key=lambda k: k[axis])
    if seen < max(2, total / 2):
        return None
    return {**found, "lists": lists, "whole": seen >= total}


def count(found):
    return sum(len(hits) for hits in found["lists"].values()) if found else 0


def agree(found):
    """False when Capture Age's header and score list show different civs: something covers one of them."""
    return found["source"] == "game" or _civs(found["lists"]["bar"]) == _civs(found["lists"]["score"])


def to_state(found, size):
    if not found:
        return {"source": "game", "players": []}
    w, h = size
    tree = {c["internal_name"]: c["tech_tree_name"] for c in civ_list()}
    bar = "duel" if _is_duel(found["lists"]["bar"], w) else "bar"
    return {"source": found["source"], "players": [
        {"civ": tree[k["civ"]], "at": bar if at == "bar" else "score", "x": round(k["x"] / w, 4), "y": round(k["y"] / h, 4),
         "w": round(k["size"] / w, 4), "h": round(k["size"] / h, 4)}
        for at, hits in found["lists"].items() for k in hits if k.get("sure", True)]}


def read_screen(image, civs=None):
    """State for a single picture, trying unusual interface sizes only if the usual one finds nothing."""
    found = locate(image, civs=civs) or locate(image, civs=civs, any_scale=True)
    return to_state(found, image.size)
