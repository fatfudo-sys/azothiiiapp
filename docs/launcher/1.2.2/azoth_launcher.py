"""AZOTH Store launcher -- runs on your PC so the store web page can install / run / update AZOTH II screen apps.

  python azoth_launcher.py                     start (listens on 127.0.0.1:47321 only)
  python azoth_launcher.py --autostart on|off  start it automatically when you log in to Windows
  python azoth_launcher.py --catalog URL       use another catalog (https, or http on 127.0.0.1 for testing)
  python azoth_launcher.py --no-self-update    never let the launcher replace itself with a newer version

The store page can also save an app's settings (for example the Carousel's pages and rules): they are written as
config.json into that app's own data folder and nowhere else.

Safety: it only talks to this PC (127.0.0.1) and only accepts requests from the store page origin (CORS +
Origin/Host checks). Apps are downloaded only from the catalog's own host over https and must match the
sha256 in the catalog. Apps run as `python -I -u -X utf8 app.py` (isolated mode; the log is written at once, in UTF-8) and
only one runs at a time.
The launcher updates itself the same way (same host, same sha256 check) and restarts when no app is running;
the version it replaced is kept next to it as azoth_launcher.py.bak and is put back if the new one does not start.
Needs Windows + Python 3.8+ (stdlib only) and ROG MCP Service installed.
"""
import argparse, glob, hashlib, http.client, json, os, re, shutil, subprocess, sys, threading, time
import urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.2.2"                             # bump on every change: running launchers update themselves to it
PORT = 47321
DEFAULT_CATALOG = "https://fatfudo-sys.github.io/azothiiiapp/catalog.json"
ALLOWED_ORIGINS = {"https://fatfudo-sys.github.io"}           # plus http://localhost / http://127.0.0.1 (any port)
UPDATE_EVERY_S = 6 * 3600
CONFIG_MAX = 65536                            # bytes of settings the store page may save for one app
RETRY_S = 300                                 # when the catalog could not be read (no network yet at log-in, ...)
HANDOVER_WAIT_S = 30                          # how long an updated launcher gets to start serving before it is rolled back
IDLE_POLL_S = 15                              # how often a downloaded launcher update checks whether it may restart
ID_RE, VER_RE = re.compile(r"^[a-z0-9_-]{1,32}$"), re.compile(r"^[0-9A-Za-z.\-]{1,24}$")
HOME = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AzothStore")
APPS_DIR, DATA_DIR, LOG_DIR = (os.path.join(HOME, n) for n in ("apps", "data", "logs"))
STATE_FILE = os.path.join(HOME, "state.json")
SELF = os.path.abspath(__file__)

lock = threading.RLock()
state = {"installed": {}, "launches": {}, "skip_launcher": None}   # id -> version; id -> times started on this PC;
                                                                   # a launcher version that failed to start here
catalog = {"apps": {}, "launcher": None, "fetched": 0.0, "error": ""}
running = {"id": None, "proc": None, "since": 0.0, "exit": None}
selfup = {"enabled": True, "pending": None, "error": "", "restarting": False}   # pending: version already written to SELF
selfup_lock = threading.Lock()
SERVER = None
CATALOG_URL = DEFAULT_CATALOG

# ---------------------------------------------------------------- helpers
def vkey(v):
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", v))

def find_rog_exe():
    env = os.environ.get("ROG_MCP_EXE")
    if env and os.path.isfile(env):
        return env
    pats = [r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe",
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "*ROG*", "**", "ROG MCP Service.exe")]
    for p in pats:
        hits = sorted(glob.glob(p, recursive=True), reverse=True)
        if hits:
            return hits[0]
    return None

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        state["installed"] = {k: v for k, v in d.get("installed", {}).items() if ID_RE.match(k) and VER_RE.match(str(v))}
        state["launches"] = {k: v for k, v in d.get("launches", {}).items() if ID_RE.match(k) and type(v) is int and v > 0}
        skip = d.get("skip_launcher")
        state["skip_launcher"] = skip if isinstance(skip, str) and VER_RE.match(skip) else None
    except (OSError, ValueError):
        pass

def save_state():
    os.makedirs(HOME, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)

def url_ok(url):
    """https only; plain http only for loopback (local testing)."""
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" or (p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost"))

def http_get(url, limit=8_000_000):
    if not url_ok(url):
        raise ValueError("refusing non-https URL")
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-store-launcher/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download too large")
    return data

# ---------------------------------------------------------------- catalog / install
def refresh_catalog():
    try:
        d = json.loads(http_get(CATALOG_URL).decode("utf-8"))
        apps = {}
        for a in d["apps"]:
            if ID_RE.match(a["id"]) and VER_RE.match(a["version"]) and re.match(r"^[0-9a-f]{64}$", a["sha256"]):
                apps[a["id"]] = a
        l = d.get("launcher")
        if not (isinstance(l, dict) and VER_RE.match(str(l.get("version"))) and isinstance(l.get("file"), str)
                and re.match(r"^[0-9a-f]{64}$", str(l.get("sha256"))) and type(l.get("size")) is int):
            l = None
        with lock:
            catalog.update(apps=apps, launcher=l, fetched=time.time(), error="")
    except Exception as e:                                           # keep the old catalog, report the error
        with lock:
            catalog["error"] = "%s: %s" % (type(e).__name__, e)
        return False
    return True

def app_dir(app_id, ver):
    return os.path.join(APPS_DIR, app_id, ver)

def fetch_verified(a):
    """Download a catalog entry's file: only from the catalog's own host, and only if it matches the catalog's sha256/size."""
    url = urllib.parse.urljoin(CATALOG_URL, a["file"])
    if urllib.parse.urlparse(url).netloc != urllib.parse.urlparse(CATALOG_URL).netloc:
        raise ValueError("file is not on the catalog host")
    data = http_get(url)
    if hashlib.sha256(data).hexdigest() != a["sha256"] or len(data) != a["size"]:
        raise ValueError("sha256/size mismatch: refusing to install")
    return data

def known(app_id):
    """The catalog entry of an app, re-reading the catalog once if it is not there (it may have been published after the
    last read; the catalog is only read every few hours)."""
    with lock:
        a = catalog["apps"].get(app_id)
    if not a and refresh_catalog():
        with lock:
            a = catalog["apps"].get(app_id)
    return a

def install(app_id):
    """Download the catalog's current version of app_id, verify it, make it the installed version."""
    a = known(app_id)
    if not a:
        raise KeyError("unknown app (catalog not loaded?)")
    data = fetch_verified(a)
    dst = app_dir(app_id, a["version"])
    os.makedirs(dst, exist_ok=True)
    tmp = os.path.join(dst, "app.py.part")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(dst, "app.py"))
    with lock:
        state["installed"][app_id] = a["version"]
        save_state()
    # keep the newest two versions only (the older one is the rollback)
    vers = sorted((v for v in os.listdir(os.path.join(APPS_DIR, app_id)) if VER_RE.match(v)), key=vkey, reverse=True)
    for v in vers[2:]:
        shutil.rmtree(app_dir(app_id, v), ignore_errors=True)
    return a["version"]

def update_installed():
    updated = []
    with lock:
        todo = [i for i, v in state["installed"].items() if i in catalog["apps"] and vkey(catalog["apps"][i]["version"]) > vkey(v)]
    for i in todo:
        try:
            updated.append((i, install(i)))
        except Exception as e:
            print("update failed for", i, e)
    return updated

def update_self():
    """Put a newer launcher from the catalog in place of this file. It takes effect at the next start, which
    restart_if_idle() arranges. Returns the new version, or None if there is nothing to do or it failed (selfup["error"])."""
    with selfup_lock:
        with lock:
            l = catalog["launcher"]
        if not selfup["enabled"] or not l or vkey(l["version"]) <= vkey(selfup["pending"] or VERSION):
            return None
        if l["version"] == state["skip_launcher"]:                       # it was tried and rolled back: wait for the next one
            selfup["error"] = "launcher %s did not start on this PC, staying on %s" % (l["version"], VERSION)
            return None
        tmp = SELF + ".part"
        try:
            data = fetch_verified(l)
            with open(tmp, "wb") as f:
                f.write(data)
            # it must start and be the version the catalog promised: a wrong VERSION inside it would update forever
            r = subprocess.run([sys.executable, "-I", tmp, "--version"], capture_output=True, text=True, timeout=60,
                               stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0 or r.stdout.strip() != l["version"]:
                raise ValueError("the new launcher failed its self-test")
            shutil.copyfile(SELF, SELF + ".bak")                         # the version being replaced, for the rollback
            for attempt in range(5):                                     # antivirus/indexers briefly lock new files
                try:
                    os.replace(tmp, SELF); break
                except PermissionError:
                    if attempt == 4: raise
                    time.sleep(0.5 * (attempt + 1))
        except Exception as e:
            selfup["error"] = "%s: %s" % (type(e).__name__, e)
            try: os.remove(tmp)
            except OSError: pass
            return None
        selfup.update(pending=l["version"], error="")
        print("launcher %s downloaded: restarting as soon as no app is running" % l["version"])
        return l["version"]

def restart_if_idle():
    """Hand over to the updated file once no app is running (a restart would stop it). True if the launcher is going down."""
    with lock:
        if not selfup["pending"] or selfup["restarting"] or poll_running():
            return False
        selfup["restarting"] = True                                  # run_app() refuses from here on
    SERVER.shutdown()                                                # main() starts the new file once serve_forever() returns
    return True

def updater_loop():
    next_check = 0.0
    while True:
        if time.time() >= next_check:
            ok = refresh_catalog()
            next_check = time.time() + (UPDATE_EVERY_S if ok else RETRY_S)
            if ok:
                for i, v in update_installed():
                    print("updated %s -> %s (takes effect the next time it starts)" % (i, v))
                update_self()
        if restart_if_idle():
            return
        time.sleep(IDLE_POLL_S)

def served_version(port, child):
    """The version answering on our port, once the child launcher serves (None if it exits or stays silent too long)."""
    end = time.time() + HANDOVER_WAIT_S
    while time.time() < end and child.poll() is None:
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            c.request("GET", "/status")
            return json.loads(c.getresponse().read()).get("version")
        except (OSError, ValueError, http.client.HTTPException):
            time.sleep(0.5)
    return None

def handover(port):
    """Start the updated file (SELF) in our place. If it does not come up, put the previous version back and start that."""
    new, argv, env = selfup["pending"], [sys.executable, SELF] + sys.argv[1:], dict(os.environ, AZOTH_HANDOVER="1")
    print("restarting as launcher", new)
    child = subprocess.Popen(argv, env=env)
    if served_version(port, child) != new:
        print("launcher %s did not start: going back to %s" % (new, VERSION))
        try:
            child.kill(); child.wait(timeout=10)
        except Exception:
            pass
        try:
            shutil.copyfile(SELF + ".bak", SELF)
            with lock:
                state["skip_launcher"] = new; save_state()               # do not try this version again
        except OSError as e:
            print("could not restore the previous launcher:", e)
        child = subprocess.Popen(argv, env=env)
    if sys.stdout is not None and sys.stdout.isatty():                   # started in a console: keep it attached to the
        try: child.wait()                                                # launcher, so Ctrl+C and the window still stop it
        except KeyboardInterrupt: pass

# ---------------------------------------------------------------- run / stop
def kill_tree(proc):
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15)
    except Exception:
        proc.kill()

def poll_running():
    with lock:
        p = running["proc"]
        if p is not None and p.poll() is not None:
            running.update(exit=p.returncode, proc=None)
        return running["id"] if running["proc"] else None

def stop_app():
    with lock:
        p = running["proc"]
        if p is not None:
            kill_tree(p)
            try: p.wait(timeout=10)
            except Exception: pass
        running.update(id=None, proc=None, exit=None)

def run_app(app_id):
    with lock:
        if selfup["restarting"]:
            raise RuntimeError("the launcher is restarting to update itself: try again in a few seconds")
        if app_id not in state["installed"]:
            install(app_id)
        ver = state["installed"][app_id]
        path = os.path.join(app_dir(app_id, ver), "app.py")
        if not os.path.isfile(path):
            install(app_id); ver = state["installed"][app_id]; path = os.path.join(app_dir(app_id, ver), "app.py")
        stop_app()                                                   # one app at a time: they all own the screen
        exe = find_rog_exe()
        if not exe:
            raise RuntimeError("ROG MCP Service.exe not found. Install ROG MCP Service, or set ROG_MCP_EXE.")
        os.makedirs(LOG_DIR, exist_ok=True); os.makedirs(os.path.join(DATA_DIR, app_id), exist_ok=True)
        env = dict(os.environ, ROG_MCP_EXE=exe, AZOTH_DATA=os.path.join(DATA_DIR, app_id),
                   PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")   # for what the app starts itself: -I ignores them
        log = open(os.path.join(LOG_DIR, app_id + ".log"), "wb")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        argv = [sys.executable, "-I", "-u", "-X", "utf8", path]       # -u: the log fills while it runs; utf8: not ANSI
        proc = subprocess.Popen(argv, cwd=os.path.dirname(path), env=env, stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
        running.update(id=app_id, proc=proc, since=time.time(), exit=None)
        try:                                                         # the store page turns this count into a star rating
            state["launches"][app_id] = state["launches"].get(app_id, 0) + 1
            save_state()
        except OSError:
            pass                                                     # the app is already running: a lost count must not fail it
        return ver

def read_log(app_id, n=4000):
    try:
        with open(os.path.join(LOG_DIR, app_id + ".log"), "rb") as f:
            f.seek(0, 2); size = f.tell(); f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""

def config_path(app_id):
    return os.path.join(DATA_DIR, app_id, "config.json")

def read_config(app_id):
    """The settings saved for an app, or None."""
    try:
        with open(config_path(app_id), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None

def write_config(app_id, config):
    """Save an app's settings where the app looks for them. Only a JSON object of limited size is accepted."""
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    data = json.dumps(config).encode("utf-8")
    if len(data) > CONFIG_MAX:
        raise ValueError("config too large")
    path = config_path(app_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)

def status():
    poll_running()
    with lock:
        cat = catalog["apps"]
        return {"launcher": 1, "version": VERSION, "features": ["config"], "rog_exe": bool(find_rog_exe()), "catalog_url": CATALOG_URL,
                "catalog_age_s": int(time.time() - catalog["fetched"]) if catalog["fetched"] else None,
                "catalog_error": catalog["error"], "running": running["id"] if running["proc"] else None,
                "last_exit": running["exit"], "installed": dict(state["installed"]),
                "launches": dict(state["launches"]),
                "self_update": {k: selfup[k] for k in ("enabled", "pending", "error")},
                "available": {i: a["version"] for i, a in cat.items()},
                "updates": [i for i, v in state["installed"].items() if i in cat and vkey(cat[i]["version"]) > vkey(v)]}

# ---------------------------------------------------------------- HTTP API
def origin_allowed(origin):
    if origin in ALLOWED_ORIGINS:
        return True
    p = urllib.parse.urlparse(origin)
    return p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1")

class Server(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second launcher bind the same port without any error: two would fight for the screen.
    allow_reuse_address = os.name != "nt"

class Handler(BaseHTTPRequestHandler):
    server_version = "AzothLauncher/1"
    def log_message(self, *a):
        pass
    def _guard(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):                      # DNS-rebinding guard
            self._send(403, {"error": "bad host"}); return False
        o = self.headers.get("Origin")
        if o and not origin_allowed(o):
            self._send(403, {"error": "origin not allowed"}); return False
        return True
    def _send(self, code, obj, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8" if raw is None else "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        o = self.headers.get("Origin")
        if o and origin_allowed(o):
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers(); self.wfile.write(body)
    def do_OPTIONS(self):
        if not self._guard(): return
        self.send_response(204)
        o = self.headers.get("Origin")
        if o and origin_allowed(o):
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0"); self.end_headers()
    def do_GET(self):
        if not self._guard(): return
        if self.path == "/status":
            self._send(200, status())
        elif self.path.startswith("/log/") and ID_RE.match(self.path[5:]):
            self._send(200, None, raw=read_log(self.path[5:]).encode("utf-8"))
        elif self.path.startswith("/config/") and ID_RE.match(self.path[8:]):
            self._send(200, {"ok": True, "config": read_config(self.path[8:])})
        else:
            self._send(404, {"error": "not found"})
    def do_POST(self):
        if not self._guard(): return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            limit = CONFIG_MAX + 4096 if self.path == "/config" else 4096
            if n > limit:
                self._send(413, {"ok": False, "error": "request too large"}); return
            body = json.loads(self.rfile.read(n) or b"{}")
            app_id = body.get("id", "") if isinstance(body, dict) else ""
            if self.path in ("/install", "/update", "/run", "/remove", "/config") and \
                    not (isinstance(app_id, str) and ID_RE.match(app_id)):
                self._send(400, {"error": "bad id"}); return
            if self.path in ("/install", "/update"):
                if not catalog["apps"]: refresh_catalog()
                self._send(200, {"ok": True, "version": install(app_id)})
            elif self.path == "/run":
                if not catalog["apps"]: refresh_catalog()
                self._send(200, {"ok": True, "version": run_app(app_id)})
            elif self.path == "/stop":
                stop_app(); self._send(200, {"ok": True})
            elif self.path == "/remove":
                with lock:
                    if running["id"] == app_id: stop_app()
                    state["installed"].pop(app_id, None); save_state()
                shutil.rmtree(os.path.join(APPS_DIR, app_id), ignore_errors=True)
                self._send(200, {"ok": True})
            elif self.path == "/config":
                write_config(app_id, body.get("config")); self._send(200, {"ok": True})
            elif self.path == "/refresh":
                self._send(200, {"ok": refresh_catalog(), "updated": update_installed(), "launcher": update_self()})
            else:
                self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(500, {"ok": False, "error": "%s: %s" % (type(e).__name__, e)})

# ---------------------------------------------------------------- autostart + main
def set_autostart(on):
    startup = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
    cmd = os.path.join(startup, "AzothStoreLauncher.cmd")
    if on:
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        paths = (pyw if os.path.isfile(pyw) else sys.executable, os.path.abspath(__file__))
        # cmd.exe reads a batch file in the console's code page, not the one Python writes by default: switch to UTF-8 first,
        # so a user name outside ASCII survives. A % starts a variable even inside quotes, so it is doubled.
        with open(cmd, "w", encoding="utf-8", newline="\r\n") as f:
            f.write('@chcp 65001 >nul\n@start "" /min "%s" "%s"\n' % tuple(p.replace("%", "%%") for p in paths))
        print("autostart on:", cmd)
    else:
        try: os.remove(cmd); print("autostart off")
        except OSError: print("autostart was not on")

def main():
    global CATALOG_URL, SERVER
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", default=DEFAULT_CATALOG)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--autostart", choices=("on", "off"))
    ap.add_argument("--no-self-update", action="store_true")
    ap.add_argument("--version", action="version", version=VERSION)
    a = ap.parse_args()
    if a.autostart:
        set_autostart(a.autostart == "on"); return
    if not url_ok(a.catalog):
        raise SystemExit("--catalog must be https (or http on 127.0.0.1)")
    CATALOG_URL = a.catalog
    # a launcher inside a git checkout (<repo>/launcher/) is a developer's copy: git updates it, not the store
    checkout = os.path.basename(os.path.dirname(SELF)) == "launcher" and \
        os.path.exists(os.path.join(os.path.dirname(os.path.dirname(SELF)), ".git"))
    selfup["enabled"] = not (a.no_self_update or checkout)
    load_state()
    srv = None
    for _ in range(30 if os.environ.pop("AZOTH_HANDOVER", None) else 1):     # after an update the old launcher is just leaving
        try:
            srv = SERVER = Server(("127.0.0.1", a.port), Handler); break
        except OSError:
            time.sleep(0.5)
    if srv is None:
        raise SystemExit("Port %d is busy: is the launcher already running?" % a.port)
    threading.Thread(target=updater_loop, daemon=True).start()
    print("AZOTH Store launcher %s on http://127.0.0.1:%d  (catalog: %s)" % (VERSION, a.port, CATALOG_URL))
    print("ROG MCP Service:", find_rog_exe() or "NOT FOUND (apps cannot show images until it is installed)")
    print("Self-update:", "on" if selfup["enabled"] else "off (--no-self-update, or running from a git checkout)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_app()
        srv.server_close()
    if selfup["restarting"]:                                         # this file is now the new version: start it and leave
        handover(a.port)

if __name__ == "__main__":
    main()
