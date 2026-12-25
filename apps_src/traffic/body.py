"""ROG AZOTH II Nearby Traffic.

A small map of the roads around you (OpenStreetMap, darkened for the screen) with the freeways drawn in live
congestion colours from Taiwan's MOTC TDX open data platform: green flowing, yellow busy, orange slow, red jammed.
A second view lists the slowest freeway sections nearby ("國1 南向 台北-三重 23 KM/H"), a third explains the colours.
Live traffic needs a free TDX account: put its client ID and secret on the store page. Without them the map still shows.
Keys (only these are swallowed, normal typing is untouched):
  INS next view (MAP / SLOWEST / LEGEND)   INS+LEFT / INS+RIGHT pan west / east   INS+UP / INS+DOWN pan north / south
  INS+ENTER zoom (11 / 12 / 13 / 14)   INS+BACKSPACE back to my place
  spare keys: F9 next view   F10 zoom   F11 back   F12 quit
Map: OpenStreetMap tiles (tile.openstreetmap.org, (c) OpenStreetMap contributors, ODbL), at most 2 x 2 tiles for the
view, each kept on disk for at least 7 days. Traffic: MOTC TDX freeway live traffic, section names and shapes
(tdx.transportdata.tw), every 2-5 minutes. Location: the store page's choice, or AUTO (approximate, from this PC's
internet address via ipwho.is / geojs.io). The TDX token stays in memory and is never shown or written anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, re, shutil, urllib.error, urllib.parse
# uses: net, image
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}   # F13-F16: keys
REPEAT = (0x7C, 0x7D, 0x7E, 0x7F)                                                                # the keyboard lacks
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+LEFT": "F13", "INS+RIGHT": "F14",
            "INS+UP": "F15", "INS+DOWN": "F16"}
VIEWS = ("map", "slowest", "legend")
ZOOMS = (11, 12, 13, 14)                 # tile zoom; tiles are shown at half size, so the view is 16 / 8 / 4 / 2 km wide
EVERY_MIN = (2, 3, 5)
OPT_DEFAULTS = {"place": "auto", "latlon": "", "zoom": 12, "every": 3, "tdx_id": "", "tdx_secret": ""}
MAP_TOP, MAP_H = 11, 65                   # the map fills rows 11..75 of the safe area
VW = X1 - X0 + 1
HALF = 128                                # a 256 px tile shown at half size
PAN_X, PAN_Y = 40, 24                     # one pan step in screen pixels
PAN_MAX = 0.003                           # how far the view may wander from home, in world units (about 100 km)
OPT_S, HINT_S, WORK_S = 5.0, 6.0, 1.0
UA = "AzothNearbyTraffic/1.0 (ROG AZOTH II keyboard screen app; +https://fatfudo-sys.github.io/azothiiiapp/)"
TILE_URL = "https://tile.openstreetmap.org/%d/%d/%d.png"
TILE_DAYS, TILE_KEEP_DAYS, TILE_FILES = 7, 30, 400      # fresh for 7 days, deleted after 30 or beyond 400 files
TDX = "https://tdx.transportdata.tw"
TOKEN_URL = TDX + "/auth/realms/TDXConnect/protocol/openid-connect/token"
LIVE_URL = TDX + "/api/basic/v2/Road/Traffic/Live/Freeway?%24format=JSON"
SECTION_URL = TDX + "/api/basic/v2/Road/Traffic/Section/Freeway?%24format=JSON"
SHAPE_URL = TDX + "/api/basic/v2/Road/Traffic/SectionShape/Freeway?%24format=JSON"
STATIC_DAYS = 7                           # section names and shapes rarely change
NEAR_KM = 25                              # the SLOWEST list looks this far from the middle of the view
ROW_PX, ROW_W = 11, 98                    # its Chinese: text height and the width left of the speed
EARTH_KM = 40075.0
LEVEL_COLOUR = (GRAY2, SYS_GREEN, SYS_YELLOW, SYS_ORANGE, SYS_RED)
LEVEL_TEXT = (("NO DATA", ""), ("80+", "FLOWING"), ("60-79", "BUSY"), ("40-59", "SLOW"), ("UNDER 40", "JAMMED"))
EMPTY_PX = bytes((16, 14, 14))            # blue, green, red of map area without a tile
DIRS = {"N": "北向", "S": "南向", "E": "東向", "W": "西向"}
# key, Chinese, English, latitude, longitude (city centres and a few places near freeway interchanges)
PLACES = (("taipei", "台北車站", "TAIPEI", 25.0478, 121.5170), ("neihu", "台北內湖", "NEIHU", 25.0796, 121.5752),
          ("banqiao", "新北板橋", "BANQIAO", 25.0143, 121.4672), ("xizhi", "新北汐止", "XIZHI", 25.0632, 121.6420),
          ("linkou", "新北林口", "LINKOU", 25.0775, 121.3892), ("keelung", "基隆", "KEELUNG", 25.1283, 121.7419),
          ("taoyuan", "桃園", "TAOYUAN", 24.9936, 121.3010), ("zhongli", "中壢", "ZHONGLI", 24.9537, 121.2257),
          ("hsinchu", "新竹", "HSINCHU", 24.8039, 120.9647), ("zhubei", "竹北", "ZHUBEI", 24.8387, 121.0177),
          ("miaoli", "苗栗", "MIAOLI", 24.5602, 120.8214), ("taichung", "台中", "TAICHUNG", 24.1477, 120.6736),
          ("changhua", "彰化", "CHANGHUA", 24.0809, 120.5385), ("nantou", "南投", "NANTOU", 23.9157, 120.6839),
          ("douliu", "斗六", "DOULIU", 23.7092, 120.5434), ("chiayi", "嘉義", "CHIAYI", 23.4801, 120.4491),
          ("tainan", "台南", "TAINAN", 22.9997, 120.2270), ("kaohsiung", "高雄", "KAOHSIUNG", 22.6273, 120.3014),
          ("pingtung", "屏東", "PINGTUNG", 22.6762, 120.4929), ("yilan", "宜蘭", "YILAN", 24.7570, 121.7533),
          ("hualien", "花蓮", "HUALIEN", 23.9872, 121.6015), ("taitung", "台東", "TAITUNG", 22.7583, 121.1444))
PLACE_BY_KEY = {p[0]: p for p in PLACES}

# ---------------------------------------------------------------- map maths (Web Mercator, as the OSM tiles use)
def world(lat, lon):
    """(u, v) in 0..1: the whole world as one square, u east, v south."""
    lat = max(-85.05112878, min(85.05112878, lat))
    s = math.sin(math.radians(lat))
    return ((lon + 180.0) / 360.0) % 1.0, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)

def latlon(u, v):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v)))), u * 360.0 - 180.0

def tile_of(lat, lon, z):
    u, v = world(lat, lon)
    n = 2 ** z
    return min(n - 1, int(u * n)), min(n - 1, max(0, int(v * n)))

def view_box(u, v, z):
    """(left, top, scale): the view's top-left corner in half-size tile pixels, and pixels per world unit."""
    scale = HALF * 2 ** z
    return int(math.floor(u * scale - VW / 2.0)), int(math.floor(v * scale - MAP_H / 2.0)), scale

def view_tiles(left, top, z):
    """The tiles (z, x, y) under the view: never more than 2 x 2."""
    n = 2 ** z
    xs = range(left // HALF, (left + VW - 1) // HALF + 1)
    ys = range(max(0, top // HALF), min(n - 1, (top + MAP_H - 1) // HALF) + 1)
    return [(z, x % n, y) for y in ys for x in xs]

def compose(tiles, left, top, z):
    """The map area as bytes (MAP_H rows of VW pixels, blue-green-red) cut from half-size tiles {(z, x, y): frame}."""
    n, out = 2 ** z, bytearray()
    for r in range(MAP_H):
        yy = top + r
        ty, iy = yy // HALF, yy % HALF
        xx = left
        while xx < left + VW:
            tx, ix = xx // HALF, xx % HALF
            take = min(HALF - ix, left + VW - xx)
            f = tiles.get((z, tx % n, ty)) if 0 <= ty < n else None
            if f:
                i = (iy * HALF + ix) * 3
                out += f[i:i + take * 3]
            else:
                out += EMPTY_PX * take
            xx += take
    return bytes(out)

_dark = {}

def dark_rgb(r, g, b):
    """An OpenStreetMap colour turned into a dark map: pale land nearly black, white streets grey, coloured main roads
    a muted version of their colour, water and parks dark blue and green, dark labels light."""
    lum = (r * 299 + g * 587 + b * 114) // 1000
    hi, lo = max(r, g, b), min(r, g, b)
    if r == hi and hi - lo > 40 and lum > 150:
        base = 46.0                                       # motorway, trunk, primary ...
    elif lum >= 252:
        base = 64.0                                       # streets
    elif lum >= 244:
        base = 18.0 + (lum - 244) * 46.0 / 8.0            # the soft edges of streets
    elif lum >= 228:
        base = 18.0                                       # land
    elif lum >= 150:
        base = 18.0 + (228 - lum) * 0.2                   # buildings, water, parks
    else:
        base = 70.0 + (150 - lum) * 0.8                   # labels
    return tuple(max(0, min(255, int(base + (c - lum) * 0.4))) for c in (r, g, b))

def dark_frame(frame):
    """A tile frame (blue, green, red bytes) in the dark style."""
    out = bytearray(len(frame))
    for i in range(0, len(frame) - 2, 3):
        key = frame[i:i + 3]
        c = _dark.get(key)
        if c is None:
            if len(_dark) > 20000:
                _dark.clear()
            r, g, b = dark_rgb(key[2], key[1], key[0])
            c = _dark[key] = bytes((b, g, r))
        out[i:i + 3] = c
    return bytes(out)

def decode_tile(data):
    """PNG bytes of a 256 px tile -> a half-size frame in the dark style, or None."""
    f = load_frame(data, HALF, HALF, "fill")
    return dark_frame(f) if f and len(f) == HALF * HALF * 3 else None

# ---------------------------------------------------------------- fetching
class HttpError(Exception):
    def __init__(self, code):
        super().__init__("HTTP %d" % code)
        self.code = code

def http_get(url, headers=None, data=None, limit=4_000_000, timeout=25):
    """GET (or POST with data) -> the body as bytes, gzip undone. Errors carry the status only (never a header)."""
    h = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise HttpError(e.code) from None
    if body[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(47)
        body = d.decompress(body, limit + 1)
        if d.unconsumed_tail:
            raise ValueError("response too large")
    if len(body) > limit:
        raise ValueError("response too large")
    return body

def locate():
    """(lat, lon) of this PC's internet address, city level."""
    try:
        j = http_json("https://ipwho.is/?fields=success,latitude,longitude")
        if j.get("success") and j.get("latitude") is not None:
            return float(j["latitude"]), float(j["longitude"])
    except Exception:
        pass
    j = http_json("https://get.geojs.io/v1/ip/geo.json")
    return float(j["latitude"]), float(j["longitude"])

class TileStore:
    """OpenStreetMap tiles on disk, in the app's data folder: fresh for TILE_DAYS, then fetched again when needed."""
    def __init__(self, folder):
        self.dir = folder
    def path(self, z, x, y):
        return os.path.join(self.dir, "%d_%d_%d.png" % (z, x, y))
    def read(self, key, now):
        """(bytes or None, still fresh?)"""
        p = self.path(*key)
        try:
            age = now - os.stat(p).st_mtime
            with open(p, "rb") as f:
                return f.read(2_000_000), age < TILE_DAYS * 86400
        except OSError:
            return None, False
    def write(self, key, data):
        try:
            os.makedirs(self.dir, exist_ok=True)
            p = self.path(*key)
            with open(p + ".tmp", "wb") as f:
                f.write(data)
            os.replace(p + ".tmp", p)
        except OSError:
            pass
    def prune(self, now):
        """Delete tiles not used for TILE_KEEP_DAYS, and the oldest beyond TILE_FILES."""
        try:
            files = []
            for name in os.listdir(self.dir):
                if name.endswith(".png"):
                    p = os.path.join(self.dir, name)
                    files.append((os.stat(p).st_mtime, p))
            files.sort(reverse=True)
            for i, (t, p) in enumerate(files):
                if i >= TILE_FILES or now - t > TILE_KEEP_DAYS * 86400:
                    os.remove(p)
        except OSError:
            pass

class TdxAuth:
    """The TDX access token (OAuth client credentials), kept in memory until shortly before it expires."""
    def __init__(self, post):
        self.post, self.tok, self.exp, self.who, self.fetches = post, None, 0.0, None, 0
    def token(self, cid, secret, now):
        if self.tok and self.who == (cid, secret) and now < self.exp - 120:
            return self.tok
        self.tok = None
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid,
                                       "client_secret": secret}).encode()
        self.fetches += 1
        j = json.loads(self.post(TOKEN_URL, body).decode("utf-8"))
        tok = j.get("access_token") if isinstance(j, dict) else None
        if not isinstance(tok, str) or not tok:
            raise ValueError("no token in the answer")
        life = j.get("expires_in")
        life = float(life) if isinstance(life, (int, float)) and life > 0 else 3600.0
        self.tok, self.exp, self.who = tok, now + life, (cid, secret)
        return tok
    def drop(self):
        self.tok = None

# ---------------------------------------------------------------- TDX data
def items(j, *names):
    """The list of records in a TDX answer: under one of `names`, or the answer itself when it is a list."""
    if isinstance(j, list):
        return [x for x in j if isinstance(x, dict)]
    if isinstance(j, dict):
        for n in names:
            if isinstance(j.get(n), list):
                return [x for x in j[n] if isinstance(x, dict)]
    return []

def road_short(name):
    """國道1號 -> 國1, 國道3甲 -> 國3甲, 台61線 -> 台61; anything else: its first characters."""
    s = str(name or "").strip()
    m = re.match(r"^國道\s*(\d+)\s*號?(甲|乙)?", s)
    if m:
        return "國" + m.group(1) + (m.group(2) or "")
    m = re.match(r"^[台臺](\d+)(甲|乙)?線?", s)
    if m:
        return "台" + m.group(1) + (m.group(2) or "")
    return s[:4]

def road_num(short):
    """國3甲 -> 3A, for the English fallback."""
    return "".join(ch for ch in short if ch.isdigit()) + ("A" if "甲" in short else "B" if "乙" in short else "")

def parse_wkt(s):
    """LINESTRING / MULTILINESTRING text -> lists of (lon, lat); anything unreadable is skipped."""
    out = []
    for part in re.findall(r"\(([^()]+)\)", str(s or "")):
        pts = []
        for pair in part.split(","):
            xy = pair.split()
            try:
                lon, lat = float(xy[0]), float(xy[1])
            except (IndexError, ValueError):
                continue
            if -180 <= lon <= 180 and -85 <= lat <= 85:
                pts.append((lon, lat))
        if len(pts) >= 2:
            out.append(pts)
    return out

def parse_static(sec_j, shape_j):
    """{SectionID: [road, direction, name, km, lines]}: lines are lists of [u, v] world points (shapes thinned to
    about 30 m). Sections without a usable shape are left out."""
    shapes = {}
    for sh in items(shape_j, "SectionShapes", "SectionShapeList"):
        sid = str(sh.get("SectionID") or "").strip()
        lines = parse_wkt(sh.get("Geometry"))
        if sid and lines:
            shapes[sid] = lines
    out = {}
    for s in items(sec_j, "Sections", "SectionList"):
        sid = str(s.get("SectionID") or "").strip()
        if sid not in shapes:
            continue
        rs = s.get("RoadSection") if isinstance(s.get("RoadSection"), dict) else {}
        a, b = str(rs.get("Start") or "").strip(), str(rs.get("End") or "").strip()
        name = ("%s-%s" % (a, b)) if a and b else str(s.get("SectionName") or "").strip()
        mile = s.get("SectionMile") if isinstance(s.get("SectionMile"), dict) else {}
        km = re.match(r"^\s*(\d+(?:\.\d+)?)\s*K", str(mile.get("StartKM") or ""))
        lines = []
        for pts in shapes[sid]:
            keep = []
            for lon, lat in pts:
                u, v = world(lat, lon)
                if not keep or abs(u - keep[-1][0]) + abs(v - keep[-1][1]) > 3e-7 or (lon, lat) == pts[-1]:
                    keep.append([round(u, 8), round(v, 8)])
            lines.append(keep)
        d = str(s.get("RoadDirection") or "").strip().upper()
        out[sid] = [road_short(s.get("RoadName")), d if d in DIRS else "", name[:20], km.group(1) if km else "", lines]
    return out

def parse_live(j):
    """({SectionID: (speed km/h or -1, congestion level text)}, "HH:MM" of the data or "")."""
    out = {}
    for t in items(j, "LiveTraffics", "LiveTrafficList"):
        sid = str(t.get("SectionID") or "").strip()
        if not sid:
            continue
        sp = t.get("TravelSpeed")
        try:
            sp = float(sp)
        except (TypeError, ValueError):
            sp = -1.0
        lv = t.get("CongestionLevel", t.get("CongestionLevelID", ""))
        out[sid] = (sp if 0 < sp < 250 else -1.0, str(lv if lv is not None else "").strip())
    at = j.get("UpdateTime") or j.get("SrcUpdateTime") if isinstance(j, dict) else ""
    m = re.search(r"T(\d\d):(\d\d)", str(at or ""))
    return out, ("%s:%s" % m.groups()) if m else ""

def level_of(speed, level=""):
    """0 no data, 1 flowing (80+ km/h), 2 busy (60-79), 3 slow (40-59), 4 jammed (under 40). The speed decides;
    without one, TDX's own congestion level (1-5) does."""
    if isinstance(speed, (int, float)) and 0 < speed < 250:
        return 1 if speed >= 80 else 2 if speed >= 60 else 3 if speed >= 40 else 4
    return {"1": 1, "2": 2, "3": 3, "4": 4, "5": 4}.get(str(level).strip(), 0)

def project(line, left, top, scale, side=1.3):
    """World points -> screen points, shifted `side` pixels to the right of the direction of travel, so that the two
    directions of a freeway show side by side."""
    pts = [((u * scale - left) + X0, (v * scale - top) + MAP_TOP) for u, v in line]
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    d = math.hypot(x1 - x0, y1 - y0)
    if d > 0:
        ox, oy = -(y1 - y0) / d * side, (x1 - x0) / d * side     # screen y grows downwards: right of travel
        pts = [(x + ox, y + oy) for x, y in pts]
    return tuple((round(x, 1), round(y, 1)) for x, y in pts)

def visible(pts):
    return any(X0 - 4 <= x <= X1 + 4 for x, _ in pts) and any(MAP_TOP - 4 <= y <= MAP_TOP + MAP_H + 4 for _, y in pts)

def clip_pts(pts):
    """Points of a polyline near the view only (long shapes would cost drawing time off screen)."""
    keep = [i for i, (x, y) in enumerate(pts) if X0 - 30 <= x <= X1 + 30 and MAP_TOP - 30 <= y <= MAP_TOP + MAP_H + 30]
    if not keep:
        return pts
    return pts[max(0, keep[0] - 1):keep[-1] + 2]

def parse_options(o):
    """(place key or "custom" / "auto", lat, lon, zoom, every minutes, client id, secret), all validated."""
    o = o if isinstance(o, dict) else {}
    ll = str(o.get("latlon") or "").replace("，", ",").strip()
    lat = lon = None
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$", ll)
    if m and abs(float(m.group(1))) <= 85 and abs(float(m.group(2))) <= 180:
        key, lat, lon = "custom", float(m.group(1)), float(m.group(2))
    elif o.get("place") in PLACE_BY_KEY:
        key = o["place"]
        lat, lon = PLACE_BY_KEY[key][3], PLACE_BY_KEY[key][4]
    else:
        key = "auto"
    z = o.get("zoom")
    z = int(z) if isinstance(z, (int, float)) and int(z) in ZOOMS else OPT_DEFAULTS["zoom"]
    ev = o.get("every")
    ev = int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_MIN else OPT_DEFAULTS["every"]
    cid = str(o.get("tdx_id") or "").strip()[:200]
    sec = str(o.get("tdx_secret") or "").strip()[:200]
    return key, lat, lon, z, ev, cid, sec

def backoff(fails):
    """Seconds to wait after `fails` failures in a row: 1, 2, 4 ... minutes, at most 15."""
    return min(900, 60 * 2 ** max(0, fails - 1))

# ---------------------------------------------------------------- Chinese text (the approach of the news and horoscope apps)
def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows."""
    WB, HB = 256, 24
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                 ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.face, self.fonts = gdi32, face, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t, self.missing = table, set()
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add((px, ch))
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: English instead
        return None

class Zh:
    """Chinese text for snapshots: rasters from GDI (Windows) or from a glyph table (previews), or None."""
    def __init__(self, text=None):
        self.text, self.ready, self.cache = text, text is not None, {}
    def ok(self):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        return self.text is not None
    def fit(self, s, px, width):
        """A raster of s, shortened until it is at most `width` pixels wide; None when GDI fails."""
        key = (s, px, width)
        if key not in self.cache:
            if len(self.cache) > 200:
                self.cache.clear()
            try:
                while len(s) > 1 and self.text.width(s, px) > width:
                    s = s[:-1]
                self.cache[key] = self.text.raster(s, px)
            except Exception:
                self.text = None
                return None
        return self.cache[key]

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; nothing outside the safe area."""
    _, rows = r
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, mono=time.monotonic, options=None, get=None, post=None, locate_fn=None,
                 store=None, decode=None, text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        self.get = get or (lambda url, headers=None: http_get(url, headers, limit=40_000_000))
        self.auth = TdxAuth(post or (lambda url, body: http_get(
            url, {"Content-Type": "application/x-www-form-urlencoded"}, body, limit=100_000)))
        self.locate = locate_fn or locate
        folder = os.path.dirname(SAVE)
        self.store = store if store is not None else (TileStore(os.path.join(folder, "osm_tiles")) if persist else None)
        self.static_path = os.path.join(folder, "azoth_traffic_freeway.json") if persist else None
        self.decode = decode or decode_tile
        self.zh = Zh(text)
        d = {"view": 0, "zoom": OPT_DEFAULTS["zoom"], "pan_u": 0.0, "pan_v": 0.0, "home": "", "opt_zoom": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["view"] < len(VIEWS):
            self.s["view"] = 0
        if self.s["zoom"] not in ZOOMS:
            self.s["zoom"] = OPT_DEFAULTS["zoom"]
        self.s["pan_u"] = max(-PAN_MAX, min(PAN_MAX, float(self.s["pan_u"])))
        self.s["pan_v"] = max(-PAN_MAX, min(PAN_MAX, float(self.s["pan_v"])))
        self.place, self.lat, self.lon, self.every, self.cid, self.secret = "auto", None, None, 3, "", ""
        self.opt_at = -1e9
        self.auto = None                                       # (lat, lon) found from the internet address
        self.wait = {}                                         # what -> (failures in a row, next try at)
        self.tiles, self.tile_err = {}, ""
        self.sections, self.live, self.live_at, self.data_time = None, None, 0.0, ""
        self.tdx_err, self.bad_key, self.key_seen = "", False, ("", "")
        self.scene_key, self.scene_ref, self.scene = None, (), None
        self.stop_flag, self.wake = threading.Event(), threading.Event()
        m = mono()
        self.hint_from, self.hint_until = m, m + HINT_S
    # ---- options and the view
    def _opts(self, force=False):
        m = self.mono()
        if m < self.opt_at and not force:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
        except Exception:
            o = {}
        key, lat, lon, z, ev, cid, sec = parse_options(o)
        home = key if key != "custom" else "%.4f,%.4f" % (lat, lon)
        if home != self.s["home"]:                             # a new place: start from its middle
            self.s.update(home=home, pan_u=0.0, pan_v=0.0)
        if z != self.s["opt_zoom"]:                            # the store page's zoom wins once each time it changes
            self.s.update(zoom=z, opt_zoom=z)
        if (cid, sec) != self.key_seen:                        # new credentials: try again at once
            self.key_seen, self.bad_key = (cid, sec), False
            self.wait.pop("token", None); self.wait.pop("static", None); self.wait.pop("live", None)
            self.auth.drop()
            self.wake.set()
        self.place, self.lat, self.lon, self.every, self.cid, self.secret = key, lat, lon, ev, cid, sec
    def home(self):
        """(lat, lon) of the chosen place, or None while AUTO has not found one."""
        if self.place == "auto":
            return self.auto
        return self.lat, self.lon
    def centre(self):
        h = self.home()
        if h is None:
            return None
        u, v = world(*h)
        return (u + self.s["pan_u"]) % 1.0, max(0.0, min(1.0, v + self.s["pan_v"]))
    def view_keys(self):
        c = self.centre()
        if c is None:
            return []
        left, top, _ = view_box(c[0], c[1], self.s["zoom"])
        return view_tiles(left, top, self.s["zoom"])
    def due(self, what, now):
        return now >= self.wait.get(what, (0, 0.0))[1]
    def failed(self, what, now, pause=None):
        fails = self.wait.get(what, (0, 0.0))[0] + 1
        self.wait[what] = (fails, now + (pause if pause is not None else backoff(fails)))
    # ---- the background work: one network request per call at most
    def work(self, now):
        """Find the place, then the tiles under the view, then the TDX data. Returns what it fetched ("" if nothing)."""
        if self.place == "auto" and self.auto is None:
            if not self.due("locate", now):
                return ""
            try:
                lat, lon = self.locate()
                if not (-85 <= lat <= 85 and -180 <= lon <= 180):
                    raise ValueError("bad location")
                self.auto = (lat, lon)
                self.wait.pop("locate", None)
            except Exception:
                self.failed("locate", now)
            return "locate"
        for key in self.view_keys():
            if key in self.tiles:
                continue
            data, fresh = self.store.read(key, now) if self.store else (None, False)
            if data is not None and fresh and self._put_tile(key, data):
                continue
            if not self.due(key, now):
                if data is not None:
                    self._put_tile(key, data)                  # waiting after a failure: the old tile meanwhile
                continue
            try:
                new = self.get(TILE_URL % key, None)
                if not self._put_tile(key, new):
                    raise ValueError("unreadable tile")
                if self.store:
                    self.store.write(key, new)
                self.wait.pop(key, None)
                self.tile_err = ""
            except Exception as e:
                self.tile_err = type(e).__name__
                self.failed(key, now)
                if data is not None:
                    self._put_tile(key, data)                  # an old tile is better than none
            return "tile"
        return self._tdx_work(now)
    def _put_tile(self, key, data):
        try:
            f = self.decode(data)
        except Exception:
            f = None
        if not f:
            return False
        t = dict(self.tiles)                                   # replaced as a whole: snapshot() may be reading it
        t[key] = f
        for k in list(t)[:-12]:                                # keep the dozen most recent tiles
            del t[k]
        self.tiles = t
        return True
    def _tdx(self, url, now):
        """A TDX answer as JSON; a refused token is fetched again once."""
        for attempt in (0, 1):
            try:
                tok = self.auth.token(self.cid, self.secret, now)
            except HttpError as e:
                if e.code in (400, 401, 403):
                    self.bad_key = True
                raise
            try:
                return json.loads(self.get(url, {"authorization": "Bearer " + tok, "Accept": "application/json"}))
            except HttpError as e:
                if e.code != 401 or attempt:
                    raise
                self.auth.drop()
    def _tdx_work(self, now):
        if not (self.cid and self.secret) or self.bad_key:
            return ""
        if self.sections is None:
            if not self.due("static", now):
                return ""
            cached = self._read_static(now)
            if cached is not None and cached[1]:
                self.sections = cached[0]
                return ""
            try:
                sec = self._tdx(SECTION_URL, now)
                shape = self._tdx(SHAPE_URL, now)
                self.sections = parse_static(sec, shape)
                if not self.sections:
                    raise ValueError("no sections")
                self._write_static(now)
                self.wait.pop("static", None)
            except Exception as e:
                self.tdx_err = "KEY" if self.bad_key else type(e).__name__
                self.failed("static", now, 600 if self.bad_key else None)
                if cached is not None:
                    self.sections = cached[0]
            return "static"
        if now - self.live_at < self.every * 60 or not self.due("live", now):
            return ""
        try:
            live, at = parse_live(self._tdx(LIVE_URL, now))
            if not live:
                raise ValueError("no live data")
            self.live, self.live_at, self.data_time, self.tdx_err = live, now, at, ""
            self.wait.pop("live", None)
        except Exception as e:
            self.tdx_err = "KEY" if self.bad_key else type(e).__name__
            self.failed("live", now, 600 if self.bad_key else None)
        return "live"
    def _read_static(self, now):
        """(sections, still fresh?) from the disk cache, or None."""
        if not self.static_path:
            return None
        try:
            with open(self.static_path, encoding="utf-8") as f:
                d = json.load(f)
            secs = d["sections"]
            if not isinstance(secs, dict) or not secs:
                return None
            return secs, now - float(d["at"]) < STATIC_DAYS * 86400
        except (OSError, ValueError, KeyError, TypeError):
            return None
    def _write_static(self, now):
        if self.static_path:
            try:
                with open(self.static_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump({"at": now, "sections": self.sections}, f, ensure_ascii=False, separators=(",", ":"))
                os.replace(self.static_path + ".tmp", self.static_path)
            except OSError:
                pass
    def _run(self):
        if self.store:
            self.store.prune(self.now())
        while not self.stop_flag.is_set():
            try:
                did = self.work(self.now())
            except Exception:                                  # never let the worker die
                did = ""
            self.wake.wait(0.2 if did == "tile" else WORK_S)
            self.wake.clear()
    def start(self):
        self._opts(True)
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stop_flag.set(); self.wake.set()
        if self.persist:
            save_settings(self.s)
    # ---- keys
    def on_key(self, key):
        self._opts()
        z = self.s["zoom"]
        step_u, step_v = PAN_X / (HALF * 2.0 ** z), PAN_Y / (HALF * 2.0 ** z)
        if key == "F9":
            self.s["view"] = (self.s["view"] + 1) % len(VIEWS)
        elif key == "F10":
            self.s["zoom"] = ZOOMS[(ZOOMS.index(z) + 1) % len(ZOOMS)] if z in ZOOMS else ZOOMS[0]
        elif key == "F11":
            self.s.update(pan_u=0.0, pan_v=0.0, view=0)
        elif key in ("F13", "F14", "F15", "F16"):
            du = {"F13": -step_u, "F14": step_u}.get(key, 0.0)
            dv = {"F15": -step_v, "F16": step_v}.get(key, 0.0)
            self.s["pan_u"] = max(-PAN_MAX, min(PAN_MAX, self.s["pan_u"] + du))
            self.s["pan_v"] = max(-PAN_MAX, min(PAN_MAX, self.s["pan_v"] + dv))
            self.s["view"] = 0
        if self.persist:
            save_settings(self.s)
        m = self.mono()
        self.hint_from, self.hint_until = m, m + HINT_S
        self.wake.set()                                        # the worker fetches the new tiles at once
    # ---- the picture
    def _scene(self, c, z):
        """(map bytes or None, segments, my place on screen or None, slowest rows): kept until something changes."""
        ref, key = (self.tiles, self.sections, self.live), (c, z, self.home())
        if key == self.scene_key and all(x is y for x, y in zip(ref, self.scene_ref)):
            return self.scene
        tiles, secs, live = ref
        left, top, scale = view_box(c[0], c[1], z)
        bg = compose(tiles, left, top, z) if tiles else None
        segs, near = [], []
        lat0 = latlon(*c)[0]
        km_per = EARTH_KM * math.cos(math.radians(lat0))
        for sid, sec in (secs or {}).items():
            try:
                road, d, name, km, lines = sec
                sp, lv = (live or {}).get(sid, (-1.0, ""))
                level = level_of(sp, lv) if live else 0
                for line in lines:
                    pts = project(line, left, top, scale)
                    if visible(pts):
                        segs.append((level, clip_pts(pts)))
                if live and sp > 0:
                    mu, mv = lines[0][len(lines[0]) // 2]
                    dist = math.hypot(mu - c[0], mv - c[1]) * km_per
                    if dist <= NEAR_KM:
                        near.append((sp, road, d, name, km, level_of(sp, lv)))
            except (TypeError, ValueError, IndexError):
                continue                                       # one odd section is skipped, not the map
        segs.sort(key=lambda s: s[0])                          # the jams are drawn last, on top
        near.sort(key=lambda r: (r[0], r[1], r[2]))
        h = self.home()
        mark = None
        if h:
            hu, hv = world(*h)
            mx, my = (hu * scale - left) + X0, (hv * scale - top) + MAP_TOP
            if X0 + 3 <= mx <= X1 - 3 and MAP_TOP + 3 <= my <= MAP_TOP + MAP_H - 3:
                mark = (round(mx, 1), round(my, 1))
        self.scene_key, self.scene_ref, self.scene = key, ref, (bg, tuple(segs), mark, tuple(near[:4]))
        return self.scene
    def status(self):
        """What the map has to say instead of (or besides) traffic: a tuple of lines, or ()."""
        if not (self.cid and self.secret):
            return ("ADD TDX KEY", "ON THE STORE PAGE")
        if self.bad_key:
            return ("TDX KEY REFUSED", "CHECK STORE PAGE")
        if self.live is None:
            return ("TDX: " + self.tdx_err.upper()[:12],) if self.tdx_err else ("LOADING TRAFFIC",)
        return ()
    def snapshot(self):
        self._opts()
        m, now = self.mono(), self.now()
        view, z = VIEWS[self.s["view"]], self.s["zoom"]
        hint = 0 if m >= self.hint_until else min(3, 1 + int((m - self.hint_from) * 3 / HINT_S))
        old = self.live is not None and (now - self.live_at > self.every * 60 * 2 + 60)     # two updates missed
        base = dict(view=view, zoom=z, hint=hint, msg=self.status(), time=self.data_time, old=old,
                    place=self.place, every=self.every)
        c = self.centre()
        if c is None:
            return dict(base, wait="LOCATING" if self.place == "auto" else "NO PLACE", bg=None, segs=(), mark=None,
                        rows=())
        bg, segs, mark, near = self._scene(c, z)
        rows = ()
        if view == "slowest":
            zh = self.zh.ok()
            out = []
            for sp, road, d, name, km, level in near:
                text = ("%s%s %s" % (road, DIRS.get(d, ""), name)).strip() if zh else ""
                r = self.zh.fit(text, ROW_PX, ROW_W) if zh else None
                en = "%s %s %s" % ("FWY " + road_num(road), d, (km + "K") if km else "")
                out.append((r, en.strip(), int(round(sp)), level))
            rows = tuple(out)
        return dict(base, wait="", bg=bg if view == "map" else None, segs=segs if view == "map" else (),
                    mark=mark if view == "map" else None, rows=rows, near=len(near))

# ---------------------------------------------------------------- drawing
def copyright_mark(cv, x, y, color):
    """A small (c) sign: the smooth typeface has none."""
    cv.ring(x + 3.5, y + 3.5, 3.2, 1.0, color)
    cv.ring(x + 3.5, y + 3.5, 1.3, 1.0, color, 0.72, 40)

def hint_text(stage):
    if stage == 1:
        return "%s NEXT VIEW" % ins_label("F9", INS_KEYS)
    if stage == 2:
        return "%s ZOOM" % ins_label("F10", INS_KEYS)
    return "INS+ARROWS MOVE"

def map_right(s):
    """The header's right side on the map: the time of the traffic data (or OLD) and the zoom."""
    return ("OLD " if s["old"] else (s["time"] + " ") if s["time"] else "") + "Z%d" % s["zoom"]

def legend_line(s):
    return "MOTC TDX  EVERY %d MIN" % s["every"]

def render_map(cv, s):
    if s["bg"]:
        bg = s["bg"]
        for r in range(MAP_H):
            i = ((MAP_TOP + r) * W + X0) * 3
            cv.px[i:i + VW * 3] = bg[r * VW * 3:(r + 1) * VW * 3]
    for level, pts in s["segs"]:
        cv.polyline(list(pts), 2.0, LEVEL_COLOUR[level])
    if s["mark"]:
        x, y = s["mark"]
        cv.dot(x, y, 3.2, (0, 0, 0))
        cv.dot(x, y, 2.2, LABEL)
    cv.rect(0, 0, W, MAP_TOP, BLACK)                          # whatever crossed the edges of the map goes
    cv.rect(0, MAP_TOP + MAP_H, W, H - MAP_TOP - MAP_H, BLACK)
    cv.rect(0, 0, X0, H, BLACK)
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    if s["hint"]:
        csmooth(cv, hint_text(s["hint"]), 2, 7, GRAY1, 0.15)
    else:
        header(cv, "TRAFFIC", SYS_ORANGE, map_right(s), SYS_ORANGE if s["old"] else LABEL2)
    if s["wait"]:
        csmooth(cv, s["wait"], 38, 8, LABEL2, 0.15)
    elif s["msg"]:
        n = len(s["msg"])
        cv.rrect(L + 2, 43 - n * 7, R - L - 3, n * 14 + 4, 5, GRAY6, 0.88)
        for i, ln in enumerate(s["msg"]):
            csmooth(cv, ln, 46 - n * 7 + i * 14, 8 if smooth_width(ln, 8) <= R - L - 8 else 7, LABEL, 0.16)
    copyright_mark(cv, L, 77, GRAY1)
    draw_smooth(cv, "OPENSTREETMAP", L + 10, 77, 7, GRAY1, 0.15)

def render_slowest(cv, s):
    header(cv, "SLOWEST", SYS_ORANGE, "KM/H")
    if s["wait"] or s["msg"]:
        lines = (s["wait"],) if s["wait"] else s["msg"]
        for i, ln in enumerate(lines):
            csmooth(cv, ln, 32 + i * 14 - (len(lines) - 1) * 7, 8 if smooth_width(ln, 8) <= R - L else 7, LABEL2, 0.15)
    elif not s["rows"]:
        csmooth(cv, "NO FREEWAY", 30, 8, LABEL2, 0.15)
        csmooth(cv, "WITHIN %d KM" % NEAR_KM, 44, 8, LABEL2, 0.15)
    for i, (r, en, sp, level) in enumerate(s["rows"]):
        y = 15 + i * 15
        col = LEVEL_COLOUR[level]
        if r:
            blit(cv, r, L, y - 2, LABEL)
        else:
            draw_smooth(cv, en, L, y + 2, 7, LABEL, 0.15)
        rsmooth(cv, str(sp), R, y + 1, 9, col, 0.17)
    if s["hint"]:
        footer(cv, hint_text(s["hint"]))
    elif s["rows"] and s["time"]:
        footer(cv, ("OLD DATA " if s["old"] else "TDX ") + s["time"], SYS_ORANGE if s["old"] else GRAY2)

def render_legend(cv, s):
    header(cv, "LEGEND", SYS_ORANGE, "KM/H")
    for i in range(4):
        level = i + 1
        y = 15 + i * 12
        cv.polyline([(L + 1, y + 3.5), (L + 13, y + 3.5)], 2.6, LEVEL_COLOUR[level])
        draw_smooth(cv, LEVEL_TEXT[level][0], L + 19, y, 7, LABEL, 0.15)
        rsmooth(cv, LEVEL_TEXT[level][1], R, y, 7, LABEL2, 0.15)
    draw_smooth(cv, legend_line(s), L, 64, 7, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, hint_text(s["hint"]))
    else:
        copyright_mark(cv, L, 77, GRAY1)
        draw_smooth(cv, "OPENSTREETMAP", L + 10, 77, 7, GRAY1, 0.15)

DRAW = {"map": render_map, "slowest": render_slowest, "legend": render_legend}

def render(s):
    cv = Canvas()
    DRAW[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqtl81u1DAQx99lz0Xyt+O+StWDZ+y8RNUjQggqQEjtpRJHONIDEvA8gMRbMP5MQjdLAkS7kX/ricf/zHjsvTpwfji/Ojw5nF/Is4sDY+xwtuOOqDZZXl6e"
    "HcjRhS0+WO850pJjbVnfWgMbu92mlkAcEfmqj99baX5y2/wUAKrc8pyJ2HollpYNUbTfDOQWp2a2Ixumip1BBM52ze/b5+c0Q86nKS6NjhPWC/5oKYrh8Ocx"
    "T9DQ/LXE2PRckvf96fut8ryck/CdAHPcq1h623wUjIVGBt1EHBnIRpxCKlBW8ioNq/tz+SoEuS3jwPbKe3m3Ko/nT6OQP42QlRnMSGd5CEDJjhZmfaM59Vwj"
    "FTNJk0ZxJDO/G9O9e8Qo+8w2yru5OxE9sSBs5ICumG72UV9O3EBfX6OAglnDyupBOaCJmlfiUqKUjVwe02KPXvlOJIPdHb1XH7cmpxzmkcW5dMq3VDQKJeAG"
    "a+IGAO8G7xZjljLDxryeQn0OazYeozG9Swhst7zXb7bKc3NBEmaFBkJI3t2RVYN5ZU6ENcuPEmXfbM3WrJjWnvqL6N2/2CQvpvccA47duRigFnZabkB9oZJQ"
    "ijvRUg6ocvjJkgQA9pQTSnjT+tBqP8DY09GlulNorIVz3C/v7XZ53QHFxBgz9GnGvNYa6XQ1El4p1QWJmEPUCMgwNOIhYuh9lpKFO/2v8h4eNu97sKAwbdqV"
    "yooKlcJ/pLbthcXMhg3yvt5tludtp7TUU05CLwNTgU+tVFblSt+MZMizLgcAV2pXIatmRE0VJ8sd0ftxu7FymuxN1KOVBzDoB51Jeio0bdLSU3n3SbrIhyuO"
    "9GGljnLaE8E1YlyjZp28RKegUk58ZypJ5h13rFnukXf/4YQ8tZKOi50un7vy6mjn1WG0sy2EyupEXqOxjayjUbwp5CCP6X0axbnqQYvj3vlGee8+rcmzCyJf"
    "MYzoOqFFkUmTNtWJzsl86mOO0nik52Krjnx6zs5HMYsxq4fQiE6AMDDQu6P35XY9eqqToFebsqOeK63hjrNaD1U65htRKQXDpR27CFJag2mWdKJMrdZnc9a2"
    "Pqq8OPJaf6Vjks4Rqo6pKVxuYD4XE/74PLUq7+ezm3V5XEhty18V2tUgDtbmPyRC0hXSLSWSSvtASDdZopdTNZS/LtIpFZSCo7SwVHWU4k/QFejL+yEwX2ZX"
    "9K6vfwHj0D28"
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

def png_bytes(w, h, rows):
    """A PNG (8-bit RGB) from rows of bytes: sample tiles for the previews and checks."""
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

# OpenStreetMap's own colours, so that the sample tiles go through the dark style like real ones
OSM_LAND, OSM_STREET, OSM_WATER = (242, 239, 233), (255, 255, 255), (170, 211, 223)
OSM_PARK, OSM_BUILDING, OSM_PRIMARY = (200, 250, 204), (217, 208, 201), (252, 214, 164)
_tiles_made = {}

def sample_tile(z, x, y):
    """A made-up 256 px tile in OSM colours, continuous across tiles: blocks of streets, a river, parks, avenues."""
    key = (z, x, y)
    if key not in _tiles_made:
        k = 2 ** (z - 12)                                      # the pattern keeps its size on the ground
        rows = []
        for py in range(256):
            gy = (y * 256 + py) / k
            row = bytearray()
            for px in range(256):
                gx = (x * 256 + px) / k
                if abs((gy % 900) - 450 - 50 * math.sin(gx / 110.0)) < 16:
                    c = OSM_WATER
                elif (gx % 230) < 5 or (gy % 170) < 5:
                    c = OSM_PRIMARY
                elif (gx % 46) < 2 or (gy % 38) < 2:
                    c = OSM_STREET
                elif int(gx // 46 + gy // 38) % 9 == 0:
                    c = OSM_PARK
                elif int(gx // 23 + 3 * (gy // 19)) % 4 == 0:
                    c = OSM_BUILDING
                else:
                    c = OSM_LAND
                row += bytes(c)
            rows.append(row)
        _tiles_made[key] = png_bytes(256, 256, rows)
    return _tiles_made[key]

# freeway sections around Taipei for the previews and checks, in TDX's own format
SAMPLE_SECTIONS = {"Sections": [
    {"SectionID": "0010", "SectionName": "台北交流道到三重交流道", "RoadID": "000010", "RoadName": "國道1號",
     "RoadDirection": "S", "RoadSection": {"Start": "台北", "End": "三重"}, "SectionMile": {"StartKM": "25K+300"}},
    {"SectionID": "0011", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "三重", "End": "台北"},
     "SectionMile": {"StartKM": "23K+000"}},
    {"SectionID": "0012", "RoadName": "國道1號", "RoadDirection": "S", "RoadSection": {"Start": "圓山", "End": "台北"}},
    {"SectionID": "0013", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "台北", "End": "圓山"}},
    {"SectionID": "0014", "RoadName": "國道1號", "RoadDirection": "S", "RoadSection": {"Start": "內湖", "End": "圓山"}},
    {"SectionID": "0015", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "圓山", "End": "內湖"}},
    {"SectionID": "0030", "RoadName": "國道3號", "RoadDirection": "S", "RoadSection": {"Start": "木柵", "End": "新店"}},
    {"SectionID": "0031", "RoadName": "國道3號", "RoadDirection": "N", "RoadSection": {"Start": "新店", "End": "木柵"}},
    {"SectionID": "0099", "RoadName": "國道5號", "RoadDirection": "S"},                         # no shape: left out
    "not a record",
]}
SAMPLE_SHAPES = {"SectionShapes": [
    {"SectionID": "0010", "Geometry": "LINESTRING(121.5050 25.0610,121.4900 25.0640,121.4750 25.0660)"},
    {"SectionID": "0011", "Geometry": "LINESTRING(121.4750 25.0660,121.4900 25.0640,121.5050 25.0610)"},
    {"SectionID": "0012", "Geometry": "LINESTRING (121.5270 25.0705, 121.5150 25.0640, 121.5050 25.0610)"},
    {"SectionID": "0013",
     "Geometry": "MULTILINESTRING((121.5050 25.0610,121.5150 25.0640),(121.5150 25.0640,121.5270 25.0705))"},
    {"SectionID": "0014", "Geometry": "LINESTRING(121.5800 25.0760,121.5550 25.0760,121.5400 25.0730,121.5270 25.0705)"},
    {"SectionID": "0015", "Geometry": "LINESTRING(121.5270 25.0705,121.5400 25.0730,121.5550 25.0760,121.5800 25.0760)"},
    {"SectionID": "0030", "Geometry": "LINESTRING(121.5700 24.9950,121.5450 24.9750)"},
    {"SectionID": "0031", "Geometry": "LINESTRING(121.5450 24.9750,121.5700 24.9950)"},
    {"SectionID": "0040", "Geometry": "LINESTRING(nonsense)"},
]}
SAMPLE_LIVE = {"UpdateTime": "2026-12-02T08:41:00+08:00", "UpdateInterval": 60, "LiveTraffics": [
    {"SectionID": "0010", "TravelSpeed": 23, "TravelTime": 180, "CongestionLevel": "3"},
    {"SectionID": "0011", "TravelSpeed": 88, "CongestionLevel": "1"},
    {"SectionID": "0012", "TravelSpeed": 58, "CongestionLevel": "2"},
    {"SectionID": "0013", "TravelSpeed": "74", "CongestionLevel": "1"},
    {"SectionID": "0014", "TravelSpeed": 31, "CongestionLevel": "3"},
    {"SectionID": "0015", "TravelSpeed": 92, "CongestionLevel": "1"},
    {"SectionID": "0030", "TravelSpeed": 46, "CongestionLevel": "2"},
    {"SectionID": "0031", "TravelSpeed": -99, "CongestionLevel": "-99"},
    {"SectionID": "", "TravelSpeed": 10},
]}

class FakeNet:
    """TDX and the tile server as the previews and checks see them: canned answers, counted, failures on demand."""
    def __init__(self):
        self.calls, self.fail, self.token_fail, self.expired = [], set(), 0, False
        self.tokens = 0
    def get(self, url, headers=None):
        self.calls.append(url.split("?")[0].rsplit("/", 2)[-2:] if "tdx" in url else ["tile"])
        if "tile" in self.fail and "openstreetmap" in url or "tdx" in self.fail and "tdx" in url:
            raise HttpError(503)
        if "openstreetmap" in url:
            z, x, y = (int(v) for v in url[:-4].rsplit("/", 3)[1:])
            return sample_tile(z, x, y)
        if self.expired:
            self.expired = False
            raise HttpError(401)
        if not (headers or {}).get("authorization", "").startswith("Bearer tok"):
            raise HttpError(401)
        j = SAMPLE_LIVE if "/Live/" in url else SAMPLE_SHAPES if "SectionShape" in url else SAMPLE_SECTIONS
        return json.dumps(j).encode()
    def post(self, url, body):
        self.calls.append(["token"])
        if self.token_fail:
            raise HttpError(self.token_fail)
        self.tokens += 1
        return json.dumps({"access_token": "tok%d" % self.tokens, "expires_in": 86400, "token_type": "Bearer"}).encode()

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _app(text="glyphs", net=None, **opts):
    c, wall = FakeClock(), FakeClock(1_790_000_000.0)
    net = net or FakeNet()
    o = dict(OPT_DEFAULTS, **opts)
    a = App(now=wall, mono=c, options=lambda: dict(o), get=net.get, post=net.post, locate_fn=lambda: (25.0478, 121.517),
            text=preview_text() if text == "glyphs" else text, persist=False)
    return a, c, wall, net, o

def settle(a, c, wall, n=20):
    for _ in range(n):
        a.snapshot()
        a.work(wall.t)
        wall.t += 1; c.t += 1

def previews(text=None):
    text = text or preview_text()
    a, c, wall, _, _ = _app(text, latlon="25.060,121.525", tdx_id="demo", tdx_secret="demo")
    settle(a, c, wall)
    c.t += HINT_S
    one = a.snapshot()
    a.on_key("F9"); c.t += HINT_S
    two = a.snapshot()
    b, cb, wb, _, _ = _app(text, place="taichung", zoom=13)
    settle(b, cb, wb, 8)
    cb.t += HINT_S
    three = b.snapshot()
    return [("1_map.png", one), ("2_slowest.png", two), ("3_no_key.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else half of that."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # tile maths
    def classic(lat, lon, z):                                  # the formula as the OSM wiki writes it
        n = 2 ** z
        r = math.radians(lat)
        return int((lon + 180.0) / 360.0 * n), int((1.0 - math.asinh(math.tan(r)) / math.pi) / 2.0 * n)
    spots = [(25.0478, 121.517), (22.6273, 120.3014), (51.5, -0.12), (-33.86, 151.2), (0.0, 0.0), (60.0, -150.0)]
    check("tiles like the OSM wiki", [tile_of(la, lo, z) for la, lo in spots for z in (0, 5, 12, 15)],
          [classic(la, lo, z) for la, lo in spots for z in (0, 5, 12, 15)])
    check("Taipei at zoom 12", tile_of(25.0478, 121.517, 12), (3430, 1753))
    back = [latlon(*world(la, lo)) for la, lo in spots]
    check("lat/lon round trip", all(abs(a - la) < 1e-9 and abs(b - lo) < 1e-9 for (a, b), (la, lo) in zip(back, spots)), True)
    check("the poles are clamped", (abs(world(89.9, 0)[1]) < 1e-6, abs(world(-89.9, 0)[1] - 1) < 1e-6), (True, True))
    many = []
    for i in range(400):
        u, v = (i * 0.618034) % 1.0, 0.2 + (i * 0.414214) % 0.6
        for z in ZOOMS:
            left, top, _ = view_box(u, v, z)
            many.append(len(view_tiles(left, top, z)))
    check("never more than 2 x 2 tiles", max(many) <= 4 and min(many) >= 1, True)
    check("tiles at the date line wrap", sorted(view_tiles(-10, 100, 2)), [(2, 0, 0), (2, 0, 1), (2, 3, 0), (2, 3, 1)])
    frames = {(3, x, y): bytes((x * 30, y * 30, 7)) * (HALF * HALF) for x in range(8) for y in range(8)}
    m = compose(frames, 100, 120, 3)
    check("compose: size", len(m), VW * MAP_H * 3)
    check("compose: corners from the right tiles", (m[0:3], m[(VW - 1) * 3:VW * 3], m[-3:]),
          (bytes((0, 0, 7)), bytes((30, 0, 7)), bytes((30, 30, 7))))
    check("compose: a missing tile is dark", compose({}, 0, 0, 3)[:3], EMPTY_PX)
    check("compose: above the top row", compose(frames, 0, -200, 3)[:3], EMPTY_PX)
    # the dark style
    land, street, water = dark_rgb(*OSM_LAND), dark_rgb(*OSM_STREET), dark_rgb(*OSM_WATER)
    check("dark map: land darker than streets", sum(land) < sum(street) and max(land) < 40, True)
    check("dark map: water stays blue", water[2] > water[0], True)
    check("dark map: labels turn light", sum(dark_rgb(40, 40, 40)) > 300, True)
    png = png_bytes(4, 4, [bytes(OSM_LAND) * 4] * 4)
    f = decode_tile(png)
    check("a PNG tile decodes to a dark frame", (len(f), f[:3]), (HALF * HALF * 3, bytes(dark_rgb(*OSM_LAND)[::-1])))
    check("junk is not a tile", (decode_tile(b"<html>"), decode_tile(b"")), (None, None))
    # the tile cache on disk
    folder = tempfile.mkdtemp(prefix="azoth_traffic_")
    try:
        st = TileStore(folder)
        check("cache: nothing yet", st.read((12, 1, 2), 5000.0), (None, False))
        st.write((12, 1, 2), b"abc")
        t0 = os.stat(st.path(12, 1, 2)).st_mtime
        check("cache: fresh", st.read((12, 1, 2), t0 + 6 * 86400), (b"abc", True))
        check("cache: older than 7 days", st.read((12, 1, 2), t0 + 7 * 86400 + 1), (b"abc", False))
        for i in range(5):
            st.write((12, i, 9), b"x")
            os.utime(st.path(12, i, 9), (t0 - i * 10 * 86400, t0 - i * 10 * 86400))
        st.prune(t0)
        check("cache: tiles unused for 30 days go", sorted(os.listdir(folder)),
              ["12_0_9.png", "12_1_2.png", "12_1_9.png", "12_2_9.png", "12_3_9.png"])
        net = FakeNet()
        a = App(now=FakeClock(t0), mono=FakeClock(), options=lambda: dict(OPT_DEFAULTS, place="taipei"), get=net.get,
                post=net.post, store=st, text=BoxText(), persist=False)
        a._opts(True)
        keys = a.view_keys()
        for k in keys:
            st.write(k, sample_tile(*k))
        for _ in range(6):
            a.work(t0 + 100)
        check("cache: fresh tiles are not fetched", (net.calls, sorted(a.tiles) == sorted(keys)), ([], True))
        a.tiles = {}
        net.fail.add("tile")
        for _ in range(6):
            a.work(t0 + 8 * 86400)
        check("cache: stale tiles are fetched again, and used when that fails",
              (len(net.calls), sorted(a.tiles) == sorted(keys), a.tile_err), (len(keys), True, "HttpError"))
        n = len(net.calls)
        a.tiles = {}
        for _ in range(6):
            a.work(t0 + 8 * 86400 + 10)
        check("cache: no tile is re-fetched while it waits, the old one shows", (len(net.calls), len(a.tiles)), (n, len(keys)))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    # TDX token
    net, wallt = FakeNet(), [5000.0]
    auth = TdxAuth(net.post)
    t1 = auth.token("id", "sec", wallt[0])
    check("token fetched once and kept", (t1, auth.token("id", "sec", wallt[0] + 3600), auth.fetches), ("tok1", "tok1", 1))
    check("token renewed before it expires", (auth.token("id", "sec", wallt[0] + 86400 - 100), auth.fetches), ("tok2", 2))
    check("new credentials, new token", (auth.token("id2", "sec", wallt[0] + 86400), auth.fetches), ("tok3", 3))
    auth.drop()
    check("a dropped token is fetched again", (auth.token("id2", "sec", wallt[0] + 86400), auth.fetches), ("tok4", 4))
    bad = TdxAuth(lambda url, body: b'{"error": "invalid_client"}')
    try:
        bad.token("a", "b", 0.0)
        check("an answer without a token is an error", False, True)
    except ValueError:
        pass
    # the app with TDX
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="demo", tdx_secret="s3cret")
    v = a.snapshot()
    check("before any data", (v["msg"], v["bg"]), (("LOADING TRAFFIC",), None))
    settle(a, c, wall)
    v = a.snapshot()
    check("one token, section data once, live once", ([x for x in net.calls if x != ["tile"]],),
          ([["token"], ["Section", "Freeway"], ["SectionShape", "Freeway"], ["Live", "Freeway"]],))
    check("the map is there", (v["msg"], v["time"], len(v["bg"]), v["mark"] is not None), ((), "08:41", VW * MAP_H * 3, True))
    check("sections in view, coloured", sorted({lv for lv, _ in v["segs"]}), [1, 2, 3, 4])
    check("the secret and the token are never in a snapshot", any(w in repr(v) for w in ("s3cret", "tok1", "Bearer")), False)
    check("tiles: at most four", len([x for x in net.calls if x == ["tile"]]) <= 4, True)
    n = len(net.calls)
    settle(a, c, wall, 100)
    check("live data is not fetched before its time", len(net.calls), n)
    wall.t += 3 * 60
    settle(a, c, wall, 2)
    check("then it is, with the same token", net.calls[n:], [["Live", "Freeway"]])
    net.expired = True
    wall.t += 3 * 60
    settle(a, c, wall, 2)
    check("a refused token is renewed once", net.calls[n + 1:], [["Live", "Freeway"], ["token"], ["Live", "Freeway"]])
    net.fail.add("tdx")
    times = []
    for _ in range(4000):
        wall.t += 1
        if a.work(wall.t) == "live":
            times.append(wall.t)
        if len(times) == 4:
            break
    gaps = [round(y - x) for x, y in zip(times, times[1:])]
    check("errors back off", gaps, [60, 120, 240])
    check("old data is kept and marked", (a.snapshot()["msg"], a.snapshot()["old"], a.tdx_err), ((), True, "HttpError"))
    net.fail.discard("tdx")
    wall.t += 900
    settle(a, c, wall, 3)
    check("and recovers", (a.tdx_err, a.snapshot()["old"]), ("", False))
    o["every"] = 7
    c.t += OPT_S
    a.snapshot()
    check("a bad interval falls back", a.every, 3)
    # no key, a refused key
    a, c, wall, net, o = _app(BoxText(), place="taipei")
    settle(a, c, wall)
    v = a.snapshot()
    check("no key: the map, and a message", (v["msg"], v["bg"] is not None, [x for x in net.calls if x != ["tile"]]),
          (("ADD TDX KEY", "ON THE STORE PAGE"), True, []))
    net.token_fail = 401
    o.update(tdx_id="x", tdx_secret="y")
    c.t += OPT_S
    settle(a, c, wall)
    check("a refused key is said so and not hammered", (a.snapshot()["msg"], net.calls.count(["token"])),
          (("TDX KEY REFUSED", "CHECK STORE PAGE"), 1))
    net.token_fail = 0
    o.update(tdx_secret="z")
    c.t += OPT_S
    settle(a, c, wall, 5)
    check("a new key is tried at once", (a.snapshot()["msg"], a.bad_key), ((), False))
    # parsing odd data
    secs = parse_static(SAMPLE_SECTIONS, SAMPLE_SHAPES)
    check("sections with shapes only", sorted(secs), ["0010", "0011", "0012", "0013", "0014", "0015", "0030", "0031"])
    check("a section", secs["0010"][:4], ["國1", "S", "台北-三重", "25"])
    check("MULTILINESTRING gives two lines", len(secs["0013"][4]), 2)
    check("odd answers", (parse_static({}, {}), parse_static([], None), parse_static({"Sections": "x"}, [1, 2])), ({}, {}, {}))
    check("wkt", parse_wkt("LINESTRING(1 2, 3 4, x y, 500 1)"), [[(1.0, 2.0), (3.0, 4.0)]])
    check("wkt nonsense", (parse_wkt(None), parse_wkt("POINT(1 2)"), parse_wkt(12)), ([], [], []))
    live, at = parse_live(SAMPLE_LIVE)
    check("live", (live["0010"], live["0013"], live["0031"], at, "" in live),
          ((23.0, "3"), (74.0, "1"), (-1.0, "-99"), "08:41", False))
    check("odd live answers",
          (parse_live(None), parse_live([{"SectionID": 5, "TravelSpeed": None}]), parse_live({"UpdateTime": 3})),
          (({}, ""), ({"5": (-1.0, "")}, ""), ({}, "")))
    check("road names", [road_short(x) for x in ("國道1號", "國道3甲", "國道 5 號", "台61線", "臺62甲線", None, "環河快速道路")],
          ["國1", "國3甲", "國5", "台61", "台62甲", "", "環河快速"])
    check("English road numbers", [road_num(x) for x in ("國1", "國3甲", "")], ["1", "3A", ""])
    # congestion colours
    check("levels from speed", [level_of(s) for s in (110, 80, 79.9, 60, 45, 40, 39, 5, 0, -99, 300, None)],
          [1, 1, 2, 2, 3, 3, 4, 4, 0, 0, 0, 0])
    check("levels from TDX's level", [level_of(-1, x) for x in ("1", "2", "3", "4", "5", "-99", None)], [1, 2, 3, 4, 4, 0, 0])
    check("speed wins over the level", level_of(25, "1"), 4)
    # projection onto the view
    u, v0 = world(25.05, 121.52)
    left, top, scale = view_box(u, v0, 12)
    p = project([[u, v0], [u + 10 / scale, v0]], left, top, scale, 0)
    check("the middle of the view is the middle of the map",
          (abs(p[0][0] - X0 - VW / 2.0) <= 1, abs(p[0][1] - MAP_TOP - MAP_H / 2.0) <= 1), (True, True))
    check("ten pixels east", round(p[1][0] - p[0][0], 1), 10.0)
    east = project([[u, v0], [u + 10 / scale, v0]], left, top, scale)
    west = project([[u + 10 / scale, v0], [u, v0]], left, top, scale)
    check("driving on the right: eastbound south of westbound", east[0][1] > west[0][1], True)
    check("off the view", (visible(((0, 0), (5, 5))), visible(((50, 30), (60, 40)))), (False, True))
    long = tuple((X0 - 500 + i * 10.0, 40.0) for i in range(120))
    check("long shapes are clipped near the view", len(clip_pts(long)) < 30, True)
    # panning and zoom
    a, c, wall, net, o = _app(BoxText(), place="taipei", zoom=12)
    a.snapshot()
    u0, v0 = a.centre()
    a.on_key("F14")
    check("INS+> pans east by 40 pixels", round((a.centre()[0] - u0) * HALF * 2 ** 12, 3), 40.0)
    a.on_key("F13"); a.on_key("F13")
    check("INS+< pans west", round((a.centre()[0] - u0) * HALF * 2 ** 12, 3), -40.0)
    a.on_key("F15")
    check("INS+UP pans north", round((a.centre()[1] - v0) * HALF * 2 ** 12, 3), -24.0)
    a.on_key("F16"); a.on_key("F16")
    check("INS+DOWN pans south", round((a.centre()[1] - v0) * HALF * 2 ** 12, 3), 24.0)
    for _ in range(400):
        a.on_key("F14")
    check("panning stops at about 100 km", a.s["pan_u"], PAN_MAX)
    a.on_key("F11")
    check("INS+BACKSPACE: home", (a.centre(), a.s["view"]), ((u0, v0), 0))
    zs = []
    for _ in range(4):
        a.on_key("F10"); zs.append(a.s["zoom"])
    check("INS+ENTER cycles the zoom", zs, [13, 14, 11, 12])
    vs = []
    for _ in range(3):
        a.on_key("F9"); vs.append(a.snapshot()["view"])
    check("INS walks the views", vs, ["slowest", "legend", "map"])
    a.on_key("F9"); a.on_key("F15")
    check("panning shows the map", a.snapshot()["view"], "map")
    o["zoom"] = 14; c.t += OPT_S; a.snapshot()
    check("a new zoom on the store page wins", a.s["zoom"], 14)
    a.on_key("F10"); c.t += OPT_S; a.snapshot()
    check("then the keys decide", a.s["zoom"], 11)
    o["place"] = "kaohsiung"; c.t += OPT_S; a.snapshot()
    check("a new place starts at its middle", (a.s["pan_u"], a.s["pan_v"], round(latlon(*a.centre())[0], 4)),
          (0.0, 0.0, 22.6273))
    # options
    check("options: lat,lon wins", parse_options({"latlon": " 24.15 , 120.67", "place": "taipei"})[:3],
          ("custom", 24.15, 120.67))
    check("options: full-width comma", parse_options({"latlon": "24.15，120.67"})[:3], ("custom", 24.15, 120.67))
    check("options: bad lat,lon", [parse_options({"latlon": x})[0] for x in ("95,10", "abc", "1,2,3", "24.1")], ["auto"] * 4)
    check("options: unknown place", parse_options({"place": "atlantis"})[0], "auto")
    check("options: zoom and interval", [parse_options({"zoom": z, "every": e})[3:5] for z, e in
                                         ((13, 5), (16, 1), ("12", "2"), (11.0, 2.0))],
          [(13, 5), (12, 3), (12, 3), (11, 2)])
    check("options: not a dict", parse_options(None)[0], "auto")
    check("options: keys trimmed", parse_options({"tdx_id": " a ", "tdx_secret": 5})[5:], ("a", "5"))
    # AUTO location
    a, c, wall, net, o = _app(BoxText())
    v = a.snapshot()
    check("AUTO: locating first", (v["wait"], a.work(wall.t), a.home()), ("LOCATING", "locate", (25.0478, 121.517)))
    def nowhere():
        raise OSError("offline")
    b = App(now=wall, mono=c, options=lambda: dict(OPT_DEFAULTS), get=net.get, post=net.post, locate_fn=nowhere,
            text=BoxText(), persist=False)
    b.snapshot()
    check("AUTO: a failure waits", (b.work(wall.t), b.work(wall.t + 1), b.home()), ("locate", "", None))
    check("AUTO: odd answers are refused", (App(locate_fn=lambda: (500, 1), persist=False).work(1.0),), ("locate",))
    # SLOWEST list
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="d", tdx_secret="d")
    settle(a, c, wall)
    a.on_key("F9")
    v = a.snapshot()
    check("slowest first", [(r[2], r[3]) for r in v["rows"]], [(23, 4), (31, 4), (46, 3), (58, 3)])
    check("rows in Chinese", (v["rows"][0][0][0] <= ROW_W, v["rows"][0][1]), (True, "FWY 1 S 25K"))
    a.zh.text = None
    v = a.snapshot()
    check("without Chinese: English rows", [r[1] for r in v["rows"]][:2], ["FWY 1 S 25K", "FWY 1 S"])
    o["place"] = "hualien"; c.t += OPT_S
    check("nothing near", a.snapshot()["rows"], ())
    # misc
    check("hints fit", [smooth_width(hint_text(k), 7) <= R - L + 1 for k in (1, 2, 3)], [True] * 3)
    check("header fits", all(smooth_width("TRAFFIC", 8, 0.17) + 6 + smooth_width(map_right(
        {"old": old, "time": "23:59", "zoom": 14}), 8, 0.14) <= R - L + 1 for old in (True, False)), True)
    check("legend line fits", smooth_width(legend_line({"every": 5}), 7) <= R - L + 1, True)
    check("message lines fit", all(smooth_width(x, 7) <= R - L - 8 for x in ("TDX KEY REFUSED", "CHECK STORE PAGE",
                                                                         "ADD TDX KEY", "ON THE STORE PAGE")), True)
    check("INS chords", ins_table(KEYS, INS_KEYS)["INS+LEFT"], "F13")
    check("hint labels", (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)), ("INS", "INS+ENTER"))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("App() without arguments starts no thread and fetches nothing", App(persist=False).snapshot()["wait"], "LOCATING")
    g = preview_text()
    previews(g)
    check("the glyph table covers the previews", sorted(g.missing), [])
    snaps = [p for _, p in previews()]
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="d", tdx_secret="d")
    snaps.append(a.snapshot())
    settle(a, c, wall)
    for k in ("F9", "F9", "F9", "F14", "F14", "F16", "F10", "F10", "F9"):
        a.on_key(k); snaps.append(a.snapshot()); c.t += HINT_S / 2; snaps.append(a.snapshot())
    a.on_key("F9"); a.zh.text = None; snaps.append(a.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s" % sn["view"], False, True)
                break
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("traffic sim:", "ok" if ok else "FAILED")
    return ok
