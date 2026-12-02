"""ROG AZOTH II Teams status.

Your Microsoft Teams presence as a big coloured dot and word (green AVAILABLE, red BUSY / DO NOT DISTURB, yellow
BE RIGHT BACK / AWAY), who is signed in and when it was last changed here. A tap of INS steps to the next status;
it is sent 2 seconds after the last tap, so you can tap through. The status is read again every 60 seconds.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next status (or sign in)   INS+ENTER refresh   INS+BACKSPACE sign out (press twice)   INS+ESC quit
  Spare keys: F9 next status   F10 refresh   F11 sign out   F12 quit
Microsoft Graph: GET /me/presence and POST /me/presence/setUserPreferredPresence (delegated Presence.ReadWrite).
Sign-in is the OAuth 2.0 device code flow of the Microsoft identity platform (login.microsoftonline.com): the screen
shows a short code to enter at microsoft.com/devicelogin on any browser; the app never sees a password. It needs the
client ID of an app registration made in the user's own Microsoft Entra tenant, entered on the store page.
The refresh token is kept in this app's save file (encrypted for the Windows user with DPAPI); tokens are never shown.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, re, urllib.error, urllib.parse, urllib.request
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
LOGIN = "https://login.microsoftonline.com/%s/oauth2/v2.0/"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = "Presence.ReadWrite offline_access openid profile"   # openid profile: an ID token with the user's name
SETTLE_S, POLL_S, ARM_S, OPTS_S = 2.0, 60.0, 3.0, 5.0
ACCENT = SYS_INDIGO
OPTION_DEFAULTS = {"client_id": "", "tenant": "organizations",
                   "statuses": ["Available", "Busy", "DoNotDisturb", "BeRightBack", "Away"]}
# availability -> (word, colour); the first five are the ones that can be set (with the same activity)
SETTABLE = ("Available", "Busy", "DoNotDisturb", "BeRightBack", "Away")
SHOW = {"Available": ("AVAILABLE", SYS_GREEN), "AvailableIdle": ("AVAILABLE", SYS_GREEN), "Busy": ("BUSY", SYS_RED),
        "BusyIdle": ("BUSY", SYS_RED), "DoNotDisturb": ("DO NOT DISTURB", SYS_RED),
        "BeRightBack": ("BE RIGHT BACK", SYS_YELLOW), "Away": ("AWAY", SYS_YELLOW), "Offline": ("OFFLINE", GRAY1),
        "PresenceUnknown": ("UNKNOWN", GRAY1)}
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")

def clean(s, n=40):
    t = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(t.split())[:n]

def parse_statuses(lines):
    """The store page's list of statuses -> the settable ones, in order, without repeats; all five if none is valid."""
    alias = {k.lower(): k for k in SETTABLE}
    alias.update({"dnd": "DoNotDisturb", "brb": "BeRightBack"})
    out = []
    for ln in lines if isinstance(lines, list) else []:
        k = alias.get(re.sub(r"[^a-z]", "", str(ln).lower()))
        if k and k not in out:
            out.append(k)
    return out or list(SETTABLE)

def words(camel):
    """"InAMeeting" -> "IN A MEETING"."""
    return clean(re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(camel)))

def short_uri(uri):
    return clean(re.sub(r"^https?://(www\.)?", "", str(uri or "microsoft.com/devicelogin")).rstrip("/"))

def jwt_claims(token):
    """The claims of a JWT (here the ID token), for the user's name only; {} when it cannot be read."""
    try:
        part = str(token).split(".")[1]
        d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        return d if isinstance(d, dict) else {}
    except (IndexError, ValueError, UnicodeDecodeError):
        return {}

def user_of(claims):
    """A short name to show: the part of the sign-in name before the @, else the display name."""
    u = claims.get("preferred_username") or claims.get("upn") or claims.get("email") or ""
    return clean(str(u).split("@")[0], 24) or clean(claims.get("name", ""), 24)

# ---------------------------------------------------------------- errors -> short screens
AADSTS = {65001: ("ASK IT:", "APPROVE THE APP"), 90094: ("ASK IT:", "APPROVE THE APP"),
          90095: ("ASK IT:", "APPROVE THE APP"), 53003: ("ASK IT:", "APP NOT ALLOWED"),
          50105: ("ASK IT:", "APP NOT ALLOWED"), 7000112: ("ASK IT:", "APP NOT ALLOWED"),
          700016: ("CHECK THE", "CLIENT ID"), 90002: ("CHECK THE", "TENANT"), 900023: ("CHECK THE", "TENANT"),
          7000218: ("TURN ON", "PUBLIC CLIENT FLOWS"), 65004: ("SIGN IN", "DECLINED"),
          70000: ("PLEASE", "SIGN IN AGAIN"), 700082: ("PLEASE", "SIGN IN AGAIN"), 50173: ("PLEASE", "SIGN IN AGAIN"),
          50076: ("PLEASE", "SIGN IN AGAIN"), 50079: ("PLEASE", "SIGN IN AGAIN"), 70043: ("PLEASE", "SIGN IN AGAIN")}
OAUTH = {"authorization_declined": ("SIGN IN", "DECLINED"), "expired_token": ("CODE", "EXPIRED"),
         "bad_verification_code": ("CODE NOT", "RECOGNISED"), "invalid_client": ("CHECK THE", "CLIENT ID"),
         "unauthorized_client": ("ASK IT:", "APP NOT ALLOWED"), "invalid_scope": ("CHECK THE", "API PERMISSION"),
         "invalid_grant": ("PLEASE", "SIGN IN AGAIN"), "consent_required": ("ASK IT:", "APPROVE THE APP"),
         "interaction_required": ("PLEASE", "SIGN IN AGAIN"), "access_denied": ("SIGN IN", "DECLINED")}

def auth_error(d, status=0):
    """An error answer of the sign-in service -> two short lines. AADSTS numbers win over the OAuth error name."""
    codes = [c for c in (d.get("error_codes") or []) if isinstance(c, int)]
    codes += [int(c) for c in re.findall(r"AADSTS(\d+)", str(d.get("error_description", "")))]
    for c in codes:
        if c in AADSTS:
            return AADSTS[c]
    if d.get("error") in OAUTH:
        return OAUTH[d["error"]]
    return ("SIGN-IN ERROR", ("AADSTS%d" % codes[0]) if codes else clean(d.get("error") or status or "?", 18))

def graph_error(status, d):
    if status == 403:
        return ("NO ACCESS TO", "TEAMS PRESENCE")
    if status == 404:
        return ("NO TEAMS FOR", "THIS ACCOUNT")
    code = (d.get("error") or {}).get("code", "") if isinstance(d.get("error"), dict) else ""
    return ("TEAMS ERROR", clean("%s %s" % (status, words(code)), 18))

class NetError(Exception):
    pass

class AuthError(Exception):
    def __init__(self, lines, signout=False):
        Exception.__init__(self, " ".join(lines))
        self.lines, self.signout = lines, signout

def http(method, url, form=None, body=None, token=None, timeout=15):
    """One request -> (status, answer as a dict). Raises NetError when there is no answer at all. Error answers
    (4xx/5xx) are returned like any other, with their JSON body; a Retry-After header is put in as "_retry"."""
    headers = {"Accept": "application/json", "User-Agent": "azoth-teamsstatus"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    retry = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read(300000)
    except urllib.error.HTTPError as e:
        status, retry = e.code, e.headers.get("Retry-After") if e.headers else None
        try:
            raw = e.read(300000)
        except OSError:
            raw = b""
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise NetError(type(e).__name__)
    try:
        d = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (ValueError, UnicodeDecodeError):
        d = {}
    d = d if isinstance(d, dict) else {}
    if retry and str(retry).isdigit():
        d["_retry"] = int(retry)
    return status, d

# ---------------------------------------------------------------- the refresh token at rest (Windows DPAPI)
class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

def dpapi(data, protect):
    """CryptProtectData / CryptUnprotectData for the current Windows user (no UI). Raises OSError on failure."""
    c = ctypes.WinDLL("crypt32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = c.CryptProtectData if protect else c.CryptUnprotectData
    P, VP = ctypes.POINTER, ctypes.c_void_p
    fn.argtypes = [P(DATA_BLOB), VP, P(DATA_BLOB), VP, VP, ctypes.c_uint32, P(DATA_BLOB)]
    fn.restype = ctypes.c_int
    k.LocalFree.argtypes = [VP]
    k.LocalFree.restype = VP
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = DATA_BLOB(len(data), ctypes.cast(buf, P(ctypes.c_char))), DATA_BLOB()
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):    # CRYPTPROTECT_UI_FORBIDDEN
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        k.LocalFree(ctypes.cast(out.pbData, VP))

def seal(token):
    if not token:
        return ""
    if os.name == "nt":
        try:
            return "dpapi:" + base64.b64encode(dpapi(token.encode("utf-8"), True)).decode("ascii")
        except Exception:
            pass
    return "plain:" + token

def unseal(stored):
    kind, _, v = str(stored).partition(":")
    if kind == "plain":
        return v
    if kind == "dpapi" and os.name == "nt":
        try:
            return dpapi(base64.b64decode(v), False).decode("utf-8")
        except Exception:
            return ""
    return ""

# ---------------------------------------------------------------- sign-in and presence, one step at a time
class Teams:
    """All of the app's logic. step() does at most a request or two and is run over and over by a worker thread
    (and directly by sim()). Keys only leave requests here; nothing in on_key waits for the network."""
    def __init__(self, persist=True, http=http, now=time.monotonic, hhmm=lambda: time.strftime("%H:%M"),
                 options=None, saved=None):
        self.persist, self.http, self.now, self.hhmm = persist, http, now, hhmm
        self.options = options or (lambda: load_options(OPTION_DEFAULTS) if persist else dict(OPTION_DEFAULTS))
        d = {"client": "", "tenant": "", "rt": "", "user": ""}
        self.saved = (load_settings(d) if persist else dict(d)) if saved is None else dict(d, **saved)
        self.lock = threading.Lock()
        self.client, self.tenant, self.cycle = "", "", list(SETTABLE)
        self.opts_at = -1e9
        self.phase = "init"              # init noid out starting code ready error
        self.refresh, self.access, self.access_until, self.user = "", "", 0.0, self.saved["user"]
        self.code = None                 # dict(user_code, uri, device_code, until, interval, next_at)
        self.avail, self.activity, self.changed = "", "", ""
        self.err, self.net = None, ""
        self.next_poll = 0.0
        self.pending, self.settle_at, self.seq = "", 0.0, 0
        self.want_signin = self.want_refresh = self.want_signout = False
        self.armed_until = 0.0
        self._options(self.now())

    # -- store page options and the save file
    def _options(self, t):
        self.opts_at = t
        o = self.options()
        cid, ten = str(o.get("client_id", "")).strip(), str(o.get("tenant", "")).strip() or "organizations"
        self.cycle = parse_statuses(o.get("statuses"))
        if not re.match(r"^[A-Za-z0-9.-]{1,100}$", ten):
            ten = "organizations"
        if (cid, ten) != (self.client, self.tenant):
            self.client, self.tenant = cid, ten
            if self.phase != "init":
                self._signout(keep_error=False)          # a token belongs to one app registration and tenant
    def _save(self):
        self.saved = {"client": self.client, "tenant": self.tenant, "rt": seal(self.refresh), "user": self.user}
        if self.persist:
            save_settings(self.saved)
    def _signout(self, keep_error=True):
        self.refresh, self.access, self.access_until, self.code = "", "", 0.0, None
        self.avail, self.activity, self.changed, self.pending, self.net = "", "", "", "", ""
        self.user = ""
        if not keep_error:
            self.err = None
        self.phase = "error" if keep_error and self.err else "out"
        self._save()

    # -- tokens
    def _tokens(self, t, d):
        self.access = d.get("access_token", "")
        self.access_until = t + max(60, int(d.get("expires_in") or 3600))
        if d.get("refresh_token"):
            self.refresh = d["refresh_token"]             # refresh tokens rotate: always keep the newest
        if d.get("id_token"):
            self.user = user_of(jwt_claims(d["id_token"])) or self.user
        self._save()
    def _access_token(self, t):
        if self.access and t < self.access_until - 60:
            return self.access
        if not self.refresh:
            raise AuthError(("PLEASE", "SIGN IN AGAIN"), True)
        st, d = self.http("POST", LOGIN % self.tenant + "token",
                          form={"client_id": self.client, "grant_type": "refresh_token",
                                "refresh_token": self.refresh, "scope": SCOPE})
        if st != 200 or not d.get("access_token"):
            lines = auth_error(d, st)
            raise AuthError(lines, d.get("error") in ("invalid_grant", "interaction_required", "invalid_client"))
        self._tokens(t, d)
        return self.access
    def _graph(self, t, method, path, body=None):
        tok = self._access_token(t)
        st, d = self.http(method, GRAPH + path, body=body, token=tok)
        if st == 401:                                     # revoked or expired early: one fresh token, one retry
            self.access = ""
            tok = self._access_token(t)
            st, d = self.http(method, GRAPH + path, body=body, token=tok)
        return st, d

    # -- keys (main thread): only requests
    def key(self, name):
        t = self.now()
        with self.lock:
            if name == "F9":
                if self.phase in ("out", "error"):
                    self.want_signin = True
                elif self.phase == "ready" and self.cycle:
                    base = self.pending or {"AvailableIdle": "Available", "BusyIdle": "Busy"}.get(self.avail, self.avail)
                    i = self.cycle.index(base) if base in self.cycle else -1
                    self.pending = self.cycle[(i + 1) % len(self.cycle)]
                    self.settle_at, self.seq = t + SETTLE_S, self.seq + 1
            elif name == "F10":
                if self.phase == "ready":
                    self.want_refresh = True
                elif self.phase == "error":
                    self.want_signin = True
            elif name == "F11":
                if self.phase == "code" or (self.phase in ("ready", "error") and t < self.armed_until):
                    self.want_signout, self.armed_until = True, 0.0
                elif self.phase in ("ready", "error") and (self.refresh or self.saved.get("rt")):
                    self.armed_until = t + ARM_S

    # -- one step of work (worker thread)
    def step(self):
        try:
            self._step()
        except NetError as e:
            self.net = "OFFLINE"
            self.next_poll = self.now() + 30
        except Exception as e:                            # never let the worker die; show the kind of failure
            self.err, self.phase = ("APP ERROR", clean(type(e).__name__, 18)), "error"
    def _step(self):
        t = self.now()
        if t - self.opts_at >= OPTS_S:
            self._options(t)
        with self.lock:
            signout, self.want_signout = self.want_signout, False
        if signout:
            self._signout(keep_error=False)
            return
        if not self.client:
            self.phase = "noid"
            return
        if self.phase in ("init", "noid"):
            same = (self.saved.get("client"), self.saved.get("tenant")) == (self.client, self.tenant)
            self.refresh = unseal(self.saved.get("rt", "")) if same else ""
            self.user = self.saved.get("user", "") if self.refresh else ""
            self.phase, self.next_poll = ("ready", t) if self.refresh else ("out", 0.0)
        with self.lock:
            signin, self.want_signin = self.want_signin, False
            refresh, self.want_refresh = self.want_refresh, False
        if self.phase in ("out", "error") and signin:
            if self.refresh:                              # an error while signed in: just try again
                self.err, self.phase, self.next_poll = None, "ready", t
            else:
                self.err, self.phase = None, "starting"
        if self.phase == "starting":
            self._start_code(t)
        elif self.phase == "code":
            self._poll_code(t)
        elif self.phase == "ready":
            with self.lock:
                due = self.pending if self.pending and t >= self.settle_at else ""
                seq = self.seq
            try:
                if due:
                    self._set(t, due, seq)
                elif refresh or t >= self.next_poll:
                    self._read(t)
            except AuthError as e:
                self.err = e.lines
                if e.signout:
                    self._signout()
                else:
                    self.phase = "error"
    def _start_code(self, t):
        self.net = ""
        st, d = self.http("POST", LOGIN % self.tenant + "devicecode", form={"client_id": self.client, "scope": SCOPE})
        if st != 200 or not d.get("device_code") or not d.get("user_code"):
            self.err, self.phase = auth_error(d, st), "error"
            return
        iv = max(1, min(60, int(d.get("interval") or 5)))
        self.code = dict(user_code=clean(d["user_code"], 16), uri=short_uri(d.get("verification_uri")),
                         device_code=d["device_code"], until=t + max(60, int(d.get("expires_in") or 900)),
                         interval=iv, next_at=t + iv)
        self.phase = "code"
    def _poll_code(self, t):
        c = self.code
        if t >= c["until"]:
            self.code, self.err, self.phase = None, OAUTH["expired_token"], "error"
            return
        if t < c["next_at"]:
            return
        c["next_at"] = t + c["interval"]
        st, d = self.http("POST", LOGIN % self.tenant + "token",
                          form={"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                "client_id": self.client, "device_code": c["device_code"]})
        self.net = ""
        if st == 200 and d.get("access_token"):
            self.code, self.err = None, None
            self._tokens(t, d)
            self.phase, self.next_poll = "ready", t
            return
        e = d.get("error")
        if e == "authorization_pending":
            return
        if e == "slow_down":                              # RFC 8628: wait 5 s longer from now on
            c["interval"] += 5
            c["next_at"] = t + c["interval"]
            return
        self.code, self.err, self.phase = None, auth_error(d, st), "error"
    def _read(self, t):
        st, d = self._graph(t, "GET", "/me/presence")
        self.net = ""
        if st == 200:
            self.avail, self.activity = str(d.get("availability", "")), str(d.get("activity", ""))
            self.next_poll = t + POLL_S
        elif st == 429 or st >= 500:
            self.next_poll = t + max(30, int(d.get("_retry") or 30))
        else:
            self.err, self.phase = graph_error(st, d), "error"
            self.next_poll = t + POLL_S
    def _set(self, t, status, seq):
        st, d = self._graph(t, "POST", "/me/presence/setUserPreferredPresence",
                            body={"availability": status, "activity": status, "expirationDuration": "PT8H"})
        self.net = ""
        if st in (200, 204):
            with self.lock:
                if self.seq == seq:                       # no new tap while it was being sent
                    self.pending = ""
            self.avail, self.activity, self.changed = status, status, self.hhmm()
            self.next_poll = t + 10                       # read back what Teams shows, soon
        elif st == 429 or st >= 500:
            with self.lock:
                self.settle_at = t + max(10, int(d.get("_retry") or 10))
        else:
            with self.lock:
                if self.seq == seq:
                    self.pending = ""
            self.err, self.phase = graph_error(st, d), "error"

    def view(self):
        """Plain data for the screen: never a token."""
        t = self.now()
        with self.lock:
            pending, armed = self.pending, t < self.armed_until
            phase = "out" if self.want_signout else self.phase
        c = self.code
        return dict(phase=phase, avail=self.avail, activity=self.activity, pending=pending, changed=self.changed,
                    user=self.user, net=self.net, err=self.err, armed=armed,
                    code=None if not c or phase != "code" else
                    (c["user_code"], c["uri"], max(1, int((c["until"] - t + 59) // 60))))

class App:
    def __init__(self, persist=True, teams=None):
        self.t = teams or Teams(persist=persist)
        self.hint_until = time.monotonic() + 8
        self.stopped = threading.Event()
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stopped.set()
    def _run(self):
        while not self.stopped.is_set():
            self.t.step()
            self.stopped.wait(0.5)
    def on_key(self, key):
        self.t.key(key)
        self.hint_until = time.monotonic() + 5
    def snapshot(self):
        return dict(self.t.view(), hint=time.monotonic() < self.hint_until)

# ---------------------------------------------------------------- drawing
def dim(c):
    return tuple(v // 5 for v in c)

def split_lines(text, width, size):
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if smooth_width(trial, size, 0.17) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = w
    return lines + [cur] if cur else lines

def cut(s, width, size):
    while s and smooth_width(s, size) > width:
        s = s[:-1]
    return s

def render(s):
    cv = Canvas()
    ph = s["phase"]
    hint = s["hint"]
    if ph == "noid":
        header(cv, "TEAMS", ACCENT)
        csmooth(cv, "ADD CLIENT ID", 26, 11, LABEL, 0.17)
        csmooth(cv, "ON THE STORE PAGE", 44, 8, LABEL2)
        footer(cv, "SEE THE APP NOTES")
        return cv
    if ph in ("init", "starting"):
        header(cv, "TEAMS", ACCENT)
        csmooth(cv, "GETTING A CODE" if ph == "starting" else "STARTING", 36, 9, LABEL2, 0.16)
        return cv
    if ph == "out":
        header(cv, "TEAMS", ACCENT, "SIGNED OUT")
        cv.ring(CX, 30, 11, 2.5, ACCENT)
        cv.dot(CX, 27, 3.5, ACCENT)
        cv.ring(CX, 38, 6, 2.5, ACCENT, 0.5, 180)
        csmooth(cv, "INS TO SIGN IN", 48, 10, LABEL, 0.17)
        csmooth(cv, "SHOWS A CODE TO ENTER", 63, 7, LABEL2)
        return cv
    if ph == "code":
        code, uri, mins = s["code"]
        header(cv, "SIGN IN", ACCENT, "%d MIN" % mins)
        csmooth(cv, "OPEN", 14, 7, LABEL2)
        csmooth(cv, uri, 24, fit_size(uri, R - L, (8, 7)), LABEL, 0.16)
        csmooth(cv, "AND ENTER", 37, 7, LABEL2)
        size = fit_size(code, R - L - 8, (16, 14, 12, 10), 0.17)
        cv.rrect(L, 47, R - L + 1, 26, 6, GRAY6)
        csmooth(cv, code, 60 - size // 2, size, SYS_CYAN, 0.17)
        footer(cv, ins_label("F11", INS_KEYS) + " CANCEL" if hint else "WAITING FOR YOU")
        return cv
    if ph == "error":
        a, b = s["err"] or ("ERROR", "")
        header(cv, "TEAMS", ACCENT, s["user"])
        red = a.startswith("ASK IT")
        csmooth(cv, a, 20, 10, SYS_RED if red else SYS_ORANGE, 0.17)
        lines = split_lines(b, R - L, 10)[:2]
        for i, ln in enumerate(lines):
            csmooth(cv, cut(ln, R - L, 10), 36 + i * 14, 10, LABEL, 0.17)
        if s["armed"]:
            footer(cv, "AGAIN: SIGN OUT", SYS_RED)
        else:
            footer(cv, ins_label("F9", INS_KEYS) + " TRY AGAIN")
        return cv
    # signed in
    header(cv, "TEAMS", ACCENT, cut(s["net"] or s["user"] or "SIGNED IN", 70, 8),
           SYS_ORANGE if s["net"] else LABEL2)
    key = s["pending"] or s["avail"]
    word, col = SHOW.get(key, (words(key) or "--", GRAY1))
    cx, cy = L + 13, 35
    if s["pending"]:                                   # not sent yet: a ring, filled once Teams has it
        cv.ring(cx, cy, 10, 3, col)
    elif s["avail"]:
        cv.dot(cx, cy, 11, col)
        cv.ring(cx, cy, 13.5, 1.2, dim(col))
    else:
        cv.ring(cx, cy, 10, 3, GRAY4)
    tx = L + 31
    size = 13
    lines = split_lines(word, R - tx, size)
    while size > 9 and (len(lines) > 2 or any(smooth_width(ln, size, 0.17) > R - tx for ln in lines)):
        size -= 1
        lines = split_lines(word, R - tx, size)
    y = cy - (len(lines) * (size + 4) - 4) // 2
    for ln in lines[:2]:
        draw_smooth(cv, ln, tx, y, size, LABEL if s["avail"] or s["pending"] else GRAY2, 0.17)
        y += size + 4
    if s["pending"]:
        draw_smooth(cv, "SETTING...", L, 58, 7, col)
    elif s["activity"] and s["activity"] != s["avail"]:
        draw_smooth(cv, cut(words(s["activity"]), R - L, 7), L, 58, 7, LABEL2)
    elif not s["avail"]:
        draw_smooth(cv, "READING...", L, 58, 7, LABEL2)
    if s["changed"]:
        draw_smooth(cv, "CHANGED " + s["changed"], L, 67, 7, GRAY1)
    if s["armed"]:
        footer(cv, "%s AGAIN: SIGN OUT" % ins_label("F11", INS_KEYS), SYS_RED)
    elif hint:
        footer(cv, "%s NEXT  %s REFRESH" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    return cv

# ---------------------------------------------------------------- previews and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

class FakeHttp:
    """Canned answers by (method, part of the URL): each route pops its next answer, the last one repeats."""
    def __init__(self):
        self.routes, self.calls = [], []
    def on(self, method, part, *answers):
        self.routes.insert(0, (method, part, list(answers)))
        return self
    def __call__(self, method, url, form=None, body=None, token=None, timeout=15):
        self.calls.append((method, url, dict(form or {}), body, token))
        for m, part, answers in self.routes:
            if m == method and part in url and answers:
                a = answers.pop(0) if len(answers) > 1 else answers[0]
                if isinstance(a, Exception):
                    raise a
                return a[0], dict(a[1])
        raise NetError("no route")

def fake_jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return "%s.%s.sig" % (enc({"alg": "none"}), enc(claims))

OPTS = dict(OPTION_DEFAULTS, client_id="11111111-2222-3333-4444-555555555555")
TOKEN = {"token_type": "Bearer", "expires_in": 3599, "access_token": "AT-1", "refresh_token": "RT-1",
         "id_token": fake_jwt({"preferred_username": "jane.doe" + "@" + "contoso.com", "name": "Jane Doe"})}
CODE = {"device_code": "DC-secret", "user_code": "F7KQ2XRT", "verification_uri": "https://microsoft.com/devicelogin",
        "expires_in": 900, "interval": 5, "message": "To sign in, use a web browser..."}

def _teams(opts=OPTS, saved=None, fake=None, clock=None):
    return Teams(persist=False, http=fake or FakeHttp(), now=clock or Clock(), hhmm=lambda: "12:03",
                 options=lambda: dict(opts), saved=saved)

def previews():
    one = _teams(saved={"client": OPTS["client_id"], "tenant": "organizations", "rt": "plain:RT", "user": "JANE.DOE"})
    one.phase, one.refresh, one.user = "ready", "RT", "JANE.DOE"
    one.avail, one.activity, one.changed = "Available", "Available", "12:03"
    two = _teams()
    two.phase = "code"
    two.code = dict(user_code="F7KQ2XRT", uri="MICROSOFT.COM/DEVICELOGIN", device_code="x", until=1000 + 14 * 60,
                    interval=5, next_at=0)
    three = _teams()
    three.phase, three.refresh, three.user = "ready", "RT", "JANE.DOE"
    three.avail, three.activity, three.changed = "DoNotDisturb", "Presenting", "09:41"
    return [("1_available.png", dict(one.view(), hint=False)), ("2_signin.png", dict(two.view(), hint=False)),
            ("3_dnd.png", dict(three.view(), hint=False))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def shown(v):
        render(dict(v, hint=False)); render(dict(v, hint=True)); render(dict(v, armed=True, hint=False))
        text = json.dumps(v)
        return not any(x in text for x in ("AT-", "RT-", "DC-secret"))     # tokens never reach the screen
    check("statuses", parse_statuses(["busy", "Do Not Disturb", "nonsense", "BUSY", "brb"]),
          ["Busy", "DoNotDisturb", "BeRightBack"])
    check("statuses fallback", parse_statuses([]), list(SETTABLE))
    check("activity words", (words("InAMeeting"), words("OutOfOffice"), words("BeRightBack")),
          ("IN A MEETING", "OUT OF OFFICE", "BE RIGHT BACK"))
    check("user name", user_of(jwt_claims(TOKEN["id_token"])), "JANE.DOE")
    check("bad jwt", jwt_claims("nope"), {})
    check("uri", short_uri("https://www.microsoft.com/devicelogin"), "MICROSOFT.COM/DEVICELOGIN")
    check("admin consent", auth_error({"error": "invalid_grant", "error_codes": [65001]}), ("ASK IT:", "APPROVE THE APP"))
    check("blocked", auth_error({"error": "invalid_request", "error_description": "AADSTS53003: Access has been blocked"}),
          ("ASK IT:", "APP NOT ALLOWED"))
    check("public client off", auth_error({"error": "invalid_client", "error_codes": [7000218]}),
          ("TURN ON", "PUBLIC CLIENT FLOWS"))
    check("unknown app", auth_error({"error": "unauthorized_client", "error_codes": [700016]}), ("CHECK THE", "CLIENT ID"))
    check("expired", auth_error({"error": "expired_token"}), ("CODE", "EXPIRED"))
    check("unknown code", auth_error({"error": "x", "error_codes": [12345]}), ("SIGN-IN ERROR", "AADSTS12345"))
    check("graph 403", graph_error(403, {}), ("NO ACCESS TO", "TEAMS PRESENCE"))
    check("seal away from Windows", (seal("abc"), unseal(seal("abc")), unseal("dpapi:zzz") if os.name != "nt" else ""),
          ("plain:abc", "abc", "") if os.name != "nt" else (seal("abc"), "abc", ""))
    check("DATA_BLOB layout", ctypes.sizeof(DATA_BLOB), 16 if ctypes.sizeof(ctypes.c_void_p) == 8 else 8)
    # no client ID
    t = _teams(opts=OPTION_DEFAULTS)
    t.step()
    v = t.view()
    check("no client id", v["phase"], "noid")
    shown(v)
    # sign in: device code, pending, slow_down, success
    c, f = Clock(), FakeHttp()
    f.on("POST", "/devicecode", (200, CODE))
    f.on("POST", "/token", (400, {"error": "authorization_pending"}), (400, {"error": "slow_down"}),
         (400, {"error": "authorization_pending"}), (200, TOKEN))
    f.on("GET", "/me/presence", (200, {"availability": "Busy", "activity": "InAMeeting"}))
    t = _teams(fake=f, clock=c)
    t.step()
    check("signed out at start", t.view()["phase"], "out")
    check("signed out screen safe", shown(t.view()), True)
    t.key("F9"); t.step()
    v = t.view()
    check("code shown", (v["phase"], v["code"]), ("code", ("F7KQ2XRT", "MICROSOFT.COM/DEVICELOGIN", 15)))
    check("code request", (f.calls[-1][2]["client_id"], f.calls[-1][2]["scope"], "/organizations/" in f.calls[-1][1]),
          (OPTS["client_id"], SCOPE, True))
    check("code screen safe", shown(v), True)
    n = len(f.calls)
    c.t += 2; t.step()
    check("waits for the interval", len(f.calls), n)
    c.t += 3; t.step()                                         # pending
    c.t += 5; t.step()                                         # slow_down -> interval 10
    check("slow down", t.code["interval"], 10)
    calls = len(f.calls)
    c.t += 5; t.step()
    check("slower polling", len(f.calls), calls)
    c.t += 5; t.step()                                         # pending
    check("device code grant", f.calls[-1][2].get("grant_type"), "urn:ietf:params:oauth:grant-type:device_code")
    c.t += 10; t.step()                                        # success
    check("signed in", (t.phase, t.user, t.saved["rt"]), ("ready", "JANE.DOE", "plain:RT-1"))
    t.step()                                                   # first presence read
    v = t.view()
    check("presence", (v["avail"], v["activity"]), ("Busy", "InAMeeting"))
    check("bearer used", f.calls[-1][4], "AT-1")
    check("ready screen safe", shown(v), True)
    # status cycle and settle timer
    t.key("F9"); t.key("F9")
    check("cycle from current", t.view()["pending"], "BeRightBack")
    f.on("POST", "setUserPreferredPresence", (200, {}))
    c.t += 1; t.step()
    check("not sent while settling", [x for x in f.calls if "setUser" in x[1]], [])
    t.key("F9")
    check("tap restarts the timer", t.view()["pending"], "Away")
    c.t += 1.5; t.step()
    check("still settling", [x for x in f.calls if "setUser" in x[1]], [])
    c.t += 1; t.step()
    sent = [x for x in f.calls if "setUser" in x[1]]
    check("sent once", [x[3] for x in sent], [{"availability": "Away", "activity": "Away", "expirationDuration": "PT8H"}])
    v = t.view()
    check("applied", (v["avail"], v["pending"], v["changed"]), ("Away", "", "12:03"))
    t.key("F9")
    check("wraps around", t.view()["pending"], "Available")
    c.t += 3; t.step()
    # 401 -> refresh -> retry
    f.on("GET", "/me/presence", (401, {}), (200, {"availability": "Available", "activity": "Available"}))
    f.on("POST", "/token", (200, dict(TOKEN, access_token="AT-2", refresh_token="RT-2")))
    t.key("F10"); t.step()
    check("refresh after 401", (t.view()["avail"], t.access, t.saved["rt"], f.calls[-1][4]),
          ("Available", "AT-2", "plain:RT-2", "AT-2"))
    check("refresh grant", [x[2].get("grant_type") for x in f.calls if "/token" in x[1]][-1], "refresh_token")
    # access token expiry -> refresh before the call
    c.t += 4000
    f.on("POST", "/token", (200, {"token_type": "Bearer", "expires_in": 3599, "access_token": "AT-3"}))
    t.step()
    check("expired access token renewed", (t.access, t.saved["rt"]), ("AT-3", "plain:RT-2"))
    # network failure keeps the state
    f.on("GET", "/me/presence", NetError("URLError"))
    t.key("F10"); t.step()
    check("offline", (t.view()["net"], t.view()["avail"], t.phase), ("OFFLINE", "Available", "ready"))
    shown(t.view())
    # refresh token rejected -> signed out with a reason
    c.t += 4000
    f.on("POST", "/token", (400, {"error": "invalid_grant", "error_codes": [70000]}))
    t.step()
    check("session ended", (t.phase, t.err, t.refresh, t.saved["rt"]), ("error", ("PLEASE", "SIGN IN AGAIN"), "", ""))
    shown(t.view())
    t.key("F9");
    f.on("POST", "/devicecode", (200, CODE))
    t.step()
    check("sign in again from the error", t.phase, "code")
    t.key("F11"); t.step()
    check("cancel sign-in", (t.phase, t.code), ("out", None))
    # expired code and declined
    f.on("POST", "/token", (400, {"error": "authorization_pending"}))
    t.key("F9"); t.step()
    c.t += 901; t.step()
    check("code expired", (t.phase, t.err), ("error", ("CODE", "EXPIRED")))
    t.key("F9"); t.step()
    f.on("POST", "/token", (400, {"error": "invalid_grant", "error_codes": [90094]}))
    c.t += 5; t.step()
    check("admin consent screen", (t.phase, t.err), ("error", ("ASK IT:", "APPROVE THE APP")))
    shown(t.view())
    f.on("POST", "/devicecode", (400, {"error": "unauthorized_client", "error_codes": [7000218]}))
    t.key("F9"); t.step()
    check("device code refused", t.err, ("TURN ON", "PUBLIC CLIENT FLOWS"))
    # signed in from the save file; Graph 403; sign out needs two presses
    f2, c2 = FakeHttp(), Clock()
    f2.on("POST", "/token", (200, dict(TOKEN, access_token="AT-9")))
    f2.on("GET", "/me/presence", (403, {"error": {"code": "Forbidden"}}))
    saved = {"client": OPTS["client_id"], "tenant": "organizations", "rt": "plain:RT-saved", "user": "JANE.DOE"}
    u = _teams(fake=f2, clock=c2, saved=saved)
    u.step()
    check("restored", (u.phase, u.err), ("error", ("NO ACCESS TO", "TEAMS PRESENCE")))
    check("refresh token from save", [x[2].get("refresh_token") for x in f2.calls if "/token" in x[1]], ["RT-saved"])
    f2.on("GET", "/me/presence", (200, {"availability": "Away", "activity": "Away"}))
    u.key("F10"); u.step()
    check("retry from error", (u.phase, u.view()["avail"]), ("ready", "Away"))
    u.key("F11")
    check("armed", (u.view()["armed"], u.want_signout), (True, False))
    shown(u.view())
    c2.t += 4; u.key("F11")
    check("arm expired: arms again", u.want_signout, False)
    c2.t += 1; u.key("F11"); u.step()
    check("signed out", (u.phase, u.refresh, u.saved["rt"], u.user), ("out", "", "", ""))
    other = _teams(fake=FakeHttp(), saved=dict(saved, client="someone-else"))
    other.step()
    check("token of another client id is not used", other.phase, "out")
    # changing the client ID on the store page signs out
    opts = dict(OPTS)
    f3 = FakeHttp().on("GET", "/me/presence", (200, {"availability": "Busy", "activity": "Busy"}))
    f3.on("POST", "/token", (200, TOKEN))
    w = Teams(persist=False, http=f3, now=c2, hhmm=lambda: "00:00", options=lambda: dict(opts), saved=saved)
    w.step()
    check("ready", w.view()["avail"], "Busy")
    opts["client_id"] = "99999999-2222-3333-4444-555555555555"
    c2.t += OPTS_S; w.step()
    check("new client id signs out", (w.phase, w.refresh), ("out", ""))
    opts["client_id"] = ""
    c2.t += OPTS_S; w.step()
    check("client id removed", w.view()["phase"], "noid")
    # the worker never dies
    bad = _teams(fake=lambda *a, **k: 1 / 0)
    bad.key("F9"); bad.step(); bad.key("F9"); bad.step()
    check("unexpected failure shown", bad.phase, "error")
    shown(bad.view())
    for ph in ("init", "starting"):
        render(dict(t.view(), phase=ph, hint=False))
    for _, sn in previews():
        render(sn)
    print("teamsstatus sim:", "ok" if ok else "FAILED")
    return ok
