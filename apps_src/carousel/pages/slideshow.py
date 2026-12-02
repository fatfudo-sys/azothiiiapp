"""ROG AZOTH II Slideshow.

Shows the pictures of a folder one after another. Put PNG or BMP files in the folder named slideshow inside the
app's data folder (it is made on the first start): each picture fills the screen for ten seconds, in the order of
the file names. The folder is looked at every few seconds, so new pictures join in by themselves.
Keys (only these are swallowed, normal typing is untouched):
  F9 previous picture   F10 next picture   F11 pause / go on   F12 quit
Settings, in the page's settings file: "folder" (another folder; empty = the one above), "interval" (seconds per
picture, 2 to 3600) and "fit" ("fill" crops the picture to fill the screen, "fit" shows all of it with black bars).
Read with the standard library only: BMP with 24 or 32 bits and no compression, and PNG that is not interlaced.
JPEG cannot be read. A file that cannot be read is left out; pictures larger than 4096 pixels a side are too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: itertools, re
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F9", "INS+3": "F11", "INS+SPACE": "F11",
            "INS+ENTER": "F11", "INS+BACKSPACE": None}                     # used when it runs on its own
FX, FW, FH = X0, X1 - X0 + 1, H        # where a picture goes: the safe area, so the strips beside it stay black
EXTS = (".png", ".bmp")
FITS = ("fill", "fit")
MAX_SIDE, MAX_PIXELS, MAX_BYTES = 4096, 16000000, 80 << 20
SAMPLES = 4                            # at most 4 x 4 pixels of the picture are averaged for one pixel of the screen
INTERVAL_MIN, INTERVAL_MAX = 2, 3600
SCAN_S, OVERLAY_S, HINT_S, KEEP = 5, 2, 6, 6
PNG_MAGIC = bytes((137, 80, 78, 71, 13, 10, 26, 10))
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}                  # colour type -> values per pixel
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}

# ---------------------------------------------------------------- reading pictures
# A reader returns (width, height, rows, pick): `rows` yields the lines of the picture from the top, in the file's
# own pixel format, and pick(row, x) gives (red, green, blue) of one pixel. Only the pixels that are needed for the
# small screen are ever picked. Anything wrong with a file raises an exception; the caller skips that file.
def check_size(w, h):
    if w < 1 or h < 1:
        raise ValueError("no pixels")
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
        raise ValueError("too large")

def add_bytes(a, b):
    """Two byte strings of the same length added byte by byte (modulo 256), all at once as two huge numbers."""
    n = len(a)
    low, high = int.from_bytes(bytes((127,)) * n, "little"), int.from_bytes(bytes((128,)) * n, "little")
    x, y = int.from_bytes(a, "little"), int.from_bytes(b, "little")
    return (((x & low) + (y & low)) ^ ((x ^ y) & high)).to_bytes(n, "little")

def unfilter(kind, row, prev, bpp):
    """One line of a PNG without its filter. prev is the line above (already restored), bpp the bytes per pixel."""
    if kind == 0:
        return bytes(row)
    if kind == 2:                                              # Up
        return add_bytes(row, prev)
    n = len(row)
    out = bytearray(row)
    if kind == 1:                                              # Sub: a running sum along the line, channel by channel
        for c in range(bpp):
            out[c::bpp] = bytes(map((255).__and__, itertools.accumulate(row[c::bpp])))
    elif kind == 3:                                            # Average
        for i in range(min(bpp, n)):
            out[i] = (row[i] + (prev[i] >> 1)) & 255
        for i in range(bpp, n):
            out[i] = (row[i] + ((out[i - bpp] + prev[i]) >> 1)) & 255
    elif kind == 4:                                            # Paeth
        for i in range(min(bpp, n)):
            out[i] = (row[i] + prev[i]) & 255
        for i in range(bpp, n):
            a, b, c = out[i - bpp], prev[i], prev[i - bpp]
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
            out[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    else:
        raise ValueError("unknown filter")
    return bytes(out)

def png_head(data):
    """The first bytes of a PNG file -> (width, height, bit depth, colour type), or ValueError if it cannot be shown."""
    if data[:8] != PNG_MAGIC or data[12:16] != b"IHDR" or len(data) < 33:
        raise ValueError("not a PNG")
    w, h, depth, ctype, comp, filt, lace = struct.unpack(">IIBBBBB", data[16:29])
    check_size(w, h)
    if depth not in PNG_DEPTHS.get(ctype, ()) or comp or filt:
        raise ValueError("unknown kind of PNG")
    if lace:
        raise ValueError("interlaced")
    return w, h, depth, ctype

def png_open(data):
    w, h, depth, ctype = png_head(data)
    chunks, pos = [], 8
    while pos + 12 <= len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunks.append((kind, pos + 8, n))
        pos += 12 + n
    part = {kind: data[at:at + n] for kind, at, n in chunks if kind in (b"PLTE", b"tRNS")}
    step = max(1, depth // 8)                                  # bytes per value (of 16 bits the high byte is used)
    bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
    stride = (w * PNG_CHANNELS[ctype] * depth + 7) // 8
    def rows():
        z, buf, prev = zlib.decompressobj(), bytearray(), bytes(stride)
        for kind, at, n in chunks:
            if kind != b"IDAT":
                continue
            piece = data[at:at + n]
            while piece:                                       # a little at a time: a large picture never unpacks at once
                buf += z.decompress(piece, 1 << 16)
                piece = z.unconsumed_tail
                o = 0
                while len(buf) - o > stride:
                    prev = unfilter(buf[o], buf[o + 1:o + 1 + stride], prev, bpp)
                    o += stride + 1
                    yield prev
                del buf[:o]
    if ctype in (0, 3):                                        # one value per pixel: grey, or a number in the palette
        top = (1 << min(depth, 8)) - 1
        if ctype == 0:
            table = [(v * 255 // top,) * 3 for v in range(top + 1)]
        else:
            pal, alpha = part.get(b"PLTE", b""), part.get(b"tRNS", b"")
            table = [tuple(pal[i * 3:i * 3 + 3]) for i in range(len(pal) // 3)]
            table = [tuple(v * alpha[i] // 255 for v in c) if i < len(alpha) else c for i, c in enumerate(table)]
            table += [(0, 0, 0)] * (256 - len(table))
        if depth >= 8:
            pick = lambda row, x: table[row[x * step]]
        else:
            pick = lambda row, x: table[row[x * depth >> 3] >> (8 - depth - (x * depth & 7)) & top]
    elif ctype == 2:
        pick = lambda row, x: (row[x * 3 * step], row[x * 3 * step + step], row[x * 3 * step + 2 * step])
    elif ctype == 4:                                           # grey with alpha: over black
        def pick(row, x):
            v = row[x * 2 * step] * row[x * 2 * step + step] // 255
            return v, v, v
    else:                                                      # red, green, blue, alpha: over black
        def pick(row, x):
            i = x * 4 * step
            a = row[i + 3 * step]
            return row[i] * a // 255, row[i + step] * a // 255, row[i + 2 * step] * a // 255
    return w, h, rows(), pick

def bmp_head(data, size):
    """The first bytes of a BMP file of `size` bytes -> (width, height, bottom-up?, bytes per pixel, offset, stride)."""
    if data[:2] != b"BM" or len(data) < 54:
        raise ValueError("not a BMP")
    off, hsize, w, h, planes, bits, comp = struct.unpack("<IIiiHHI", data[10:34])
    if hsize < 40:
        raise ValueError("old kind of BMP")
    check_size(w, abs(h))
    if bits not in (24, 32) or comp not in (0, 3) or (comp == 3 and bits != 32):
        raise ValueError("unknown kind of BMP")
    if comp == 3 and struct.unpack("<III", data[54:66].ljust(12, bytes(1))) != (0xFF0000, 0xFF00, 0xFF):
        raise ValueError("unusual colour order")
    step = bits // 8
    stride = (w * step + 3) & ~3
    if off < 54 or off + stride * (abs(h) - 1) + w * step > size:
        raise ValueError("cut short")
    return w, abs(h), h > 0, step, off, stride

def bmp_open(data):
    w, h, flip, step, off, stride = bmp_head(data, len(data))
    def rows():
        for y in range(h):
            at = off + (h - 1 - y if flip else y) * stride
            yield data[at:at + w * step]
    return w, h, rows(), lambda row, x: (row[x * step + 2], row[x * step + 1], row[x * step])

def probe(path, size):
    """A quick look at the start of a file: raises unless it is a picture this page can read."""
    with open(path, "rb") as f:
        data = f.read(66)
    if size > MAX_BYTES:
        raise ValueError("too large")
    if data[:8] == PNG_MAGIC:
        png_head(data)
    else:
        bmp_head(data, size)

# ---------------------------------------------------------------- scaling
def placement(w, h, mode):
    """Where a picture of w x h goes: (the part of it that is used: x, y, w, h), (where on the frame: x, y, w, h).
    "fill" cuts off what does not fit the shape of the screen, "fit" keeps everything and leaves black bars."""
    wide = w * FH >= h * FW
    if mode == "fit":
        dw, dh = (FW, max(1, (h * FW + w // 2) // w)) if wide else (max(1, (w * FH + h // 2) // h), FH)
        return (0, 0, w, h), ((FW - dw) // 2, (FH - dh) // 2, dw, dh)
    if wide:
        cw = max(1, (h * FW + FH // 2) // FH)
        return ((w - cw) // 2, 0, cw, h), (0, 0, FW, FH)
    ch = max(1, (w * FH + FW // 2) // FW)
    return (0, (h - ch) // 2, w, ch), (0, 0, FW, FH)

def spans(start, length, n):
    """`length` picture pixels from `start` on, shared out over n screen pixels: for each, the positions to average.
    A screen pixel covers a box of the picture; of a box wider than SAMPLES only that many positions are taken."""
    out = []
    for i in range(n):
        lo = start + i * length // n
        hi = max(lo, start + ((i + 1) * length + n - 1) // n - 1)
        k = hi - lo + 1
        out.append(tuple(lo + (2 * j + 1) * k // (2 * SAMPLES) for j in range(SAMPLES)) if k > SAMPLES
                   else tuple(range(lo, hi + 1)))
    return out

def scale(w, h, rows, pick, mode="fill"):
    """A picture from a reader -> a frame: FW x FH pixels of 3 bytes in the canvas's order (blue, green, red)."""
    (sx, sy, sw, sh), (dx, dy, dw, dh) = placement(w, h, mode)
    cols, lines = spans(sx, sw, dw), spans(sy, sh, dh)
    need = {}                                                  # line of the picture -> lines of the frame it goes into
    for oy, ys in enumerate(lines):
        for y in ys:
            need.setdefault(y, []).append(oy)
    last, got, sums = max(need), 0, [None] * dh
    for y, row in enumerate(rows):
        if y in need:
            line = []
            for xs in cols:
                r = g = b = 0
                for x in xs:
                    p = pick(row, x)
                    r += p[0]; g += p[1]; b += p[2]
                line += (b, g, r)
            for oy in need[y]:
                sums[oy] = line if sums[oy] is None else [u + v for u, v in zip(sums[oy], line)]
            got += 1
        if y >= last:
            break
    if got < len(need):
        raise ValueError("the picture ends early")
    out = bytearray(FW * FH * 3)
    for oy in range(dh):
        at, k, ny, acc = ((dy + oy) * FW + dx) * 3, 0, len(lines[oy]), sums[oy]
        for xs in cols:
            d = ny * len(xs)
            out[at], out[at + 1], out[at + 2] = (acc[k] + d // 2) // d, (acc[k + 1] + d // 2) // d, (acc[k + 2] + d // 2) // d
            at += 3; k += 3
    return bytes(out)

def frame_of(data, mode="fill"):
    """The bytes of a PNG or BMP file -> a frame. The kind is told from the first bytes, not from the file's name."""
    return scale(*((png_open if data[:8] == PNG_MAGIC else bmp_open)(data) + (mode,)))

def natural(name):
    """Sort key for file names: letters without case, and numbers by their value (2.png before 10.png)."""
    stem, ext = os.path.splitext(name.lower())
    return [int(t) if t.isdigit() else t for t in re.split("([0-9]+)", stem)], ext

def folder_label(path):
    """A folder as the typeface can show it: capitals, forward slashes, a ? for every other character."""
    s = path.replace(chr(92), "/").upper()
    return "".join(c if c in GLYPHS else "-" if c == "~" else "?" for c in s)

# ---------------------------------------------------------------- the page
class App:
    def __init__(self, folder=None, clock=time.monotonic, persist=True, interval=None, fit=None, frames=None):
        """folder, interval, fit: fixed values instead of the saved settings (for the checks).
        frames: ready-made frames to show instead of a folder (for the sample screens)."""
        self.clock, self.persist = clock, persist
        self.fixed = (folder, interval, fit)
        self.default = os.path.join(os.path.dirname(SAVE), "slideshow") if persist else ""
        self.lock = threading.Lock()
        self.folder, self.fit, self.interval, self.label = None, "fill", 10, ""
        self.names, self.sigs, self.cache, self.bad = [], {}, {}, {}   # playlist; file -> (time, size); frames; failures
        self.pos, self.frame, self.paused, self.scanned = 0, None, False, False
        self.thread, self.stopping = None, threading.Event()
        now = clock()
        self.since, self.next_scan, self.overlay_until, self.hint_until = now, now, 0.0, now + HINT_S
        self.ready = frames is not None
        self._configure(first=True)
        if self.ready:                                         # nothing to read: every "file" has its frame already
            self.names = ["%03d" % i for i in range(len(frames))]
            self.cache = {n: (None, f) for n, f in zip(self.names, frames)}
            self.scanned = True
    def _configure(self, first=False):
        """Take the settings (again): they are read from the file whenever the folder is looked at, so a change made
        there works without a restart. A new folder or way of fitting starts the show afresh."""
        d = {"folder": "", "interval": 10, "fit": "fill"}
        s = load_settings(d) if self.persist else d
        folder, interval, fit = self.fixed
        folder = folder if folder is not None else s["folder"].strip() or self.default
        fit = fit if fit is not None else s["fit"].strip().lower()
        self.interval = max(INTERVAL_MIN, min(INTERVAL_MAX, interval if interval is not None else s["interval"]))
        fit = fit if fit in FITS else "fill"
        if (folder, fit) != (self.folder, self.fit):
            with self.lock:
                self.folder, self.fit, self.label = folder, fit, folder_label(folder)
                self.names, self.sigs, self.cache, self.bad, self.pos = [], {}, {}, {}, 0
        if first and self.persist:
            if folder == self.default:
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError:
                    pass
            save_settings(s)                                   # so that there is a file with the three settings to edit
    def start(self):
        if self.thread is None and not self.ready:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                busy = self.work()
            except Exception:
                busy = False
            if not busy:
                self.stopping.wait(0.25)
    def scan(self):
        """Look at the folder: the playlist is its PNG and BMP files in the order of their names, without those that
        cannot be read. A file is tried again when its time stamp or size changes."""
        found = {}
        try:
            for e in os.scandir(self.folder) if self.folder else ():
                if e.name.lower().endswith(EXTS) and e.is_file():
                    st = e.stat()
                    found[e.name] = (st.st_mtime, st.st_size)
        except OSError:
            found = {}
        bad = {n: g for n, g in self.bad.items() if found.get(n) == g}
        for n, g in found.items():
            if n not in bad and self.sigs.get(n) != g:         # new or changed: is it a picture at all?
                try:
                    probe(os.path.join(self.folder, n), g[1])
                except Exception:
                    bad[n] = g
        with self.lock:
            cur = self.names[self.pos] if self.names else None
            self.bad, self.sigs = bad, found
            self.cache = {n: v for n, v in self.cache.items() if found.get(n) == v[0]}
            self.names = sorted((n for n in found if n not in bad), key=natural)
            self.pos = self.names.index(cur) if cur in self.names else min(self.pos, max(0, len(self.names) - 1))
            self.scanned = True
    def work(self):
        """One piece of work for the background: look at the folder when it is time, then read one picture that will
        be wanted soon (the one on show, the next, the one before). False when there was nothing to read."""
        if self.ready:
            return False
        now = self.clock()
        if now >= self.next_scan:
            self.next_scan = now + SCAN_S
            if self.persist:
                self._configure()
            self.scan()
        with self.lock:
            n, folder, fit = len(self.names), self.folder, self.fit
            want = [self.names[(self.pos + k) % n] for k in (0, 1, -1)] if n else []
            name = next((x for x in want if x not in self.cache), None)
            sig = self.sigs.get(name)
            for old in [x for x in self.cache if x not in want][:max(0, len(self.cache) - KEEP)]:
                del self.cache[old]
        if name is None:
            return False
        try:
            with open(os.path.join(folder, name), "rb") as f:
                frame = frame_of(f.read(MAX_BYTES + 1), fit)
        except Exception:                                      # whatever is wrong with it: this file is left out
            frame = None
        with self.lock:
            if (folder, fit) != (self.folder, self.fit) or self.sigs.get(name) != sig:
                return True                                    # the settings or the file changed meanwhile
            if frame is not None:
                self.cache[name] = (sig, frame)
            else:
                self.bad[name] = sig
                if name in self.names:
                    i = self.names.index(name)
                    self.names.remove(name)
                    self.pos = (self.pos - (i < self.pos)) % max(1, len(self.names))
        return True
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            n = len(self.names)
            if key == "F9" and n:
                self.pos = (self.pos - 1) % n
            elif key == "F10" and n:
                self.pos = (self.pos + 1) % n
            elif key == "F11":
                self.paused = not self.paused
        self.since, self.overlay_until, self.hint_until = now, now + OVERLAY_S, 0.0    # each picture gets its full time
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            n = len(self.names)
            if n > 1 and not self.paused and now - self.since >= self.interval:
                nxt = (self.pos + 1) % n
                if self.names[nxt] in self.cache:              # still being read: stay rather than show a gap
                    self.pos, self.since = nxt, now
            hit = self.cache.get(self.names[self.pos]) if n else None
            if hit:
                self.frame = hit[1]
            elif not n:
                self.frame = None
            state = "show" if self.frame is not None else "empty" if self.scanned and not n else "wait"
            return dict(state=state, frame=self.frame, pos=self.pos + 1 if n else 0, count=n, paused=self.paused,
                        overlay=now < self.overlay_until, hint=now < self.hint_until, label=self.label,
                        skipped=len(self.bad))

ACCENT = SYS_PINK
VEIL = 0.62                            # how dark the capsules over a picture are

def cut_px(s, width, size, rows):
    """A folder cut into at most `rows` lines of `width` pixels, broken after a slash where possible; if it is too
    long its start is dropped, folder by folder."""
    bits = s.split("/")
    parts = [b + "/" for b in bits[:-1]] + bits[-1:]
    while True:
        lines, cur = [], ""
        for part in parts:
            if cur and smooth_width(cur + part, size) > width:
                lines.append(cur); cur = ""
            for ch in part:                                    # a name longer than a line is cut where the line ends
                if cur and smooth_width(cur + ch, size) > width:
                    lines.append(cur); cur = ""
                cur += ch
        lines.append(cur)
        if len(lines) <= rows or len(parts) < 3:
            return lines[-rows:]
        parts = [".../"] + parts[2 if parts[0] == ".../" else 1:]

def icon(cv, x, y, c):
    """A small framed picture: two hills and a sun."""
    cv.rframe(x, y, 30, 23, 5, c, 1.6)
    cv.polyline([(x + 5.5, y + 17.5), (x + 11.5, y + 10.5), (x + 15.5, y + 14.5), (x + 19.5, y + 9.5), (x + 24.5, y + 17.5)],
                1.6, c)
    cv.dot(x + 9.0, y + 7.0, 2.0, c)

def render(s):
    cv = Canvas()
    keys = "%s NEXT %s %s" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS), "GO ON" if s["paused"] else "PAUSE")
    if s["frame"] is None:                                     # no picture: say where pictures go
        wait = s["state"] == "wait"
        header(cv, "SLIDESHOW", ACCENT, "READING" if wait else "")
        icon(cv, L, 16, ACCENT if wait else GRAY1)
        for i, text in enumerate(("ONE MOMENT", "PLEASE") if wait else ("PUT PNG OR", "BMP FILES IN")):
            draw_smooth(cv, text, L + 37, 18 + i * 12, fit_size(text, R - L - 36, (8, 7)), LABEL, 0.15)
        cv.rrect(X0, 44, X1 - X0 + 1, 28, 5, GRAY6)
        lines = cut_px(s["label"], R - L - 7, 7, 2) if s["label"] else ["NO FOLDER IS SET"]
        y = 44 + (28 - len(lines) * 10 + 3) // 2
        for i, ln in enumerate(lines):
            draw_smooth(cv, ln, L + 4, y + i * 10, 7, SYS_CYAN if s["label"] else LABEL2, 0.15)
        if s["hint"] or s["overlay"]:
            footer(cv, keys)
        elif s["skipped"]:
            footer(cv, "%d UNREADABLE FILE%s" % (min(s["skipped"], 999), "S" if s["skipped"] > 1 else ""), SYS_ORANGE)
        else:
            footer(cv, "JPEG CANNOT BE READ", GRAY2)
        return cv
    f, n = s["frame"], FW * 3
    for y in range(FH):
        i = (y * W + FX) * 3
        cv.px[i:i + n] = f[y * n:(y + 1) * n]
    if s["overlay"] and s["count"]:                            # after a key: which picture of how many
        text = "%d/%d" % (s["pos"], s["count"])
        w = int(smooth_width(text, 7, 0.16)) + 11
        cv.rrect(X0 + 3, 3, w, 11, 5.5, BLACK, VEIL)
        draw_smooth(cv, text, X0 + 8, 5, 7, LABEL, 0.16)
    if s["paused"]:                                            # two bars in the corner for as long as it is paused
        cv.rrect(X1 - 17, 3, 15, 11, 5.5, BLACK, VEIL)
        cv.rrect(X1 - 13, 5, 2, 7, 1, LABEL); cv.rrect(X1 - 8, 5, 2, 7, 1, LABEL)
    if s["hint"]:
        w = int(smooth_width(keys, 7, 0.15)) + 12
        cv.rrect(CX - w // 2, 73, w, 11, 5.5, BLACK, VEIL)
        csmooth(cv, keys, 75, 7, LABEL, 0.15, CX - w // 2 + w / 2.0)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def blend(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

def evening(u, v):
    """The colour at (u, v), each 0..1, of a sunset behind two ridges, mirrored in a lake."""
    shore = 0.64
    far = 0.47 + 0.06 * math.sin(u * 7 + 1) + 0.025 * math.sin(u * 19)
    near = 0.57 + 0.04 * math.sin(u * 5 + 4) + 0.02 * math.sin(u * 23 + 2)
    d = math.hypot((u - 0.63) * 1.38, v - 0.43)                # how far from the sun
    if v >= shore:                                             # water: the sky's colours fading, and a path of light
        c = blend((214, 96, 72), (16, 14, 52), (v - shore) / (1 - shore) * 1.3)
        if abs(u - 0.63) < 0.03 + 0.12 * (v - shore) and int(v * 86) % 2:
            c = blend(c, (255, 206, 130), 0.55)
        return c
    if v >= near:
        return (26, 16, 46)
    if v >= far:
        return (78, 40, 92)
    if d < 0.105:
        return (255, 236, 170)
    return blend(blend((38, 26, 96), (255, 122, 66), (v / shore) ** 1.4), (255, 190, 110), 0.9 - d * 3.2)

def summer(u, v):
    """The colour at (u, v) of a summer day: sun, two clouds and green hills."""
    far = 0.60 + 0.07 * math.sin(u * 4 + 0.5)
    near = 0.76 + 0.06 * math.sin(u * 6 + 2.5)
    if v >= near:
        return blend((60, 196, 84), (22, 120, 60), (v - near) * 3.2)
    if v >= far:
        return blend((36, 150, 96), (30, 128, 84), (v - far) * 4)
    c = blend((30, 118, 232), (160, 214, 255), v / 0.62)
    if math.hypot((u - 0.36) * 1.38, v - 0.36) < 0.09:
        return (255, 222, 60)
    for cx, cy, rx, ry in ((0.62, 0.22, 0.17, 0.06), (0.74, 0.27, 0.13, 0.05), (0.16, 0.44, 0.12, 0.04)):
        c = blend(c, (255, 255, 255), (1 - ((u - cx) / rx) ** 2 - ((v - cy) / ry) ** 2) * 2.5)
    return c

def painted(colour, w=FW * 2, h=FH * 2, mode="fill"):
    """A frame of a picture made in code: colour(u, v) is asked for every pixel, as if it were a file of w x h."""
    rows = (b"".join(bytes(colour(x / (w - 1.0), y / (h - 1.0))) for x in range(w)) for y in range(h))
    return scale(w, h, rows, lambda row, x: tuple(row[3 * x:3 * x + 3]), mode)

def png_bytes(w, h, lines, ctype=2, depth=8, filters=(0,), extra=(), lace=0, pieces=1):
    """A PNG file made in memory. lines: the pixel bytes of each line in the file's format; filters are used in turn;
    extra: (kind, data) chunks before the picture data, which is cut into `pieces` chunks."""
    bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
    raw, prev = b"", bytes(len(lines[0]))
    for y, row in enumerate(lines):
        kind = filters[y % len(filters)]
        out = bytearray()
        for i, v in enumerate(row):
            a, b, c = (row[i - bpp] if i >= bpp else 0), prev[i], (prev[i - bpp] if i >= bpp else 0)
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
            guess = (0, a, b, (a + b) >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[kind]
            out.append((v - guess) & 255)
        raw += bytes((kind,)) + bytes(out)
        prev = row
    def chunk(kind, d):
        return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
    z = zlib.compress(raw)
    cut = [len(z) * i // pieces for i in range(pieces + 1)]
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, lace))
            + b"".join(chunk(k, d) for k, d in extra) + b"".join(chunk(b"IDAT", z[a:b]) for a, b in zip(cut, cut[1:]))
            + chunk(b"IEND", b""))

def bmp_bytes(w, h, pixels, bits=24, top_down=False, comp=0):
    """A BMP file made in memory. pixels: lines from the top, each a list of (red, green, blue)."""
    step = bits // 8
    body = b""
    for row in (pixels if top_down else pixels[::-1]):
        line = b"".join(bytes((b, g, r, 255)[:step]) for r, g, b in row)
        body += line + bytes(-len(line) % 4)
    masks = struct.pack("<III", 0xFF0000, 0xFF00, 0xFF) if comp == 3 else b""
    off = 54 + len(masks)
    return (b"BM" + struct.pack("<IHHI", off + len(body), 0, 0, off)
            + struct.pack("<IiiHHIIiiII", 40, w, -h if top_down else h, 1, bits, comp, len(body), 2835, 2835, 0, 0)
            + masks + body)

def solid_png(colour, w=4, h=3):
    return png_bytes(w, h, [bytes(colour) * w] * h)

def pixel(frame, x, y):
    """(red, green, blue) of the frame at column x, line y."""
    i = (y * FW + x) * 3
    return frame[i + 2], frame[i + 1], frame[i]

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    frames = [painted(evening), painted(summer)]
    a = App(clock=c, persist=False, frames=frames * 6)
    a.hint_until = 0.0
    one = a.snapshot()                                         # a picture on its own, as it is most of the time
    b = App(clock=c, persist=False, frames=frames * 6)
    b.on_key("F10"); b.on_key("F11")
    two = b.snapshot()                                         # just after a key: 2/12, and paused
    three = dict(App(clock=c, persist=False).snapshot(), hint=False,
                 label=folder_label("C:/Users/You/AppData/Roaming/Azoth/carousel/slideshow"))
    return [("1_picture.png", one), ("2_paused.png", two), ("3_no_pictures.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def fails(make):
        try:
            make()
        except Exception as e:
            return True
        return False
    def read(data):
        """Every pixel of a picture file, through the reader the page uses."""
        w, h, rows, pick = png_open(data) if data[:8] == PNG_MAGIC else bmp_open(data)
        return [[pick(row, x) for x in range(w)] for row in rows]
    # PNG: filters and pixel formats
    noise = [bytes((x * 37 + y * 91 + (x * y) % 7 * 29) & 255 for x in range(15)) for y in range(6)]
    for bpp in (1, 3, 4):
        lines = [r[:15 // bpp * bpp] for r in noise]
        data = png_bytes(15 // bpp, 6, lines, {1: 0, 3: 2, 4: 6}[bpp], filters=(0, 1, 2, 3, 4, 4))
        check("every filter is undone, %d bytes per pixel" % bpp, list(png_open(data)[2]), lines)
    check("adding bytes wraps at 256", add_bytes(bytes((250, 3, 128, 255)), bytes((10, 4, 128, 255))), bytes((4, 7, 0, 254)))
    rgb = [[(x * 60, y * 80, 255 - x * 60) for x in range(5)] for y in range(4)]
    flat = [b"".join(bytes(p) for p in row) for row in rgb]
    check("PNG, red green blue", read(png_bytes(5, 4, flat, filters=(4, 3, 1, 2), pieces=3)), rgb)
    deep = [bytes(v for b in r for v in (b, 7)) for r in flat]
    check("PNG, 16 bits: the high bytes", read(png_bytes(5, 4, deep, depth=16)), rgb)
    rgba = [bytes((200, 100, 50, 255, 200, 100, 50, 0, 200, 100, 50, 51))]
    check("PNG with alpha: over black", read(png_bytes(3, 1, rgba, 6)), [[(200, 100, 50), (0, 0, 0), (40, 20, 10)]])
    check("PNG, grey", read(png_bytes(3, 1, [bytes((0, 128, 255))], 0)), [[(0, 0, 0), (128, 128, 128), (255, 255, 255)]])
    check("PNG, grey with alpha", read(png_bytes(2, 1, [bytes((200, 255, 200, 0))], 4)), [[(200, 200, 200), (0, 0, 0)]])
    check("PNG, grey of 1 bit", read(png_bytes(10, 1, [bytes((0b10110000, 0b01000000))], 0, 1)),
          [[(255,) * 3 if b == "1" else (0,) * 3 for b in "1011000001"]])
    pal = [(b"PLTE", bytes((255, 0, 0, 0, 255, 0, 0, 0, 255))), (b"tRNS", bytes((255, 0)))]
    check("PNG with a palette", read(png_bytes(4, 1, [bytes((0, 1, 2, 9))], 3, extra=pal)),
          [[(255, 0, 0), (0, 0, 0), (0, 0, 255), (0, 0, 0)]])
    check("PNG with a palette of 2 bits", read(png_bytes(4, 1, [bytes((0b00011011,))], 3, 2, extra=pal[:1])),
          [[(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)]])
    good = png_bytes(5, 4, flat)
    huge = PNG_MAGIC + struct.pack(">I4sIIBBBBB", 13, b"IHDR", 5000, 5000, 8, 2, 0, 0, 0) + bytes(40)
    junk = good[:33] + struct.pack(">I4s", 9, b"IDAT") + b"not zlib!" + bytes(4)
    check("PNG that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
        png_bytes(5, 4, flat, lace=1), huge, good[:60], junk, b"PNG" + good[3:],
        png_bytes(5, 4, flat, depth=4), png_bytes(0, 4, flat))], [True] * 7)
    check("a picture that ends early", fails(lambda: frame_of(png_bytes(5, 4, flat[:2]))), True)
    # BMP
    check("BMP, 24 bits, lines padded and bottom-up", read(bmp_bytes(5, 4, rgb)), rgb)
    check("BMP, 32 bits, top-down", read(bmp_bytes(5, 4, rgb, 32, True)), rgb)
    check("BMP, 32 bits with the usual masks", read(bmp_bytes(5, 4, rgb, 32, comp=3)), rgb)
    bmp = bmp_bytes(5, 4, rgb)
    check("BMP that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
        bmp[:-9], bmp[:28] + struct.pack("<H", 8) + bmp[30:], bmp[:30] + struct.pack("<I", 1) + bmp[34:], b"BM" + bytes(20),
        bmp_bytes(5000, 1, [[(1, 2, 3)] * 5000]), b"GIF89a" + bytes(80))], [True] * 6)
    # scaling
    check("fill: a wide picture loses its sides, a tall one its top and bottom",
          (placement(400, 86, "fill"), placement(119, 200, "fill"), placement(238, 172, "fill")),
          (((140, 0, 119, 86), (0, 0, FW, FH)), ((0, 57, 119, 86), (0, 0, FW, FH)), ((0, 0, 238, 172), (0, 0, FW, FH))))
    check("fit: all of it, with bars", (placement(400, 100, "fit"), placement(100, 400, "fit"), placement(1, 4000, "fit")),
          (((0, 0, 400, 100), (0, 28, 119, 30)), ((0, 0, 100, 400), (48, 0, 22, 86)), ((0, 0, 1, 4000), (59, 0, 1, 86))))
    check("boxes: every pixel once when shrinking by a whole number", spans(10, 12, 4),
          [(10, 11, 12), (13, 14, 15), (16, 17, 18), (19, 20, 21)])
    check("a wide box is sampled, a small picture is repeated", (spans(0, 40, 2), spans(0, 2, 5)),
          ([(2, 7, 12, 17), (22, 27, 32, 37)], [(0,), (0,), (0, 1), (1,), (1,)]))
    four = ((0, 0, 0), (100, 40, 8), (200, 80, 16), (100, 40, 8))
    f = frame_of(bmp_bytes(238, 172, [[four[(x % 2) + 2 * (y % 2)] for x in range(238)] for y in range(172)]))
    check("2 x 2 pixels are averaged into one", (len(f), set(f[0::3]), set(f[1::3]), set(f[2::3])),
          (FW * FH * 3, {8}, {40}, {100}))
    half = [[(255, 0, 0)] * 100 + [(0, 0, 255)] * 100 for _ in range(50)]
    f = frame_of(bmp_bytes(200, 50, half), "fit")
    check("fit: black bars above and below", [pixel(f, x, y) for x, y in ((10, 27), (10, 28), (110, 57), (110, 58), (50, 40))],
          [(0, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 0), (255, 0, 0)])
    f = frame_of(bmp_bytes(200, 50, half), "fill")
    check("fill: the middle of it, no bars", [pixel(f, x, y) for x, y in ((0, 0), (58, 85), (62, 0), (118, 85))],
          [(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)])
    f = frame_of(png_bytes(2, 2, [bytes((255, 0, 0, 0, 255, 0)), bytes((0, 0, 255, 255, 255, 255))]), "fit")
    spots = ((15, 0), (16, 0), (101, 0), (16, 85), (101, 85), (102, 85))
    check("a tiny picture is enlarged", [pixel(f, x, y) for x, y in spots],
          [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)])
    big = png_bytes(595, 430, [bytes((9, 90, 200)) * 595] * 430, filters=(1, 2))
    f = frame_of(big)
    check("a large picture, sampled", set(pixel(f, x, y) for x in range(0, FW, 7) for y in range(0, FH, 5)), {(9, 90, 200)})
    check("file names in natural order", sorted(["b.png", "10.png", "A.bmp", "2.png", "a2.png", "a10.png"], key=natural),
          ["2.png", "10.png", "A.bmp", "a2.png", "a10.png", "b.png"])
    check("the folder as the typeface can show it", folder_label("C:" + chr(92) + "Users" + chr(92) + "me~1/My pics"),
          "C:/USERS/ME-1/MY PICS")
    check("a long folder is cut to two lines that fit",
          [len(x) == 2 and x[0].startswith("...") and all(smooth_width(ln, 7) <= R - L - 7 for ln in x)
           for x in (cut_px("C:/USERS/SOMEBODY/APPDATA/ROAMING/AZOTH/DATA/CAROUSEL/SLIDESHOW", R - L - 7, 7, 2),)], [True])
    # the page without a folder
    c = FakeClock()
    a = App(clock=c, persist=False)
    s = a.snapshot()
    check("no folder without persist: the empty state, the disk is not touched",
          (a.folder, s["state"], s["frame"], s["pos"], s["count"], s["hint"]), ("", "empty", None, 0, 0, True))
    for key in ("F9", "F10", "F11"):
        a.on_key(key); render(a.snapshot())
    check("pausing an empty show does no harm", (a.snapshot()["paused"], a.snapshot()["state"]), (True, "empty"))
    check("the interval is kept within bounds, an unknown fit is fill",
          [(x.interval, x.fit) for x in (App(persist=False, interval=0, fit="stretch"),
                                         App(persist=False, interval=99999, fit="fit"))],
          [(INTERVAL_MIN, "fill"), (INTERVAL_MAX, "fit")])
    # the page with a folder
    colours = {"2.png": (200, 0, 0), "10.png": (0, 200, 0), "a.bmp": (0, 0, 200), "b.png": (200, 200, 0),
               "Z.PNG": (0, 200, 200)}
    def shown(snap):
        """The name of the picture on show, told from its colour."""
        return {v: k for k, v in colours.items()}.get(pixel(snap["frame"], 60, 40)) if snap["frame"] else None
    with tempfile.TemporaryDirectory() as tmp:
        stamp = [1700000000]
        def write(name, data):
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(data)
            stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
            os.utime(os.path.join(tmp, name), (stamp[0], stamp[0]))
        def settle(app):
            while app.work():
                pass
            return app.snapshot()
        a = App(tmp, c, persist=False, interval=10)
        s = settle(a)
        check("an empty folder", (s["state"], s["count"], s["label"] != ""), ("empty", 0, True))
        render(s)
        for name, col in colours.items():
            write(name, bmp_bytes(4, 3, [[col] * 4] * 3) if name.endswith("bmp") else solid_png(col))
        write("broken.png", b"this is not a picture at all")
        write("cut.bmp", bmp_bytes(40, 30, [[(1, 2, 3)] * 40] * 30)[:500])
        write("photo.jpg", bytes((255, 216, 255, 224)) + bytes(100))
        write("notes.txt", b"hello")
        write("b2.png", png_bytes(5, 4, flat[:2]))            # a PNG that starts well and ends early
        os.mkdir(os.path.join(tmp, "folder.png"))
        check("the folder is looked at every few seconds, not more often", settle(a)["count"], 0)
        c.t += SCAN_S
        s = settle(a)
        check("the pictures in the order of their names; what is no picture is left out",
              (a.names, s["count"], s["pos"], s["state"], shown(s)),
              (["2.png", "10.png", "a.bmp", "b.png", "b2.png", "Z.PNG"], 6, 1, "show", "2.png"))
        check("files that failed the first look", sorted(a.bad), ["broken.png", "cut.bmp"])
        check("only the pictures around the one on show are read", sorted(a.cache), ["10.png", "2.png", "Z.PNG"])
        seen = []
        for _ in range(3):
            a.on_key("F10"); seen.append(shown(settle(a)))
        check("F10: the next picture", seen, ["10.png", "a.bmp", "b.png"])
        check("the damaged file was found on the way and dropped", (a.names, sorted(a.bad), a.snapshot()["skipped"]),
              (["2.png", "10.png", "a.bmp", "b.png", "Z.PNG"], ["b2.png", "broken.png", "cut.bmp"], 3))
        a.on_key("F10"); a.on_key("F10")
        s = settle(a)
        check("F10 wraps round", (shown(s), s["pos"], s["count"], s["overlay"]), ("2.png", 1, 5, True))
        a.on_key("F9")
        check("F9: the one before, round the start", (shown(settle(a)), a.snapshot()["pos"]), ("Z.PNG", 5))
        c.t += OVERLAY_S + 0.1
        check("the number goes away after two seconds", a.snapshot()["overlay"], False)
        c.t += 7.8
        check("not before its ten seconds", shown(settle(a)), "Z.PNG")
        c.t += 0.2
        check("then the next one by itself", (shown(settle(a)), a.snapshot()["pos"]), ("2.png", 1))
        c.t += 10.5
        check("and the one after", shown(settle(a)), "10.png")
        a.on_key("F11"); c.t += 500
        s = settle(a)
        check("F11 pauses", (shown(s), s["paused"], s["overlay"]), ("10.png", True, False))
        a.on_key("F10")
        check("the keys still work while it is paused", shown(settle(a)), "a.bmp")
        a.on_key("F11"); c.t += 9.9
        check("F11 again: on it goes, with the full time", (shown(settle(a)), a.snapshot()["paused"]), ("a.bmp", False))
        c.t += 0.2
        check("to the next", shown(settle(a)), "b.png")
        check("few frames are kept", len(a.cache) <= KEEP, True)
        # the folder changes (paused, so that the picture on show only moves for that reason)
        a.on_key("F11")
        colours["a5.png"] = (90, 90, 90)
        write("a5.png", solid_png(colours["a5.png"]))
        os.remove(os.path.join(tmp, "2.png"))
        c.t += SCAN_S
        s = settle(a)
        check("a new file and a removed one: the picture on show stays", (a.names, shown(s), s["pos"], s["count"]),
              (["10.png", "a.bmp", "a5.png", "b.png", "Z.PNG"], "b.png", 4, 5))
        colours["b.png"] = (10, 20, 30)
        write("b.png", solid_png(colours["b.png"], 7, 5))
        c.t += SCAN_S
        check("a changed file is read again", pixel(settle(a)["frame"], 5, 5), (10, 20, 30))
        write("b2.png", solid_png((1, 1, 1)))
        colours["b2.png"] = (1, 1, 1)
        c.t += SCAN_S; settle(a); a.on_key("F10")
        check("a repaired file joins in", (shown(settle(a)), a.snapshot()["count"], a.snapshot()["skipped"]), ("b2.png", 6, 2))
        os.remove(os.path.join(tmp, "b2.png"))
        c.t += SCAN_S
        s = settle(a)
        check("the picture on show is removed: the one that follows", (shown(s), s["pos"], s["count"]), ("Z.PNG", 5, 5))
        wide = App(tmp, c, persist=False, fit="fit")
        write("0.bmp", bmp_bytes(200, 50, half))
        f = settle(wide)["frame"]
        check("the fit setting reaches the reader", (pixel(f, 10, 5), pixel(f, 10, 40)), ((0, 0, 0), (255, 0, 0)))
        live = App(tmp, persist=False)                         # the real thing: a thread reads, snapshot() only looks
        live.start()
        end = time.time() + 20
        while live.snapshot()["state"] != "show" and time.time() < end:
            time.sleep(0.02)
        live.stop()
        check("the background thread reads the pictures", (live.snapshot()["state"], live.snapshot()["count"]), ("show", 6))
        for name in os.listdir(tmp):
            if os.path.isfile(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
        c.t += SCAN_S
        s = settle(a)
        check("all pictures gone", (s["state"], s["frame"], s["count"], s["pos"]), ("empty", None, 0, 0))
        render(s)
    c.t += SCAN_S
    check("the folder itself gone", settle(a)["state"], "empty")
    # sample pictures and drawing
    shots = previews()
    check("three sample screens: two pictures and the empty state", [(sn["state"], sn["pos"], sn["count"], sn["paused"])
                                                                     for _, sn in shots],
          [("show", 1, 12, False), ("show", 2, 12, True), ("empty", 0, 0, False)])
    white = bytes((255,)) * (FW * FH * 3)
    extra = [dict(shots[1][1], frame=white, hint=True), dict(shots[2][1], state="wait", label=""),
             dict(shots[2][1], skipped=3), dict(shots[2][1], hint=True, paused=True, label="X" * 90)]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("slideshow sim:", "ok" if ok else "FAILED")
    return ok
