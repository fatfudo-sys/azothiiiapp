"""ROG AZOTH II Link to QR.

Copy a web address (Ctrl+C on the address bar of Chrome or any other browser) and it shows on the keyboard screen
as a QR code, so a phone camera can open the same page. Tracking parameters (utm_*, fbclid, gclid ...) are dropped
first so the code stays small; an address too long for a code the screen can show gives LINK TOO LONG and the site's
name instead. The code hides itself after 3 minutes, because the panel may be OLED.
PRIVACY: copied text that is not one http(s) address is ignored: never shown, kept or written anywhere. The address
lives in memory only, nothing is saved (except the colour setting) and nothing is sent anywhere.
Keys (only these are swallowed, normal typing is untouched):
  INS show the last link again / hide it   INS+ENTER invert the colours (some phones scan that better)
  spare keys: F9 show / hide   F10 invert   F12 quit
The clipboard is read through Windows (user32), and only when its sequence number has changed (looked at every 0.5 s).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+1": None, "INS+2": None}
POLL_S, SHOW_S = 0.5, 180
MAX_READ = 4096                # characters read from the clipboard at most; a web address is far shorter
MAX_URL = 2048
ACCENT = SYS_BLUE

# ---------------------------------------------------------------- web addresses
TRACKING = {"fbclid", "gclid", "dclid", "gbraid", "wbraid", "gclsrc", "msclkid", "yclid", "twclid", "ttclid", "igshid",
            "igsh", "si", "ref_src", "ref_url", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "mkt_tok", "oly_anon_id",
            "oly_enc_id", "vero_id", "rb_clickid", "s_cid", "spm", "srsltid"}

def find_url(text):
    """The copied text as a web address, or None. Only one http(s) address and nothing else counts: no spaces,
    no line breaks, a host name, and no user name or password in it."""
    if not isinstance(text, str) or len(text) > MAX_URL + 64:
        return None
    t = text.strip()
    if not t or len(t) > MAX_URL or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in t):
        return None
    m = re.match(r"(?i)https?://", t)
    if not m:
        return None
    authority = re.split(r"[/?#]", t[m.end():], maxsplit=1)[0]
    if not authority or "@" in authority or "\\" in authority:
        return None                                            # a login inside the address: not ours to show
    if authority.startswith("["):                              # IPv6 literal
        host, _, port = authority[1:].partition("]")
        if not host or not re.fullmatch(r"[0-9a-fA-F:.]+", host) or (port and not re.fullmatch(r":[0-9]{1,5}", port)):
            return None
        return t
    host, _, port = authority.partition(":")
    if port and not re.fullmatch(r"[0-9]{1,5}", port):
        return None
    if not host or host.startswith(".") or ".." in host or any(c in host for c in "<>\"'`{}|^%"):
        return None
    if "." not in host.strip(".") and host.lower() != "localhost":
        return None
    return t

def tracking_key(part):
    key = part.split("=", 1)[0].lower()
    return key.startswith("utm_") or key in TRACKING

def clean_url(url):
    """(address without tracking parameters and without an empty '#' at the end, how many were removed).
    Everything else stays exactly as copied."""
    rest, hashmark, frag = url.partition("#")
    tail = hashmark + frag if frag else ""
    base, qmark, query = rest.partition("?")
    removed = 0
    if qmark:
        parts = query.split("&")
        kept = [p for p in parts if not tracking_key(p)]
        removed = len(parts) - len(kept)
        query = "&".join(kept)
    return base + ("?" + query if query else "") + tail, removed

def host_of(url):
    """The site's name as the screen can draw it: upper case, without "www.", non-Latin letters as '?'."""
    rest = url.split("://", 1)[-1]
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    host = authority[1:].split("]")[0] if authority.startswith("[") else authority.split(":")[0]
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    out = []
    for c in host.upper():
        if c in GLYPHS and c != " ":
            out.append(c)
        elif not out or out[-1] != "?":
            out.append("?")
    return "".join(out) or "?"

# ---------------------------------------------------------------- QR code (ISO/IEC 18004), byte mode, versions 1-6
def _gf_tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D                                         # x^8 + x^4 + x^3 + x^2 + 1
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log

GF_EXP, GF_LOG = _gf_tables()

def gf_mul(a, b):
    return 0 if a == 0 or b == 0 else GF_EXP[GF_LOG[a] + GF_LOG[b]]

def rs_generator(n):
    """Coefficients (highest power first) of (x - a^0)(x - a^1)...(x - a^(n-1)) over GF(256)."""
    g = [1]
    for i in range(n):
        ng = g + [0]
        for j, c in enumerate(g):
            ng[j + 1] ^= gf_mul(c, GF_EXP[i])
        g = ng
    return g

def rs_ecc(data, n):
    """The n error correction codewords of a block: the remainder of data * x^n divided by the generator."""
    gen, rem = rs_generator(n), [0] * n
    for d in data:
        f = d ^ rem[0]
        rem = rem[1:] + [0]
        if f:
            for j in range(n):
                rem[j] ^= gf_mul(gen[j + 1], f)
    return rem

def rs_syndromes(block, n):
    """The block (data then ecc) as a polynomial evaluated at a^0..a^(n-1): all zero for a valid block."""
    out = []
    for i in range(n):
        s = 0
        for c in block:
            s = gf_mul(s, GF_EXP[i]) ^ c
        out.append(s)
    return out

# version: {level: (ecc codewords per block, data codewords of each block)}, from table 9 of the standard
ECC_TABLE = {1: {"L": (7, (19,)), "M": (10, (16,))}, 2: {"L": (10, (34,)), "M": (16, (28,))},
             3: {"L": (15, (55,)), "M": (26, (44,))}, 4: {"L": (20, (80,)), "M": (18, (32, 32))},
             5: {"L": (26, (108,)), "M": (24, (43, 43))}, 6: {"L": (18, (68, 68)), "M": (16, (27, 27, 27, 27))}}
ALIGN = {2: 18, 3: 22, 4: 26, 5: 30, 6: 34}                   # versions 2-6 have one alignment pattern
LEVEL_BITS = {"L": 1, "M": 0}
MAX_VERSION = 6

def capacity(version, level):
    """Bytes that fit: 4 bits of mode and 8 of length come first."""
    return sum(ECC_TABLE[version][level][1]) - 2

def choose_version(n):
    """The smallest version that holds n bytes, level M where it fits, else L; None when nothing up to 6 does."""
    for v in range(1, MAX_VERSION + 1):
        for level in ("M", "L"):
            if n <= capacity(v, level):
                return v, level
    return None

def codewords(data, version, level):
    """Data codewords split into blocks, each followed by its ecc, interleaved as the symbol stores them."""
    ec, blocks = ECC_TABLE[version][level]
    total = sum(blocks)
    bits = [0, 1, 0, 0] + [(len(data) >> i) & 1 for i in range(7, -1, -1)]
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, total * 8 - len(bits))               # terminator
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    words += [pad[i % 2] for i in range(total - len(words))]
    split, at = [], 0
    for n in blocks:
        split.append(words[at:at + n]); at += n
    eccs = [rs_ecc(b, ec) for b in split]
    out = [b[i] for i in range(max(blocks)) for b in split if i < len(b)]
    out += [e[i] for i in range(ec) for e in eccs]
    return out

def format_bits(level, mask):
    """15 format bits: level and mask, BCH(15,5) protected, XOR 101010000010010."""
    data = LEVEL_BITS[level] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412

def function_map(version):
    """(matrix with the function patterns drawn, matrix of which modules belong to them)."""
    size = 17 + 4 * version
    m = [[0] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]
    def put(r, c, v):
        m[r][c], fn[r][c] = v, True
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):     # finders with their light separators
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    ring = max(abs(dr - 3), abs(dc - 3))
                    put(r, c, 1 if ring in (0, 1, 3) else 0)
    for i in range(8, size - 8):                               # timing patterns
        put(6, i, 1 - i % 2); put(i, 6, 1 - i % 2)
    a = ALIGN.get(version)
    if a:
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                put(a + dr, a + dc, 1 if max(abs(dr), abs(dc)) != 1 else 0)
    for i in range(9):                                         # format information, filled in later
        if not fn[8][i]: put(8, i, 0)
        if not fn[i][8]: put(i, 8, 0)
    for i in range(8):
        put(8, size - 1 - i, 0); put(size - 1 - i, 8, 0)
    put(size - 8, 8, 1)                                        # the dark module
    return m, fn

def data_order(fn):
    """(row, column) of every data module, in the zigzag order of the standard: two columns at a time from the
    bottom right, up then down, skipping the vertical timing column."""
    size, out = len(fn), []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            r = size - 1 - vert if upward else vert
            for c in (right, right - 1):
                if not fn[r][c]:
                    out.append((r, c))
        right -= 2
    return out

MASKS = (lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
         lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
         lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
         lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0)

def draw_format(m, level, mask):
    size, bits = len(m), format_bits(level, mask)
    bit = lambda i: (bits >> i) & 1
    for i in range(6):
        m[i][8] = bit(i)
    m[7][8], m[8][8], m[8][7] = bit(6), bit(7), bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    for i in range(8):
        m[8][size - 1 - i] = bit(i)
    for i in range(8, 15):
        m[size - 15 + i][8] = bit(i)
    m[size - 8][8] = 1

def finder_like(line):
    """Rule 3: dark-light-dark-dark-dark-light-dark with 4 light modules before or after it; the area outside the
    symbol counts as light. One count per pattern, as ISO/IEC 18004:2015 7.8.3.1 reads."""
    p, score, i = [0] * 4 + list(line) + [0] * 4, 0, 4
    core = [1, 0, 1, 1, 1, 0, 1]
    while i <= len(p) - 11:
        if p[i:i + 7] == core:
            if not any(p[i - 4:i]) or not any(p[i + 7:i + 11]):
                score += 40; i += 7
            else:
                i += 4
        else:
            i += 1
    return score

def penalty(m):
    """The four penalty rules of the standard: runs, 2x2 blocks, finder-like patterns, dark/light balance."""
    size, score = len(m), 0
    lines = [row for row in m] + [[m[r][c] for r in range(size)] for c in range(size)]
    for line in lines:
        run, prev = 0, None
        for v in line:
            if v == prev:
                run += 1
            else:
                if run >= 5: score += run - 2
                run, prev = 1, v
        if run >= 5: score += run - 2
        score += finder_like(line)
    for r in range(size - 1):
        for c in range(size - 1):
            v = m[r][c]
            if v == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark, total = sum(map(sum, m)), size * size
    score += 10 * (abs(dark * 20 - total * 10) // total)      # 10 points per full 5 % away from half dark
    return score

def qr_matrix(data, version, level, mask):
    base, fn = function_map(version)
    words = codewords(data, version, level)
    bits = [(w >> i) & 1 for w in words for i in range(7, -1, -1)]
    m = [row[:] for row in base]
    for k, (r, c) in enumerate(data_order(fn)):
        v = bits[k] if k < len(bits) else 0                    # remainder bits are 0
        m[r][c] = v ^ (1 if MASKS[mask](r, c) else 0)
    draw_format(m, level, mask)
    return m

def qr_encode(text, mask=None):
    """{"version", "level", "mask", "rows": tuple of "0"/"1" strings (1 = dark)} for the text in UTF-8, or None when it
    needs a version above 6. The mask with the lowest penalty is used unless one is given."""
    data = text.encode("utf-8")
    vl = choose_version(len(data))
    if vl is None:
        return None
    v, level = vl
    best = None
    for k in (range(8) if mask is None else (mask,)):
        m = qr_matrix(data, v, level, k)
        p = penalty(m)
        if best is None or p < best[0]:
            best = (p, k, m)
    return dict(version=v, level=level, mask=best[1], rows=tuple("".join(map(str, row)) for row in best[2]))

def qr_decode(rows):
    """Read a symbol back (used by the checks): format bits, unmask, codewords, Reed-Solomon syndromes, byte data.
    Returns (text, version, level, mask) or raises ValueError."""
    m = [[int(ch) for ch in row] for row in rows]
    size = len(m)
    version = (size - 17) // 4
    if size != 17 + 4 * version or version not in ECC_TABLE or any(len(r) != size for r in m):
        raise ValueError("size")
    copy1 = sum(m[i][8] << i for i in range(6)) | m[7][8] << 6 | m[8][8] << 7 | m[8][7] << 8
    copy1 |= sum(m[8][14 - i] << i for i in range(9, 15))
    copy2 = sum(m[8][size - 1 - i] << i for i in range(8)) | sum(m[size - 15 + i][8] << i for i in range(8, 15))
    if copy1 != copy2:
        raise ValueError("format copies differ")
    found = [(lv, k) for lv in LEVEL_BITS for k in range(8) if format_bits(lv, k) == copy1]
    if not found:
        raise ValueError("format bits")
    level, mask = found[0]
    base, fn = function_map(version)
    for r in range(size):
        for c in range(size):
            if fn[r][c] and (r, c) not in format_cells(size) and m[r][c] != base[r][c]:
                raise ValueError("function pattern at %d,%d" % (r, c))
    bits = [m[r][c] ^ (1 if MASKS[mask](r, c) else 0) for r, c in data_order(fn)]
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    ec, blocks = ECC_TABLE[version][level]
    split = [[] for _ in blocks]
    at = 0
    for i in range(max(blocks)):
        for j, n in enumerate(blocks):
            if i < n:
                split[j].append(words[at]); at += 1
    for j in range(len(blocks)):
        split[j] += words[at + j::len(blocks)][:ec]
        if any(rs_syndromes(split[j], ec)):
            raise ValueError("Reed-Solomon check of block %d" % j)
    data = [w for j, n in enumerate(blocks) for w in split[j][:n]]
    bits = [(w >> i) & 1 for w in data for i in range(7, -1, -1)]
    if bits[:4] != [0, 1, 0, 0]:
        raise ValueError("not byte mode")
    n = int("".join(map(str, bits[4:12])), 2)
    body = bytes(int("".join(map(str, bits[12 + 8 * i:20 + 8 * i])), 2) for i in range(n))
    return body.decode("utf-8"), version, level, mask

def format_cells(size):
    cells = {(i, 8) for i in range(9)} | {(8, i) for i in range(9)}
    cells |= {(8, size - 1 - i) for i in range(8)} | {(size - 1 - i, 8) for i in range(8)}
    return cells

# ---------------------------------------------------------------- clipboard
class Clip:
    """The Windows clipboard, text only. Every method answers None when it cannot (not Windows, or busy)."""
    def __init__(self):
        self.u = self.k = None
        self.tried = False
    def _load(self):
        self.tried = True
        if os.name != "nt":
            return
        try:
            u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
            V, I, U = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32   # handles and pointers are 64 bits wide: c_void_p
            for fn, args, res in ((u.GetClipboardSequenceNumber, [], U), (u.OpenClipboard, [V], I),
                                  (u.CloseClipboard, [], I), (u.IsClipboardFormatAvailable, [U], I),
                                  (u.GetClipboardData, [U], V), (k.GlobalLock, [V], V), (k.GlobalUnlock, [V], I),
                                  (k.GlobalSize, [V], ctypes.c_size_t)):
                fn.argtypes, fn.restype = args, res
            self.u, self.k = u, k
        except Exception:
            pass
    def _ready(self):
        if not self.tried:
            self._load()
        return self.u is not None
    def seq(self):
        """A number that changes whenever the clipboard does."""
        try:
            return int(self.u.GetClipboardSequenceNumber()) if self._ready() else None
        except Exception:
            return None
    def read(self):
        """The copied text ("" when it is not text), at most MAX_READ + 1 characters; None when busy."""
        if not self._ready():
            return None
        try:
            if not self.u.OpenClipboard(None):
                return None                                    # another program has it open
            try:
                if not self.u.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
                    return ""
                h = self.u.GetClipboardData(13)                # owned by the clipboard: never freed here
                p = self.k.GlobalLock(h) if h else None
                if not p:
                    return ""
                try:
                    n = min(self.k.GlobalSize(h) // 2, MAX_READ + 1)    # never read past the block
                    return ctypes.wstring_at(p, n).split("\0", 1)[0]
                finally:
                    self.k.GlobalUnlock(h)
            finally:
                self.u.CloseClipboard()
        except Exception:
            return None

# ---------------------------------------------------------------- the app
def make_link(url):
    """Everything shown for a copied address: the cleaned address, its site, and its QR code (None: too long)."""
    clean, removed = clean_url(url)
    return dict(url=clean, host=host_of(clean), removed=removed, qr=qr_encode(clean), n=len(clean.encode("utf-8")))

class App:
    def __init__(self, clip=None, mono=time.monotonic, persist=True, saved=None):
        self.clip, self.mono, self.persist = clip or Clip(), mono, persist
        d = saved if saved is not None else load_settings({"invert": False}) if persist else {}
        self.invert = isinstance(d, dict) and d.get("invert") is True
        self.link = None                       # the last address, in memory only
        self.shown, self.show_until = False, 0.0
        self.seq, self.next_poll, self.na = None, 0.0, False
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self):
        self.link = None
    def poll(self, force=False):
        m = self.mono()
        if m < self.next_poll and not force:
            return
        self.next_poll = m + POLL_S
        try:
            seq = self.clip.seq()
        except Exception:
            seq = None
        self.na = seq is None
        if seq is None or seq == self.seq:
            return
        if self.seq is None:                   # what was copied before the app started is left alone
            self.seq = seq
            return
        try:
            text = self.clip.read()
        except Exception:
            text = None
        if text is None:
            return                             # busy: the next poll tries again
        self.seq = seq
        url = find_url(text)
        text = None                            # anything else is dropped here, unseen
        if url:
            self.take(url)
    def take(self, url):
        try:
            self.link = make_link(url)
        except Exception:
            self.link = None
            return
        self.shown, self.show_until = True, self.mono() + SHOW_S
    def on_key(self, key):
        m = self.mono()
        if key == "F9":
            if self.shown:
                self.shown = False
            elif self.link:
                self.shown, self.show_until = True, m + SHOW_S
        elif key == "F10":
            self.invert = not self.invert
            if self.persist:
                save_settings({"invert": self.invert})
            if self.link:
                self.shown, self.show_until = True, m + SHOW_S
        self.hint_until = m + 5
    def snapshot(self):
        self.poll()
        m = self.mono()
        if self.shown and m >= self.show_until:
            self.shown = False
        hint = m < self.hint_until
        k = self.link
        if k and self.shown:
            q = k["qr"]
            if q is None:
                return dict(mode="long", host=k["host"], n=k["n"], hint=hint)
            return dict(mode="qr", rows=q["rows"], ver="V%d-%s" % (q["version"], q["level"]), host=k["host"], n=k["n"],
                        removed=k["removed"], invert=self.invert)
        if k:
            return dict(mode="hidden", host=k["host"], n=k["n"], hint=hint, invert=self.invert)
        return dict(mode="idle", na=self.na, hint=hint, invert=self.invert)

# ---------------------------------------------------------------- drawing
def qr_layout(size):
    """(module pixels, quiet zone in modules, total pixels): 3 px modules when they fit, a 2-module quiet zone where
    it fits the 86 px screen (version 6 gets a 1-module zone)."""
    k = 3 if (size + 4) * 3 <= H else 2
    qz = 2 if (size + 4) * k <= H else 1
    return k, qz, (size + 2 * qz) * k

def draw_qr(cv, rows, x, y, invert):
    size = len(rows)
    k, qz, total = qr_layout(size)
    dark, light = ((255, 255, 255), (0, 0, 0)) if invert else ((0, 0, 0), (255, 255, 255))
    cv.rect(x, y, total, total, light)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v == "1":
                cv.rect(x + (qz + c) * k, y + (qz + r) * k, k, k, dark)
    return total

def host_lines(host, width, size=7, most=3):
    """The site's name in lines of at most `width` pixels, broken after dots, the last cut with ".." if needed."""
    lines, cur = [], ""
    for part in re.findall(r"[^.]+\.?|\.", host):
        if cur and smooth_width(cur + part, size) > width:
            lines.append(cur); cur = part
        else:
            cur += part
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        while ln and smooth_width(ln, size) > width:
            ln = ln[:-1]
        out.append(ln)
    if len(lines) > most or any(a != b for a, b in zip(out, lines)):
        out = out[:most]
        last = out[-1]
        while last and smooth_width(last + "..", size) > width:
            last = last[:-1]
        out[-1] = last + ".."
    return out

def vtext(cv, s, x, y_bottom, size, color, weight=0.15):
    """Text turned a quarter left (read from bottom to top), its letters' tops facing left, starting at y_bottom."""
    tmp = Canvas()
    draw_smooth(tmp, s, 0, 1, size, color, weight)
    w = min(W, int(smooth_width(s, size, weight)) + 2)
    for tx in range(w):
        for ty in range(size + 4):
            i = (ty * W + tx) * 3
            px = tmp.px[i:i + 3]
            if any(px):
                cv.blend(x + ty, y_bottom - tx, (px[2], px[1], px[0]), 1.0)

def size_text(n):
    return "%d CHARS" % n if n < 1000 else "%d CH" % n

def render(s):
    cv = Canvas()
    mode = s["mode"]
    show, invert = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
    if mode == "qr":
        rows = s["rows"]
        total = qr_layout(len(rows))[2]
        y = (H - total) // 2
        draw_qr(cv, rows, X0, y, s["invert"])
        x = X0 + total + 4
        col = R - x + 1
        if col >= 36:                                         # a wide column: name, size and what was cleaned
            n = size_text(s["n"])
            n = n if smooth_width(n, 7) <= col else "%d CH" % s["n"]
            extra = [(n, LABEL2), (s["ver"], GRAY2)]
            if s["removed"]:
                extra.append(("CLEANED" if smooth_width("CLEANED", 7) <= col else "-%d" % s["removed"], SYS_GREEN))
            lines = host_lines(s["host"], col, 7, 3)
            ty = (H - (len(lines) + len(extra)) * 11 - 4) // 2 + 1
            for ln in lines:
                draw_smooth(cv, ln, x, ty, 7, LABEL, 0.16); ty += 11
            ty += 4
            for t, colr in extra:
                draw_smooth(cv, t, x, ty, 7, colr); ty += 11
        else:                                                  # a narrow column: the name read sideways
            host = s["host"]
            while host and smooth_width(host, 8) > H - 6:
                host = host[:-1]
            vtext(cv, host if host == s["host"] else host[:-2] + "..", x, H - 4, 8, LABEL, 0.16)
            vtext(cv, size_text(s["n"]), x + 13, H - 4, 7, SYS_GREEN if s["removed"] else LABEL2)
        return cv
    if mode == "long":
        header(cv, "LINK TOO LONG", SYS_ORANGE)
        lines = host_lines(s["host"], R - L + 1, 9, 2)
        for i, ln in enumerate(lines):
            csmooth(cv, ln, 22 + i * 14, 9, LABEL, 0.16)
        csmooth(cv, "%s, MAX %d" % (size_text(s["n"]), capacity(MAX_VERSION, "L")), 52, 7, LABEL2)
        footer(cv, "%s HIDE" % show if s["hint"] else "COPY A SHORTER LINK", GRAY1 if s["hint"] else GRAY2)
        return cv
    header(cv, "LINK TO QR", ACCENT, "INVERT" if s["invert"] else "")
    icon(cv, L + 13, 38)
    x = L + 33
    if mode == "hidden":
        draw_smooth(cv, "HIDDEN", x, 20, 9, LABEL, 0.17)
        for i, ln in enumerate(host_lines(s["host"], R - x + 1, 7, 2)):
            draw_smooth(cv, ln, x, 36 + i * 11, 7, LABEL2)
        footer(cv, "%s SHOWS IT AGAIN" % show)
        return cv
    if s["na"]:
        draw_smooth(cv, "CLIPBOARD --", x, 22, 8, LABEL, 0.16)
        draw_smooth(cv, "NEEDS WINDOWS", x, 38, 7, LABEL2)
    else:
        draw_smooth(cv, "COPY A", x, 18, 9, LABEL, 0.17)
        draw_smooth(cv, "WEB LINK", x, 31, 9, LABEL, 0.17)
        draw_smooth(cv, "IN ANY BROWSER", x, 47, 7, LABEL2)
    footer(cv, "%s INVERTS" % invert if s["hint"] else "ONLY LINKS ARE USED", GRAY1 if s["hint"] else GRAY2)
    return cv

def icon(cv, cx, cy):
    """A small QR-like sign: three finder squares and a few dots, in the page's colour."""
    for dx, dy in ((-11, -11), (5, -11), (-11, 5)):
        cv.rframe(cx + dx, cy + dy, 7, 7, 1.5, ACCENT, 1.5)
        cv.rect(cx + dx + 2, cy + dy + 2, 3, 3, ACCENT)
    for dx, dy in ((5, 5), (9, 7), (7, 10), (11, 11), (1, 1), (-2, 8), (9, -2)):
        cv.rect(cx + dx, cy + dy, 2, 2, LABEL2)

# ---------------------------------------------------------------- previews and checks
class FakeClip:
    """A clipboard for the checks: set() copies something new."""
    def __init__(self, text="", seq=1):
        self.text, self.n, self.busy, self.reads = text, seq, False, 0
    def set(self, text):
        self.text, self.n = text, self.n + 1
    def seq(self):
        return self.n
    def read(self):
        if self.busy:
            return None
        self.reads += 1
        return self.text

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

SAMPLE_LINKS = ("https://www.youtube.com/watch?v=aqz-KE-bpKQ&si=Xy12AbCdEfGh34Ij",
                "https://rog.asus.com/keyboards/keyboards/full-size/rog-azoth-extreme/?utm_source=newsletter"
                "&utm_medium=email&utm_campaign=launch",
                "https://en.wikipedia.org/wiki/QR_code#Standards")

def _app(link=None, invert=False):
    c, clip = FakeClock(), FakeClip()
    a = App(clip, c, persist=False, saved={"invert": invert})
    a.snapshot()
    if link:
        clip.set(link); c.t += POLL_S
        a.snapshot()
    a.hint_until = 0
    return a, c, clip

def previews():
    one = _app(SAMPLE_LINKS[0])[0].snapshot()
    two = _app(SAMPLE_LINKS[1])[0].snapshot()
    a, c, clip = _app()
    a.hint_until = c.t + 5
    return [("1_youtube.png", one), ("2_cleaned.png", two), ("3_waiting.png", a.snapshot())]

# reference symbols made independently with another QR library (segno 1.6.6, its spec-exact padding), same mask
REF_SYMBOLS = (("https://example.com", 2, "M", 1, (
    "1FD547F", "104DD41", "175C95D", "1749C5D", "174A45D", "105B441", "1FD557F", "0009700", "1467D25", "1B9FAEB",
    "12EE29D", "099F928", "03F5B61", "0D1D363", "1DD1FCD", "002B5B8", "1968DF2", "0010D11", "1FD6151", "1040B13",
    "174BBF3", "1749096", "1759FBB", "104B7F0", "1FDCD49")),
    ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", 3, "L", 6, (
    "1FDE647F", "10435241", "174AE15D", "17463F5D", "1747465D", "104A5141", "1FD5557F", "0019A100", "1B490A41",
    "0214E2B6", "0AF931E4", "06B05BC9", "005C2161", "090DF55F", "0EC42725", "1D0150B5", "14EFA108", "1D226B96",
    "1869EB49", "1802D5BC", "1F42CBFE", "0019F518", "1FC2E758", "104F6B12", "1757A3FA", "1754BDA1", "174BA437",
    "105E26ED", "1FD15798")))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- Reed-Solomon against the worked example of the standard (Annex I: "01234567", version 1-M)
    data = [0x10, 0x20, 0x0C, 0x56, 0x61, 0x80, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]
    check("RS codewords of the standard's example", rs_ecc(data, 10),
          [0xA5, 0x24, 0xD4, 0xC1, 0xED, 0x36, 0xC7, 0x87, 0x2C, 0x55])
    check("syndromes of a valid block are zero", rs_syndromes(data + rs_ecc(data, 10), 10), [0] * 10)
    check("a changed codeword is caught", any(rs_syndromes([data[0] ^ 1] + data[1:] + rs_ecc(data, 10), 10)), True)
    check("generator of degree 7 (table A.1)", [GF_LOG[c] for c in rs_generator(7)], [0, 87, 229, 146, 149, 238, 102, 21])
    # -- format information (table C.1)
    want = {("L", 0): "111011111000100", ("L", 1): "111001011110011", ("L", 2): "111110110101010",
            ("L", 3): "111100010011101", ("L", 4): "110011000101111", ("L", 5): "110001100011000",
            ("L", 6): "110110001000001", ("L", 7): "110100101110110", ("M", 0): "101010000010010",
            ("M", 1): "101000100100101", ("M", 2): "101111001111100", ("M", 3): "101101101001011",
            ("M", 4): "100010111111001", ("M", 5): "100000011001110", ("M", 6): "100111110010111",
            ("M", 7): "100101010100000"}
    check("format bits", {k: format(format_bits(*k), "015b") for k in want}, want)
    # -- capacities (table 7, byte mode) and version choice
    check("byte capacities L", [capacity(v, "L") for v in range(1, 7)], [17, 32, 53, 78, 106, 134])
    check("byte capacities M", [capacity(v, "M") for v in range(1, 7)], [14, 26, 42, 62, 84, 106])
    check("codewords per version", [sum(ECC_TABLE[v][lv][1]) + ECC_TABLE[v][lv][0] * len(ECC_TABLE[v][lv][1])
                                    for v in range(1, 7) for lv in "LM"],
          [26, 26, 44, 44, 70, 70, 100, 100, 134, 134, 172, 172])
    check("version choice", [choose_version(n) for n in (14, 15, 17, 18, 106, 107, 134, 135)],
          [(1, "M"), (1, "L"), (1, "L"), (2, "M"), (5, "L"), (6, "L"), (6, "L"), None])
    # -- the standard's example, fully: data codewords of "01234567" in byte mode differ, so build them from bits
    check("data codewords + pad", codewords(b"AB", 1, "M")[:5], [0x40, 0x24, 0x14, 0x20, 0xEC])
    # -- the whole symbol against a reference made by another library
    for text, v, level, mask, hexrows in REF_SYMBOLS:
        size = 17 + 4 * v
        q = qr_encode(text)
        check("reference %s: version, level, mask" % text, (q["version"], q["level"], q["mask"]), (v, level, mask))
        check("reference %s: every module" % text, q["rows"], tuple(format(int(h, 16), "0%db" % size) for h in hexrows))
    # -- structure of every version: finders, timing, alignment, dark module, format copies; and read back
    for v in range(1, 7):
        n = capacity(v, "L")
        text = ("https://example.org/" + "abcdefghij" * 14)[:n]
        q = qr_encode(text)
        rows, size = q["rows"], 17 + 4 * v
        check("v%d size" % v, (q["version"], len(rows), {len(r) for r in rows}), (v, size, {size}))
        finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
        for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
            check("v%d finder %d,%d" % (v, r0, c0), [rows[r0 + i][c0:c0 + 7] for i in range(7)], finder)
        check("v%d timing" % v, (rows[6][8:size - 8], "".join(rows[i][6] for i in range(8, size - 8))),
              (("10" * size)[:size - 16],) * 2)
        check("v%d dark module" % v, rows[size - 8][8], "1")
        if v > 1:
            a = ALIGN[v]
            check("v%d alignment" % v, [rows[a + i][a - 2:a + 3] for i in range(-2, 3)],
                  ["11111", "10001", "10101", "10001", "11111"])
        check("v%d reads back" % v, qr_decode(rows), (text, v, "L", q["mask"]))
        check("v%d best mask has the lowest penalty" % v,
              min(penalty([[int(ch) for ch in r] for r in qr_encode(text, k)["rows"]]) for k in range(8)),
              penalty([[int(ch) for ch in r] for r in rows]))
    for k in range(8):
        q = qr_encode("https://example.com/path?q=1", k)
        check("mask %d reads back" % k, qr_decode(q["rows"])[0::3], ("https://example.com/path?q=1", k))
    check("UTF-8 address", qr_decode(qr_encode("https://zh.wikipedia.org/wiki/二維碼")["rows"])[0],
          "https://zh.wikipedia.org/wiki/二維碼")
    check("too long for version 6", qr_encode("https://a.co/" + "x" * 122), None)
    check("just fits version 6", qr_encode("https://a.co/" + "x" * 121)["version"], 6)
    bad = list(qr_encode("https://example.com")["rows"])
    bad[12] = bad[12][:12] + ("0" if bad[12][12] == "1" else "1") + bad[12][13:]
    try:
        qr_decode(bad); check("a damaged symbol is caught", "read", "error")
    except ValueError:
        pass
    # -- web addresses: what counts, what is cleaned
    at = chr(64)
    for t in ("https://example.com", "  https://example.com/a?b=c#d \r\n", "HTTP://EXAMPLE.COM", "http://localhost:8080/x",
              "https://192.168.1.10/admin", "https://[2001:db8::1]:8443/", "https://zh.wikipedia.org/wiki/貓"):
        check("is a link: " + t.strip(), find_url(t), t.strip())
    for t in ("", "   ", "hello world", "example.com", "ftp://example.com/file", "https://", "https:///path",
              "https://example.com and more", "https://a.com\nhttps://b.com", "javascript:alert(1)",
              "https://bob:secret" + at + "example.com/", "https://bob" + at + "example.com", "https://intranet/",
              "https://exa mple.com", "https://example..com", "https://example.com:http/", "file:///C:/x.txt",
              "https://" + "a" * 3000 + ".com", "mailto:" + "x" + at + "example.com", "https://ex<am>ple.com"):
        check("not a link: " + t[:40], find_url(t), None)
    check("tracking removed", clean_url("https://site.com/p?id=7&utm_source=x&UTM_Medium=y&fbclid=Ab_1#top"),
          ("https://site.com/p?id=7#top", 3))
    check("all of the query was tracking", clean_url("https://site.com/p?gclid=1&si=2"), ("https://site.com/p", 2))
    check("empty # removed", clean_url("https://site.com/p?a=1#"), ("https://site.com/p?a=1", 0))
    check("everything else kept", clean_url("https://site.com/A%20b?x=1&&y=&ref=z;q#s=1&utm_x=2"),
          ("https://site.com/A%20b?x=1&&y=&ref=z;q#s=1&utm_x=2", 0))
    check("a key that only starts like one is kept", clean_url("https://s.com/?sid=1&simple=2&utm=3"),
          ("https://s.com/?sid=1&simple=2&utm=3", 0))
    check("host names", [host_of(u) for u in ("https://www.YouTube.com/watch", "http://localhost:8080",
                                              "https://[2001:db8::1]:8443/", "https://貓.tw/x")],
          ["YOUTUBE.COM", "LOCALHOST", "2001:DB8::1", "?.TW"])
    # -- the app: clipboard handling and privacy
    c, clip = FakeClock(), FakeClip("https://was-copied-before.com")
    a = App(clip, c, persist=False)
    check("what was copied before the start is ignored", (a.snapshot()["mode"], clip.reads), ("idle", 0))
    clip.set("my password is hunter2")
    c.t += POLL_S
    s = a.snapshot()
    check("plain text: ignored and not kept", (s["mode"], a.link, "hunter2" in repr(vars(a))), ("idle", None, False))
    clip.set(SAMPLE_LINKS[0]); c.t += 0.1
    check("polled only every 0.5 s", a.snapshot()["mode"], "idle")
    c.t += POLL_S
    s = a.snapshot()
    check("a link becomes a code", (s["mode"], s["host"], s["removed"], s["ver"]), ("qr", "YOUTUBE.COM", 1, "V3-L"))
    check("the tracking part is gone", a.link["url"], "https://www.youtube.com/watch?v=aqz-KE-bpKQ")
    reads = clip.reads
    c.t += POLL_S; a.snapshot()
    check("unchanged clipboard is not read again", clip.reads, reads)
    clip.set("some secret notes"); c.t += POLL_S
    s = a.snapshot()
    check("other text keeps the last link, unseen", (s["mode"], s["host"], "secret" in repr(vars(a))),
          ("qr", "YOUTUBE.COM", False))
    clip.busy = True; clip.set("https://busy.example.com"); c.t += POLL_S
    check("busy clipboard: tried again later", a.snapshot()["host"], "YOUTUBE.COM")
    clip.busy = False; c.t += POLL_S
    check("and read when free", a.snapshot()["host"], "BUSY.EXAMPLE.COM")
    a.on_key("F9")
    check("INS hides", a.snapshot()["mode"], "hidden")
    a.on_key("F9")
    check("INS shows it again", a.snapshot()["mode"], "qr")
    a.on_key("F10")
    check("INS+ENTER inverts", (a.snapshot()["invert"], a.invert), (True, True))
    c.t += SHOW_S + 1
    check("hidden after 3 minutes", a.snapshot()["mode"], "hidden")
    clip.set("https://" + "long.example.com/" + "p" * 150); c.t += POLL_S
    s = a.snapshot()
    check("too long", (s["mode"], s["host"], s["n"]), ("long", "LONG.EXAMPLE.COM", 175))
    a.stop()
    check("stop forgets the link", a.link, None)
    b = App(FakeClip(), c, persist=False, saved={"invert": "yes"})
    check("bad saved setting", b.invert, False)
    class NoClip:
        def seq(self): return None
        def read(self): return None
    s = App(NoClip(), c, persist=False).snapshot()
    check("no clipboard here", (s["mode"], s["na"]), ("idle", True))
    class Broken:
        def seq(self): raise OSError("x")
        def read(self): raise OSError("x")
    check("a failing clipboard does not crash", App(Broken(), c, persist=False).snapshot()["mode"], "idle")
    check("off Windows the real clipboard answers None", Clip().seq() is None or os.name == "nt", True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+ENTER": "F10", "INS+ESC": "QUIT"})
    # -- drawing: the code is drawn module by module and fits the screen
    for v in range(1, 7):
        size = 17 + 4 * v
        k, qz, total = qr_layout(size)
        check("v%d fits the screen" % v, (k >= 2, total <= H, X0 + total <= X1 + 1, qz >= (1 if v == 6 else 2)),
              (True, True, True, True))
    q = qr_encode(SAMPLE_LINKS[2])
    cv = render(dict(mode="qr", rows=q["rows"], ver="V3-L", host="EN.WIKIPEDIA.ORG", n=47, removed=0, invert=False))
    k, qz, total = qr_layout(len(q["rows"]))
    y0 = (H - total) // 2
    got = tuple("".join("1" if cv.px[((y0 + (qz + r) * k + 1) * W + X0 + (qz + c) * k + 1) * 3] < 128 else "0"
                        for c in range(len(q["rows"]))) for r in range(len(q["rows"])))
    check("the screen shows exactly the symbol", got, q["rows"])
    check("host lines fit", [smooth_width(ln, 7) <= 50 for ln in host_lines("VERY-LONG-SUBDOMAIN.EXAMPLE-SITE.CO.UK", 50)],
          [True] * 3)
    check("footers fit", [smooth_width(t, 7) <= R - L + 1 for t in ("INS+ENTER INVERTS", "ONLY LINKS ARE USED",
                                                                   "INS SHOWS IT AGAIN", "COPY A SHORTER LINK")], [True] * 4)
    for _, sn in previews():
        render(sn)
    for v in range(1, 7):
        q = qr_encode(("https://example.org/" + "abcdefghij" * 14)[:capacity(v, "L")])
        for inv in (False, True):
            render(dict(mode="qr", rows=q["rows"], ver="V", host="A" * 40, n=134, removed=2, invert=inv))
    for sn in (dict(mode="long", host="X" * 60, n=3000, hint=True), dict(mode="hidden", host="A.B.C", n=5, hint=False,
               invert=True), dict(mode="idle", na=True, hint=False, invert=False), dict(mode="idle", na=False, hint=True,
               invert=True)):
        render(sn)
    print("linkqr sim:", "ok" if ok else "FAILED")
    return ok
