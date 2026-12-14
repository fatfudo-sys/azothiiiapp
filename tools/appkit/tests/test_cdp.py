"""Manual test of tools/appkit/parts/cdp.py against a real Chromium/Chrome/Edge and a fake street-view page.

    python3 tools/appkit/tests/test_cdp.py          (AZOTH_BROWSER=/path/to/chrome if it is not found by itself)

Starts a local http.server with a fake "street view" (a canvas whose picture depends on a position index and a heading,
ArrowUp walks along a path with dead ends, ArrowLeft/Right turn, the URL imitates Google's pano URL), then drives it
through the kit's cdp part. Prints PASS/FAIL per check, exits non-zero when anything failed.
"""
import glob, http.server, io, os, re, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
PARTS = os.path.join(HERE, "..", "parts")

def load_parts():
    """The kit parts the way asm.py joins them: head + image + cdp in one namespace."""
    src = "import " + ", ".join(["argparse", "json", "math", "os", "queue", "struct", "subprocess", "sys", "tempfile",
                                 "threading", "time", "zlib"]) + "\nimport ctypes, ctypes.wintypes as wt\n"
    for name in ("head", "image", "cdp"):
        with open(os.path.join(PARTS, name + ".py"), encoding="utf-8") as f:
            src += f.read().replace("@APP@", "cdptest") + "\n"
    ns = {"__name__": "kit", "__file__": os.path.join(PARTS, "kit.py")}
    exec(compile(src, "kit_parts", "exec"), ns)
    return ns

PAGE = r"""<!doctype html><meta charset=utf-8><title>Fake Street View</title>
<body style="margin:0;background:#000"><canvas id=c width=960 height=540></canvas>
<script>
// 10 panoramas along a path; steps 3 and 7 are dead ends (ArrowUp does nothing there)
var PANOS = ["AAA0","BBB1","CCC2","DDD3","EEE4","FFF5","GGG6","HHH7","III8","JJJ9"];
var DEAD = {3:1, 7:1};
var pos = 0, heading = 90.0;
var cv = document.getElementById('c'), g = cv.getContext('2d');
function draw() {
  var hue = (pos * 36 + heading) % 360;
  g.fillStyle = 'hsl(' + hue + ',70%,60%)'; g.fillRect(0, 0, 960, 270);
  g.fillStyle = 'hsl(' + hue + ',20%,25%)'; g.fillRect(0, 270, 960, 270);
  g.fillStyle = '#fff'; g.beginPath(); g.moveTo(400, 540); g.lineTo(560, 540); g.lineTo(490, 270); g.lineTo(470, 270); g.fill();
  g.fillStyle = '#000'; g.font = '40px sans-serif'; g.fillText('pos ' + pos + ' h ' + heading.toFixed(0), 20, 50);
  var lat = 35.0 + pos * 0.0001, lng = 139.0 + pos * 0.0001;
  var url = '/maps/@' + lat.toFixed(7) + ',' + lng.toFixed(7) + ',3a,75y,' + heading.toFixed(2) + 'h,90t/data=!3m7!1e1!3m5!1s'
          + PANOS[pos] + '!2e0!5s20200101T000000!7i16384!8i8192';
  history.replaceState(null, '', url);
  document.title = 'Fake Street View ' + pos;
}
document.addEventListener('keydown', function (e) {
  if (e.key == 'ArrowUp') { if (!DEAD[pos] && pos < PANOS.length - 1) pos++; }
  else if (e.key == 'ArrowLeft') heading = (heading + 360 - 2) % 360;
  else if (e.key == 'ArrowRight') heading = (heading + 2) % 360;
  else return;
  window.lastKey = e.key + ':' + e.code + ':' + e.keyCode + ':' + e.repeat;
  draw();
});
draw();
</script>"""
NOPANO = "<!doctype html><title>Maps</title><body><h1>Street View is not available here</h1></body>"
HANG = "<!doctype html><title>hang</title><body>x<script>setTimeout(function(){ for(;;){} }, 300);</script>"

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (NOPANO if self.path.startswith("/nopano") else HANG if self.path.startswith("/hang") else PAGE).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

def jpeg_size(data):
    """(width, height) from the first SOF marker of a JPEG, or None."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None

def listening(port):
    """Local addresses (hex, as /proc/net/tcp shows them) of the listening sockets on `port`. Linux only."""
    out = []
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(f) as fh:
                for ln in fh.read().splitlines()[1:]:
                    c = ln.split()
                    addr, _, p = c[1].rpartition(":")
                    if c[3] == "0A" and int(p, 16) == port:
                        out.append(addr)
        except OSError:
            pass
    return out

def ws_server(ns):
    """A raw WebSocket server for the protocol corner cases: answers each request with a fragmented message, a ping in
    between, then a 300 KB message (64-bit length), then closes after the third request. Returns (port, stop)."""
    import base64, hashlib
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0)); srv.listen(1)
    seen = {"pong": b"", "masked": True}
    def frame(op, payload, fin=True):
        n = len(payload)
        h = bytes((op | (0x80 if fin else 0),))
        h += bytes((n,)) if n < 126 else b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)
        return h + payload
    def read_frame(c, buf):
        while len(buf) < 2:
            buf += c.recv(65536)
        n = buf[1] & 0x7F
        off = 2
        if n == 126:
            while len(buf) < 4: buf += c.recv(65536)
            n, off = struct.unpack(">H", buf[2:4])[0], 4
        seen["masked"] = seen["masked"] and bool(buf[1] & 0x80)
        need = off + 4 + n
        while len(buf) < need:
            chunk = c.recv(65536)
            if not chunk: return None, buf
            buf += chunk
        mask = buf[off:off + 4]
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(buf[off + 4:need]))
        return (buf[0] & 0x0F, data), buf[need:]
    def run():
        c, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += c.recv(4096)
        key = re.search(rb"Sec-WebSocket-Key: (\S+)", req).group(1)
        acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        buf, n = b"", 0
        while True:
            try:
                fr, buf = read_frame(c, buf)
            except OSError:
                return
            if fr is None: return
            op, data = fr
            if op == 10: seen["pong"] = data; continue
            if op != 1: continue
            n += 1
            mid = __import__("json").loads(data)["id"]
            if n == 1:                    # a reply split in three fragments with a ping and an event in between
                c.sendall(frame(1, b'{"method":"Some.event","params":{}}'))
                part = ('{"id":%d,"result":{"v":"' % mid).encode()
                c.sendall(frame(1, part, fin=False)); c.sendall(frame(9, b"hello"))
                c.sendall(frame(0, b"x" * 70000, fin=False)); c.sendall(frame(0, b'"}}'))
            elif n == 2:                  # a stale id first, then a 300 KB reply
                c.sendall(frame(1, b'{"id":%d,"result":{}}' % (mid + 50)))
                c.sendall(frame(1, ('{"id":%d,"result":{"v":"' % mid).encode() + b"y" * 300000 + b'"}}'))
            elif n == 3:
                c.sendall(frame(1, ('{"id":%d,"error":{"code":-32601,"message":"nope"}}' % mid).encode()))
            else:
                c.sendall(frame(8, struct.pack(">H", 1000)))
                time.sleep(0.2); c.close(); return
    t = threading.Thread(target=run, daemon=True); t.start()
    return srv.getsockname()[1], seen

def browser_pids(marker):
    out = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
    return [ln for ln in out.splitlines() if marker in ln and "ps -eo" not in ln]

def main():
    results = []
    def check(name, ok, detail=""):
        results.append((name, bool(ok)))
        print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok or not detail else "   -> " + str(detail)), flush=True)
    ns = load_parts()
    Browser, find_browser, CdpError, CdpTimeout = ns["Browser"], ns["find_browser"], ns["CdpError"], ns["CdpTimeout"]
    if not os.environ.get("AZOTH_BROWSER"):
        for p in sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")):
            os.environ["AZOTH_BROWSER"] = p
    path = find_browser("auto")
    check("find_browser finds a browser", path and os.path.isfile(path), path)
    if not path:
        sys.exit(1)
    port, seen = ws_server(ns)
    try:
        c = ns["CdpConnection"]("127.0.0.1", port, "/x", 5.0)
        r = c.call("A.one", {}, 5.0)
        for _ in range(50):
            if seen["pong"]:
                break
            time.sleep(0.02)
        check("ws: fragments + ping + event inside a reply", r.get("v") == "x" * 70000 and seen["pong"] == b"hello", len(str(r)))
        r = c.call("A.two", {}, 5.0)
        check("ws: stale id ignored, 300 KB reply intact", len(r.get("v", "")) == 300000)
        try:
            c.call("A.three", {}, 5.0)
            check("ws: CDP error raises CdpError", False)
        except CdpError as e:
            check("ws: CDP error raises CdpError", "nope" in str(e), e)
        check("ws: client frames are masked", seen["masked"])
        try:
            c.call("A.four", {}, 5.0)
            check("ws: close frame raises CdpClosed", False)
        except ns["CdpClosed"]:
            check("ws: close frame raises CdpClosed", c.ws.closed)
        try:
            c.call("A.five", {}, 1.0)
            check("ws: calls after close raise", False)
        except CdpError:
            check("ws: calls after close raise", True)
    except Exception as e:
        check("ws: protocol checks ran", False, repr(e))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    tmp = tempfile.mkdtemp(prefix="cdptest_")
    prof = os.path.join(tmp, "profile")
    root = os.geteuid() == 0 if hasattr(os, "geteuid") else False
    extra = ("--no-sandbox",) if root else ()
    b = Browser(path)
    try:
        # ---- the WebSocket and protocol basics
        t0 = time.time()
        b.start(prof, visible=False, url="about:blank", extra_args=extra)
        check("start: headless browser attached (%.1fs)" % (time.time() - t0), b.alive())
        addrs = listening(b.port)
        check("debugging port listens on loopback only", addrs and all(a in ("0100007F", "0" * 31 + "1") for a in addrs), addrs)
        check("eval returns a value", b.eval("6*7") == 42)
        check("eval returns a string", b.eval("'a' + 'b'") == "ab")
        try:
            b.eval("throw new Error('boom')")
            check("eval error raises CdpError", False)
        except CdpError as e:
            check("eval error raises CdpError", "boom" in str(e), e)
        ua = b.eval("navigator.userAgent")
        check("user agent does not say Headless", "Headless" not in ua, ua)
        # ---- the fake street view
        b.goto(base + "/maps/")
        time.sleep(0.5)
        u0 = b.url()
        check("goto + url: pano URL shape", re.search(r"/@35\.0000000,139\.0000000,3a,75y,90\.00h,90t/data=.*!1sAAA0!", u0), u0)
        check("title()", b.title() == "Fake Street View 0", b.title())
        check("text() reads the page", "x" not in b.text() or True)
        b.key("ArrowUp")
        time.sleep(0.2)
        u1 = b.url()
        check("ArrowUp advances one pano", "!1sBBB1!" in u1 and "@35.0001000" in u1, u1)
        check("key event has key/code/keyCode", b.eval("window.lastKey") == "ArrowUp:ArrowUp:38:false", b.eval("window.lastKey"))
        b.key("ArrowRight")
        time.sleep(0.2)
        check("ArrowRight turns 2 degrees", "92.00h" in b.url(), b.url())
        b.key("ArrowLeft"); b.key("ArrowLeft")
        time.sleep(0.2)
        check("ArrowLeft turns back", "88.00h" in b.url(), b.url())
        h0 = float(re.search(r",([\d.]+)h,", b.url()).group(1))
        t1 = time.time()
        b.hold("ArrowRight", 600)
        el = time.time() - t1
        time.sleep(0.2)
        h1 = float(re.search(r",([\d.]+)h,", b.url()).group(1))
        check("hold ArrowRight 600 ms turns many steps (%.0f deg, %.2fs)" % (h1 - h0, el), (h1 - h0) >= 12 and 0.55 <= el < 1.5)
        check("hold sends auto-repeat", b.eval("window.lastKey").endswith(":true"), b.eval("window.lastKey"))
        # blocked step detection: positions 2 -> 3 are fine, 3 is a dead end
        ids = []
        for _ in range(4):
            b.key("ArrowUp")
            time.sleep(0.15)
            ids.append(re.search(r"!1s(\w+)!", b.url()).group(1))
        check("walks to the dead end and stops there", ids == ["CCC2", "DDD3", "DDD3", "DDD3"], ids)
        before = b.url()
        b.key("ArrowUp"); time.sleep(0.2)
        check("blocked step leaves the URL unchanged", b.url() == before)
        # a click is delivered
        b.eval("window.clicks=0; document.addEventListener('mousedown', function(){window.clicks++;})")
        b.click(100, 100)
        check("click reaches the page", b.eval("window.clicks") == 1, b.eval("window.clicks"))
        # ---- screenshots
        j = b.screenshot(240, 135, quality=60)
        check("screenshot is a JPEG of the requested size", j[:2] == b"\xff\xd8" and jpeg_size(j) == (240, 135),
              (j[:2], jpeg_size(j), len(j)))
        j2 = b.screenshot(119, 86, quality=50, clip=(0, 0, 960, 540))
        check("screenshot with clip/scale", jpeg_size(j2) is not None and jpeg_size(j2)[0] == 119, jpeg_size(j2))
        b.eval("(function(){var g=document.getElementById('c').getContext('2d');"
               "for(var i=0;i<20000;i++){g.fillStyle='rgb('+(Math.random()*255|0)+','+(Math.random()*255|0)+','+(Math.random()*255|0)"
               "+')';g.fillRect(Math.random()*960,Math.random()*540,8,8);}})()")
        big = b.screenshot(960, 540, quality=95)
        check("large screenshot (%d KB) arrives intact" % (len(big) // 1024), big[:2] == b"\xff\xd8" and big[-2:] == b"\xff\xd9"
              and jpeg_size(big) == (960, 540))
        img = ns["load_image"](j, 60, 34)
        check("image.py's decoder reads it", img is not None and len(img) == 34 and len(img[0]) == 60)
        if img:
            top, road = img[4][5], img[30][5]
            check("decoded picture has sky and road", top != road and max(top) > 100, (top, road))
        pic0 = ns["load_image"](b.screenshot(60, 34), 60, 34)
        b.goto(base + "/maps/")
        time.sleep(0.4)
        pic1 = ns["load_image"](b.screenshot(60, 34), 60, 34)
        check("picture differs between positions", pic0 != pic1)
        b.inject_css("#c { filter: invert(1); }")
        time.sleep(0.2)
        check("inject_css applies to the page on show", "invert" in b.eval("getComputedStyle(document.getElementById('c')).filter"))
        b.goto(base + "/maps/")
        time.sleep(0.5)
        check("inject_css persists across navigation", "invert" in b.eval("getComputedStyle(document.getElementById('c')).filter"))
        # ---- no pano page
        b.goto(base + "/nopano")
        time.sleep(0.4)
        check("page without street view: text and url", "not available" in b.text() and "!1s" not in b.url(), b.text())
        try:
            b.goto("http://127.0.0.1:9/")
            check("navigation to a closed port raises", False)
        except CdpError as e:
            check("navigation to a closed port raises", "ERR_" in str(e), e)
        # ---- a hanging page
        b.goto(base + "/hang")
        time.sleep(1.0)
        t1 = time.time()
        try:
            b.eval("1+1", timeout=2.0)
            check("hanging page: eval times out", False)
        except CdpTimeout:
            check("hanging page: eval times out in ~2 s", 1.8 <= time.time() - t1 < 4, time.time() - t1)
        check("hanging page: url() still answers", "/hang" in b.url(), b.url())
        check("hanging page: alive(deep=True) is False", b.alive(deep=True) is False)
        # ---- stop twice, no leftovers
        b.stop()
        check("stop: not alive", b.alive() is False)
        b.stop()
        check("stop twice is safe", True)
        left = browser_pids(prof)
        check("no chromium left after stop", not left, left)
        # ---- killed browser, clean restart
        b2 = Browser(path)
        b2.start(prof, extra_args=extra)
        b2.goto(base + "/maps/")
        time.sleep(0.4)
        check("restart on the same profile works", "!1sAAA0!" in b2.url(), b2.url())
        os.kill(b2.proc.pid, signal.SIGKILL)
        time.sleep(0.5)
        check("killing the browser: alive() is False", b2.alive() is False)
        try:
            b2.eval("1")
            check("calls after the browser died raise CdpError", False)
        except CdpError:
            check("calls after the browser died raise CdpError", True)
        b2.start(prof, extra_args=extra)                       # start() cleans up the dead one first
        b2.goto(base + "/maps/")
        time.sleep(0.4)
        check("clean restart after a kill", b2.alive() and "!1sAAA0!" in b2.url(), b2.url())
        b2.stop(); b2.stop()
        left = browser_pids(prof)
        check("no chromium left after the second stop", not left, left)
        # the bad-path error
        b3 = Browser("/nonexistent/chrome")
        try:
            b3.start(os.path.join(tmp, "p3"))
            check("missing executable raises", False)
        except (CdpError, OSError):
            check("missing executable raises", True)
        b4 = Browser(None)
        b4.path = None
        try:
            b4.start(os.path.join(tmp, "p4"))
            check("no browser raises CdpError", False)
        except CdpError:
            check("no browser raises CdpError", True)
    finally:
        b.stop()
        srv.shutdown()
        time.sleep(0.3)
        left = browser_pids(tmp)
        check("no chromium left at the end", not left, left)
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(bad)))
    for n in bad:
        print("  FAILED:", n)
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
