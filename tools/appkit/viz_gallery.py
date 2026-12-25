"""Draw every visual style of parts/viz.py: the "# style: name" examples of README.md, run exactly as written there.

Usage:  python3 tools/appkit/viz_gallery.py OUT_DIR [name ...]
        python3 tools/appkit/viz_gallery.py --times            (one typical call of every viz_ function, in ms)
Writes OUT_DIR/<name>.png (640x344), <name>_anim.png (8 s, animated) for the looks that move, sheet_1.png ...
(six looks each) and index.html, prints the render time of each, and fails if a look draws outside the safe area.
"""
import json, math, os, re, struct, sys, threading, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import apng
import sheet

def kit():
    ns = {"__file__": os.path.join(HERE, "viz_gallery.py"), "__name__": "kit"}
    src = "import json, math, os, struct, threading, time, zlib\n"
    for part in ("head", "viz"):
        with open(os.path.join(HERE, "parts", part + ".py"), encoding="utf-8") as f:
            src += f.read().replace("@APP@", "gallery")
    exec(compile(src, "kit", "exec"), ns)
    return ns

def examples():
    """[(name, code)] of the README's "# style:" blocks."""
    with open(os.path.join(HERE, "README.md"), encoding="utf-8") as f:
        text = f.read()
    return re.findall(r"^```python\n# style: (\w+)\n(.*?)^```", text, re.M | re.S)

def draw(ns, code, t):
    cv = ns["Canvas"]()
    exec(code, dict(ns, cv=cv, t=t))
    return cv

def outside(ns, cv):
    """Number of lit pixels in the strips beside the safe area."""
    W, H, X0, X1 = ns["W"], ns["H"], ns["X0"], ns["X1"]
    return sum(1 for y in range(H) for x in range(W) if not X0 <= x <= X1 and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]))

# one typical call of every function in viz.py; "R" repeats of the small ones are averaged
CALLS = {
    "viz_rand": "viz_rand(7, 3)", "viz_noise": "viz_noise(3.7, 2)", "viz_mix": "viz_mix(SYS_RED, SYS_BLUE, 0.4)",
    "viz_ramp": "viz_ramp((SYS_RED, SYS_GREEN, SYS_BLUE), 0.4)", "viz_clip": "viz_clip(cv)",
    "viz_vgrad": "viz_vgrad(cv, (SYS_RED, SYS_BLUE))", "viz_shade": "viz_shade(cv, 0.6)",
    "viz_poly": "viz_poly(cv, [(40, 20), (70, 30), (60, 55), (35, 45)], SYS_TEAL)",
    "viz_dash": "viz_dash(cv, 23, 40, 137, 40, LABEL2)", "viz_lcd_width": "viz_lcd_width('12:45', 34)",
    "viz_lcd": "viz_lcd(cv, '12:45', None, 24, 34)", "viz_lcd_panel": "viz_lcd_panel(cv)",
    "viz_flaps": "viz_flaps(cv, 'GATE B12', 30)", "viz_flip_card": "viz_flip_card(cv, 24, 12, 55, 58, '09', '08', 0.3)",
    "viz_flip_clock": "viz_flip_clock(cv, '10', '09', old=('10', '08'), flip=0.3)",
    "viz_neon_path": "viz_neon_path(cv, [[(30, 60), (60, 20), (90, 60), (125, 25)]], SYS_PINK)",
    "viz_neon_text": "viz_neon_text(cv, 'HELLO', 28, 26, SYS_PINK)",
    "viz_neon_frame": "viz_neon_frame(cv, 25, 5, 110, 76, SYS_PURPLE)", "viz_scanlines": "viz_scanlines(cv)",
    "viz_crt": "viz_crt(cv, ['AZOTH OS', '> STATUS', 'CPU 12% OK', 'MEM 48% OK', 'NET UP', '> _'], 1.0)",
    "viz_paper": "viz_paper(cv)", "viz_inkwash": "viz_inkwash(cv, 2.0)", "viz_seal": "viz_seal(cv, 30, 20, 'A')",
    "viz_blueprint": "viz_blueprint(cv, 2.0)", "viz_dimension": "viz_dimension(cv, 40, 119, 20, '310 MM')",
    "viz_gauge": "viz_gauge(cv, 80, 44, 38, 0.6, unit='KM/H')", "viz_radar": "viz_radar(cv, 63, 43, 39, 2.0, [(40, 0.7)])",
    "viz_rings": "viz_rings(cv, [(0.8, SYS_PINK), (0.5, SYS_GREEN), (0.6, SYS_CYAN)])",
    "viz_heatmap": "viz_heatmap(cv, [[0.5] * 7] * 16, 25, 20)",
    "viz_area": "viz_area(cv, [3, 5, 4, 8, 6, 9, 7, 10, 12, 11], 23, 38, 115, 45)",
    "viz_bars": "viz_bars(cv, [3, 5, 4, 8, 6, 9, 7], 26, 16, 108, 66, labels='MTWTFSS', mark=6)",
    "viz_donut": "viz_donut(cv, 58, 43, 35, [(46, SYS_BLUE), (28, SYS_PURPLE), (26, SYS_PINK)])",
    "viz_iso_block": "viz_iso_block(cv, 80, 70, 22, 20, SYS_TEAL)", "viz_iso": "viz_iso(cv, [[10] * 5] * 5)",
    "viz_sky": "viz_sky(cv, 17.5, 2.0)", "viz_hills": "viz_hills(cv, 2.0)", "viz_synthwave": "viz_synthwave(cv, 2.0)",
    "viz_rain": "viz_rain(cv, 2.0)", "viz_snow": "viz_snow(cv, 2.0)", "viz_stars": "viz_stars(cv, 2.0)",
    "viz_embers": "viz_embers(cv, 2.0)", "viz_confetti": "viz_confetti(cv, 2.0)", "viz_dot_width": "viz_dot_width('LINE 2')",
    "viz_dotmatrix": "viz_dotmatrix(cv, 'LINE 2', 30)", "viz_bubble": "viz_bubble(cv, 'Time for a glass of water!')",
    "viz_barcode": "viz_barcode(cv, 30, 70, 100, 8)",
    "viz_ticket": "viz_ticket(cv, 'SUMMARY', [('FOCUS', '3H'), ('WATER', '6'), ('KEYS', '8,412')], ('SCORE', '92'))",
    "viz_halftone": "viz_halftone(cv, 21, 43, 119, 43, SYS_PINK)", "viz_speedlines": "viz_speedlines(cv, 1.0)",
    "viz_slant": "viz_slant(cv, 30, 20, 60, 15, SYS_CYAN)", "viz_chevrons": "viz_chevrons(cv, 40, 70, 3, SYS_CYAN)",
    "viz_scoreboard": "viz_scoreboard(cv, ('ALPHA', 12), ('BRAVO', 9), 'MAP 2', 'MATCH POINT')",
    "viz_sprite_size": "viz_sprite_size('cat', 2)", "viz_sprite": "viz_sprite(cv, 'cat', 30, 30, shadow=True)",
}

def times():
    """{function name: milliseconds of one typical call} (best of several runs, glyphs already cached)."""
    ns = kit()
    missing = sorted(n for n in ns if n.startswith("viz_") and n not in CALLS)
    if missing:
        raise SystemExit("add a typical call to CALLS for: " + ", ".join(missing))
    out = {}
    for name, call in CALLS.items():
        code, best = compile(call, name, "eval"), 1e9
        for _ in range(5):
            env = dict(ns, cv=ns["Canvas"]())
            eval(code, env)
            start = time.perf_counter()
            eval(code, env)
            best = min(best, time.perf_counter() - start)
        out[name] = best * 1000
    return out

def main():
    if sys.argv[1:] == ["--times"]:
        for name, ms in times().items():
            print("%-16s %6.2f ms   %s" % (name, ms, "" if ms < 100 else "SLOW"))
        return
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    out, only = sys.argv[1], sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    ns = kit()
    done, bad = [], []
    for name, code in examples():
        if only and name not in only:
            continue
        compiled = compile(code, name, "exec")
        best = 1e9
        for _ in range(3):
            start = time.perf_counter()
            cv = draw(ns, compiled, 2.0)
            best = min(best, time.perf_counter() - start)
        path = os.path.join(out, name + ".png")
        cv.save_png(path)
        frames = [draw(ns, compiled, i * 0.5) for i in range(16)]
        stray = max(outside(ns, c) for c in frames + [cv])
        moves = len({bytes(c.px) for c in frames}) > 1
        if moves:
            small = []
            for c in frames:
                c.save_png(path + ".frame", 2)
                small.append(apng.read_png(path + ".frame")[2])
            os.remove(path + ".frame")
            apng.write_apng(os.path.join(out, name + "_anim.png"), 320, 172, small, 500)
        done.append((name, path, best * 1000, moves))
        if stray:
            bad.append("%s draws %d pixels outside the safe area" % (name, stray))
        print("%-11s %7.1f ms%s" % (name, best * 1000, "  animated" if moves else ""))
    if not only:
        for n in range(0, len(done), 6):
            group = [sheet.read_png(d[1]) for d in done[n:n + 6]]
            group += [(640, 344, [b"\x50\x50\x50" * 640] * 344)] * (6 - len(group))
            rows = []
            for i in range(0, 6, 2):
                rows += [group[i][2][y] + b"\x50\x50\x50" * 8 + group[i + 1][2][y] for y in range(344)]
                rows += [b"\x50\x50\x50" * 1288] * 8
            sheet.write_png(os.path.join(out, "sheet_%d.png" % (n // 6 + 1)), 1288, len(rows), rows)
        cards = "".join('<figure><img src="%s"><figcaption>%s &middot; %.0f ms</figcaption></figure>\n'
                        % (name + ("_anim.png" if moves else ".png"), name, ms) for name, _, ms, moves in done)
        with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
            f.write('<!DOCTYPE html><meta charset="utf-8"><title>viz styles</title><style>body{background:#111;color:#bbb;'
                    'font:14px sans-serif;display:flex;flex-wrap:wrap;gap:14px}img{width:320px;height:172px;'
                    'image-rendering:pixelated}figure{margin:0}</style>\n' + cards)
    print("%d looks in %s" % (len(done), out))
    if bad:
        raise SystemExit("\n".join(bad))

if __name__ == "__main__":
    main()
