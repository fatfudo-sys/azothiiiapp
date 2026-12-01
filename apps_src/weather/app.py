"""ROG AZOTH II 7-day weather forecast.

One column per day (today first): weekday, weather icon, high / low temperature (deg C) and the
chance of rain (%). Header: city, current temperature, time of the last update.
Data: Open-Meteo (free, no key; only the city's coordinates are sent). Refreshes every 10 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Quit with Ctrl+Alt+Q.   Usage: python -I azoth_forecast.py [--city TAIPEI --lat 25.03 --lon 121.56]
"""
import argparse, ctypes, datetime, json, os, struct, subprocess, tempfile, threading, time, urllib.request

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
COL = 17                  # 7 columns x 17 px = 119 px
POLL_S = 600

# ---------------------------------------------------------------- data
data = {"ok": False, "days": [], "now": None, "updated": "", "err": "", "ver": 0}
lock = threading.Lock()

def kind_of(code):
    if code == 0: return "sun"
    if code in (1, 2): return "partly"
    if code == 3: return "cloud"
    if code in (45, 48): return "fog"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
    if code in (71, 73, 75, 77, 85, 86): return "snow"
    if code >= 95: return "storm"
    return "cloud"

def fetch(lat, lon):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&timezone=auto&forecast_days=7"
           "&current=temperature_2m&daily=weather_code,temperature_2m_max,temperature_2m_min,"
           "precipitation_probability_max" % (lat, lon))
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "azoth-forecast"}), timeout=15) as r:
        j = json.load(r)
    d = j["daily"]
    days = []
    for i, ds in enumerate(d["time"][:7]):
        days.append(dict(wd=datetime.date.fromisoformat(ds).strftime("%a").upper()[:2],
                         kind=kind_of(d["weather_code"][i]),
                         hi=d["temperature_2m_max"][i], lo=d["temperature_2m_min"][i],
                         rain=d["precipitation_probability_max"][i] or 0))
    return days, j["current"]["temperature_2m"]

def poller(lat, lon):
    while True:
        try:
            days, now = fetch(lat, lon)
            new = dict(ok=True, days=days, now=now, updated=datetime.datetime.now().strftime("%H:%M"), err="")
        except Exception as e:
            new = dict(err=type(e).__name__)
        with lock:
            data.update(new); data["ver"] += 1
        time.sleep(POLL_S)

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)
    def rect(self, x, y, w, h, c):
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                i = (yy * W + xx) * 3
                self.px[i], self.px[i + 1], self.px[i + 2] = c[2], c[1], c[0]
    def save_bmp(self, path):
        rows = b"".join(bytes(self.px[(H - 1 - y) * W * 3:(H - y) * W * 3]) for y in range(H))
        hdr = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
        dib = struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
        with open(path + ".tmp", "wb") as f:
            f.write(hdr + dib + rows)
        os.replace(path + ".tmp", path)

_F = ("01110100011000110001111111000110001 11110100011000111110100011000111110 01110100011000010000100001000101110 "
      "11110100011000110001100011000111110 11111100001000011110100001000011111 11111100001000011110100001000010000 "
      "01110100011000010111100011000101111 10001100011000111111100011000110001 01110001000010000100001000010001110 "
      "00111000100001000010100101001001100 10001100101010011000101001001010001 10000100001000010000100001000011111 "
      "10001110111010110101100011000110001 10001110011010110011100011000110001 01110100011000110001100011000101110 "
      "11110100011000111110100001000010000 01110100011000110001101011001001101 11110100011000111110101001001010001 "
      "01111100001000001110000010000111110 11111001000010000100001000010000100 10001100011000110001100011000101110 "
      "10001100011000110001100010101000100 10001100011000110101101011101110001 10001100010101000100010101000110001 "
      "10001100010101000100001000010000100 11111000010001000100010001000011111").split()
FONT = {chr(65 + i): s for i, s in enumerate(_F)}
_D = ("01110100011001110101110011000101110 00100011000010000100001000010001110 01110100010000100010001000100011111 "
      "11110000010000101110000010000111110 00010001100101010010111110001000010 11111100001111000001000011000101110 "
      "00110010001000011110100011000101110 11111000010001000100010000100001000 01110100011000101110100011000101110 "
      "01110100011000101111000010001001100").split()
FONT.update({str(i): s for i, s in enumerate(_D)})
FONT[":"] = "00000001000010000000000001000010000"
FONT["-"] = "00000000000000011111000000000000000"

def text_width(s, sc):
    return len(s) * 6 * sc - sc if s else 0
def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        bits = FONT.get(ch)
        if bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc

WHITE, GRAY, DIM = (255, 255, 255), (120, 120, 120), (30, 34, 48)
SUN, CLOUD, RAIN, SNOW, BOLT = (255, 200, 40), (190, 195, 205), (70, 160, 255), (235, 245, 255), (255, 230, 60)
HI, LO, POP = (255, 150, 90), (110, 170, 255), (90, 220, 240)

def _sun(cv, x, y, big=True):
    if big:
        for (ox, w, dy) in ((2, 3, 0), (1, 5, 1), (0, 7, 2), (0, 7, 3), (0, 7, 4), (1, 5, 5), (2, 3, 6)):
            cv.rect(x + 2 + ox, y + 2 + dy, w, 1, SUN)
        for rx, ry in ((5, 0), (5, 10), (0, 5), (10, 5), (1, 1), (9, 1), (1, 9), (9, 9)):
            cv.rect(x + rx, y + ry, 1, 1, SUN)
    else:
        for (ox, w, dy) in ((1, 3, 0), (0, 5, 1), (0, 5, 2), (0, 5, 3), (1, 3, 4)):
            cv.rect(x + ox, y + dy, w, 1, SUN)
def _cloud(cv, x, y):
    cv.rect(x + 3, y, 4, 2, CLOUD); cv.rect(x + 1, y + 2, 9, 3, CLOUD); cv.rect(x + 2, y + 5, 7, 1, CLOUD)

def icon(cv, kind, x, y):
    if kind == "sun":
        _sun(cv, x, y)
    elif kind == "partly":
        _sun(cv, x, y, big=False)
        cv.rect(x + 5, y + 4, 4, 2, CLOUD); cv.rect(x + 3, y + 6, 8, 3, CLOUD); cv.rect(x + 4, y + 9, 6, 1, CLOUD)
    elif kind == "cloud":
        cv.rect(x + 3, y + 2, 4, 2, CLOUD); cv.rect(x + 1, y + 4, 9, 4, CLOUD); cv.rect(x + 2, y + 8, 7, 1, CLOUD)
    elif kind == "fog":
        for i in range(4):
            cv.rect(x + (i % 2), y + 1 + i * 3, 10 - (i % 2), 1, CLOUD)
    else:
        _cloud(cv, x, y)
        if kind == "rain":
            for dx, dy in ((2, 7), (5, 8), (8, 7)):
                cv.rect(x + dx, y + dy, 1, 3, RAIN)
        elif kind == "snow":
            for dx, dy in ((2, 7), (5, 9), (8, 7), (4, 7), (7, 9)):
                cv.rect(x + dx, y + dy, 1, 1, SNOW)
        elif kind == "storm":
            cv.rect(x + 5, y + 7, 2, 1, BOLT); cv.rect(x + 4, y + 8, 2, 1, BOLT); cv.rect(x + 5, y + 9, 2, 1, BOLT)
            cv.rect(x + 4, y + 10, 1, 1, BOLT)

def render(d, city):
    cv = Canvas()
    L, R = X0 + 1, X1 - 1
    if not d["ok"]:
        draw_text(cv, "NO DATA", (X0 + X1) // 2 - text_width("NO DATA", 2) // 2, 36, 2, DIM if not d["err"] else GRAY)
        if d["err"]:
            draw_text(cv, d["err"][:18].upper(), L, 70, 1, GRAY)
        return cv
    head = "%s %d" % (city, round(d["now"]))
    draw_text(cv, head, L, 2, 1, WHITE)
    draw_text(cv, d["updated"], R - text_width(d["updated"], 1), 2, 1, GRAY)
    cv.rect(X0, 11, X1 - X0 + 1, 1, DIM)
    for i, day in enumerate(d["days"]):
        cx = X0 + i * COL
        if i == 0:
            cv.rect(cx, 12, COL, 72, DIM)               # highlight today
        mid = cx + COL // 2
        draw_text(cv, day["wd"], mid - text_width(day["wd"], 1) // 2, 15, 1, WHITE if i == 0 else GRAY)
        icon(cv, day["kind"], mid - 5, 26)
        hi, lo = str(round(day["hi"])), str(round(day["lo"]))
        draw_text(cv, hi, mid - text_width(hi, 1) // 2, 42, 1, HI)
        draw_text(cv, lo, mid - text_width(lo, 1) // 2, 52, 1, LO)
        pop = str(min(99, int(day["rain"])))
        draw_text(cv, pop, mid - text_width(pop, 1) // 2, 66, 1, POP)
        cv.rect(mid - 1, 62, 2, 2, POP)                 # tiny drop marker above the rain %
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-forecast", "version": "1"}}})
        self._recv()
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    def _nid(self):
        self.id += 1; return self.id
    def _send(self, o):
        self.p.stdin.write((json.dumps(o) + "\n").encode()); self.p.stdin.flush()
    def _recv(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("MCP service closed the connection")
        return json.loads(line)
    tool = "display_show_image"            # service 1.0.0.4+; older versions call it show_image
    def show(self, path):
        for _ in range(2):
            self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "tools/call",
                        "params": {"name": self.tool, "arguments": {"model": MODEL, "imagePath": path}}})
            r = self._recv()
            if r.get("error", {}).get("message", "").startswith("Unknown tool") and self.tool != "show_image":
                self.tool = "show_image"; continue
            break
        text = r.get("result", {}).get("content", [{}])[0].get("text", "") or str(r.get("error", ""))
        return text.startswith("Success"), text
    def close(self):
        try: self.p.terminate()
        except Exception: pass

def quit_pressed():
    g = ctypes.windll.user32.GetAsyncKeyState
    return bool(g(0x11) & 0x8000 and g(0x12) & 0x8000 and g(0x51) & 0x8000)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="TAIPEI")
    ap.add_argument("--lat", default="25.03")
    ap.add_argument("--lon", default="121.56")
    ap.add_argument("--preview", help="fetch once, save a BMP to this path and exit")
    a = ap.parse_args()
    if a.preview:
        days, now = fetch(a.lat, a.lon)
        render(dict(ok=True, days=days, now=now, updated=datetime.datetime.now().strftime("%H:%M"), err=""), a.city).save_bmp(a.preview)
        print(now, [(x["wd"], x["kind"], x["hi"], x["lo"], x["rain"]) for x in days]); return
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_forecast_"), "frame.bmp")
    link = Link()
    threading.Thread(target=poller, args=(a.lat, a.lon), daemon=True).start()
    print("Running. Quit with Ctrl+Alt+Q.")
    shown = -1
    try:
        while not quit_pressed():
            with lock:
                snap = dict(data)
            if snap["ver"] == shown:
                time.sleep(0.05); continue
            shown = snap["ver"]
            render(snap, a.city).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); shown = -1; time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
