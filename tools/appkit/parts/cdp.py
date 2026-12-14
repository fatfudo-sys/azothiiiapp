# ---------------------------------------------------------------- a browser driven over the DevTools protocol (parts/cdp.py)
# Edge or Chrome is started as a child process and driven through its DevTools endpoint on 127.0.0.1 (never any other
# address): a hand-written WebSocket client, then Browser.goto / key / hold / click / eval / screenshot / inject_css.
# Everything here may raise (CdpError and its children, OSError): the app wraps calls in try/except and restarts the
# browser with a back-off. Nothing is ever deleted: the profile folder belongs to the app.
# If the parent process dies the browser must not stay behind: on Linux the child gets PR_SET_PDEATHSIG, on Windows it is
# put in a job object that kills it when the parent's handle closes; elsewhere atexit and stop() are all there is.
import socket as _socket, base64 as _b64, hashlib as _hashlib, random as _random, re as _re, shutil as _shutil
import atexit as _atexit, weakref as _weakref, http.client as _httpc

CDP_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"        # fixed by RFC 6455
CDP_MAX_MESSAGE = 64 << 20                               # a screenshot is ~300 KB; refuse absurd frames
CDP_KEYS = {"ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}   # key and code names -> virtual key

class CdpError(Exception):
    """Anything that went wrong while talking to the browser."""

class CdpTimeout(CdpError):
    """The browser did not answer in time (a hung page)."""

class CdpClosed(CdpError):
    """The connection or the browser is gone."""

class WebSocket:
    """A minimal client: text frames in and out, fragmentation, ping/pong, close, large payloads, deadlines."""
    def __init__(self):
        self.sock, self.buf, self.closed, self._partial = None, b"", False, False
    def connect(self, host, port, path, timeout=10.0):
        s = _socket.create_connection((host, port), timeout)
        self.sock = s
        key = _b64.b64encode(bytes(_random.getrandbits(8) for _ in range(16))).decode()
        s.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key)).encode())
        data = b""
        deadline = time.time() + timeout
        while b"\r\n\r\n" not in data:
            if len(data) > 65536:
                raise CdpError("handshake answer too long")
            s.settimeout(max(0.05, deadline - time.time()))
            chunk = s.recv(4096)
            if not chunk:
                raise CdpClosed("closed during the handshake")
            data += chunk
        head, _, self.buf = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        if len(lines[0].split()) < 2 or lines[0].split()[1] != "101":
            raise CdpError("WebSocket upgrade refused: " + lines[0][:80])
        hdr = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            hdr[k.strip().lower()] = v.strip()
        want = _b64.b64encode(_hashlib.sha1((key + CDP_GUID).encode()).digest()).decode()
        if hdr.get("sec-websocket-accept") != want:
            raise CdpError("bad Sec-WebSocket-Accept")
    def _frame(self, opcode, payload):
        n = len(payload)
        head = bytes((0x80 | opcode,))
        if n < 126:
            head += bytes((0x80 | n,))
        elif n < 65536:
            head += bytes((0x80 | 126,)) + struct.pack(">H", n)
        else:
            head += bytes((0x80 | 127,)) + struct.pack(">Q", n)
        mask = bytes(_random.getrandbits(8) for _ in range(4))
        if n:
            x = int.from_bytes(payload, "little") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "little")
            payload = x.to_bytes(n, "little")
        return head + mask + payload
    def send(self, text):
        if self.closed or self.sock is None:
            raise CdpClosed("not connected")
        try:
            self.sock.settimeout(15.0)
            self.sock.sendall(self._frame(1, text.encode("utf-8")))
        except OSError as e:
            self.closed = True
            raise CdpClosed("send failed: %s" % e)
    def _need(self, n, deadline):
        while len(self.buf) < n:
            left = deadline - time.time()
            if left <= 0:
                raise CdpTimeout("no answer")
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(max(65536, n - len(self.buf)))
            except _socket.timeout:
                raise CdpTimeout("no answer")
            except OSError as e:
                self.closed = True
                raise CdpClosed("receive failed: %s" % e)
            if not chunk:
                self.closed = True
                raise CdpClosed("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def recv(self, timeout):
        """The next complete text message (fragments joined, pings answered), within `timeout` seconds."""
        deadline = time.time() + timeout
        try:
            return self._message(deadline)
        except CdpTimeout:
            if self._partial:                                          # half a frame was consumed: the stream is lost
                self.closed = True
                raise CdpClosed("timed out inside a message")
            raise
    def _message(self, deadline):
        parts, total = [], 0
        while True:
            self._partial = bool(parts)
            b0, b1 = self._need(2, deadline)
            self._partial = True
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._need(2, deadline))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._need(8, deadline))[0]
            if n > CDP_MAX_MESSAGE:
                self.closed = True
                raise CdpError("message too large")
            mask = self._need(4, deadline) if b1 & 0x80 else b""
            data = self._need(n, deadline) if n else b""
            if mask and n:
                data = (int.from_bytes(data, "little") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "little")
                        ).to_bytes(n, "little")
            if op == 8:                                                # close
                self.closed = True
                try:
                    self.sock.sendall(self._frame(8, data[:2]))
                except OSError:
                    pass
                raise CdpClosed("closed by the browser")
            if op == 9:                                                # ping -> pong with the same payload
                try:
                    self.sock.sendall(self._frame(10, data))
                except OSError:
                    self.closed = True
                    raise CdpClosed("pong failed")
                continue
            if op == 10:
                continue
            if op in (1, 2, 0):                                        # text, binary, continuation
                parts.append(data)
                total += len(data)
                if total > CDP_MAX_MESSAGE:
                    self.closed = True
                    raise CdpError("message too large")
                if fin:
                    self._partial = False
                    return b"".join(parts).decode("utf-8", "replace")
            self._partial = bool(parts)
    def close(self):
        s, self.sock, self.closed = self.sock, None, True
        if s is not None:
            try:
                s.sendall(self._frame(8, struct.pack(">H", 1000)))
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

class CdpConnection:
    """One WebSocket to one DevTools target: call(method, params) -> result. Only one request is in flight at a time;
    replies are matched by id, events are ignored (except the two that say the page is gone) and stale replies of
    requests that timed out are dropped."""
    def __init__(self, host, port, path, timeout=10.0):
        self.ws, self.lock, self.next_id, self.gone = WebSocket(), threading.Lock(), 0, ""
        self.ws.connect(host, port, path, timeout)
    def call(self, method, params=None, timeout=15.0):
        with self.lock:
            if self.ws.closed:
                raise CdpClosed("connection closed")
            self.next_id += 1
            mid = self.next_id
            self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            deadline = time.time() + timeout
            while True:
                try:
                    msg = json.loads(self.ws.recv(max(0.01, deadline - time.time())))
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("id") == mid:
                    if "error" in msg:
                        e = msg["error"] if isinstance(msg["error"], dict) else {}
                        raise CdpError("%s: %s" % (method, e.get("message", msg["error"])))
                    r = msg.get("result")
                    return r if isinstance(r, dict) else {}
                if msg.get("method") in ("Inspector.targetCrashed", "Inspector.detached"):
                    self.gone = msg["method"]
                    raise CdpClosed("the page is gone (%s)" % self.gone)
    def close(self):
        self.ws.close()

def find_browser(prefer="auto"):
    """Path of Edge or Chrome, or None. prefer: "auto" (Edge first: it comes with Windows), "edge" or "chrome"; the other
    one is the fallback. AZOTH_BROWSER (a path) wins, for tests."""
    env = os.environ.get("AZOTH_BROWSER")
    if env:
        if os.path.isdir(env):
            env = os.path.join(env, "chrome")
        if os.path.isfile(env):
            return env
    found = {"edge": [], "chrome": []}
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        roots = [r for r in roots if r] or [r"C:\Program Files", r"C:\Program Files (x86)"]
        for r in roots:
            found["edge"].append(os.path.join(r, "Microsoft", "Edge", "Application", "msedge.exe"))
            found["chrome"].append(os.path.join(r, "Google", "Chrome", "Application", "chrome.exe"))
    else:
        for name in ("microsoft-edge", "microsoft-edge-stable"):
            found["edge"].append(_shutil.which(name) or "")
        found["edge"].append("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
            found["chrome"].append(_shutil.which(name) or "")
        found["chrome"].append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    order = ["chrome", "edge"] if prefer == "chrome" else ["edge", "chrome"]
    for kind in order:
        for p in found[kind]:
            if p and os.path.isfile(p):
                return p
    return None

_cdp_live = _weakref.WeakSet()

def _cdp_cleanup():
    for b in list(_cdp_live):
        try:
            b.stop()
        except Exception:
            pass
_atexit.register(_cdp_cleanup)

def _cdp_job():
    """Windows only: a job object that kills its processes when our handle closes (i.e. when we die). None elsewhere."""
    if os.name != "nt":
        return None
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        job = k.CreateJobObjectW(None, None)
        if not job:
            return None
        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wt.DWORD), ("c", ctypes.c_size_t),
                        ("d", ctypes.c_size_t), ("e", wt.DWORD), ("f", ctypes.c_size_t), ("g", wt.DWORD), ("h", wt.DWORD)]
        class Io(ctypes.Structure):
            _fields_ = [("x%d" % i, ctypes.c_uint64) for i in range(6)]
        class Ext(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", Io), ("p", ctypes.c_size_t), ("j", ctypes.c_size_t),
                        ("pm", ctypes.c_size_t), ("pk", ctypes.c_size_t)]
        info = Ext()
        info.basic.flags = 0x2000                                  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        if not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return (k, job)
    except Exception:
        return None

def _cdp_pdeathsig():
    """preexec_fn on Linux: the child gets SIGKILL when the parent dies."""
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, 9)       # PR_SET_PDEATHSIG, SIGKILL
    except Exception:
        pass

class Browser:
    """Edge or Chrome on a profile folder, driven over DevTools. See the module comment for what may raise."""
    def __init__(self, path=None, prefer="auto"):
        self.path = path or find_browser(prefer)
        self.proc, self.cdp, self.port, self.profile = None, None, 0, ""
        self.size, self.visible, self._job, self._stopped = (960, 540), False, None, True
        self.browser_ws = ""
        _cdp_live.add(self)
    def start(self, profile_dir, visible=False, url="about:blank", size=(960, 540), extra_args=(), gpu=False, timeout=25.0):
        """Launch and attach. gpu=False adds --disable-gpu (stable headless); gpu=True lets the browser use the GPU."""
        if not self.path:
            raise CdpError("no browser found")
        self.stop()
        os.makedirs(profile_dir, exist_ok=True)
        self.profile, self.size, self.visible, self._stopped = profile_dir, tuple(size), bool(visible), False
        stale = os.path.join(profile_dir, "DevToolsActivePort")
        try:
            os.remove(stale)                                       # a leftover from a crash would name a dead port
        except OSError:
            pass
        args = [self.path, "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                "--user-data-dir=" + profile_dir, "--window-size=%d,%d" % self.size, "--no-first-run",
                "--no-default-browser-check", "--mute-audio", "--disable-extensions", "--lang=en-US",
                "--hide-scrollbars", "--disable-infobars", "--disable-features=Translate"]
        if not gpu:
            args.append("--disable-gpu")
        if not visible:
            args.append("--headless=new")
        args += list(extra_args) + [url]
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kw["creationflags"] = 0 if visible else 0x08000000     # CREATE_NO_WINDOW for headless
        else:
            kw["start_new_session"] = True                         # its own process group: stop() can kill the tree
            if sys.platform.startswith("linux"):
                kw["preexec_fn"] = _cdp_pdeathsig
        self.proc = subprocess.Popen(args, **kw)
        self._job = _cdp_job()
        if self._job:
            try:
                self._job[0].OpenProcess.restype = ctypes.c_void_p
                h = self._job[0].OpenProcess(0x1F0FFF, False, self.proc.pid)
                self._job[0].AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                if h:
                    self._job[0].AssignProcessToJobObject(self._job[1], ctypes.c_void_p(h))
                    self._job[0].CloseHandle.argtypes = [ctypes.c_void_p]
                    self._job[0].CloseHandle(ctypes.c_void_p(h))
            except Exception:
                pass
        try:
            self._attach(stale, timeout)
        except BaseException:
            self.stop()
            raise
    def _attach(self, port_file, timeout):
        deadline = time.time() + timeout
        port = 0
        while port == 0:
            if self.proc.poll() is not None:
                raise CdpError("the browser exited at once (code %s)" % self.proc.returncode)
            if time.time() > deadline:
                raise CdpTimeout("the browser did not open its DevTools port")
            try:
                with open(port_file, encoding="utf-8") as f:
                    lines = f.read().split("\n")
                if len(lines) >= 2 and lines[0].strip().isdigit() and lines[1].strip():
                    port = int(lines[0].strip())
                    self.browser_ws = lines[1].strip()
            except OSError:
                pass
            if port == 0:
                time.sleep(0.1)
        self.port = port
        page = None
        while page is None:
            try:
                for t in self._http("GET", "/json/list"):
                    if (t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                            and not t.get("url", "").startswith("devtools:")):
                        page = t
                        break
                if page is None:
                    try:
                        page = self._http("PUT", "/json/new?about:blank")
                    except CdpError:
                        pass
            except CdpError:
                pass
            if page is None:
                if self.proc.poll() is not None or time.time() > deadline:
                    raise CdpError("no page to attach to")
                time.sleep(0.15)
        m = _re.match(r"wss?://[^/]+(/.*)$", page["webSocketDebuggerUrl"])
        if not m:
            raise CdpError("odd DevTools address")
        self.cdp = CdpConnection("127.0.0.1", port, m.group(1), 10.0)
        self.cdp.call("Inspector.enable")
        self.cdp.call("Page.enable")
        try:                                                       # a headless browser tells sites it is "HeadlessChrome"
            ua = self.cdp.call("Browser.getVersion")["userAgent"]
            if "Headless" in ua:
                self.cdp.call("Emulation.setUserAgentOverride", {"userAgent": ua.replace("HeadlessChrome", "Chrome")})
        except CdpError:
            pass
        if not self.visible:                                       # a fixed, known viewport (a real window keeps its own)
            self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": self.size[0], "height": self.size[1],
                                                                 "deviceScaleFactor": 1, "mobile": False})
    def _http(self, method, path, timeout=5.0):
        c = _httpc.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path)
            r = c.getresponse()
            body = r.read(4 << 20)
            if r.status != 200:
                raise CdpError("DevTools HTTP %s" % r.status)
            return json.loads(body.decode("utf-8", "replace"))
        except (OSError, ValueError, _httpc.HTTPException) as e:
            raise CdpError("DevTools HTTP failed: %s" % e)
        finally:
            c.close()
    def _target(self):
        """The page's entry in /json/list: its url and title, answered by the browser process even when the page hangs."""
        for t in self._http("GET", "/json/list"):
            if t.get("type") == "page" and not t.get("url", "").startswith("devtools:"):
                return t
        raise CdpClosed("the page is gone")
    def _c(self):
        if self.cdp is None or self._stopped:
            raise CdpClosed("the browser is not running")
        return self.cdp
    # ---- the page
    def goto(self, url, timeout=20.0):
        r = self._c().call("Page.navigate", {"url": url}, timeout)
        if r.get("errorText"):
            raise CdpError("navigate: " + str(r["errorText"]))
    def key(self, name, down_ms=60):
        """Press and release an arrow key (ArrowUp / ArrowDown / ArrowLeft / ArrowRight), down for down_ms milliseconds."""
        self._key_event("rawKeyDown", name, False)
        time.sleep(max(0, down_ms) / 1000.0)
        self._key_event("keyUp", name, False)
    def hold(self, name, ms):
        """Keep a key down for ms milliseconds, with auto-repeat key-downs every 40 ms like a real keyboard."""
        self._key_event("rawKeyDown", name, False)
        end = time.time() + max(0, ms) / 1000.0
        while True:
            left = end - time.time()
            if left <= 0:
                break
            time.sleep(min(0.04, left))
            if end - time.time() > 0.02:
                self._key_event("rawKeyDown", name, True)
        self._key_event("keyUp", name, False)
    def _key_event(self, kind, name, repeat):
        vk = CDP_KEYS.get(name)
        if vk is None:
            raise CdpError("unknown key " + str(name))
        self._c().call("Input.dispatchKeyEvent", {
            "type": kind, "key": name, "code": name, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
            "autoRepeat": bool(repeat), "location": 0, "modifiers": 0}, 10.0)
    def click(self, x, y):
        c = self._c()
        base = {"x": x, "y": y, "button": "left", "clickCount": 1}
        c.call("Input.dispatchMouseEvent", dict(base, type="mouseMoved", button="none", clickCount=0), 10.0)
        c.call("Input.dispatchMouseEvent", dict(base, type="mousePressed"), 10.0)
        c.call("Input.dispatchMouseEvent", dict(base, type="mouseReleased"), 10.0)
    def eval(self, js, timeout=10.0):
        r = self._c().call("Runtime.evaluate", {"expression": js, "returnByValue": True}, timeout)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise CdpError("script error: " + str((d.get("exception") or {}).get("description") or d.get("text")))
        return (r.get("result") or {}).get("value")
    def url(self):
        return str(self._target().get("url", ""))
    def title(self):
        return str(self._target().get("title", ""))
    def text(self, limit=4000):
        """The visible text of the page (document.body.innerText), cut to `limit` characters."""
        v = self.eval("(document.body ? document.body.innerText : '').slice(0, %d)" % int(limit), 8.0)
        return v if isinstance(v, str) else ""
    def viewport(self):
        v = self.eval("[window.innerWidth, window.innerHeight]", 5.0)
        return (int(v[0]), int(v[1])) if isinstance(v, list) and len(v) == 2 else self.size
    def screenshot(self, w, h, quality=60, clip=None):
        """JPEG bytes of the page scaled to w x h (about: the scale is w / the clipped width). clip = (x, y, width, height)
        in page pixels, default the whole viewport."""
        if clip is None:
            vw, vh = self.viewport()
            clip = (0, 0, vw, vh)
        cx, cy, cw, ch = clip
        scale = max(0.05, float(w) / max(1, cw))
        r = self._c().call("Page.captureScreenshot", {
            "format": "jpeg", "quality": int(quality), "fromSurface": True, "captureBeyondViewport": False,
            "clip": {"x": cx, "y": cy, "width": cw, "height": ch, "scale": scale}}, 20.0)
        return _b64.b64decode(r.get("data", ""))
    def inject_css(self, css):
        """Add a <style> to every page that loads from now on, and to the one on show."""
        js = ("(function(){var s=document.createElement('style');s.textContent=%s;"
              "(document.head||document.documentElement).appendChild(s);})();" % json.dumps(css))
        c = self._c()
        c.call("Page.addScriptToEvaluateOnNewDocument", {"source": "document.addEventListener('DOMContentLoaded',function(){"
               + js + "});" + js}, 10.0)
        try:
            self.eval(js, 5.0)
        except CdpError:
            pass
    # ---- life
    def alive(self, deep=False):
        """False when the process has exited, the connection is closed or the page crashed. deep=True also asks the page."""
        if self._stopped or self.proc is None or self.proc.poll() is not None or self.cdp is None:
            return False
        if self.cdp.ws.closed or self.cdp.gone:
            return False
        if deep:
            try:
                return self.eval("1", 3.0) == 1
            except CdpError:
                return False
        return True
    def stop(self):
        """Close the browser (politely first, so the profile is saved), then kill whatever is left. Safe to call twice."""
        if self._stopped and self.proc is None:
            return
        self._stopped = True
        proc, cdp, self.proc, self.cdp = self.proc, self.cdp, None, None
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
        if proc is None:
            return
        try:
            if proc.poll() is None and self.browser_ws:
                m = _re.match(r"(/.*)$", self.browser_ws)
                if m and self.port:
                    b = CdpConnection("127.0.0.1", self.port, m.group(1), 2.0)
                    try:
                        b.call("Browser.close", {}, 2.0)
                    except CdpError:
                        pass
                    b.close()
                    t0 = time.time()
                    while proc.poll() is None and time.time() - t0 < 4.0:
                        time.sleep(0.05)
        except Exception:
            pass
        self._kill(proc)
        if self._job:
            try:
                self._job[0].CloseHandle.argtypes = [ctypes.c_void_p]
                self._job[0].CloseHandle(self._job[1])
            except Exception:
                pass
            self._job = None
    @staticmethod
    def _kill(proc):
        """Terminate the process and everything it started."""
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=0x08000000, timeout=10)
            else:
                import signal as _signal
                try:
                    os.killpg(proc.pid, _signal.SIGTERM)
                except OSError:
                    pass
                for _ in range(20):
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                try:
                    os.killpg(proc.pid, _signal.SIGKILL)               # stragglers (renderers outlive a dead parent briefly)
                except OSError:
                    pass
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
