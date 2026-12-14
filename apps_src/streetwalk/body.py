"""ROG AZOTH II Street Walk.

Drops you at a random place in Google Street View and walks slowly forward on its own: a step every few seconds, now
and then a turn at a corner, a look around, and after a few minutes a jump to somewhere else. No keys at all.
It needs no API key: a real Edge or Chrome runs hidden, opens the ordinary Google Maps page, presses the arrow keys in
it and sends small screenshots of the picture to the keyboard. Sign in to your own Google account once with the
"show window" switch on the store page (the sign-in is kept in a profile folder inside the app's data folder).
Automated use of the Google Maps website is outside Google's terms of service, can break whenever Google changes the
page, and may bring up a "verify you are not a robot" page (the app then pauses and asks for the window).
Keys: none. Nothing is swallowed and INS is not touched; F12 or Ctrl+Alt+Q quits.
Where the places come from: a built-in list of cities with Street View coverage in 24 regions (the store page sets how
likely each region is), or one start place of your own (a name, looked up once on OpenStreetMap Nominatim, or lat,lon).
Needs Windows + Edge or Chrome + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, collections, random, re, shutil, urllib.parse, urllib.request
# uses: image, cdp
KEYS = {}                              # no keys at all: the kit then installs no INS layer either
REPEAT = ()
ACCENT = SYS_CYAN
FW, FH = X1 - X0 + 1, H                # the picture covers the safe area, full height
VIEW = (960, 540)                      # the hidden browser's viewport (16:9)
# The part of the page that is sent to the keyboard: the middle of the viewport, which cuts away the search box, layer
# buttons and footer of Google Maps; the aspect is 119:86 like the screen so "fill" crops nothing more.
CLIP = (134, 20, 692, 500)
SHOT = (238, 172)                      # screenshot size: twice the screen's, so the JPEG decoder can halve it
SHOT_EVERY = 0.55                      # seconds between screenshots (the screen takes ~1.8 frames a second anyway)
SHOT_QUALITY = 55
FRESH_S = 25                           # a picture older than this is not shown any more
INTRO_S, OPTS_S = 6.0, 4.0
VEIL = 0.6
# --- walking. Every number here is a guess that cannot be checked without the real Google page.
DEG_PER_S = 60.0                       # UNVERIFIED: how fast Street View turns while an arrow key is held (degrees / second)
SPEEDS = {"slow": 6.0, "normal": 4.0, "fast": 2.5}          # seconds between forward steps
TURN_RATES = {"low": 0.15, "normal": 0.30, "high": 0.50}    # chance of turning before a step
JITTER = 0.25                          # every wait is the nominal time x (1 +- 25 %)
PRESS_MS, SETTLE_S = 80, 1.2           # how long ArrowUp is held, and how long to wait before reading the new URL
SMALL_TURN, CORNER, CORNER_SHARE = (20, 45), 90, 0.25       # degrees; a quarter of the turns are corners
LOOK_EVERY, LOOK_DEG, LOOK_CHUNK = (8, 15), (60, 120), 30   # a look around every 8-15 steps, in pieces of 30 degrees
BLOCK_TURN, BLOCK_LIMIT = (90, 180), 3                      # after a blocked step turn this much; 3 in a row: jump
LOAD_S, POLL_S, VERIFY_POLL_S, OFFLINE_S = 20.0, 0.5, 3.0, 15.0
HOP_MAX = 60
OPTION_DEFAULTS = None                 # filled below, once the regions are known
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")
NOMINATIM = "https://nominatim.openstreetmap.org/search?q=%s&format=jsonv2&limit=1"
AGENT = "azoth-streetwalk/1.0 (ROG AZOTH II keyboard app; one lookup of a start place the user typed)"
# Opened in the visible window for the one-time sign-in (UNVERIFIED address; Google may redirect it).
SIGNIN_URL = "https://accounts.google.com/ServiceLogin?service=local&continue=https%3A%2F%2Fwww.google.com%2Fmaps"
# UNVERIFIED GUESSES at the parts of the Google Maps page that sit on top of the picture; they are hidden by injected CSS
# and the screenshot is cropped (CLIP) as a second line of defence. Google renames these things from time to time.
HIDE_SELECTORS = [
    "#searchbox", "#omnibox-container", ".searchbox-container", "#minimap", ".minimap", "#layer-switcher",
    "#zoom", ".widget-zoom", "#compass", ".compass", "#watermark", "#scene-footer", ".scene-footer", "#fineprint",
    "#titlecard", ".widget-titlecard", "#image-header", "#runway-expand-button", "#assistive-chips", "#vasquette",
    ".app-viewcard-strip", "#minimap-container", "header", "footer", "[aria-label*='Report a problem']",
]
HIDE_CSS = (", ".join(HIDE_SELECTORS) + " { display: none !important; }\n"
            "html, body { overflow: hidden !important; cursor: none !important; }")
VERIFY_WORDS = ("unusual traffic", "not a robot", "captcha", "verify it's you", "verify it’s you")
NOPANO_WORDS = ("no imagery", "street view is not available", "streetview is not available", "no street view")

# ---------------------------------------------------------------- the places
# region id: (default weight, [(label, latitude, longitude, radius in km), ...]). Cities with Street View coverage; the
# radius keeps the random point inside the dense part of the city (a point with no road nearby just gets "no imagery").
REGIONS = {
    "japan": (5, [("TOKYO, JAPAN", 35.681, 139.767, 8), ("OSAKA, JAPAN", 34.693, 135.502, 5), ("KYOTO, JAPAN", 35.011,
        135.768, 4),
                  ("SAPPORO, JAPAN", 43.062, 141.354, 4), ("FUKUOKA, JAPAN", 33.590, 130.402, 4),
                  ("NAGOYA, JAPAN", 35.181, 136.906, 4), ("YOKOHAMA, JAPAN", 35.444, 139.638, 4),
                  ("KOBE, JAPAN", 34.690, 135.196, 3), ("SENDAI, JAPAN", 38.268, 140.869, 3),
                  ("HIROSHIMA, JAPAN", 34.385, 132.455, 3), ("NAHA, JAPAN", 26.212, 127.679, 3)]),
    "taiwan": (5, [("TAIPEI, TAIWAN", 25.034, 121.565, 6), ("TAICHUNG, TAIWAN", 24.147, 120.674, 4),
                   ("KAOHSIUNG, TAIWAN", 22.627, 120.301, 5), ("TAINAN, TAIWAN", 22.999, 120.227, 4),
                   ("HUALIEN, TAIWAN", 23.977, 121.607, 3), ("HSINCHU, TAIWAN", 24.804, 120.968, 3),
                   ("TAOYUAN, TAIWAN", 24.993, 121.301, 3)]),
    "korea": (1, [("SEOUL, KOREA", 37.566, 126.978, 7), ("BUSAN, KOREA", 35.180, 129.076, 5), ("DAEGU, KOREA", 35.871,
        128.601, 4),
                  ("JEJU, KOREA", 33.499, 126.531, 3), ("INCHEON, KOREA", 37.456, 126.705, 3)]),
    "southeast_asia": (1, [("SINGAPORE", 1.352, 103.820, 8), ("BANGKOK, THAILAND", 13.756, 100.502, 6),
                           ("KUALA LUMPUR, MALAYSIA", 3.139, 101.687, 5), ("CHIANG MAI, THAILAND", 18.788, 98.985, 3),
                           ("GEORGE TOWN, MALAYSIA", 5.414, 100.329, 3), ("JAKARTA, INDONESIA", -6.200, 106.845, 5),
                           ("MANILA, PHILIPPINES", 14.599, 120.984, 4)]),
    "hongkong_macau": (1, [("HONG KONG", 22.300, 114.170, 5), ("HONG KONG ISLAND", 22.282, 114.158, 3),
                           ("MACAU", 22.198, 113.544, 2.5)]),
    "usa_west": (2, [("LOS ANGELES, USA", 34.052, -118.244, 10), ("SAN FRANCISCO, USA", 37.774, -122.419, 5),
                     ("SEATTLE, USA", 47.606, -122.332, 5), ("PORTLAND, USA", 45.515, -122.679, 5),
                     ("SAN DIEGO, USA", 32.716, -117.161, 6), ("LAS VEGAS, USA", 36.114, -115.173, 6),
                     ("PHOENIX, USA", 33.448, -112.074, 7)]),
    "usa_east": (2, [("NEW YORK, USA", 40.758, -73.985, 8), ("BOSTON, USA", 42.360, -71.058, 4),
                     ("WASHINGTON, USA", 38.907, -77.037, 5), ("PHILADELPHIA, USA", 39.952, -75.165, 5),
                     ("MIAMI, USA", 25.762, -80.192, 6), ("ATLANTA, USA", 33.749, -84.388, 6)]),
    "usa_central": (2, [("CHICAGO, USA", 41.878, -87.630, 8), ("HOUSTON, USA", 29.760, -95.370, 8),
                        ("DALLAS, USA", 32.777, -96.797, 7), ("DENVER, USA", 39.739, -104.990, 6),
                        ("NEW ORLEANS, USA", 29.951, -90.072, 4), ("MINNEAPOLIS, USA", 44.978, -93.265, 5),
                        ("AUSTIN, USA", 30.267, -97.743, 5), ("NASHVILLE, USA", 36.163, -86.781, 5)]),
    "canada": (1, [("TORONTO, CANADA", 43.653, -79.383, 7), ("VANCOUVER, CANADA", 49.283, -123.121, 5),
                   ("MONTREAL, CANADA", 45.502, -73.567, 6), ("CALGARY, CANADA", 51.045, -114.057, 6),
                   ("OTTAWA, CANADA", 45.421, -75.697, 5), ("QUEBEC, CANADA", 46.813, -71.208, 3)]),
    "mexico": (1, [("MEXICO CITY, MEXICO", 19.433, -99.133, 8), ("GUADALAJARA, MEXICO", 20.659, -103.349, 5),
                   ("MONTERREY, MEXICO", 25.686, -100.316, 5), ("CANCUN, MEXICO", 21.161, -86.851, 4)]),
    "southamerica": (1, [("SAO PAULO, BRAZIL", -23.551, -46.633, 8), ("RIO DE JANEIRO, BRAZIL", -22.907, -43.173, 6),
                         ("BUENOS AIRES, ARGENTINA", -34.604, -58.382, 8), ("SANTIAGO, CHILE", -33.449, -70.669, 6),
                         ("LIMA, PERU", -12.046, -77.043, 5), ("BOGOTA, COLOMBIA", 4.711, -74.072, 5),
                         ("MONTEVIDEO, URUGUAY", -34.901, -56.164, 4)]),
    "uk_ireland": (2, [("LONDON, UK", 51.507, -0.128, 8), ("EDINBURGH, UK", 55.953, -3.189, 3), ("MANCHESTER, UK", 53.481,
        -2.243, 4),
                       ("DUBLIN, IRELAND", 53.350, -6.260, 4), ("BIRMINGHAM, UK", 52.486, -1.890, 4),
                       ("GLASGOW, UK", 55.864, -4.252, 4), ("CARDIFF, UK", 51.482, -3.179, 3)]),
    "france": (2, [("PARIS, FRANCE", 48.857, 2.352, 6), ("LYON, FRANCE", 45.764, 4.836, 4), ("MARSEILLE, FRANCE", 43.296,
        5.370, 4),
                   ("BORDEAUX, FRANCE", 44.838, -0.579, 3), ("NICE, FRANCE", 43.710, 7.262, 3),
                   ("TOULOUSE, FRANCE", 43.604, 1.444, 3), ("STRASBOURG, FRANCE", 48.573, 7.752, 3)]),
    "germany": (2, [("BERLIN, GERMANY", 52.520, 13.405, 7), ("MUNICH, GERMANY", 48.135, 11.582, 5),
                    ("HAMBURG, GERMANY", 53.551, 9.994, 5), ("COLOGNE, GERMANY", 50.938, 6.960, 4),
                    ("FRANKFURT, GERMANY", 50.110, 8.682, 4), ("STUTTGART, GERMANY", 48.775, 9.182, 4)]),
    "italy": (2, [("ROME, ITALY", 41.903, 12.496, 6), ("MILAN, ITALY", 45.464, 9.190, 5), ("FLORENCE, ITALY", 43.769,
        11.255, 3),
                  ("VENICE, ITALY", 45.440, 12.316, 2), ("NAPLES, ITALY", 40.852, 14.268, 4), ("TURIN, ITALY", 45.070,
                  7.687, 4),
                  ("BOLOGNA, ITALY", 44.494, 11.343, 3)]),
    "spain_portugal": (2, [("MADRID, SPAIN", 40.417, -3.704, 6), ("BARCELONA, SPAIN", 41.385, 2.173, 5),
                           ("SEVILLE, SPAIN", 37.389, -5.984, 4), ("VALENCIA, SPAIN", 39.470, -0.376, 4),
                           ("LISBON, PORTUGAL", 38.722, -9.139, 5), ("PORTO, PORTUGAL", 41.150, -8.611, 3)]),
    "nordics": (2, [("STOCKHOLM, SWEDEN", 59.329, 18.069, 5), ("OSLO, NORWAY", 59.914, 10.752, 5),
                    ("COPENHAGEN, DENMARK", 55.676, 12.568, 5), ("HELSINKI, FINLAND", 60.170, 24.938, 5),
                    ("GOTHENBURG, SWEDEN", 57.709, 11.975, 4), ("BERGEN, NORWAY", 60.392, 5.324, 3),
                    ("REYKJAVIK, ICELAND", 64.147, -21.942, 3)]),
    "benelux": (2, [("AMSTERDAM, NETHERLANDS", 52.370, 4.895, 5), ("ROTTERDAM, NETHERLANDS", 51.924, 4.477, 4),
                    ("BRUSSELS, BELGIUM", 50.850, 4.352, 5), ("ANTWERP, BELGIUM", 51.220, 4.400, 3),
                    ("LUXEMBOURG", 49.612, 6.130, 3), ("UTRECHT, NETHERLANDS", 52.091, 5.122, 3)]),
    "eastern_europe": (2, [("WARSAW, POLAND", 52.230, 21.012, 5), ("PRAGUE, CZECHIA", 50.075, 14.438, 5),
                           ("BUDAPEST, HUNGARY", 47.498, 19.040, 5), ("KRAKOW, POLAND", 50.065, 19.945, 3),
                           ("VIENNA, AUSTRIA", 48.208, 16.373, 5), ("BUCHAREST, ROMANIA", 44.427, 26.103, 5),
                           ("SOFIA, BULGARIA", 42.698, 23.322, 4), ("ATHENS, GREECE", 37.984, 23.728, 5),
                           ("TALLINN, ESTONIA", 59.437, 24.754, 3), ("RIGA, LATVIA", 56.950, 24.105, 3)]),
    "australia": (1, [("SYDNEY, AUSTRALIA", -33.869, 151.209, 7), ("MELBOURNE, AUSTRALIA", -37.814, 144.963, 7),
                      ("BRISBANE, AUSTRALIA", -27.470, 153.026, 5), ("PERTH, AUSTRALIA", -31.953, 115.857, 5),
                      ("ADELAIDE, AUSTRALIA", -34.929, 138.601, 4)]),
    "new_zealand": (1, [("AUCKLAND, NEW ZEALAND", -36.849, 174.763, 5), ("WELLINGTON, NEW ZEALAND", -41.289, 174.777, 3),
                        ("CHRISTCHURCH, NEW ZEALAND", -43.532, 172.636, 4), ("QUEENSTOWN, NEW ZEALAND", -45.031, 168.663, 2)]),
    "middle_east": (1, [("DUBAI, UAE", 25.205, 55.271, 8), ("ISTANBUL, TURKEY", 41.008, 28.978, 6),
                        ("ABU DHABI, UAE", 24.454, 54.377, 5), ("TEL AVIV, ISRAEL", 32.085, 34.782, 4),
                        ("AMMAN, JORDAN", 31.953, 35.910, 4)]),
    "southern_africa": (1, [("CAPE TOWN, SOUTH AFRICA", -33.925, 18.424, 6), ("JOHANNESBURG, SOUTH AFRICA", -26.205, 28.047, 7),
                            ("DURBAN, SOUTH AFRICA", -29.858, 31.021, 5), ("PRETORIA, SOUTH AFRICA", -25.747, 28.188, 5)]),
    "india": (1, [("MUMBAI, INDIA", 19.076, 72.878, 6), ("DELHI, INDIA", 28.614, 77.209, 7), ("BANGALORE, INDIA", 12.972,
        77.594, 6),
                  ("CHENNAI, INDIA", 13.083, 80.270, 5), ("KOLKATA, INDIA", 22.573, 88.364, 5),
                  ("HYDERABAD, INDIA", 17.385, 78.487, 5)]),
}
REGION_IDS = list(REGIONS)
DEFAULT_REGION_LINES = ["%s=%d" % (k, REGIONS[k][0]) for k in REGION_IDS]
OPTION_DEFAULTS = {"regions": DEFAULT_REGION_LINES, "start": "", "speed": "normal", "turn_rate": "normal", "hop_minutes": 5,
                   "browser": "auto", "show_window": False, "show_name": True, "clear_login": False}

def clean(s, n=24):
    """Text as the typeface can show it: capitals, the allowed signs, single spaces, at most n characters."""
    t = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(t.split())[:n]

def region_key(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")

def parse_regions(lines):
    """The "regions" option (lines of name=weight) -> ({region id: weight}, [problems as short upper-case text]).
    Unknown names and weights that are not numbers from 0 to 100 are ignored and reported; a bare name counts as weight 1.
    Nothing valid (or nothing at all, or only zeros) means every region equally likely."""
    weights, problems = {}, []
    rows = [str(x).strip() for x in lines if str(x).strip()] if isinstance(lines, (list, tuple)) else []
    for row in rows:
        name, sep, val = row.partition("=")
        key = region_key(name)
        if key not in REGIONS:
            problems.append("UNKNOWN " + (clean(name, 16) or "?"))
            continue
        try:
            w = float(val.strip()) if sep else 1.0
        except ValueError:
            w = -1.0
        if not (0.0 <= w <= 100.0) or not math.isfinite(w):
            problems.append("BAD WEIGHT " + key.upper().replace("_", " ")[:14])
            continue
        weights[key] = w
    if not weights or sum(weights.values()) <= 0:
        if rows:
            problems.append("USING ALL EQUALLY")
        weights = {k: 1.0 for k in REGION_IDS}
    return weights, problems

def region_label(key):
    return key.upper().replace("_", " ")

def pick_place(rng, weights, recent=None):
    """A random place: a region by weight, a city of it uniformly, then a point uniformly in a disc of the city's radius.
    `recent` (a deque of city labels) makes a city that was just visited unlikely to come up again. -> (label, lat, lon)."""
    ws = {k: weights[k] for k in REGION_IDS if weights.get(k, 0) > 0} or {k: 1.0 for k in REGION_IDS}
    ids, total, city = list(ws), sum(ws.values()), None
    for attempt in range(6):
        x, acc, rid = rng.random() * total, 0.0, ids[-1]
        for k in ids:
            acc += ws[k]
            if x < acc:
                rid = k
                break
        city = rng.choice(REGIONS[rid][1])
        if recent is None or city[0] not in recent:
            break
    label, lat, lon, km = city
    r, a = km * math.sqrt(rng.random()), rng.random() * 2 * math.pi
    lat2 = lat + r * math.sin(a) / 111.32
    lon2 = lon + r * math.cos(a) / (111.32 * math.cos(math.radians(lat)))
    if recent is not None:
        recent.append(label)
    return label, round(lat2, 6), round(lon2, 6)

def distance_km(lat1, lon1, lat2, lon2):
    dx = (lon2 - lon1) * 111.32 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, (lat2 - lat1) * 111.32)

def parse_latlon(text):
    """"35.68,139.76" -> (35.68, 139.76), or None when the text is not a coordinate pair."""
    m = re.match(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$", str(text))
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None

def nominatim(text, timeout=12):
    """One lookup of a place name on OpenStreetMap Nominatim -> (lat, lon) or None. Used once per name, then cached."""
    req = urllib.request.Request(NOMINATIM % urllib.parse.quote(text), headers={"User-Agent": AGENT,
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read(200000).decode("utf-8"))
    if isinstance(data, list) and data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    o["regions"] = [str(x) for x in o["regions"]] if isinstance(o["regions"], list) else list(DEFAULT_REGION_LINES)
    o["start"] = " ".join(str(o["start"]).split())[:60]
    o["speed"] = o["speed"] if o["speed"] in SPEEDS else "normal"
    o["turn_rate"] = o["turn_rate"] if o["turn_rate"] in TURN_RATES else "normal"
    hop = o["hop_minutes"]
    ok = type(hop) in (int, float) and math.isfinite(hop)
    o["hop_minutes"] = int(max(0, min(HOP_MAX, hop))) if ok else 5
    o["browser"] = o["browser"] if o["browser"] in ("auto", "edge", "chrome") else "auto"
    for k in ("show_window", "show_name", "clear_login"):
        o[k] = bool(o[k]) if type(o[k]) is bool else OPTION_DEFAULTS[k]
    return o

# ---------------------------------------------------------------- the Google Maps page
def build_url(lat, lon, heading=None):
    """The public Maps URL that opens the Street View panorama nearest to a point (no key needed)."""
    u = "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=%.6f,%.6f" % (lat, lon)
    if heading is not None:
        u += "&heading=%d&pitch=0&fov=90" % (int(heading) % 360)
    return u

def parse_url(url):
    """What the address of a Maps page says: {"pano": id or "", "heading": degrees or None, "lat", "lng"} (None when
    absent). Written defensively: Google's data part changes shape, so only the pieces needed are looked for."""
    out = {"pano": "", "heading": None, "lat": None, "lng": None}
    url = str(url)
    m = re.search(r"/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", url)
    if m:
        out["lat"], out["lng"] = float(m.group(1)), float(m.group(2))
    m = re.search(r"@[-\d.]+,[-\d.]+,\d+(?:\.\d+)?a,[\d.]+y,(-?\d+(?:\.\d+)?)h",
        url) or re.search(r",(-?\d+(?:\.\d+)?)h(?:,|/|$)", url)
    if m:
        out["heading"] = float(m.group(1)) % 360
    streetview = re.search(r",\d+(?:\.\d+)?a,", url) or "!3m" in url
    if streetview:
        for m in re.finditer(r"!1s([A-Za-z0-9_%\-]{8,})(?=!|/|\?|&|$)", url):    # not a place id (0x...:0x...)
            if not m.group(1).startswith("0x"):
                out["pano"] = m.group(1)
                break
    return out

def classify(url, text=""):
    """What kind of page this is: "ok", "verify" (captcha / unusual traffic), "consent", "signin" or "nopano"."""
    u, t = str(url).lower(), str(text).lower()
    if "/sorry/" in u or any(w in t for w in VERIFY_WORDS):
        return "verify"
    if "consent.google" in u or "consent.youtube" in u:
        return "consent"
    if "accounts.google." in u:
        return "signin"
    if any(w in t for w in NOPANO_WORDS):
        return "nopano"
    return "ok"

def focus_page(b, click=False):
    """UNVERIFIED: give the page keyboard focus so that arrow keys reach Street View. Normally the page is focused once
    it has loaded; this makes sure (focus the canvas, else the body). `click=True` is the last resort after repeated blocked
    steps: one click on a far-left point of the viewport that is most likely empty; it is never aimed at the panorama's
    middle, where a click could start a drag or follow a link."""
    try:
        b.eval("window.focus();var c=document.querySelector('canvas');"
               "if(c){c.setAttribute('tabindex','0');c.focus();}else if(document.body){document.body.focus();}")
        if click:
            b.click(6, VIEW[1] // 2)
    except Exception:
        pass

# ---------------------------------------------------------------- the walking logic
class Walk:
    """Decides what to do next and does it through a browser object (goto, key, hold, url, text, eval, click). It never
    sleeps on its own account: it gets `sleep` and `clock` from outside, so the checks can run it on a fake clock.
    tick() does at most one thing (a jump or a step) and says what; errors from the browser are left to the caller."""
    def __init__(self, rng, clock, sleep, pick, start_source=None, url_builder=build_url):
        self.rng, self.clock, self.sleep, self.pick = rng, clock, sleep, pick
        self.start_source, self.build = start_source or (lambda: None), url_builder
        self.b, self.hold = None, False
        self.speed, self.turn_rate, self.hop = SPEEDS["normal"], TURN_RATES["normal"], 5
        self.state, self.place, self.pano, self.heading = "idle", "", "", None
        self.next_at = self.hop_at = self.recheck_at = 0.0
        self.blocked, self.steps, self.look_at, self.clicked = 0, 0, rng.randint(*LOOK_EVERY), False
        self.abort = lambda: False
        self.log, self.total = collections.deque(maxlen=500), 0   # what happened, newest last (for the checks)
    def configure(self, speed, turn_rate, hop):
        self.speed, self.turn_rate, self.hop = SPEEDS[speed], TURN_RATES[turn_rate], hop
        if hop and self.state == "walking":
            self.hop_at = min(self.hop_at, self.clock() + hop * 60.0)
    def attach(self, b, hold=False):
        """A (new) browser: start by jumping to a place, or, in `hold` mode (the sign-in window), do nothing at all."""
        self.b, self.hold = b, hold
        self.state = "hold" if hold else "idle"
        self.blocked, self.steps = 0, 0
    def note(self, ev):
        self.log.append(ev)
        self.total += 1
        return ev
    def interval(self):
        return self.speed * self.rng.uniform(1 - JITTER, 1 + JITTER)
    def set_offline(self):
        self.state, self.next_at = "offline", self.clock() + OFFLINE_S
        return self.note("offline")
    def tick(self):
        now = self.clock()
        if self.b is None or self.hold:
            return "wait"
        if self.state == "verify":
            return self.recover(now)
        if self.state in ("nopano", "offline"):
            return "wait" if now < self.next_at else self.jump("retry")
        if self.state == "idle":
            return self.jump("first")
        if self.hop and now >= self.hop_at:
            return self.jump("hop")
        if now < self.next_at:
            return "wait"
        return self.step()
    # ---- jumping to a place
    def jump(self, reason):
        first = self.start_source()
        label, lat, lon = first or self.pick()
        self.note("jump:" + ("start" if first else reason))
        self.state, self.place, self.pano, self.heading = "loading", label, "", None
        self.b.goto(self.build(lat, lon, self.rng.randint(0, 359)))
        t0, polls = self.clock(), 0
        while self.clock() - t0 < LOAD_S:
            if self.abort():
                return "wait"
            self.sleep(POLL_S)
            polls += 1
            url = self.b.url()
            kind = classify(url)
            if kind != "ok" and kind != "nopano":
                return self.verify(kind)
            p = parse_url(url)
            if p["pano"]:
                return self.arrived(p)
            if polls % 4 == 0 and classify(url, self.b.text(1500)) == "nopano":
                break
        self.state, self.next_at = "nopano", self.clock() + 2.5
        return self.note("nopano")
    def arrived(self, p):
        now = self.clock()
        self.state, self.pano, self.heading = "walking", p["pano"], p["heading"]
        self.hop_at = now + self.hop * 60.0 if self.hop else float("inf")
        self.next_at = now + 1.5 + self.interval() / 2
        self.blocked, self.clicked = 0, False
        focus_page(self.b)
        return self.note("jumped")
    def verify(self, kind):
        self.state, self.recheck_at = "verify", self.clock() + VERIFY_POLL_S
        return self.note("verify:" + kind)
    def recover(self, now):
        """Paused on a Google page that wants a person. Look at the address now and then (never at the page itself)."""
        if now < self.recheck_at:
            return "wait"
        self.recheck_at = now + VERIFY_POLL_S
        url = self.b.url()
        if classify(url) not in ("ok", "nopano"):
            return "wait"
        p = parse_url(url)
        if p["pano"]:
            self.arrived(p)
            return self.note("resume")
        return self.jump("after verify")
    # ---- walking
    def hold_key(self, name, degrees):
        self.b.hold(name, int(abs(degrees) / DEG_PER_S * 1000))
    def turn(self, degrees):
        """Turn by `degrees` (positive: right). Held ArrowRight / ArrowLeft for as long as the angle needs."""
        if abs(degrees) >= 1:
            self.hold_key("ArrowRight" if degrees > 0 else "ArrowLeft", degrees)
            self.note("turn:%d" % int(degrees))
    def look_around(self):
        """Stand still and sweep 60-120 degrees in small pieces, with a pause after each so the sweep can be watched."""
        total = self.rng.uniform(*LOOK_DEG) * self.rng.choice((-1, 1))
        left = abs(total)
        while left > 0:
            piece = min(LOOK_CHUNK, left)
            self.hold_key("ArrowRight" if total > 0 else "ArrowLeft", piece)
            self.sleep(0.5)
            left -= piece
        self.note("look:%d" % int(total))
    def step(self):
        self.steps += 1
        if self.steps >= self.look_at:
            self.steps, self.look_at = 0, self.rng.randint(*LOOK_EVERY)
            self.look_around()
        elif self.rng.random() < self.turn_rate:
            deg = CORNER if self.rng.random() < CORNER_SHARE else self.rng.uniform(*SMALL_TURN)
            self.turn(deg * self.rng.choice((-1, 1)))
        return self.forward()
    def forward(self):
        before = self.pano
        self.b.key("ArrowUp", PRESS_MS)
        self.sleep(SETTLE_S)
        url = self.b.url()
        kind = classify(url)
        if kind not in ("ok", "nopano"):
            return self.verify(kind)
        p = parse_url(url)
        if p["pano"] and p["pano"] != before:
            self.pano, self.heading, self.blocked = p["pano"], p["heading"], 0
            self.next_at = self.clock() + self.interval()
            return self.note("moved")
        self.blocked += 1                                       # the picture did not change: a wall, a dead end or no focus
        self.note("blocked")
        if self.blocked >= 2 and not self.clicked:
            self.clicked = True
            focus_page(self.b, click=True)                      # maybe the page never had the keyboard focus
        if self.blocked >= BLOCK_LIMIT:
            return self.jump("blocked")
        self.turn(self.rng.uniform(*BLOCK_TURN) * self.rng.choice((-1, 1)))
        self.next_at = self.clock() + 0.8
        return "blocked"

# ---------------------------------------------------------------- the app
def is_offline(e):
    return any(w in str(e) for w in ("ERR_INTERNET_DISCONNECTED", "ERR_NAME_NOT_RESOLVED", "ERR_CONNECTION", "ERR_NETWORK",
                                     "ERR_PROXY", "ERR_ADDRESS_UNREACHABLE", "ERR_TIMED_OUT"))

def backoff(fails):
    return min(60.0, 2.0 ** max(1, fails))

class App:
    def __init__(self, persist=True, clock=time.time, rng=None, sleep=None, make_browser=None, find=None, options=None,
                 geocode=None, profile=None, url_builder=build_url, browser_args=()):
        """Everything that touches the outside is a parameter: make_browser(path) -> a cdp.Browser look-alike, find(prefer)
        -> browser path or None, options() -> the store page's options, geocode(text) -> (lat, lon) or None."""
        self.clock, self.persist = clock, persist
        self.rng = rng or random.Random()
        self.stopping = threading.Event()
        self.sleep = sleep or (lambda s: self.stopping.wait(s))
        self.make_browser = make_browser or (lambda path: Browser(path))
        self.find = find or find_browser
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.geocode = geocode or nominatim
        self.profile = profile or os.path.join(os.path.dirname(SAVE), "streetwalk_profile")
        self.browser_args = tuple(browser_args)
        self.lock, self.threads = threading.RLock(), []
        self.recent = collections.deque(maxlen=5)
        self.weights, self.problems = parse_regions(OPTION_DEFAULTS["regions"])
        self.opts = clean_options({})
        self.walk = Walk(self.rng, clock, self.sleep, self.pick, self.take_start, url_builder)
        self.walk.abort = self.stopping.is_set
        self.browser, self.launched_at, self.visible = None, 0.0, False
        self.fails, self.retry_at, self.no_browser, self.cleared = 0, 0.0, False, False
        self.frame, self.frame_at, self.last_shot = None, 0.0, 0
        self.t0, self.next_opts = clock(), 0.0
        self.start_text, self.start_pending = "", False
        self.geo = dict(load_settings({"geo": {}}).get("geo", {})) if persist else {}
        self.errors = collections.deque(maxlen=20)
        self.configure(self.t0)
    # ---- options
    def configure(self, now):
        """Take the store page's options (again). A change of window or browser restarts the browser; the rest is live."""
        self.next_opts = now + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = clean_options({})
        with self.lock:
            old, self.opts = self.opts, o
            if o["regions"] != old["regions"]:
                self.weights, self.problems = parse_regions(o["regions"])
            if o["start"] != self.start_text:
                self.start_text, self.start_pending = o["start"], bool(o["start"])
            self.walk.configure(o["speed"], o["turn_rate"], o["hop_minutes"])
            restart = self.browser is not None and (o["show_window"] != self.visible or o["browser"] != old["browser"])
        if restart:                                              # outside the lock: closing a browser takes a moment
            self.drop_browser(now, planned=True)
    def pick(self):
        with self.lock:
            return pick_place(self.rng, self.weights, self.recent)
    def take_start(self):
        """The user's own start place, once (and again when the text is changed): (label, lat, lon), or None."""
        with self.lock:
            if not self.start_pending:
                return None
            self.start_pending, text = False, self.start_text
        label = clean(text, 24)
        ll = parse_latlon(text)
        if ll is None:
            key = text.lower()
            ll = self.geo.get(key)
            if ll is None:
                try:
                    ll = self.geocode(text)
                except Exception as e:
                    self.errors.append("geocode: %s" % type(e).__name__)
                    ll = None
                if ll is not None:
                    self.geo[key] = list(ll)
                    if self.persist:
                        save_settings({"geo": dict(list(self.geo.items())[-50:])})
        if ll is None:
            return None
        return label or "START", float(ll[0]), float(ll[1])
    def on_key(self, key):
        pass                                                     # the kit's loop calls it; this app has no keys
    # ---- life
    def start(self):
        if not self.threads:
            for fn in (self._run, self._capture):
                t = threading.Thread(target=fn, daemon=True)
                t.start()
                self.threads.append(t)
    def stop(self):
        self.stopping.set()
        for t in self.threads:
            t.join(timeout=3)
        self.drop_browser(self.clock(), planned=True)
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception as e:
                self.errors.append("tick: %s" % type(e).__name__)
            self.stopping.wait(0.15)
    def _capture(self):
        while not self.stopping.is_set():
            try:
                self.capture_once()
            except Exception:
                pass
            self.stopping.wait(SHOT_EVERY)
    def drop_browser(self, now, planned=False):
        """Close the browser. Unplanned (it died, or hung): the next start waits 2, 4, 8 ... 60 seconds."""
        b, self.browser = self.browser, None
        if b is not None:
            try:
                b.stop()
            except Exception:
                pass
        self.walk.b = None
        self.walk.state = "idle"
        if not planned:
            self.fails += 1
            self.retry_at = now + backoff(self.fails)
        else:
            self.retry_at = 0.0
    def launch(self, now):
        path = self.find(self.opts["browser"])
        self.no_browser = path is None
        if path is None:
            self.retry_at = now + 10.0                          # look again: the person may install one
            return
        if self.opts["clear_login"] and not self.cleared:
            self.cleared = True
            shutil.rmtree(self.profile, ignore_errors=True)     # an option, not a habit: it clears at every start while on
        visible = self.opts["show_window"]
        b = self.make_browser(path)
        try:
            args = tuple(self.browser_args) + ("--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
                "--force-device-scale-factor=1")
            b.start(self.profile, visible=visible, url="about:blank", size=VIEW, extra_args=args, gpu=True)
            if not visible:
                b.inject_css(HIDE_CSS)
            if visible:
                b.goto(SIGNIN_URL)
        except Exception as e:
            self.errors.append("launch: %s" % type(e).__name__)
            try:
                b.stop()
            except Exception:
                pass
            self.fails += 1
            self.retry_at = now + backoff(self.fails)
            return
        self.browser, self.visible, self.launched_at = b, visible, now
        self.walk.attach(b, hold=visible)
    def tick(self):
        """One round of the background work (the thread calls it every 0.15 s; the checks call it on a fake clock)."""
        now = self.clock()
        if now >= self.next_opts:
            self.configure(now)
        if self.browser is None:
            if now >= self.retry_at:
                self.launch(now)
            return
        if not self.browser.alive():
            self.errors.append("browser died")
            self.drop_browser(now)
            return
        try:
            ev = self.walk.tick()
        except Exception as e:
            self.errors.append("walk: %s" % type(e).__name__)
            if is_offline(e):
                self.walk.set_offline()
            else:
                self.drop_browser(now)
            return
        if ev in ("jumped", "moved") and now - self.launched_at >= 60:
            self.fails = 0                                       # it has been running well: forget the earlier failures
    def capture_once(self):
        """One screenshot of the picture -> the latest frame. Only while walking; never raises."""
        b = self.browser
        if b is None or self.walk.state != "walking" or self.visible:
            return
        try:
            jpg = b.screenshot(SHOT[0], SHOT[1], SHOT_QUALITY, CLIP)
            key = hash(jpg)
            if key == self.last_shot and self.frame is not None:
                with self.lock:
                    self.frame_at = self.clock()               # nothing moved: the old frame is still right
                return
            frame = load_frame(jpg, FW, FH, "fill")
            if frame is not None:
                with self.lock:
                    self.frame, self.frame_at, self.last_shot = frame, self.clock(), key
        except Exception:
            pass
    # ---- what the screen shows
    def snapshot(self):
        now = self.clock()
        with self.lock:
            o, w = self.opts, self.walk
            fresh = self.frame is not None and now - self.frame_at < FRESH_S
            frame, name, dot = None, "", "load"
            if now - self.t0 < INTRO_S:
                state = "intro"
            elif self.no_browser and self.browser is None:
                state = "nobrowser"
            elif self.browser is not None and w.hold:
                state = "signin"
            elif w.state == "verify":
                state = "verify"
            elif w.state == "offline":
                state = "offline"
            elif w.state == "nopano":
                state = "nopano"
            elif fresh and w.state in ("walking", "loading"):
                state, frame, name = "walking", self.frame, w.place
                dot = "walk" if w.state == "walking" and now - self.frame_at < 4 else "load"
            else:
                state = "loading"
            top = sorted(self.weights.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
            return dict(state=state, frame=frame, place=name, dot=dot, show_name=o["show_name"], window=o["show_window"],
                        top=["%s %g" % (region_label(k), v) for k, v in top], problems=list(self.problems[:2]),
                        count=len(self.problems), place_now=w.place, equal=len(set(self.weights.values())) == 1)

# ---------------------------------------------------------------- drawing
def wrap_px(text, width, size, weight=0.15):
    """Words of `text` in lines no wider than `width` pixels (a word that is too wide gets a line of its own)."""
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and smooth_width(trial, size, weight) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])

def road_icon(cv, cx, cy, c, s=1.0):
    """A little road running into the distance."""
    cv.polyline([(cx - 11 * s, cy + 10 * s), (cx - 2.2 * s, cy - 10 * s)], 1.6, c)
    cv.polyline([(cx + 11 * s, cy + 10 * s), (cx + 2.2 * s, cy - 10 * s)], 1.6, c)
    for i, (y0, y1) in enumerate(((6, 9), (0, 3), (-5, -3))):
        cv.polyline([(cx, cy + y0 * s), (cx, cy + y1 * s)], 1.2 + 0.2 * (2 - i), c)

def dot_colour(dot):
    return {"walk": SYS_GREEN, "pause": SYS_ORANGE}.get(dot, SYS_YELLOW)

def short(text, width, size=7, weight=0.15):
    """A place name that fits `width` pixels: whole, else the part before the comma, else cut."""
    if smooth_width(text, size, weight) > width:
        text = text.split(",")[0]
    while len(text) > 3 and smooth_width(text, size, weight) > width:
        text = text[:-1]
    return text

def message(cv, colour, title, text, foot="", icon=True):
    """A page with a short title and a few lines of explanation, in the common layout."""
    header(cv, "STREET WALK", ACCENT)
    y = 14
    if icon:
        road_icon(cv, CX, 25, colour, 0.9)
        y = 40
    size = fit_size(title, R - L, (10, 9, 8, 7), 0.17)
    csmooth(cv, title, y, size, colour, 0.17)
    y += size + 5
    for line in wrap_px(text, R - L, 7)[:(4 if icon else 6)]:
        csmooth(cv, line, y, 7, LABEL, 0.15)
        y += 10
    if foot:
        footer(cv, short(foot, R - L), GRAY1)

def render(s):
    cv = Canvas()
    st = s["state"]
    if st == "walking" and s["frame"] is not None:
        f, n = s["frame"], FW * 3
        for y in range(FH):
            i = (y * W + X0) * 3
            cv.px[i:i + n] = f[y * n:(y + 1) * n]
        c = dot_colour(s["dot"])
        if s["show_name"] and s["place"]:
            cv.rrect(X0 + 2, 66, FW - 4, 16, 8, BLACK, VEIL)
            size = fit_size(s["place"], FW - 28, (8, 7), 0.16)
            name = short(s["place"], FW - 28, size, 0.16)
            draw_smooth(cv, name, X0 + 8, 66 + (16 - size) // 2, size, LABEL, 0.16)
            cv.dot(X1 - 9, 74, 2.4, c)
        else:
            cv.dot(X1 - 6, 6, 5, BLACK, VEIL)
            cv.dot(X1 - 6, 6, 2.4, c)
        return cv
    if st == "intro":
        header(cv, "STREET WALK", ACCENT)
        road_icon(cv, L + 12, 33, ACCENT, 1.0)
        csmooth(cv, "RANDOM PLACES", 14, 8, LABEL, 0.17, CX + 10)
        rows = s["top"] if not s["equal"] else ["ALL EQUAL"]
        for i, t in enumerate(rows[:3]):
            draw_smooth(cv, t, L + 30, 26 + i * 10, 7, LABEL2, 0.15)
        if s["problems"]:
            draw_smooth(cv, "IGNORED: %d" % s["count"], L + 30, 58, 7, SYS_ORANGE, 0.15)
            footer(cv, short(s["problems"][0], R - L), SYS_ORANGE)
        else:
            footer(cv, "NO KEYS NEEDED", GRAY1)
        return cv
    if st == "nobrowser":
        message(cv, SYS_ORANGE, "NO BROWSER", "INSTALL EDGE OR CHROME")
    elif st == "signin":
        message(cv, SYS_YELLOW, "SIGN IN", "SIGN IN IN THE WINDOW, THEN TURN OFF 'SHOW WINDOW'")
    elif st == "verify":
        text = ("GOOGLE WANTS TO VERIFY. SOLVE IT IN THE WINDOW, THEN WALKING GOES ON" if s["window"]
                else "GOOGLE WANTS TO VERIFY. TURN ON 'SHOW WINDOW' IN THE STORE SETTINGS")
        message(cv, SYS_ORANGE, "VERIFY", text, "PAUSED", icon=False)
    elif st == "nopano":
        message(cv, SYS_ORANGE, "NO STREET VIEW HERE", "JUMPING TO ANOTHER PLACE", s["place_now"])
    elif st == "offline":
        message(cv, SYS_RED, "OFFLINE", "NO CONNECTION. TRYING AGAIN SOON", "")
    else:
        where = short(s["place_now"], R - L - 40) if s["place_now"] else ""
        message(cv, ACCENT, "LOADING", "GOING TO " + where if where else "STARTING THE BROWSER")
    return cv

# ---------------------------------------------------------------- sample pictures (made in code) and checks
def hash01(a, b=0, c=0):
    return ((a * 73856093 ^ b * 19349663 ^ c * 83492791) & 0xFFFF) / 65535.0

def mixc(a, b, f):
    f = max(0.0, min(1.0, f))
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)

SCENES = {
    "day": dict(sky=((70, 130, 225), (205, 228, 250)), haze=(205, 222, 240), vx=59.0, lit=0.0, asphalt=(78, 80, 86),
                walls=((205, 190, 165), (160, 172, 184), (186, 148, 126), (128, 140, 160)), glass=(84, 116, 150)),
    "dusk": dict(sky=((30, 34, 92), (255, 150, 92)), haze=(170, 112, 110), vx=68.0, lit=0.55, asphalt=(46, 46, 58),
                 walls=((92, 80, 90), (70, 76, 98), (104, 76, 74), (62, 68, 88)), glass=(46, 58, 86)),
}

def scene_pixel(x, y, k):
    vx, hy, f, camh, side_d = k["vx"], 33.0, 62.0, 1.6, 7.0
    px, dy = x + 0.5 - vx, y + 0.5 - 33.0
    zmax = 150.0
    sky = mixc(k["sky"][0], k["sky"][1], (y / hy) ** 1.4 if y < hy else 1.0)
    if dy > 0:
        z = camh * f / dy
        lat = px * z / f
        al = abs(lat)
        if al < side_d:
            fog = min(1.0, z / 120.0) ** 0.8
            if al < 4.3:
                c = k["asphalt"]
                if al < 0.12 and int(z / 4.0) % 2 == 0:
                    c = (235, 215, 110)
                elif 3.7 < al < 3.9:
                    c = (225, 225, 225)
            elif al < 6.0:
                c = (176, 170, 164) if al > 4.45 else (120, 116, 112)
            else:
                c = (112, 104, 98)
            return mixc(c, k["haze"], fog)
    zw = side_d * f / max(abs(px), 0.35)
    if zw > zmax:
        return mixc(sky, k["haze"], 0.7) if dy <= 0 else k["haze"]
    h = camh - dy * zw / f
    blk, side = int(zw // 16), 1 if px > 0 else 0
    bh = 8 + 18 * hash01(blk, side)
    if 0 <= h <= bh:
        wz = zw % 16
        base = k["walls"][(blk * 3 + side) % 4]
        if wz < 1.1:
            c = tuple(v * 0.45 for v in base)                   # the gap between two houses
        elif h < 3.0:
            c = (70, 74, 82) if int(wz / 2.4) % 2 else (150, 60, 56)    # shop fronts and awnings
        else:
            wx, wy = (wz % 3.2) / 3.2, (h % 3.0) / 3.0
            c = base
            if 0.22 < wx < 0.78 and 0.28 < wy < 0.82:
                lit = hash01(blk, int(wz // 3.2), int(h // 3.0) + 7 * side) < k["lit"]
                c = (255, 212, 130) if lit else k["glass"]
        return mixc(c, k["haze"], min(1.0, zw / 150.0) ** 1.2)
    return sky

def scene_frame(kind):
    """A synthetic street scene of FW x FH pixels in the canvas's byte order (blue, green, red): a road running to the
    vanishing point between rows of houses, in daylight or at dusk. No network, no browser."""
    k = SCENES[kind]
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            r, g, b = scene_pixel(x, y, k)
            out += bytes((int(b), int(g), int(r)))
    return bytes(out)

def sample(state, **kw):
    s = dict(state=state, frame=None, place="", dot="walk", show_name=True, window=False, top=["JAPAN 5", "TAIWAN 5",
        "USA WEST 2"],
             problems=[], count=0, place_now="", equal=False)
    s.update(kw)
    return s

def previews():
    day, dusk = scene_frame("day"), scene_frame("dusk")
    return [("1_tokyo.png", sample("walking", frame=day, place="TOKYO, JAPAN")),
            ("2_taipei_dusk.png", sample("walking", frame=dusk, place="TAIPEI, TAIWAN", dot="load")),
            ("3_signin.png", sample("signin"))]

JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
               "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
               "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
               "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
               "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
               "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t
    def sleep(self, s): self.t += s

class FakeBrowser:
    """Stands in for cdp.Browser: a corridor of panoramas, with dead ends, "no imagery" places, a captcha and a sudden death."""
    made = []
    def __init__(self, clock, **kw):
        self.clock, self.kw, self.calls, self.running, self.visible = clock, kw, [], False, None
        self.n, self.idx, self.pano, self.mode, self.nopano = 0, 0, "", "ok", False
        self.dead_at, self.nopano_next, self.lat, self.lng, self.heading, self.css = None, 0, 0.0, 0.0, 90.0, ""
        self.alive_flag, self.fail_start = True, kw.get("fail_start", 0)
        FakeBrowser.made.append(self)
    def start(self, profile_dir, visible=False, url="about:blank", size=(960, 540), extra_args=(), gpu=False, timeout=25.0):
        if FakeBrowser.fail_starts > 0:
            FakeBrowser.fail_starts -= 1
            raise CdpError("no start")
        self.running, self.visible, self.profile, self.extra = True, visible, profile_dir, extra_args
    fail_starts = 0
    def inject_css(self, css): self.css = css
    def goto(self, url):
        self.calls.append(("goto", url))
        m = re.search(r"viewpoint=(-?[\d.]+),(-?[\d.]+)", url)
        if m:
            self.lat, self.lng = float(m.group(1)), float(m.group(2))
            self.nopano = self.nopano_next > 0
            self.nopano_next -= 1 if self.nopano else 0
            self.new_pano()
            self.idx, self.dead_at = 0, self.dead_after
    dead_after = None
    def new_pano(self):
        self.n += 1
        self.pano = "AF1QipFake%012d" % self.n
    def key(self, name, ms=60):
        self.calls.append(("key", name))
        if name == "ArrowUp" and self.mode == "ok" and not self.nopano and self.idx != self.dead_at:
            self.idx += 1
            self.new_pano()
    def hold(self, name, ms):
        self.calls.append(("hold", name, ms))
        self.heading = (self.heading + (1 if name == "ArrowRight" else -1) * ms * DEG_PER_S / 1000.0) % 360
    def click(self, x, y): self.calls.append(("click", x, y))
    def eval(self, js, timeout=10.0): self.calls.append(("eval",))
    def url(self):
        if self.mode == "captcha":
            return "https://www.google.com/sorry/index?continue=https://www.google.com/maps&q=EgQ"
        if self.mode == "consent":
            return "https://consent.google.com/m?continue=https://www.google.com/maps"
        if self.nopano:
            return "https://www.google.com/maps/@%.7f,%.7f,17z" % (self.lat, self.lng)
        return ("https://www.google.com/maps/@%.7f,%.7f,3a,75y,%.2fh,90t/data=!3m7!1e1!3m5!1s%s!2e0!7i16384!8i8192"
                % (self.lat, self.lng, self.heading, self.pano))
    def text(self, limit=4000):
        return "Street View is not available here" if self.nopano else ("Before you continue" if self.mode == "consent" else "")
    def title(self): return "Google Maps"
    def screenshot(self, w, h, quality=60, clip=None):
        self.calls.append(("shot", w, h, clip))
        return base64.b64decode(JPEG_SAMPLE)
    def alive(self, deep=False): return self.running and self.alive_flag
    def stop(self): self.running = False

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def close(a, b, tol):
        return abs(a - b) <= tol
    all_cities = [c for v in REGIONS.values() for c in v[1]]
    check("no keys declared", (KEYS, "INS_KEYS" in globals(), "watch_key" in globals()), ({}, False, False))
    check("24 regions, each with cities", len(REGIONS) == 24 and all(len(v[1]) >= 3 for v in REGIONS.values()), True)
    check("every city is on Earth", all(-90 <= c[1] <= 90 and -180 <= c[2] <= 180 and 0 < c[3] <= 12 for c in all_cities), True)
    check("city labels are drawable", all(clean(c[0], 40) == c[0] for c in all_cities), True)
    check("city labels are unique", len(set(c[0] for c in all_cities)), len(all_cities))
    # ---- region weights
    w, p = parse_regions(DEFAULT_REGION_LINES)
    check("default weights parse", (len(w), p, w["japan"], w["taiwan"], w["france"], w["canada"], w["usa_east"]),
          (len(REGIONS), [], 5.0, 5.0, 2.0, 1.0, 2.0))
    w, p = parse_regions(["Japan = 30", "taiwan=abc", "mars=5", "korea=-1", "india=101", "hongkong macau=2", "canada", "",
                          "uk ireland=0"])
    check("weights: bad ones ignored and reported", (w, p), ({"japan": 30.0, "hongkong_macau": 2.0, "canada": 1.0,
        "uk_ireland": 0.0},
          ["BAD WEIGHT TAIWAN", "UNKNOWN MARS", "BAD WEIGHT KOREA", "BAD WEIGHT INDIA"]))
    w, p = parse_regions([])
    check("weights: empty means all equal", (len(w), set(w.values()), p), (len(REGIONS), {1.0}, []))
    w, p = parse_regions(["nothing=1", "zzz"])
    check("weights: nothing valid means all equal, reported", (len(w), p),
          (len(REGIONS), ["UNKNOWN NOTHING", "UNKNOWN ZZZ", "USING ALL EQUALLY"]))
    w, p = parse_regions(["japan=0", "taiwan=0"])
    check("weights: all zero means all equal", (len(w), p[-1]), (len(REGIONS), "USING ALL EQUALLY"))
    check("weights: not a list", parse_regions("japan=5")[0] == {k: 1.0 for k in REGIONS}, True)
    w, _ = parse_regions(["japan=3", "taiwan=1", "korea=0"])
    rng, seen, n = random.Random(7), collections.Counter(), 6000
    inside = True
    for _ in range(n):
        lab, lat, lon = pick_place(rng, w)
        city = next(c for c in all_cities if c[0] == lab)
        inside = inside and distance_km(lat, lon, city[1], city[2]) <= city[3] + 0.05
        seen["japan" if lab.endswith("JAPAN") else "taiwan" if lab.endswith("TAIWAN") else "other"] += 1
    check("region draw follows weights 3:1 and never picks weight 0",
          (close(seen["japan"] / n, 0.75, 0.03), close(seen["taiwan"] / n, 0.25, 0.03), seen["other"]), (True, True, 0))
    check("random points stay inside the city's radius", inside, True)
    wd, _ = parse_regions(DEFAULT_REGION_LINES)
    tot, jp = sum(wd.values()), 0
    for _ in range(8000):
        jp += pick_place(rng, wd)[0].endswith("JAPAN")
    check("default mix: Japan gets its share", close(jp / 8000, wd["japan"] / tot, 0.02), True)
    dist, rr = [], random.Random(5)
    while len(dist) < 1500:
        lab, lat, lon = pick_place(rr, {"japan": 1})
        if lab == "TOKYO, JAPAN":
            dist.append(distance_km(35.681, 139.767, lat, lon))
    check("points fill the disc (mean distance 2/3 of the radius, none beyond it)",
          (close(sum(dist) / len(dist), 8 * 2 / 3.0, 0.4), max(dist) <= 8.05, min(dist) < 1.0), (True, True, True))
    rec, rr, labs = collections.deque(maxlen=5), random.Random(3), []
    for _ in range(300):
        labs.append(pick_place(rr, {"japan": 1, "taiwan": 1}, rec)[0])
    rep = sum(1 for i in range(1, len(labs)) if any(labs[i] == labs[j] for j in range(max(0, i - 5), i)))
    check("history keeps recent cities from coming back", rep, 0)
    small = collections.deque([c[0] for c in REGIONS["hongkong_macau"][1]], maxlen=5)
    check("history cannot lock up a tiny pool", len(pick_place(random.Random(1), {"hongkong_macau": 1}, small)), 3)
    # ---- URLs and pages
    check("url building", build_url(35.68, 139.76, 123.4),
          "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=35.680000,139.760000&heading=123&pitch=0&fov=90")
    check("url building without heading", build_url(-33.5, -70.25),
          "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=-33.500000,-70.250000")
    maps = "https://www.google.com/maps/"
    shapes = [
        (maps + "@35.6813,139.7671,3a,75y,212.5h,90t/data=!3m7!1e1!3m5!1sAF1QipOabcdefghijklmnopqrstuv!2e10!7i16384!8i8192",
         ("AF1QipOabcdefghijklmnopqrstuv", 212.5, 35.6813, 139.7671)),
        (maps + "@35.681300,139.767100,3a,90y,45.00h,85.5t/data=!3m6!1e1!3m4!1sCAoSLEFGMVFpcE5xZ2hpams!2e0!7i13312!8i6656"
         "?entry=ttu",
         ("CAoSLEFGMVFpcE5xZ2hpams", 45.0, 35.6813, 139.7671)),
        (maps + "@-33.8688,151.2093,3a,75y,0h,90t/data=!3m6!1e1!3m4!1sabcdEFGH_-12345678901!2e0!7i16384!8i8192",
         ("abcdEFGH_-12345678901", 0.0, -33.8688, 151.2093)),
        (maps + "@?api=1&map_action=pano&viewpoint=35.68,139.76", ("", None, None, None)),
        (maps + "place/Tokyo/@35.68,139.76,14z/data=!3m1!4b1!4m6!3m5!1s0x60188bfbd89f700b:0x277c49ba34ed38"
         "!8m2!3d35.68!4d139.76",
         ("", None, 35.68, 139.76)),
        (maps + "@35.1,139.2,3a,75y,359.99h,90t/data=!3m8!1e1!3m6!1sXyZ_-abcdefghijklmnop!2e0",
         ("XyZ_-abcdefghijklmnop", 359.99, 35.1, 139.2)),
        ("", ("", None, None, None)),
        ("about:blank", ("", None, None, None)),
    ]
    for url, want in shapes:
        d = parse_url(url)
        check("parse " + url[28:72], (d["pano"], d["heading"], d["lat"], d["lng"]), want)
    check("classify: normal page", classify(maps + "@1,2,3a,75y,1h,90t/data=!3m1!1sAF1QipOabcdefghij", "Tokyo"), "ok")
    check("classify: sorry page", classify("https://www.google.com/sorry/index?continue=x"), "verify")
    check("classify: unusual traffic", classify(maps, "Our systems have detected unusual traffic"), "verify")
    check("classify: consent", classify("https://consent.google.com/m?continue=x"), "consent")
    check("classify: sign-in", classify("https://accounts.google.com/v3/signin"), "signin")
    check("classify: no imagery", classify(maps + "@1,2,15z", "Sorry, we have no imagery here."), "nopano")
    check("classify: no street view", classify(maps + "@1,2,15z", "Street View is not available at this location"), "nopano")
    check("lat,lon text", (parse_latlon("35.68, 139.76"), parse_latlon("-33.8 151.2"), parse_latlon("Tokyo"),
        parse_latlon("95,10")),
          ((35.68, 139.76), (-33.8, 151.2), None, None))
    # ---- options
    o = clean_options({"speed": "warp", "turn_rate": 3, "hop_minutes": 99, "browser": "ie", "show_window": 1, "regions": "x",
                       "start": "  Taipei   101 "})
    check("options fall back", (o["speed"], o["turn_rate"], o["hop_minutes"], o["browser"], o["show_window"], o["regions"],
        o["start"]),
          ("normal", "normal", 60, "auto", False, DEFAULT_REGION_LINES, "Taipei 101"))
    check("hop 0 and a float", (clean_options({"hop_minutes": 0})["hop_minutes"],
        clean_options({"hop_minutes": 7.9})["hop_minutes"]), (0, 7))
    check("the defaults are clean", clean_options({}), OPTION_DEFAULTS)
    # ---- walking on a fake browser and a fake clock
    def make(seed=1, opts=None, **kw):
        c = FakeClock()
        FakeBrowser.made, FakeBrowser.dead_after = [], kw.pop("dead_after", None)
        FakeBrowser.fail_starts = kw.pop("fail_starts", 0)
        op = dict(OPTION_DEFAULTS, hop_minutes=0)
        op.update(opts or {})
        holder = dict(opts=op, find="/fake/chrome")
        prof = kw.pop("profile", None) or os.path.join(tempfile.gettempdir(), "sw_never_made")
        a = App(persist=False, clock=c, rng=random.Random(seed), sleep=c.sleep, make_browser=lambda path: FakeBrowser(c),
                find=lambda pref: holder["find"], options=lambda: holder["opts"], profile=prof, **kw)
        a.holder = holder
        return a, c
    def run(a, c, n, until=None):
        """Tick until n steps (moved or blocked) happened, or until(a); the clock moves 0.2 s whenever nothing happened."""
        evs, steps = [], 0
        for _ in range(600000):
            t0 = a.walk.total
            a.tick()
            new = a.walk.total - t0
            if new:
                evs += list(a.walk.log)[-new:]
                stamps.extend((e, c.t) for e in list(a.walk.log)[-new:])
            else:
                c.t += 0.2
            steps = sum(1 for e in evs if e in ("moved", "blocked"))
            if (until and until(a)) or (not until and steps >= n):
                break
        return evs
    stamps = []
    a, c = make()
    a.tick()
    check("first tick starts the browser", (len(FakeBrowser.made), a.browser is not None, a.browser.visible,
        a.browser.css == HIDE_CSS),
          (1, True, False, True))
    check("gpu fallbacks are passed on", "--enable-unsafe-swiftshader" in a.browser.extra, True)
    a.tick()
    b = a.browser
    check("jumped to a place and is walking", (a.walk.state, a.walk.pano != "", a.walk.place in [x[0] for x in all_cities]),
          ("walking", True, True))
    check("goto used the pano URL", b.calls[0][1].startswith("https://www.google.com/maps/@?api=1&map_action=pano&view"), True)
    evs = run(a, c, 400)
    check("walks forward without blocks in a free corridor", (sum(1 for e in evs if e == "moved") >= 400, "blocked" in evs),
        (True, False))
    check("forward is ArrowUp only", set(x[1] for x in b.calls if x[0] == "key"), {"ArrowUp"})
    check("turns hold only ArrowLeft / ArrowRight", set(x[1] for x in b.calls if x[0] == "hold") <= {"ArrowLeft",
        "ArrowRight"}, True)
    for rate_name, rate in TURN_RATES.items():
        a, c = make(seed=11, opts={"turn_rate": rate_name, "speed": "fast"})
        evs = run(a, c, 3000)
        turns, looks = sum(1 for e in evs if e.startswith("turn")), sum(1 for e in evs if e.startswith("look"))
        mv = sum(1 for e in evs if e == "moved")
        check("turn share at %s is about %.2f" % (rate_name, rate), close(turns / max(1, mv - looks), rate, 0.04), True)
        check("look-arounds every 8-15 steps at %s" % rate_name, mv / 15.0 - 3 <= looks <= mv / 8.0 + 3, True)
    a, c = make(seed=5)
    evs = run(a, c, 1500)
    gaps, cur = [], 0
    for e in evs:
        if e == "moved":
            cur += 1
        elif e.startswith("look"):
            gaps.append(cur)
            cur = 0
    check("each look-around follows 8 to 15 steps", (all(8 <= g <= 15 for g in gaps[1:]), len(gaps) > 80), (True, True))
    degs = [abs(int(e.split(":")[1])) for e in evs if e.startswith("turn")]
    check("turns are 20-45 degrees or a 90 degree corner", all(20 <= d <= 45 or d == 90 for d in degs), True)
    check("about a quarter of the turns are corners", close(sum(1 for d in degs if d == 90) / len(degs), CORNER_SHARE,
        0.05), True)
    check("look-arounds are 60-120 degrees",
        all(60 <= abs(int(e.split(":")[1])) <= 120 for e in evs if e.startswith("look")), True)
    check("a 90 degree corner holds the key 1500 ms", any(x[0] == "hold" and x[2] == 1500 for x in a.browser.calls), True)
    check("both turn directions are used", {x[1] for x in a.browser.calls if x[0] == "hold"}, {"ArrowLeft", "ArrowRight"})
    # step timing: slow = 6 s +-25 %, plus the time to settle
    a, c = make(seed=2, opts={"speed": "slow"})
    stamps[:] = []
    run(a, c, 200)
    t = [x[1] for x in stamps if x[0] == "moved"]
    gaps = [t[i + 1] - t[i] for i in range(len(t) - 1)]
    check("slow steps are 6 s +-25 % plus settling", (min(gaps) >= 4.5 + SETTLE_S - 0.01, close(sum(gaps) / len(gaps),
        6.0 + SETTLE_S, 1.0)), (True, True))
    # blocked -> rotate -> retry -> jump
    a, c = make(seed=4, dead_after=3)
    a.tick(); a.tick()
    b = a.browser
    gotos = lambda: sum(1 for x in b.calls if x[0] == "goto")
    evs = run(a, c, 0, until=lambda ap: gotos() >= 2)
    kinds = [e for e in evs if e in ("moved", "blocked") or e.startswith("jump:")]
    check("dead end: 3 moves, 3 blocked, then a jump", kinds[:7], ["moved", "moved", "moved", "blocked", "blocked",
        "blocked", "jump:blocked"])
    check("blocked steps rotate 90-180 degrees (key held 1.5-3 s)",
          sum(1 for i, e in enumerate(evs) if e.startswith("turn") and 90 <= abs(int(e.split(":")[1])) <= 180), 2)
    check("a click on the empty edge was tried once", b.calls.count(("click", 6, VIEW[1] // 2)), 1)
    # hop timer
    a, c = make(seed=6, opts={"hop_minutes": 5})
    a.tick(); a.tick()
    t_start, b = c.t, a.browser
    run(a, c, 0, until=lambda ap: sum(1 for x in b.calls if x[0] == "goto") >= 2)
    check("hop after 5 minutes", (close(c.t - t_start, 300, 12), "jump:hop" in a.walk.log), (True, True))
    a, c = make(seed=6, opts={"hop_minutes": 0})
    a.tick(); a.tick(); b = a.browser
    t0 = c.t
    while c.t - t0 < 3600:
        a.tick(); c.t += 0.5
    check("hop 0 never jumps", sum(1 for x in b.calls if x[0] == "goto"), 1)
    # no imagery: a jump that lands nowhere is followed by another
    a, c = make(seed=8)
    a.tick()
    a.browser.nopano_next = 2
    a.tick()
    check("no street view at the first point", (a.walk.state, a.walk.log[-1]), ("nopano", "nopano"))
    check("the intro screen comes first", a.snapshot()["state"], "intro")
    c.t += 7
    check("then the NO STREET VIEW screen", a.snapshot()["state"], "nopano")
    a.tick()
    check("second try: nothing again", a.walk.state, "nopano")
    c.t += 3
    a.tick()
    check("third try works", (a.walk.state, a.walk.log[-1]), ("walking", "jumped"))
    # verify / captcha: pause and resume
    a, c = make(seed=9)
    a.tick(); a.tick(); b = a.browser
    for _ in range(5):
        a.tick(); c.t += 5
    b.mode = "captcha"
    run(a, c, 0, until=lambda ap: ap.walk.state == "verify")
    check("captcha page pauses the walk", (a.walk.state, a.walk.log[-1]), ("verify", "verify:verify"))
    c.t += 7
    sn = a.snapshot()
    check("snapshot says verify", (sn["state"], sn["window"]), ("verify", False))
    nk = len([x for x in b.calls if x[0] in ("key", "hold")])
    for _ in range(50):
        a.tick(); c.t += 2
    check("no keys are sent while paused", len([x for x in b.calls if x[0] in ("key", "hold")]), nk)
    b.mode = "ok"
    for _ in range(10):
        a.tick(); c.t += 2
        if a.walk.state == "walking":
            break
    check("walking resumes once the page is normal", (a.walk.state, a.walk.log[-1]), ("walking", "resume"))
    b.mode = "consent"
    run(a, c, 0, until=lambda ap: ap.walk.state == "verify")
    check("a consent page also pauses", a.walk.log[-1], "verify:consent")
    # browser death and back-off
    a, c = make(seed=10, fail_starts=3)
    times = []
    for _ in range(400):
        n0 = len(FakeBrowser.made)
        a.tick()
        if len(FakeBrowser.made) != n0:
            times.append(c.t - 1000.0)
        if a.browser is not None:
            break
        c.t += 0.5
    check("failing starts back off 2, 4, 8 s", ([round(times[i + 1] - times[i]) for i in range(len(times) - 1)],
        a.browser is not None),
          ([2, 4, 8], True))
    a.tick(); a.tick()
    b1 = a.browser
    b1.alive_flag = False
    a.tick()
    check("a dead browser is dropped", (a.browser, b1.running), (None, False))
    c.t += 1
    a.tick()
    check("... not restarted at once", a.browser, None)
    c.t += backoff(a.fails)
    a.tick()
    check("... restarted after the back-off", (a.browser is not None and a.browser is not b1), True)
    a.tick()
    check("... and walks again", a.walk.state, "walking")
    check("back-off grows and is capped at 60 s", (backoff(1), backoff(3), backoff(20)), (2.0, 8.0, 60.0))
    # offline, and a hung page
    a, c = make(seed=12)
    a.tick(); a.tick(); b = a.browser
    def boom(url): raise CdpError("navigate: net::ERR_INTERNET_DISCONNECTED")
    b.goto = boom
    a.walk.hop, a.walk.hop_at = 1, 0.0
    a.tick()
    check("no network: OFFLINE and the browser stays", (a.walk.state, a.browser is b), ("offline", True))
    c.t += 7
    check("offline screen", a.snapshot()["state"], "offline")
    del b.goto
    c.t += 16
    a.tick()
    check("back online: jumps again", a.walk.state, "walking")
    a.walk.hop = 0
    def hang(*x, **y): raise CdpTimeout("no answer")
    b.key = hang
    a.walk.next_at = 0.0
    a.tick()
    check("a hung page restarts the browser", (a.browser, a.fails), (None, 1))
    # options: show_window, browser, speed
    a, c = make(seed=13)
    a.tick(); a.tick(); b1 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], show_window=True, speed="fast")
    c.t += 5
    a.tick()
    check("show_window restarts the browser, visible", (a.browser is not b1, b1.running, a.browser.visible), (True, False,
        True))
    check("... in sign-in mode, without hiding CSS", (a.walk.hold, a.browser.css, a.walk.speed), (True, "", SPEEDS["fast"]))
    check("... it opens the sign-in page first", a.browser.calls[0], ("goto", SIGNIN_URL))
    c.t += 7
    check("sign-in screen", a.snapshot()["state"], "signin")
    for _ in range(30):
        a.tick(); c.t += 3
    check("no walking while the window is shown", [x for x in a.browser.calls if x[0] in ("key", "hold")], [])
    b2 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], show_window=False)
    c.t += 5
    a.tick(); a.tick(); a.tick()
    check("hidden again: a headless browser walks", (a.browser is not b2, a.browser.visible, a.walk.state), (True, False,
        "walking"))
    b3 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], browser="chrome")
    c.t += 5
    a.tick()
    check("a different browser choice restarts it", (a.browser is not b3, b3.running), (True, False))
    a.holder["opts"] = dict(a.holder["opts"], speed="slow", turn_rate="high", hop_minutes=9)
    c.t += 5
    a.tick()
    check("speed, turn rate and hop apply live", (a.walk.speed, a.walk.turn_rate, a.walk.hop), (6.0, 0.5, 9))
    a.holder["opts"] = dict(a.holder["opts"], regions=["taiwan=1"])
    c.t += 5
    a.tick()
    check("regions apply live", set(a.weights), {"taiwan"})
    # no browser installed
    a, c = make(seed=14)
    a.holder["find"] = None
    a.tick()
    c.t += 7
    check("no browser", (a.browser, a.snapshot()["state"]), (None, "nobrowser"))
    a.holder["find"] = "/fake/edge"
    c.t += 11
    a.tick()
    check("a browser installed later is found", a.browser is not None, True)
    # clear_login
    d = tempfile.mkdtemp(prefix="sw_prof_")
    try:
        open(os.path.join(d, "Cookies"), "w").close()
        a, c = make(seed=15, opts={"clear_login": True}, profile=d)
        a.tick()
        check("clear_login removes the profile folder at the start", os.path.exists(d), False)
        os.makedirs(d)
        open(os.path.join(d, "Cookies"), "w").close()
        a.drop_browser(c.t, planned=True)
        a.tick()
        check("... but only once per start", os.path.exists(os.path.join(d, "Cookies")), True)
        a, c = make(seed=15, profile=d)
        a.tick()
        check("without the option the profile stays", os.path.exists(os.path.join(d, "Cookies")), True)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # start places
    looked = []
    def geo(text):
        looked.append(text)
        return {"taipei 101": (25.0339, 121.5645)}.get(text.lower())
    a, c = make(seed=16, opts={"start": "Taipei 101"}, geocode=geo)
    a.tick(); a.tick()
    g = [x for x in a.browser.calls if x[0] == "goto"][0][1]
    check("a start place by name goes first", ("viewpoint=25.033900,121.564500" in g, a.walk.place, looked), (True,
        "TAIPEI 101", ["Taipei 101"]))
    a.walk.hop, a.walk.hop_at = 1, 0.0
    a.tick()
    g2 = [x for x in a.browser.calls if x[0] == "goto"][1][1]
    check("the second place is random again", ("viewpoint=25.033900" in g2, a.walk.place != "TAIPEI 101", looked), (False,
        True, ["Taipei 101"]))
    a, c = make(seed=16, opts={"start": "35.6586, 139.7454"}, geocode=geo)
    a.tick(); a.tick()
    check("a start place as lat,lon needs no lookup", ("viewpoint=35.658600,139.745400" in a.browser.calls[0][1],
        a.walk.place, len(looked)),
          (True, "35.6586, 139.7454", 1))
    a, c = make(seed=16, opts={"start": "Nowhere Land"}, geocode=geo)
    a.tick(); a.tick()
    check("an unknown start place: a random one instead", (a.walk.state, a.walk.place != "NOWHERE LAND"), ("walking", True))
    def geo_fail(text): raise OSError("net down")
    a, c = make(seed=16, opts={"start": "Paris"}, geocode=geo_fail)
    a.tick(); a.tick()
    check("a failing lookup does not stop the walk", (a.walk.state, list(a.errors)), ("walking", ["geocode: OSError"]))
    a.geo["paris"] = [48.85, 2.35]
    a.start_pending = True
    check("cached lookups are reused", a.take_start(), ("PARIS", 48.85, 2.35))
    a.holder["opts"] = dict(a.holder["opts"], start="Tokyo Tower")
    c.t += 5
    a.configure(c.t)
    check("a changed start text is queued again", a.start_pending, True)
    # capture and rendering
    a, c = make(seed=17)
    a.tick(); a.tick()
    a.capture_once()
    check("capture gives a decoded frame", a.frame is not None and len(a.frame) == FW * FH * 3, True)
    shot = [x for x in a.browser.calls if x[0] == "shot"][0]
    check("screenshots ask for the clipped middle", (shot[1:3], shot[3]), (SHOT, CLIP))
    check("the clip keeps the screen's aspect", close(CLIP[2] / CLIP[3], FW / FH, 0.01), True)
    c.t += 7
    a.capture_once()
    s1 = a.snapshot()
    check("walking snapshot", (s1["state"], s1["place"] == a.walk.place, s1["dot"]), ("walking", True, "walk"))
    c.t += 30
    check("an old picture is not shown", a.snapshot()["state"], "loading")
    a.stop()
    check("stop closes the browser", a.browser, None)
    # drawing: every state stays inside the safe area
    frame = scene_frame("day")
    states = [sample("walking", frame=frame, place="TOKYO, JAPAN"),
              sample("walking", frame=frame, place="KUALA LUMPUR, MALAYSIA", dot="load"),
              sample("walking", frame=frame, place="X", show_name=False), sample("intro"), sample("intro", equal=True),
              sample("intro", problems=["UNKNOWN MARS", "BAD WEIGHT TAIWAN"], count=3), sample("nobrowser"), sample("signin"),
              sample("verify"), sample("verify", window=True), sample("nopano", place_now="HONG KONG ISLAND"),
                  sample("offline"),
              sample("loading"), sample("loading", place_now="JOHANNESBURG, SOUTH AFRICA"), sample("walking", frame=None)]
    for i, s in enumerate(states):
        cv = render(s)
        outside = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1,
            W)) for k in range(3))
        check("state %d (%s) stays inside the safe area" % (i, s["state"]), outside, False)
    check("a snapshot is plain data", all(type(v) in (str, bool, int, float, list, bytes,
        type(None)) for v in states[0].values()), True)
    if ok:
        print("streetwalk sim: ok")
    return ok
