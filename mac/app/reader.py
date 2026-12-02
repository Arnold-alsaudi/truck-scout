"""Reads the truck card and the Share popup straight from the screenshot with local OCR (ocr.py) - no AI call,
a few dozen milliseconds instead of 1-5 seconds. Every function returns None when it is not sure, so the bot
falls back to the AI for that step."""
import io
import re
from collections import Counter

import ocr
import vision


def _img(jpeg):
    from PIL import Image
    return Image.open(io.BytesIO(jpeg)).convert("RGB")


def _clean_digits(t):
    return t.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1").replace("|", "1")


# ------------------------------------------------------------------ truck card

def _server(im, W, hb, lv_x):
    """Server number (#414) left of the 'Lv.' text. Read 3 ways; at least 2 must agree."""
    from PIL import ImageOps
    votes = []
    for left, thr, pad, scale in ((0.14, 130, 20, 4), (0.12, 130, 20, 3), (0.16, 110, 0, 4)):
        c = im.crop((int(lv_x - left * W), hb[1], int(lv_x - 0.003 * W), hb[3]))
        b = ImageOps.autocontrast(ImageOps.grayscale(c)).point(lambda p, t=thr: 0 if p < t else 255)
        if pad:
            b = ImageOps.expand(b, border=pad, fill=255)
        m = re.search(r"(\d{3})", _clean_digits(" ".join(t for t, _ in ocr.read(b, scale=scale))))
        if m:
            votes.append(int(m.group(1)))
    if not votes:
        return None
    value, n = Counter(votes).most_common(1)[0]
    return value if n >= 2 else None


def _arrival(im, W, H, sy):
    from PIL import Image, ImageOps
    c = im.crop((int(0.45 * W), int(sy - 0.065 * H), int(0.80 * W), int(sy - 0.020 * H)))
    g = ImageOps.autocontrast(ImageOps.grayscale(c))
    # the time digits are the only pure-white pixels here: keep just them, black on white
    variants = []
    try:
        from PIL import ImageFilter
        white = Image.new("L", c.size, 255)
        white.putdata([0 if min(p) >= 200 else 255 for p in c.convert("RGB").getdata()])
        white = white.crop((int(white.width * 0.5), 0, white.width, white.height))     # right half: the time box
        white = white.filter(ImageFilter.MedianFilter(3))                                # drop stray specks
        bbox = ImageOps.invert(white).getbbox()
        if bbox:
            digits = white.crop((max(0, bbox[0] - 2), max(0, bbox[1] - 2), bbox[2] + 2, bbox[3] + 2))
            digits = digits.resize((digits.width * 3, digits.height * 3)).filter(ImageFilter.MinFilter(3))
            variants.append(ImageOps.expand(digits, 25, 255))
    except Exception:
        pass
    for v in variants + [g.point(lambda p: 0 if p > 150 else 255), g, ImageOps.invert(g)]:
        m = re.search(r"(\d{2})\s*[:.]\s*(\d{2})\s*[:.]\s*(\d{2})", _clean_digits(" ".join(t for t, _ in ocr.read(v, scale=3))))
        if m:
            return ":".join(m.groups())
    return ""


def _fragments(im, W, H, sy):
    """S hero fragments: gold tiles (the S puzzle piece) in the reward row. Returns (tiles, total count)."""
    x0, x1 = int(0.38 * W), int(0.80 * W)
    y0, y1 = int(sy - 0.125 * H), int(sy - 0.058 * H)
    row = im.crop((x0, y0, x1, y1))
    small = row.resize((120, max(8, int(120 * row.height / row.width))))
    px = small.load()
    w, h = small.size
    gold_cols = []
    for x in range(w):
        # S tile gold/brown (r~160-210, g~120-180, b~55-125): clearly warmer than the beige card (r-b~25) and
        # the purple tiles (b>r); very light beige-orange tiles (envelopes, r>215) are not fragments
        n = sum(1 for y in range(h) if (lambda r, g, b: 145 <= r <= 215 and r > b + 50 and g > b + 20)(*px[x, y]))
        gold_cols.append(n >= h * 0.35)
    tiles, run = [], 0
    for x, on in enumerate(gold_cols + [False]):
        if on:
            run += 1
        elif run:
            if run >= w * 0.06:                       # a whole tile, not a thin orange edge
                tiles.append((x - run, x))
            run = 0
    if not tiles:
        return 0, 0
    total = 0
    from PIL import ImageOps
    for a, b in tiles:                                # the small count in the tile's bottom-right corner
        tx0 = x0 + a * row.width / w
        tx1 = x0 + b * row.width / w
        c = im.crop((int(tx0 + (tx1 - tx0) * 0.45), int(y0 + row.height * 0.55), int(tx1), int(y1)))
        g = ImageOps.autocontrast(ImageOps.grayscale(c))
        m = re.search(r"(\d+)", _clean_digits(" ".join(t for t, _ in ocr.read(ImageOps.expand(g, 10, 0), scale=4))))
        n = int(m.group(1)) if m else 1
        total += n if 1 <= n <= 50 else 1
    return len(tiles), total


def read_card(jpeg):
    """The open truck card -> {server, player, arrival, s_fragments, rank} or None if it can't be read surely."""
    from PIL import ImageOps
    share = vision.share_button(jpeg)
    if not share:
        return None
    im = _img(jpeg)
    W, H = im.size
    sy = share[1] * H / 1000
    hb = (int(0.35 * W), int(sy - 0.195 * H), int(0.85 * W), int(sy - 0.150 * H))
    header = im.crop(hb)
    lines = ocr.read(ImageOps.autocontrast(ImageOps.grayscale(header)), scale=3)
    lv = next(((t, b) for t, b in lines if re.search(r"L?[vy][._-]?\s?\d", t)), None)
    if not lv:
        return None
    text, box = lv
    lv_x = hb[0] + box[0] * header.width / 1000
    server = _server(im, W, hb, lv_x)
    if not server:
        return None
    m = re.search(r"[vy][._-]?\s?\d+\s*(.*)$", text)
    player = (m.group(1) if m else "").strip()
    player = re.sub(r"^\[?\s*([0-9A-Za-z]{2,5})\s*[\]JI1l}]\s*", r"[\1]", player)   # "[KVZlace" -> "[KVZ]ace"
    tiles, frags = _fragments(im, W, H, sy)
    return {"server": server, "player": player, "rank": "S", "s_fragments": frags,
            "arrival": _arrival(im, W, H, sy), "coords": "", "rewards": ("S fragment x%d" % frags) if frags else "",
            "_local": True}


# ------------------------------------------------------------------ Share popup

def read_popup(jpeg):
    """The open Share popup -> {"coords": "X:743 Y:954", "close_xy": [x, y]} (0-1000 of the screen) or None."""
    from PIL import ImageOps
    im = _img(jpeg)
    W, H = im.size
    top, bottom = int(0.10 * H), int(0.55 * H)
    band = im.crop((0, top, W, bottom))
    lines = ocr.read(ImageOps.autocontrast(ImageOps.grayscale(band)), scale=2)
    title = next((b for t, b in lines if t.strip().lower() == "share"), None)
    coords = ""
    for t, _ in lines:
        m = re.search(r"X\s*[:;.]?\s*(\d{1,4})\D{1,4}Y\s*[:;.]?\s*(\d{1,4})", _clean_digits(t).replace("x", "X").replace("y", "Y"))
        if m:
            coords = "X:%s Y:%s" % m.groups()
            break
    if not title or not coords:
        return None
    # the X: rightmost white mark on the title bar's row, right of the title
    ty0 = top + title[1] * band.height / 1000
    ty1 = top + title[3] * band.height / 1000
    tcx = (title[0] + title[2]) / 2 * W / 1000
    row = im.crop((int(tcx), int(ty0 - 0.01 * H), W, int(ty1 + 0.01 * H)))
    px = row.load()
    best = None
    for x in range(row.width - 1, -1, -1):
        n = sum(1 for y in range(row.height) if min(px[x, y]) >= 225)
        if n >= max(2, row.height * 0.15):
            best = x
            break
    if best is None:
        return {"coords": coords, "close_xy": []}
    # walk left over the X's width and take its middle
    left = best
    while left > 0 and sum(1 for y in range(row.height) if min(px[left - 1, y]) >= 225) >= 2:
        left -= 1
    cx = tcx + (left + best) / 2
    cy = (ty0 + ty1) / 2
    return {"coords": coords, "close_xy": [cx * 1000 / W, cy * 1000 / H]}
