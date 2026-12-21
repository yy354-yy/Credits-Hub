import sys, statistics
from collections import Counter
from PIL import Image

def scan(p):
    im = Image.open(p).convert("RGB")
    print("=" * 60)
    print("FILE:", p)
    print("size:", im.size)
    small = im.resize((max(1, im.width // 2), max(1, im.height // 2)))
    c = Counter(small.getdata())
    tot = sum(c.values())
    print("-- top 10 dominant --")
    for rgb, n in c.most_common(10):
        print("  #%02X%02X%02X  %6.2f%%" % (rgb[0], rgb[1], rgb[2], n * 100 / tot))
    px = list(small.getdata())
    r = statistics.mean(q[0] for q in px)
    g = statistics.mean(q[1] for q in px)
    b = statistics.mean(q[2] for q in px)
    print("-- mean: #%02X%02X%02X  (r%.0f g%.0f b%.0f) --" % (int(r), int(g), int(b), r, g, b))
    pts = {
        "top-left": (5, 5),
        "top-right": (im.width - 6, 5),
        "bottom-left": (5, im.height - 6),
        "bottom-right": (im.width - 6, im.height - 6),
        "center": (im.width // 2, im.height // 2),
        "left-rail": (12, im.height // 2),
    }
    print("-- samples --")
    for name, xy in pts.items():
        print("  %-13s #%02X%02X%02X" % ((name,) + im.getpixel(xy)))
    # accent hunt: most saturated colors
    sat = Counter()
    for rgb, n in c.items():
        mx, mn = max(rgb), min(rgb)
        if mx >= 90 and (mx - mn) >= 45:
            sat[rgb] += n
    print("-- saturated accents --")
    for rgb, n in sat.most_common(8):
        print("  #%02X%02X%02X  %6.2f%%" % (rgb[0], rgb[1], rgb[2], n * 100 / tot))

for p in sys.argv[1:]:
    scan(p)
