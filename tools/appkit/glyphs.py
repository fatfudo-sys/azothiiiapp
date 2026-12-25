"""Write the embedded Chinese glyph table of an app that uses parts/cjk.py.

The body defines `glyph_texts()` -> iterable of (px, text): every string the previews and demo draw with Words().
This tool renders those characters (plus the "功" used to measure line height) with a CJK font installed here and
replaces the block between `CJK_GLYPHS = (` and the closing `)` in body.py. Needs Pillow and WenQuanYi Zen Hei;
only the person building the app needs them.

Usage:  python3 tools/appkit/glyphs.py ID [ID ...]
"""
import base64, json, os, re, subprocess, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import asm

def font_path():
    r = subprocess.run(["fc-match", "-f", "%{file}", "WenQuanYi Zen Hei"], capture_output=True, text=True, check=True)
    return r.stdout.strip()

def glyph(font, ch, px):
    from PIL import Image, ImageDraw
    adv = max(1, int(round(font.getlength(ch))))
    im = Image.new("L", (adv, px + 4), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=font, fill=255)
    d = im.load()
    return [adv, ["".join("%x" % (d[x, y] >> 4) for x in range(adv)) for y in range(im.height)]]

def build(app_id):
    from PIL import ImageFont
    path = os.path.join(asm.SRC, app_id, "body.py")
    with open(path, encoding="utf-8") as f:
        body = f.read()
    # run glyph_texts() inside the assembled app, so it sees everything the body sees
    ns = {"__name__": "glyphs", "__file__": path}
    exec(compile(asm.assemble(app_id), app_id, "exec"), ns)
    need = {}
    for px, text in ns["glyph_texts"]():
        need.setdefault(int(px), set("功")).update(ch for ch in text if ch != "\n")
    table = {}
    for px, chars in sorted(need.items()):
        font = ImageFont.truetype(font_path(), px)
        table[str(px)] = {ch: glyph(font, ch, px) for ch in sorted(chars)}
    packed = base64.b64encode(zlib.compress(json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)).decode()
    block = "CJK_GLYPHS = (\n" + "".join('    "%s"\n' % packed[i:i + 110] for i in range(0, len(packed), 110)) + ")\n"
    body, n = re.subn(r"^CJK_GLYPHS = \(\n.*?^\)\n", lambda m: block, body, flags=re.M | re.S)
    if n != 1:
        raise SystemExit("%s: body.py needs one `CJK_GLYPHS = (` ... `)` block" % app_id)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    print("%s: %d characters, %d bytes" % (app_id, sum(map(len, need.values())), len(packed)))

if __name__ == "__main__":
    for a in sys.argv[1:] or sys.exit(__doc__):
        build(a)
