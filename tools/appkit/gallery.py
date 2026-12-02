"""Draw the kit's look on a few sample screens: the smooth typeface at several sizes, the colours and the shapes.

Usage:  python3 tools/appkit/gallery.py OUT_DIR      (writes gallery_1.png ... and gallery.png, all side by side)
Use it when changing glyphs or shapes in parts/head.py: look at the result before touching every page.
"""
import math, os, struct, sys, threading, json, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sheet

def kit():
    ns = {"__file__": os.path.join(HERE, "gallery.py"), "__name__": "kit"}
    src = open(os.path.join(HERE, "parts", "head.py"), encoding="utf-8").read().replace("@APP@", "gallery")
    exec("import json, math, os, struct, threading, zlib\n" + src, ns)
    return ns

def screens(k):
    C, out = k["Canvas"], []
    cv = C()                                                  # numerals at the sizes pages use
    k["draw_smooth"](cv, "0123456789", k["L"], 2, 12, k["LABEL"])
    k["draw_smooth"](cv, "14:32", k["L"], 20, 30, k["LABEL"], 0.17)
    k["draw_smooth"](cv, "23°", k["L"] + 2, 56, 22, k["SYS_ORANGE"])
    k["draw_smooth"](cv, "-7.5%", k["L"] + 52, 60, 16, k["SYS_RED"])
    out.append(cv)
    cv = C()                                                  # the alphabet
    k["draw_smooth"](cv, "ABCDEFGHIJ", k["L"], 2, 11, k["LABEL"])
    k["draw_smooth"](cv, "KLMNOPQRS", k["L"], 17, 11, k["LABEL"])
    k["draw_smooth"](cv, "TUVWXYZ", k["L"], 32, 11, k["LABEL"])
    k["draw_smooth"](cv, ":.,-+/%'!?()$&#=<>", k["L"], 47, 11, k["LABEL2"])
    k["draw_smooth"](cv, "WEDNESDAY", k["L"], 64, 16, k["SYS_PINK"], 0.17)
    out.append(cv)
    cv = C()                                                  # small sizes and weights
    for i, (size, wt) in enumerate(((9, 0.14), (10, 0.15), (12, 0.12), (12, 0.19), (14, 0.15))):
        k["draw_smooth"](cv, "NEW YORK 07:32", k["L"], 2 + i * 16, size, k["LABEL"], wt)
    out.append(cv)
    cv = C()                                                  # shapes
    k["header"](cv, "ACTIVITY", k["SYS_GREEN"], "14:32")
    for i, (col, frac) in enumerate(((k["SYS_PINK"], 0.82), (k["SYS_GREEN"], 0.55), (k["SYS_CYAN"], 0.30))):
        cv.ring(48, 46, 28 - i * 8, 6, tuple(v // 5 for v in col))
        cv.ring(48, 46, 28 - i * 8, 6, col, frac)
    k["bar"](cv, 86, 20, 50, 6, 0.7, k["SYS_BLUE"])
    k["bar"](cv, 86, 32, 50, 6, 0.25, k["SYS_ORANGE"])
    k["bar"](cv, 86, 44, 50, 6, 1.0, k["SYS_GREEN"])
    cv.rrect(86, 56, 50, 18, 5, k["GRAY5"])
    k["draw_smooth"](cv, "CARD", 93, 60, 10, k["LABEL"])
    k["footer"](cv, "F9 NEXT  F10 MODE")
    out.append(cv)
    cv = C()                                                  # colours, outline, line chart
    names = ["SYS_RED", "SYS_ORANGE", "SYS_YELLOW", "SYS_GREEN", "SYS_MINT", "SYS_TEAL", "SYS_CYAN", "SYS_BLUE", "SYS_INDIGO",
             "SYS_PURPLE", "SYS_PINK"]
    for i, n in enumerate(names):
        cv.dot(k["L"] + 5 + i * 10.4, 8, 4.4, k[n])
    for i in range(6):
        cv.rrect(k["L"] + i * 19, 18, 17, 10, 3, k["GRAY%d" % (i + 1)])
    cv.rframe(k["L"], 34, 56, 20, 6, k["SYS_BLUE"], 1.5)
    k["draw_text"](cv, "OUTLINE", k["L"] + 8, 41, 1, k["SYS_BLUE"])
    pts = [(k["L"] + 60 + i * 3, 46 - 9 * math.sin(i / 2.3) - i * 0.3) for i in range(19)]
    cv.polyline(pts, 1.6, k["SYS_GREEN"])
    k["draw_text"](cv, "SMALL LABELS STAY", k["L"], 62, 1, k["LABEL2"])
    k["draw_text"](cv, "IN THE PIXEL FONT", k["L"], 72, 1, k["LABEL3"])
    out.append(cv)
    return out

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(out, exist_ok=True)
    files = []
    for i, cv in enumerate(screens(kit()), 1):
        files.append(os.path.join(out, "gallery_%d.png" % i))
        cv.save_png(files[-1])
    sheet.write_sheet(os.path.join(out, "gallery.png"), files[:3])
    sheet.write_sheet(os.path.join(out, "gallery_b.png"), files[3:])
    print("wrote", os.path.join(out, "gallery.png"), "and gallery_b.png")

if __name__ == "__main__":
    main()
