"""Find civ emblems in a screenshot region. Works with the standard emblems or any emblem mod.

find(image, files, region) -> [{"civ", "x", "y", "size", "score"}], positions in full-image pixels.

Only an emblem's solid pixels are compared, so whatever shows through its corners doesn't matter.
The game places emblems at fractional sizes and positions, so close matches are refined by half pixels.
A first pass on a half-size picture narrows down where to look.
files maps civ -> emblem PNG. Pass only the civs in the match when they are known: it is faster and
leaves less to confuse.
"""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
from PIL import Image

SIZES = tuple(range(20, 62, 2))
MARGIN = 200
THRESHOLD = 0.86
# How far under the threshold a rough match may start. In 203 real finds, down to 720p, the first look at a whole pixel was
# at most 0.10 under and the second, with sizes a pixel up and down, never was.
FIRST, SECOND = 0.20, 0.08
STRIP = (0.40, 0.62)  # height of the line through a defeated player's row, as shares of the emblem


@lru_cache(maxsize=4)
def _source(path):
    p = np.asarray(Image.open(path).convert("RGBA"), np.float32)
    side = p.shape[0]
    p = np.dstack([p[..., :3] * p[..., 3:] / 255, p[..., 3]])
    out = []
    for i in range(4):
        big = Image.new("F", (p.shape[1] + 2 * MARGIN, side + 2 * MARGIN))
        big.paste(Image.fromarray(p[..., i]), (MARGIN, MARGIN))
        out.append(big)
    return side, out


def _template(path, size, dx=0.0, dy=0.0, struck=False):
    """Emblem drawn `size` pixels wide at a sub-pixel offset: (rgb, mask of solid pixels).
    struck leaves out the strip where a defeated player's line runs."""
    side, planes = _source(path)
    n, k = int(np.ceil(size)) + 1, side / size
    box = (MARGIN - dx * k, MARGIN - dy * k, MARGIN + (n - dx) * k, MARGIN + (n - dy) * k)
    a = np.dstack([np.asarray(p.resize((n, n), Image.BILINEAR, box=box)) for p in planes])
    mask = a[..., 3] > 230
    if struck:
        mask[int(STRIP[0] * size + dy):int(np.ceil(STRIP[1] * size + dy))] = False
    return a[..., :3], mask


@lru_cache(maxsize=600)  # a dozen megabytes; following eight emblems needs about 200
def _solid(path, size, dx, dy, struck):
    """The template's solid pixels, ready to compare: (width, rows, columns, colours at mean 0 and length 1, their spread)."""
    t, m = _template(path, size, dx, dy, struck)
    rows, columns = np.nonzero(m)
    v = t[m].ravel()
    unit = v - v.mean()
    return m.shape[0], rows.astype(np.int32), columns.astype(np.int32), unit / (np.linalg.norm(unit) + 1e-6), float(v.std())


def _pixels(crop):
    """Colours around 0, which keeps the sums below exact enough in single precision."""
    return np.asarray(crop, np.float32) - 128


def _compare(rgb, spots, path, size, dx, dy, struck):
    """(scores, spreads) at several (y, x) at once: how well the emblem's pattern matches, and how strongly it shows there."""
    n, rows, columns, unit, _ = _solid(path, size, dx, dy, struck)
    h, w = rgb.shape[:2]
    scores, spreads = np.full(len(spots), -1.0), np.zeros(len(spots))
    inside = [i for i, (y, x) in enumerate(spots) if y >= 0 and x >= 0 and y + n <= h and x + n <= w]
    if not inside or len(rows) < 40:
        return scores, spreads
    starts = np.array([spots[i][0] * w + spots[i][1] for i in inside])
    v = rgb.reshape(-1, 3).take(starts[:, None] + (rows * w + columns), axis=0).reshape(len(inside), -1)
    energy = np.einsum("ij,ij->i", v, v) - v.sum(1) ** 2 / v.shape[1]
    scores[inside] = v @ unit / np.sqrt(np.maximum(energy, 1))
    spreads[inside] = np.sqrt(np.maximum(energy, 0) / v.shape[1])
    return scores, spreads


def _refine(rgb, y, x, path, size, struck, enough):
    """Best (score, x, y, size) within a pixel and a size step of a rough match, by halves. Gives up early on what can't
    reach `enough`: that is nearly all of them."""
    best = (-1.0, x, y, size)
    around = [(y + i, x + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
    if max(_compare(rgb, around, path, s, 0.0, 0.0, struck)[0].max() for s in (size - 1, size, size + 1)) < enough - SECOND:
        return best
    halves = (0.0, (-1, 0, 1)), (0.5, (-1, 0))
    for s in (size - 1, size - 0.5, size, size + 0.5, size + 1):
        for dy, down in halves:
            for dx, right in halves:
                spots = [(y + i, x + j) for i in down for j in right]
                scores, _ = _compare(rgb, spots, path, s, dx, dy, struck)
                k = int(scores.argmax())
                if scores[k] > best[0]:
                    best = (float(scores[k]), spots[k][1] + dx, spots[k][0] + dy, s)
    return best


def look_at(rgb, y, x, path, size, struck):
    """(score, contrast) of an emblem at one exact place. The contrast is how strongly it shows, as a share of its art.
    The score ignores that, so a faint round glow can score 0.95 against a plain round emblem; real ones measured 0.83
    and up, look-alikes 0.5 and down."""
    iy, ix = int(np.floor(y)), int(np.floor(x))
    scores, spreads = _compare(rgb, [(iy, ix)], path, size, x - ix, y - iy, struck)
    art = _solid(path, size, x - ix, y - iy, struck)[4]
    return float(scores[0]), float(spreads[0] / (art + 1e-6) * scores[0])


def still_there(image, hit, path, struck):
    """The same for something found before, reading only the pixels around it."""
    x, y, pad = int(hit["x"]), int(hit["y"]), int(np.ceil(hit["size"])) + 2
    return look_at(_pixels(image.crop((x, y, x + pad, y + pad)).convert("RGB")), hit["y"] - y, hit["x"] - x, path, hit["size"], struck)


def _lined_up(hits, axis):
    """Emblems of one list share an x (column) or a y (row) and a size: keep the strongest such line."""
    def line(a):
        return [b for b in hits if abs(b[axis] - a[axis]) <= 2 and abs(b["size"] - a["size"]) <= 2]
    return max((line(a) for a in hits), key=lambda c: sum(b["score"] for b in c), default=[])


def _fast(n):
    """Next length above n that the FFT handles quickly."""
    while True:
        m = n
        for p in (2, 3, 5):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def find(image, files, region=None, sizes=SIZES, threshold=THRESHOLD, workers=2, line="x", contrast=0.65, struck=False):
    """line: "x" for a column of emblems, "y" for a row, None to keep every match."""
    x0, y0, x1, y1 = region or (0, 0, image.width, image.height)
    crop = image.crop((x0, y0, x1, y1)).convert("RGB")
    rgb = _pixels(crop)
    half = 2 if min(sizes) >= 30 else 1  # smaller emblems lose too much detail
    small = _pixels(crop.reduce(half)) if half > 1 else rgb
    grey = small.mean(2)
    grey -= grey.mean()
    h, w = grey.shape
    shape = _fast(h), _fast(w)
    F, F2 = np.fft.rfft2(grey, shape), np.fft.rfft2(grey ** 2, shape)

    def scan(job):
        civ, size = job
        t, m = _template(files[civ], size / half, struck=struck)
        n, count = m.shape[0], m.sum()
        if n >= min(h, w) or count < 40:
            return []
        g = np.where(m, t.mean(2), 0.0)
        g = np.where(m, g - g[m].mean(), 0.0)
        M = np.conj(np.fft.rfft2(m.astype(np.float32), shape))
        top = np.fft.irfft2(F * np.conj(np.fft.rfft2(g / (np.linalg.norm(g) + 1e-6), shape)), shape)
        spread = np.fft.irfft2(F2 * M, shape) - np.fft.irfft2(F * M, shape) ** 2 / count
        ncc = (top / np.sqrt(np.maximum(spread, count * 9.0)))[:h - n + 1, :w - n + 1]
        out = []
        for _ in range(8):
            y, x = np.unravel_index(ncc.argmax(), ncc.shape)
            if ncc[y, x] < threshold - 0.3:
                break
            if _compare(small, [(y, x)], files[civ], size / half, 0.0, 0.0, struck)[0][0] > threshold - 0.3:
                spots = [(int(y) * half + i, int(x) * half + j) for i in range(1 - half, half) for j in range(1 - half, half)]
                scores, _ = _compare(rgb, spots, files[civ], size, 0.0, 0.0, struck)
                k = int(scores.argmax())
                if scores[k] > threshold - FIRST:
                    out.append((float(scores[k]), civ, size, *spots[k]))
            ncc[max(0, y - n // 2):y + n // 2 + 1, max(0, x - n // 2):x + n // 2 + 1] = -1
        return out

    with ThreadPoolExecutor(workers) as pool:
        rough = [r for rs in pool.map(scan, [(c, s) for c in sorted(files) for s in sizes]) for r in rs]

    # Best rough size per civ and place, then refine those.
    places = {}
    for r in sorted(rough, reverse=True):
        _, civ, size, y, x = r
        spot = next((k for k in places if k[0] == civ and abs(k[1] - y - size / 2) < size / 3
                     and abs(k[2] - x - size / 2) < size / 3), None)
        if spot is None:
            places[(civ, y + size / 2, x + size / 2)] = [r]
        elif len(places[spot]) < 3:
            places[spot].append(r)
    hits = []
    for tries in places.values():
        v, x, y, size = max(_refine(rgb, r[3], r[4], files[r[1]], r[2], struck, threshold) for r in tries)
        shown = look_at(rgb, y, x, files[tries[0][1]], size, struck)[1] if v >= threshold else 0
        if v >= threshold and shown >= contrast:
            hits.append({"civ": tries[0][1], "x": x + x0, "y": y + y0, "size": size, "score": round(v, 3), "contrast": round(shown, 2)})
    kept = []
    for k in sorted(hits, key=lambda k: -k["score"]):
        if all(max(abs(k["x"] - o["x"]), abs(k["y"] - o["y"])) > o["size"] / 2 for o in kept):
            kept.append(k)
    return sorted(_lined_up(kept, line) if line else kept, key=lambda k: (k["x"] if line == "y" else k["y"]))
