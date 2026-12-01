"""ROG AZOTH II live news ticker (Traditional Chinese).

Shows one headline at a time from the Google News Taiwan RSS feed (no key needed), rotating every
ROTATE_S seconds, refreshed every 5 minutes. Chinese text is drawn with the Windows GDI font
"Microsoft JhengHei" into the 160x86 frame. Needs Windows + Python 3 (stdlib only) + screen in Custom Widget mode.
Quit with Ctrl+Alt+Q.   Options: --preview OUT.png (fetch once, save a preview PNG and exit), --feed URL
"""
import argparse, ctypes, ctypes.wintypes as wt, datetime, json, os, re, struct, subprocess, tempfile, threading, time
import urllib.request, xml.etree.ElementTree as ET, zlib

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
FEED = "https://news.google.com/rss?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
ROTATE_S, POLL_S = 8, 300

# ---------------------------------------------------------------- data
news = {"items": [], "updated": "", "err": ""}
lock = threading.Lock()

def fetch(feed):
    req = urllib.request.Request(feed, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        root = ET.fromstring(r.read())
    items = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if " - " in t:
            t, s2 = t.rsplit(" - ", 1)
            src = src or s2
        if t:
            items.append((t, src))
    return items[:15]

def poller(feed):
    while True:
        try:
            items = fetch(feed)
            with lock:
                news["items"], news["err"] = items, ""
                news["updated"] = datetime.datetime.now().strftime("%H:%M")
        except Exception as e:
            with lock:
                news["err"] = type(e).__name__
        time.sleep(POLL_S if news["items"] else 20)

# ---------------------------------------------------------------- GDI text -> pixels
gdi32, user32 = ctypes.windll.gdi32, ctypes.windll.user32

class BMI(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]

for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                      ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                      ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                      ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                      ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                      ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                      ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                      ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.SIZE)])):
    f = getattr(gdi32, fn); f.restype = res; f.argtypes = args

class Gdi:
    def __init__(self, size=13, face="Microsoft JhengHei"):
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        gdi32.SelectObject(self.dc, self.bmp)
        # NONANTIALIASED_QUALITY (3): crisp 1-bit glyphs, best on a tiny screen
        self.font = gdi32.CreateFontW(-size, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 3, 0, face)
        gdi32.SelectObject(self.dc, self.font)
        gdi32.SetBkMode(self.dc, 1)
        self.buf = (ctypes.c_ubyte * (W * H * 4)).from_address(self.bits.value)
        self.px = bytearray(W * H * 3)
    def clear(self):
        ctypes.memset(self.bits, 0, W * H * 4)
        self.px = bytearray(W * H * 3)
        self.items = []
    def width(self, s):
        sz = wt.SIZE(); gdi32.GetTextExtentPoint32W(self.dc, s, len(s), ctypes.byref(sz)); return sz.cx
    def text(self, s, x, y, color):
        """Draw with GDI into the DIB (white on black), then recolor that layer into px."""
        ctypes.memset(self.bits, 0, W * H * 4)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        gdi32.TextOutW(self.dc, x, y, s, len(s))
        data = bytes(self.buf)
        px = self.px
        for i in range(W * H):
            if data[i * 4] > 127:
                px[i * 3], px[i * 3 + 1], px[i * 3 + 2] = color[2], color[1], color[0]
    def wrap(self, s, width, maxlines):
        lines, cur = [], ""
        for ch in s:
            if self.width(cur + ch) > width and cur:
                lines.append(cur); cur = ch
                if len(lines) == maxlines:
                    break
            else:
                cur += ch
        else:
            lines.append(cur)
            return lines
        lines = lines[:maxlines]
        while self.width(lines[-1] + "…") > width and len(lines[-1]) > 1:
            lines[-1] = lines[-1][:-1]
        lines[-1] += "…"
        return lines

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self, px):
        self.px = px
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
    def save_png(self, path, scale=4):
        raw = bytearray()
        for y in range(H):
            row = bytearray()
            for x in range(W):
                i = (y * W + x) * 3
                row += bytes((self.px[i + 2], self.px[i + 1], self.px[i])) * scale
            raw += (b"\x00" + bytes(row)) * scale
        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W * scale, H * scale, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))

WHITE, GRAY, CYAN, YELLOW, DIM = (255, 255, 255), (130, 130, 130), (90, 210, 255), (255, 220, 70), (50, 50, 50)

def render(g, item, idx, total, updated, err):
    g.clear()
    cv = Canvas(g.px)
    if item is None:
        g.text("載入新聞中…" if not err else "網路錯誤 " + err, X0 + 2, 30, WHITE)
        return cv
    title, src = item
    g.text("新聞 %d/%d" % (idx + 1, total), X0 + 1, 0, CYAN)
    g.text(updated, X1 - g.width(updated) - 1, 0, GRAY)
    cv.rect(X0, 14, X1 - X0 + 1, 1, DIM)
    lines = g.wrap(title, X1 - X0 - 3, 4)
    for i, ln in enumerate(lines):
        g.text(ln, X0 + 2, 17 + i * 14, WHITE)
    if src:
        s = src
        while g.width(s) > X1 - X0 - 3 and len(s) > 1:
            s = s[:-1]
        g.text(s, X0 + 2, 72, YELLOW)
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-news", "version": "1"}}})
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
    return all(user32.GetAsyncKeyState(k) & 0x8000 for k in (0x11, 0x12, 0x51))   # Ctrl+Alt+Q

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default=FEED)
    ap.add_argument("--preview", help="fetch once, save a PNG preview and exit")
    ap.add_argument("--selftest", type=int, default=0)
    a = ap.parse_args()
    g = Gdi()
    if a.preview:
        items = fetch(a.feed)
        print(len(items), "items"); [print(" ", t, "|", s) for t, s in items[:5]]
        render(g, items[0], 0, len(items), "12:00", "").save_png(a.preview)
        return
    threading.Thread(target=poller, args=(a.feed,), daemon=True).start()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_news_"), "frame.bmp")
    link = Link()
    print("Running. Ctrl+Alt+Q quits.")
    last, frames = None, 0
    try:
        while not quit_pressed():
            with lock:
                items, upd, err = list(news["items"]), news["updated"], news["err"]
            idx = int(time.time() // ROTATE_S) % len(items) if items else 0
            key = (items[idx] if items else None, idx, len(items), upd, err)
            if key != last:
                render(g, items[idx] if items else None, idx, len(items), upd, err).save_bmp(frame)
                ok, text = link.show(frame)
                if ok:
                    last = key
                else:
                    print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
                frames += 1
                if a.selftest and frames >= a.selftest:
                    print("selftest ok"); break
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
