"""ROG AZOTH II Now Playing.

The song playing on this PC: album art, title, artist and album, how far into the track it is, and which player
plays it (Spotify, Windows Media Player, a browser playing YouTube or Spotify web, VLC ... anything that reports to
the Windows media controls). INS plays / pauses, INS+LEFT / RIGHT skip back / forward; INS+ENTER shows the title in
big letters. Titles in Chinese, Japanese or Korean are drawn with a Windows font (GDI).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS play / pause   INS+LEFT previous track   INS+RIGHT next track   INS+ENTER big text   INS+ESC quit
  Spare keys: F9 play / pause   F10 previous   F11 next   F8 big text   F12 quit
Where the track comes from: Windows 10+ "Global System Media Transport Controls", read by one hidden PowerShell helper
(Windows PowerShell 5.1, no network) that prints one JSON line every 2 seconds and saves the album art to a temporary
file. When PowerShell is blocked or fails, Spotify's window title ("Artist - Title") is read instead. Nothing is sent
anywhere. The media keys are the ordinary Windows media keys.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, unicodedata
# uses: image
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F8", "INS+SPACE": "F9",
            "INS+BACKSPACE": None}
# key -> (virtual-key code, what the footer says); F8 is not a media key: it switches the view
MEDIA = {"F9": (0xB3, "PLAY / PAUSE"), "F10": (0xB1, "PREVIOUS TRACK"), "F11": (0xB0, "NEXT TRACK")}
ACCENT = SYS_GREEN
ART = 46                               # album art: ART x ART pixels at the top left
AX, AY = X0 + 1, 14
TX = AX + ART + 5                      # the text column right of the art
TW = R - TX + 1
LIVE_S = 8                             # helper data older than this: the helper is not answering
WINDOW_S = 2                           # Spotify's window title is read this often (only while the helper is not live)
HINT_S, NOTE_S = 6, 2.5
MAX_TEXT = 200
STATUS = {0: "stopped", 1: "stopped", 2: "changing", 3: "stopped", 4: "playing", 5: "paused"}   # the WinRT enum
PLACEHOLDER = (SYS_PINK, SYS_PURPLE, SYS_BLUE, SYS_TEAL, SYS_ORANGE, SYS_INDIGO)

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# Loads the WinRT media-control types, waits on their async calls through the generic AsTask(IAsyncOperation<T>)
# found by reflection, and prints one JSON line every 2 seconds. Non-ASCII is escaped as \uXXXX so the console's
# code page cannot spoil Chinese titles. The album art is written to %TEMP% only when the track changes.
# No double quotes anywhere: the whole script travels as one -Command argument.
PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-Op($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  if (-not $task.Wait(5000)) { throw 'timeout' }
  $task.Result
}
function Emit($o) {
  $j = $o | ConvertTo-Json -Compress
  $j = [regex]::Replace($j, '[^\x00-\x7f]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
}
$M = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$P = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]   # loaded with $M
try { $S = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime] }
catch { $S = $null }   # no album art then, the rest still works
$mgr = Wait-Op ($M::RequestAsync()) $M
$last = ''; $thumb = ''; $n = 0
while ($true) {
  try {
    $s = $null
    foreach ($x in $mgr.GetSessions()) {
      if ($x.GetPlaybackInfo().PlaybackStatus.ToString() -eq 'Playing') { $s = $x; break } }
    if ($null -eq $s) { $s = $mgr.GetCurrentSession() }
    if ($null -eq $s) { Emit @{ none = 1 } }
    else {
      $p = Wait-Op ($s.TryGetMediaPropertiesAsync()) $P
      $key = $s.SourceAppUserModelId + '|' + $p.Title + '|' + $p.Artist + '|' + $p.AlbumTitle
      if ($key -ne $last) {
        $thumb = ''
        if ($null -ne $p.Thumbnail -and $null -ne $S) {
          try {
            $n++; $f = Join-Path $env:TEMP ('azoth_nowplaying_' + ($n % 3) + '.img')
            $st = Wait-Op ($p.Thumbnail.OpenReadAsync()) $S
            $in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($st)
            $out = [System.IO.File]::Create($f); $in.CopyTo($out); $out.Close(); $in.Close()
            $thumb = $f; $last = $key
          } catch { $thumb = '' }
        }
      }
      $tl = $s.GetTimelineProperties()
      Emit @{ app = $s.SourceAppUserModelId; title = $p.Title; artist = $p.Artist; album = $p.AlbumTitle;
        status = $s.GetPlaybackInfo().PlaybackStatus.ToString(); pos = $tl.Position.TotalSeconds;
        start = $tl.StartTime.TotalSeconds; end = $tl.EndTime.TotalSeconds;
        age = ([DateTimeOffset]::Now - $tl.LastUpdatedTime).TotalSeconds; thumb = $thumb }
    }
  } catch { Emit @{ err = $_.Exception.Message } }
  Start-Sleep -Seconds 2
}
"""

def spawn_helper():
    """Start the hidden PowerShell helper; its stdout gives one JSON line every 2 seconds. Raises away from Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.exists(exe):
        exe = "powershell.exe"
    return subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", PS_SCRIPT],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000)              # CREATE_NO_WINDOW

def send_media(vk):
    """Press and release one media key for the whole system. True when it was sent, False away from Windows."""
    if os.name != "nt":
        return False
    try:
        u = ctypes.WinDLL("user32")
        u.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_size_t]
        u.keybd_event.restype = None
        u.keybd_event(vk, 0, 0x1, 0)                           # KEYEVENTF_EXTENDEDKEY: key down
        u.keybd_event(vk, 0, 0x1 | 0x2, 0)                     # ... | KEYEVENTF_KEYUP
        return True
    except Exception:
        return False

def spotify_titles():
    """Titles of the visible windows of Spotify.exe, or None when windows cannot be read (not Windows)."""
    if os.name != "nt":
        return None
    try:
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        u.EnumWindows.argtypes = [proc, wt.LPARAM]
        u.EnumWindows.restype = wt.BOOL
        u.IsWindowVisible.argtypes = [wt.HWND]
        u.GetWindowTextLengthW.argtypes = [wt.HWND]
        u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k.OpenProcess.restype = wt.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        k.QueryFullProcessImageNameW.restype = wt.BOOL
        k.CloseHandle.argtypes = [wt.HANDLE]
        names, out = {}, []
        def exe_of(pid):
            if pid not in names:
                names[pid] = ""
                h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
                if h:
                    try:
                        buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
                        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            names[pid] = os.path.basename(buf.value).lower()
                    finally:
                        k.CloseHandle(h)
            return names[pid]
        def each(hwnd, _):
            try:
                n = u.GetWindowTextLengthW(hwnd)
                if n and u.IsWindowVisible(hwnd):
                    pid = wt.DWORD()
                    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if exe_of(pid.value) == "spotify.exe":
                        buf = ctypes.create_unicode_buffer(n + 1)
                        u.GetWindowTextW(hwnd, buf, n + 1)
                        out.append(buf.value)
            except Exception:
                pass
            return True
        u.EnumWindows(proc(each), 0)
        return out
    except Exception:
        return None

# ---------------------------------------------------------------- parsing
def text_of(v):
    """A string field from the helper: None, numbers and odd values become text or ""; control characters go."""
    if v is None or isinstance(v, (dict, list)):
        return ""
    s = "".join(c if c >= " " and c != "\x7f" else " " for c in str(v))
    return " ".join(s.split())[:MAX_TEXT]

def num_of(v):
    """A number field: a float, or None when missing or not a finite number."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None

def status_of(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return STATUS.get(int(v), "stopped")
    s = text_of(v).lower()
    return s if s in ("playing", "paused", "changing") else "stopped"

def parse_line(line):
    """One line from the helper -> {"none": True}, {"err": text}, a track dict, or None for anything unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if d.get("none"):
        return {"none": True}
    if "err" in d:
        return {"err": text_of(d.get("err"))[:60] or "error"}
    start, end, pos = num_of(d.get("start")) or 0.0, num_of(d.get("end")), num_of(d.get("pos"))
    dur = (end - start) if end is not None and end > start else 0.0
    t = dict(app=text_of(d.get("app")), title=text_of(d.get("title")), artist=text_of(d.get("artist")),
             album=text_of(d.get("album")), status=status_of(d.get("status")),
             pos=max(0.0, (pos or 0.0) - start) if pos is not None else None, dur=dur,
             age=num_of(d.get("age")), thumb=text_of(d.get("thumb")))
    if not t["title"] and not t["artist"]:
        return {"none": True}
    return t

def track_key(t):
    return (t.get("app", ""), t.get("title", ""), t.get("artist", ""), t.get("album", ""))

def app_label(aumid):
    """The player's name from its AppUserModelId: "Spotify.exe" -> SPOTIFY, "MSEdge" -> EDGE ..."""
    a = (aumid or "").strip()
    low = a.lower()
    for part, name in (("spotify", "SPOTIFY"), ("zunemusic", "MEDIA PLAYER"), ("zunevideo", "MOVIES & TV"),
                       ("msedge", "EDGE"), ("chrome", "CHROME"), ("firefox", "FIREFOX"), ("308046b0af4a39cb", "FIREFOX"),
                       ("vlc", "VLC"), ("opera", "OPERA"), ("brave", "BRAVE"), ("itunes", "ITUNES"),
                       ("applemusic", "APPLE MUSIC"), ("foobar", "FOOBAR2000"), ("tidal", "TIDAL"), ("deezer", "DEEZER"),
                       ("youtube", "YT MUSIC"), ("windowsmediaplayer", "MEDIA PLAYER"), ("wmplayer", "MEDIA PLAYER")):
        if part in low:
            return name
    a = a.split("!")[-1]
    a = a[:-4] if a.lower().endswith(".exe") else a
    a = a.split("_")[0].split("\\")[-1].split(".")[-1]
    return ascii_only(a)[:12] or "MEDIA"

def parse_spotify_title(t):
    """A Spotify window title -> ("playing", artist, title), ("paused", "", ""), or None (not the main window).
    The main window says "Artist - Title" while a song plays (the title itself may contain " - ") and "Spotify",
    "Spotify Premium" or "Spotify Free" while paused."""
    t = " ".join((t or "").split())
    if not t or "GDI+" in t or t in ("Default IME", "MSCTFIME UI"):
        return None
    if t.lower() in ("spotify", "spotify premium", "spotify free"):
        return ("paused", "", "")
    artist, sep, title = t.partition(" - ")
    if sep and artist and title:
        return ("playing", artist, title)
    return ("playing", "", t)

def best_spotify(titles):
    """The most telling of Spotify's window titles: a playing song first, then the paused main window."""
    found = [p for p in (parse_spotify_title(t) for t in titles or []) if p]
    for p in found:
        if p[0] == "playing" and p[1]:
            return p
    for p in found:
        if p[0] == "paused":
            return p
    return found[0] if found else None

def position(t, since):
    """(seconds into the track, its length) `since` seconds after the helper's line; the length is 0 when unknown.
    The timeline is as of LastUpdatedTime (`age` seconds before the line); while playing it moves on with the clock."""
    if t.get("pos") is None:
        return None, t.get("dur") or 0.0
    pos, dur = t["pos"], t.get("dur") or 0.0
    if t.get("status") == "playing":
        age = t.get("age")
        pos += (age if age is not None and 0 <= age <= 6 * 3600 else 0.0) + max(0.0, since)
    if dur > 0:
        pos = min(pos, dur)
    return max(0.0, pos), dur

def fmt_time(s):
    s = int(max(0, s or 0))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)

class Backoff:
    """When to (re)start the helper: soon after a long healthy run, later and later after quick failures."""
    def __init__(self):
        self.fails, self.next_at, self.started, self.got = 0, 0.0, 0.0, False
    def due(self, now):
        return now >= self.next_at
    def start(self, now):
        self.started, self.got = now, False
    def data(self):
        self.got = True
    def exited(self, now):
        if self.got and now - self.started >= 30:
            self.fails = 0
            self.next_at = now + 2
        else:
            self.fails += 1
            self.next_at = now + min(300, 5 * 2 ** (self.fails - 1))
    def broken(self):
        """True after three failures in a row: Spotify's window is read meanwhile."""
        return self.fails >= 3

# ---------------------------------------------------------------- text (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
ELLIPSIS = chr(0x2026)

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    """A Windows font with glyphs for the text: Malgun Gothic for Hangul, Microsoft JhengHei (it has kana too) else."""
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in news)."""
    WB, HB = 256, 28
    def __init__(self):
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
        self.g, self.fonts = gdi32, {}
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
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
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def wrap_chars(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels, character by character (CJK has no spaces); the last line
    ends with an ellipsis when it does not all fit."""
    lines, cur = [], ""
    for ch in text:
        if cur and measure(cur + ch) > width:
            lines.append(cur.rstrip())
            cur = "" if ch == " " else ch
            if len(lines) == maxlines:
                break
        else:
            cur += ch
    else:
        if cur.strip():
            lines.append(cur.rstrip())
        return lines
    last = lines[-1]
    while last and measure(last + ELLIPSIS) > width:
        last = last[:-1]
    lines[-1] = last + ELLIPSIS
    return lines

def trim(s, width, size, weight=0.15):
    """The text cut short (with ..) so that it is at most `width` pixels wide in the kit typeface."""
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_words(s, width, size, maxlines):
    """Kit-typeface text in at most `maxlines` lines, broken at spaces, the last one trimmed."""
    words, lines, cur = s.split(), [], ""
    for i, w in enumerate(words):
        cand = (cur + " " + w).strip()
        if smooth_width(cand, size) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == maxlines - 1:
                cur = " ".join(words[i:])
                break
    lines.append(cur)
    return [trim(ln, width, size) for ln in lines[:maxlines]]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, mono=time.monotonic, spawn=None, titles=None, send=None, decode=None, text=None):
        """mono: clock; spawn() -> a process whose stdout yields the helper's lines; titles() -> Spotify's window
        titles or None; send(vk) -> True when the media key went out; decode(path) -> art frame or None;
        text: a GdiText-like object for non-Latin titles (None: made on Windows when first needed)."""
        self.persist, self.mono = persist, mono
        self.spawn, self.titles, self.send = spawn or spawn_helper, titles or spotify_titles, send or send_media
        self.decode = decode or (lambda path: load_frame(path, ART, ART, "fill"))
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.lock, self.stopping, self.threads, self.proc = threading.Lock(), threading.Event(), [], None
        self.backoff = Backoff()
        self.g, self.g_at, self.g_err = None, -1e9, ""               # the helper's last good line and when it came
        self.w, self.w_at, self.w_track, self.w_none = None, -1e9, None, False   # Spotify's window (the fallback)
        self.key, self.changes, self.thumb, self.art = None, 0, "", None
        self.big = load_settings({"big": False})["big"] if persist else False
        now = mono()
        self.hint_until, self.note, self.note_until, self.started = now + HINT_S, "", 0.0, now
    def start(self):
        if not self.threads:
            for fn in (self._helper_loop, self._window_loop):
                th = threading.Thread(target=fn, daemon=True)
                th.start()
                self.threads.append(th)
    def stop(self):
        self.stopping.set()
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass
    # ---- the helper
    def _helper_loop(self):
        while not self.stopping.is_set():
            now = self.mono()
            if not self.backoff.due(now):
                self.stopping.wait(min(1.0, max(0.05, self.backoff.next_at - now)))
                continue
            self.run_helper_once()
    def run_helper_once(self):
        """Start the helper, read its lines until it ends (or the app stops), then plan the next start."""
        self.backoff.start(self.mono())
        try:
            p = self.spawn()
        except Exception:
            self.backoff.exited(self.mono())
            return
        self.proc = p
        try:
            for raw in p.stdout:
                if self.stopping.is_set():
                    break
                self.feed(raw)
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=3)
        except Exception:
            pass
        self.proc = None
        self.backoff.exited(self.mono())
    def feed(self, raw):
        """One line from the helper: keep the track, notice a new one, decode new album art."""
        d = parse_line(raw)
        if d is None:
            return
        self.backoff.data()
        if "err" in d:
            with self.lock:
                self.g_err = d["err"]
            return
        art, key = None, None
        if "none" not in d:
            key = track_key(d)
            path = d.get("thumb") or ""
            with self.lock:
                same, have = key == self.key, path and path == self.thumb
            if path and not have:
                try:
                    art = self.decode(path)
                except Exception:
                    art = None
        with self.lock:
            self.g, self.g_at, self.g_err = d, self.mono(), ""
            if key is None:
                return
            if key != self.key:
                self.key, self.changes = key, self.changes + 1
                self.thumb, self.art = "", None
            path = d.get("thumb") or ""
            if path and path != self.thumb:
                self.thumb, self.art = path, art
    def helper_live(self, now):
        return self.g is not None and now - self.g_at < LIVE_S
    # ---- Spotify's window title, while the helper does not answer
    def _window_loop(self):
        while not self.stopping.is_set():
            if not self.helper_live(self.mono()):
                self.poll_window()
            self.stopping.wait(WINDOW_S)
    def poll_window(self):
        try:
            titles = self.titles()
        except Exception:
            titles = None
        p = best_spotify(titles) if titles is not None else None
        with self.lock:
            self.w_none = titles is None
            self.w, self.w_at = p, self.mono()
            if p and p[0] == "playing":
                self.w_track = p
            elif p is None:
                self.w_track = None
    # ---- keys
    def on_key(self, key):
        now = self.mono()
        if key == "F8":
            self.big = not self.big
            if self.persist:
                save_settings({"big": self.big})
            self.note, self.note_until = ("BIG TEXT" if self.big else "WITH COVER"), now + NOTE_S
        elif key in MEDIA:
            vk, what = MEDIA[key]
            try:
                ok = bool(self.send(vk))
            except Exception:
                ok = False
            self.note, self.note_until = (what if ok else "COULD NOT SEND KEY"), now + NOTE_S
        self.hint_until = 0.0
    # ---- what to show
    def current(self, now):
        """(track dict or None, where from: "gsmtc" / "window" / "" , seconds since it came)."""
        with self.lock:
            if self.helper_live(now):
                g = self.g
                if "none" in g:
                    return None, "gsmtc", 0.0
                return dict(g, art=self.art), "gsmtc", now - self.g_at
            w, wt_, fresh = self.w, self.w_track, now - self.w_at < 3 * WINDOW_S + 2
            if fresh and w is not None:
                if w[0] == "playing":
                    return dict(app="Spotify.exe", title=w[2], artist=w[1], album="", status="playing", pos=None,
                                dur=0.0, age=None, art=None), "window", 0.0
                if wt_ is not None:                            # paused: the song last seen in the title
                    return dict(app="Spotify.exe", title=wt_[2], artist=wt_[1], album="", status="paused", pos=None,
                                dur=0.0, age=None, art=None), "window", 0.0
            return None, "", 0.0
    def no_source(self, now):
        """True when neither way of knowing can work: not Windows, or the helper keeps failing and windows can't be read."""
        with self.lock:
            return self.backoff.broken() and self.w_none and not self.helper_live(now)
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def lines(self, s, px, size, width, maxlines, weight=0.15):
        """Text as drawable lines: ("R", raster) through the Windows font when the kit typeface lacks its letters,
        else ("S", text, size) in the kit typeface (capitals)."""
        if not s:
            return []
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    return [("R",) + self._raster(ln, px) + (px,)
                            for ln in wrap_chars(lambda t: self.text.width(t, px), s, width, maxlines)]
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(s)
        if not a:
            return [("S", "?", size)]
        if maxlines == 1:
            return [("S", trim(a, width, size, weight), size)]
        if smooth_width(a, size, weight) <= width:
            return [("S", a, size)]
        small = max(7, size - 1)
        return [("S", ln, small) for ln in wrap_words(a, width, small, maxlines)]
    def snapshot(self):
        now = self.mono()
        t, via, since = self.current(now)
        hint = now < self.hint_until
        note = self.note if now < self.note_until else ""
        if t is None:
            state = "nosource" if self.no_source(now) else "idle"
            return dict(state=state, big=self.big, hint=hint, note=note, phase=int(now - self.started) // 3 % 2)
        pos, dur = position(t, since)
        big = self.big
        title_w = R - L + 1 if big else TW
        title = self.lines(t["title"], 16 if big else 12, 12 if big else 9, title_w, 2)
        artist = self.lines(t["artist"], 12 if big else 12, 9 if big else 8, title_w, 1)
        album = self.lines(t["album"], 11, 7, R - L + 1, 1, 0.15)
        name = t.get("title") or ""
        colour = PLACEHOLDER[sum(map(ord, (t.get("album") or name)[:40])) % len(PLACEHOLDER)]
        return dict(state="track", big=big, hint=hint, note=note, phase=int(now - self.started) // 3 % 2,
                    app=app_label(t.get("app")), status=t.get("status", "stopped"), via=via,
                    title=title, artist=artist, album=album, art=t.get("art"), colour=colour,
                    el=fmt_time(pos) if pos is not None else "", tot=fmt_time(dur) if dur > 0 else "",
                    frac=round(pos / dur, 3) if pos is not None and dur > 0 else -1.0)

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    lim = X1 + 1 - x
    for dy, row in enumerate(r[1]):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

def draw_line(cv, item, x, y, color, weight=0.15, centre=False):
    """One line from App.lines(): a raster at (x, y - 3) (its glyphs sit lower in their box), or kit text at (x, y)."""
    if item[0] == "R":
        w = item[1]
        blit(cv, (w, item[2]), int(CX - w / 2) if centre else x, y - 3, color)
    elif centre:
        csmooth(cv, item[1], y, item[2], color, weight)
    else:
        draw_smooth(cv, item[1], x, y, item[2], color, weight)

def line_h(item):
    return item[3] + 1 if item[0] == "R" else item[2] + 4

def round_corners(cv, x, y, w, h, r):
    """Blacken the corners of a w x h block outside a radius r, with soft edges."""
    for cy in range(r):
        for cx in range(r):
            d = math.hypot(r - cx - 0.5, r - cy - 0.5)
            a = max(0.0, min(1.0, d - r + 0.5))
            if a > 0:
                for px, py in ((x + cx, y + cy), (x + w - 1 - cx, y + cy), (x + cx, y + h - 1 - cy),
                               (x + w - 1 - cx, y + h - 1 - cy)):
                    cv.blend(px, py, BLACK, a)

def note_icon(cv, cx, cy, s, c):
    """A pair of beamed quavers about 2s pixels wide, centred on (cx, cy)."""
    cv.dot(cx - s * 0.55, cy + s * 0.55, s * 0.32, c)
    cv.dot(cx + s * 0.55, cy + s * 0.4, s * 0.32, c)
    cv.polyline([(cx - s * 0.27, cy + s * 0.55), (cx - s * 0.27, cy - s * 0.6)], s * 0.14, c)
    cv.polyline([(cx + s * 0.83, cy + s * 0.4), (cx + s * 0.83, cy - s * 0.75)], s * 0.14, c)
    cv.polyline([(cx - s * 0.27, cy - s * 0.6), (cx + s * 0.83, cy - s * 0.75)], s * 0.26, c)

def status_glyph(cv, x, y, status, c):
    """Play triangle, pause bars or a stop square, 7 x 7 at (x, y)."""
    if status == "playing":
        for r in range(7):
            n = max(1, int(6 * (1 - abs((r + 0.5) / 7 * 2 - 1)) + 0.5))
            cv.rect(x, y + r, n, 1, c)
    elif status == "paused":
        cv.rrect(x, y, 2, 7, 1, c); cv.rrect(x + 4, y, 2, 7, 1, c)
    else:
        cv.rrect(x, y, 6, 6, 1.5, c)

def keys_hint(phase):
    if phase:
        return "%s BIG TEXT" % ins_label("F8", INS_KEYS)
    a, b = ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
    return "%s PLAY  %s %s SKIP" % (ins_label("F9", INS_KEYS), a, b[4:] if b.startswith("INS+") else b)

def draw_art(cv, s):
    if s["art"] is not None and len(s["art"]) == ART * ART * 3:
        n = ART * 3
        for y in range(ART):
            i = ((AY + y) * W + AX) * 3
            cv.px[i:i + n] = s["art"][y * n:(y + 1) * n]
        round_corners(cv, AX, AY, ART, ART, 5)
    else:
        c = s["colour"]
        cv.rrect(AX, AY, ART, ART, 5, tuple(v // 4 for v in c))
        note_icon(cv, AX + ART / 2 - 2, AY + ART / 2, 11, c)

def draw_progress(cv, s, y, big):
    playing = s["status"] == "playing"
    col = ACCENT if playing else GRAY2
    if s["frac"] >= 0:
        if big:
            bar(cv, L, y, R - L + 1, 4, s["frac"], col, GRAY5)
        else:
            draw_smooth(cv, s["el"], L + 10, y - 1, 7, LABEL2, 0.15)
            rsmooth(cv, s["tot"], R, y - 1, 7, LABEL2, 0.15)
            x0, x1 = int(L + 10 + smooth_width(s["el"], 7) + 5), int(R - smooth_width(s["tot"], 7) - 5)
            bar(cv, x0, y + 1, x1 - x0, 4, s["frac"], col, GRAY5)
    elif not big:                                              # no timeline (from the window title): just the track
        cv.rrect(L + 11, y + 1, R - L - 10, 4, 2, GRAY6)
    if not big:
        status_glyph(cv, L, y, s["status"], LABEL if playing else SYS_ORANGE)

def render(s):
    cv = Canvas()
    if s["state"] != "track":
        nosrc = s["state"] == "nosource"
        cv.ring(CX, 30, 17, 1.6, GRAY5)
        note_icon(cv, CX - 1, 30, 8, GRAY2 if not nosrc else SYS_ORANGE)
        csmooth(cv, "NO MEDIA INFO" if nosrc else "NOTHING PLAYING", 54, 8, LABEL2, 0.16)
        csmooth(cv, "NEEDS WINDOWS 10+" if nosrc else "SPOTIFY OR A BROWSER", 66, 7, GRAY2, 0.15)
        if s["note"]:
            footer(cv, s["note"], LABEL2 if s["note"] != "COULD NOT SEND KEY" else SYS_ORANGE)
        elif s["hint"]:
            footer(cv, keys_hint(s["phase"]), GRAY1)
        return cv
    playing = s["status"] == "playing"
    if s["big"]:
        draw_smooth(cv, s["app"], L, 3, 7, ACCENT, 0.17)
        status_glyph(cv, R - 6, 3, s["status"], LABEL if playing else SYS_ORANGE)
        title, artist = s["title"], s["artist"]
        h = sum(line_h(i) for i in title) + (3 + line_h(artist[0]) if artist else 0)
        y = 14 + max(0, (52 - h) // 2)
        for item in title:
            draw_line(cv, item, L, y, LABEL, 0.17, True)
            y += line_h(item)
        if artist:
            draw_line(cv, artist[0], L, y + 3, LABEL2, 0.15, True)
        draw_progress(cv, s, 68, True)
        if s["note"] or s["hint"]:
            footer(cv, s["note"] or keys_hint(s["phase"]), SYS_ORANGE if s["note"] == "COULD NOT SEND KEY" else GRAY1)
        elif s["frac"] >= 0:
            draw_smooth(cv, s["el"], L, 77, 7, LABEL2, 0.15)
            rsmooth(cv, s["tot"], R, 77, 7, LABEL2, 0.15)
        return cv
    draw_art(cv, s)
    draw_smooth(cv, trim(s["app"], TW + 2, 7), TX, AY, 7, ACCENT, 0.15)
    y = AY + 11
    for item in s["title"]:
        draw_line(cv, item, TX, y, LABEL, 0.17)
        y += line_h(item)
    if s["artist"]:
        draw_line(cv, s["artist"][0], TX, max(y + 2, AY + 34), LABEL2, 0.15)
    draw_progress(cv, s, 65, False)
    if s["note"] or s["hint"]:
        footer(cv, s["note"] or keys_hint(s["phase"]), SYS_ORANGE if s["note"] == "COULD NOT SEND KEY" else GRAY1)
    elif s["album"]:
        item = s["album"][0]
        if item[0] == "R":
            blit(cv, (item[1], item[2]), L, 72, GRAY1)
        else:
            footer(cv, item[1], GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample's Chinese title (WenQuanYi Zen Hei, 12 and 11 px, anti-aliased), so that the previews can
# show Chinese without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqdl7uuHDcMht9laxek7vKrGC4kUvMShpvAKYIUKRMbroIEcJU0qfM0sY28RUhdZnbsE589O4u9fCtplr9IkdxXFzSX568u//z94+X5CzTPXlzg6ro8ewD9"
    "AHQdbUm11iTvHaOHauVbM5AAmszlgYHANmoTLVUoBepEb6pjirQmQ00OWz5Q7iO3vsIgT9wxEgIsM8gktTGwe1DCgS9fPrt8fP/LzeJP2EiuTZ8dyTrn2DlL"
    "A4F1tMFC8p497Vh1tOLEVHKsKdHEKJsqE9KaDOwh2H0toOwwTFQL+rXdYPNX4n/76S7xTu1ramW1wwPTiDmZY7944Rjc0fZrx7xdT/at76zraHINNVjy43eN"
    "RJdrXNzAWEqJBkwi9veIf3+7eGSz0KtsZn01fVS8GOIxOUYg0lMx5YErGW0eWDYjji1yUoYAZuuT4ykP9EOtAfa1AGmzB5qakOLElqtuROThA/Mk8X+8+5Z4"
    "c8aaduxOV/G5I6+V3DEtjB37Vm09RexG8HFnV06YBHXyUtvs1WiJrsUdo0zFRI2ZzdM9/+ntuxs9L+cZoBxnPjCgnLjhPbGOIQVoZkdsEBPsWDfNENtc27wu"
    "mDulH/kY5fHY5qhmDrnTJp5QjPKQ/ClI00jZ/n7o7hD/4bsbxWuSkVjzM96KNXmTDGawn4KSMkvmSiX00HVdjgkzBZQgX2jWsz1fcGQOnGoufTKCgwzy5hWD"
    "RknPJjTNwMpklhkoiTwjzUMRWkZZK1HfQ0zT/ihKeIv4z+/ePCnh4Y66GdBwj1U5eUYT2XCXRDmkHEJbh4KlDhyuBuYcFupk1HxyjMpRSCc8rb3C/kP6y/WO"
    "bP/5zzf3lTpgSbSmH03F7FPGYtM4Bd5BQk0YoSOSHHhCrfQjIwQOSSNhVc2N+ECWkingZvKXoiA7StZ2Z7peX2UcVlxQT49UJpqniP/rXvFVdBa70JfrHGYr"
    "pOTlFIxaXaQuYD3chSLHZ7uwuiy90koBhXOWtiWGgTIL4+Hq4Bv2cBtIst3uGK3TQNPyLeL//fXDneJne9GOgmRcMnud97E5i3vGduows2OQdJntjr7jWktj"
    "8vS83oPBomSXvstZmqlIJdSs+YKtpH+U/ePcE9My0Tze4b2WkETtcj9+/4PuAZ73YC1wJzrKjuuNlvaeKxYI4qzlgAW62u6v1Q5SmJ1y7OE67xn9NVVUcsN6"
    "CQClqGRZq0eWDceT0C+EfUFXrdz/yIMjYKV609G7dFuOc37q4ijoRQ+OcUo96AdlrcRzDGOJ2eQ4WxrZ2NhoNmy+lOwlzInsNwV9Le/Tz7/fIk9SdG9QtiVh"
    "ufNRunfddlrHp7Hb5c269Lg8DTeX9lYz9MianZn0zUCltPU3gVyG408D0U4ycUOfrsbEhSeCB6l3K5qBry3DR+W9fv0fowI9fQ=="
)

def painted_art():
    """Sample album art made in code: a sunset over the sea with a big sun and stripes."""
    out = bytearray()
    for y in range(ART):
        for x in range(ART):
            u, v = x / (ART - 1.0), y / (ART - 1.0)
            if v < 0.62:
                f = v / 0.62
                c = (int(255 - 60 * f), int(90 + 40 * (1 - f)), int(140 + 60 * f))
                d = math.hypot(u - 0.5, (v - 0.5) * 1.1)
                if d < 0.24 and not (v > 0.42 and int(v * 40) % 3 == 0):
                    c = (255, int(214 - 120 * v), 90)
            else:
                f = (v - 0.62) / 0.38
                ripple = 0.5 + 0.5 * math.sin(u * 30 + v * 60)
                c = (int(40 + 30 * ripple * (1 - f)), int(30 + 20 * ripple), int(90 + 50 * (1 - f)))
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

def sample_line(**kw):
    d = dict(app="Spotify.exe", title="Neon Harbour", artist="The Sample Band", album="Night Drive",
             status="Playing", pos=84.2, start=0, end=231.0, age=0.4, thumb="C:\\Temp\\azoth_nowplaying_1.img")
    d.update(kw)
    return json.dumps(d)

class FakeMono:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _app(text=None, decode=None):
    c = FakeMono()
    a = App(persist=False, mono=c, spawn=lambda: None, titles=lambda: None, send=lambda vk: True,
            decode=decode or (lambda path: painted_art()), text=text)
    a.hint_until = 0.0
    return a, c

def previews():
    a, c = _app()
    a.feed(sample_line())
    one = a.snapshot()
    glyphs = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    b, c2 = _app(text=glyphs)
    b.feed(sample_line(app="Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic", title="夏夜晚風的約定",
                       artist="範例樂團", album="夏日的光", status="Paused", pos=152.0, end=268.0, thumb=""))
    two = b.snapshot()
    d, c3 = _app()
    d.feed(sample_line(title="Long Way Home (Live at the Harbour)", artist="Sample Artist", album="Live", pos=31.0,
                       end=305.0, app="chrome"))
    d.on_key("F8")
    d.note_until, d.hint_until = 0.0, c3.t + 5
    three = d.snapshot()
    return [("1_playing.png", one), ("2_chinese_paused.png", two), ("3_big_text.png", three)]

class BoxText:
    """For the checks: every character a full box, 13 px wide (CJK) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

class FakeProc:
    """A stand-in for the helper process: its stdout yields the given lines, then it ends."""
    def __init__(self, lines, on_line=None):
        self.lines, self.on_line, self.killed, self.done = list(lines), on_line, False, False
        self.stdout = self._out()
    def _out(self):
        for ln in self.lines:
            if self.on_line:
                self.on_line()
            yield ln.encode("utf-8") + b"\r\n"
        self.done = True
    def poll(self):
        return 0 if self.done or self.killed else None
    def kill(self):
        self.killed = True
    def wait(self, timeout=None):
        return 0

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the helper's lines
    t = parse_line(sample_line())
    check("a full line", (t["title"], t["artist"], t["album"], t["status"], t["pos"], t["dur"], t["app"]),
          ("Neon Harbour", "The Sample Band", "Night Drive", "playing", 84.2, 231.0, "Spotify.exe"))
    t = parse_line(b'{"title":"\\u590f\\u591c","artist":null,"status":5,"pos":"12.5","end":"x","start":2,"age":null}')
    check("escaped CJK, null, numbers as text, enum status", (t["title"], t["artist"], t["status"], t["pos"], t["dur"],
                                                               t["age"], t["thumb"], t["app"]),
          ("夏夜", "", "paused", 10.5, 0.0, None, "", ""))
    t = parse_line('\ufeff{"title":"  A\\n\\tB  ","artist":["x"],"album":42,"status":"Changing","pos":1e999,"end":60}')
    check("odd fields", (t["title"], t["artist"], t["album"], t["status"], t["pos"], t["dur"]),
          ("A B", "", "42", "changing", None, 60.0))
    check("unusable lines", [parse_line(x) for x in ("", "not json", "[1,2]", "42", '"x"', b"\xff\xfe")], [None] * 6)
    check("nothing playing", [parse_line(x) for x in ('{"none":1}', '{"title":"","artist":""}', '{"app":"vlc"}')],
          [{"none": True}] * 3)
    check("an error line", parse_line('{"err":"Exception calling RequestAsync"}'), {"err": "Exception calling RequestAsync"})
    check("long text is cut", len(parse_line(json.dumps({"title": "x" * 999}))["title"]), MAX_TEXT)
    check("player names", [app_label(x) for x in ("Spotify.exe", "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic",
                                                  "MSEdge", "Chrome", "308046B0AF4A39CB", "VLC.exe", "", "foo.bar.Baz.exe",
                                                  "C:\\x\\winamp.exe", "播放器")],
          ["SPOTIFY", "MEDIA PLAYER", "EDGE", "CHROME", "FIREFOX", "VLC", "MEDIA", "BAZ", "WINAMP", "MEDIA"])
    # progress maths
    base = dict(status="playing", pos=60.0, dur=200.0, age=1.5)
    check("playing moves on", position(base, 2.0), (63.5, 200.0))
    check("paused stays", position(dict(base, status="paused"), 30.0), (60.0, 200.0))
    check("never past the end", position(base, 500.0), (200.0, 200.0))
    check("an absurd age is ignored", position(dict(base, age=1e9), 1.0), (61.0, 200.0))
    check("a negative age is ignored", position(dict(base, age=-5), 0.0), (60.0, 200.0))
    check("no length", position(dict(base, dur=0.0), 1.0), (62.5, 0.0))
    check("no position", position(dict(base, pos=None), 1.0), (None, 200.0))
    check("times", [fmt_time(x) for x in (0, 59.9, 61, 3599, 3661, None, -3)],
          ["0:00", "0:59", "1:01", "59:59", "1:01:01", "0:00", "0:00"])
    # track changes and album art
    decoded = []
    def decode(path):
        decoded.append(path); return painted_art()
    a, c = _app(decode=decode)
    a.feed(sample_line()); c.t += 2; a.feed(sample_line(pos=86.2))
    check("same track twice: one change, art decoded once", (a.changes, decoded), (1, ["C:\\Temp\\azoth_nowplaying_1.img"]))
    s = a.snapshot()
    check("the snapshot", (s["state"], s["app"], s["status"], s["el"], s["tot"], s["frac"], s["art"] is not None, s["via"]),
          ("track", "SPOTIFY", "playing", "1:26", "3:51", 0.375, True, "gsmtc"))
    c.t += 1
    check("a second later, the clock moves the bar", a.snapshot()["el"], "1:27")
    a.feed(sample_line(title="Next One", thumb=""))
    check("new track without art yet: placeholder", (a.changes, a.snapshot()["art"]), (2, None))
    a.feed(sample_line(title="Next One", thumb="C:\\Temp\\azoth_nowplaying_2.img"))
    check("its art arrives later", (a.changes, a.snapshot()["art"] is not None, len(decoded)), (2, True, 2))
    a.feed('{"err":"boom"}')
    check("an error line keeps the track", (a.snapshot()["state"], a.g_err), ("track", "boom"))
    a.feed('{"none":1}')
    check("nothing playing now", a.snapshot()["state"], "idle")
    c.t += LIVE_S + 1
    check("helper silent: idle (window not readable yet)", a.snapshot()["state"], "idle")
    bad, cb = _app(decode=lambda p: 1 / 0)
    bad.feed(sample_line())
    check("art that cannot be read: placeholder", (bad.snapshot()["state"], bad.snapshot()["art"]), ("track", None))
    # restart and back-off
    b = Backoff()
    delays = []
    for i in range(8):
        b.start(100.0 * i); b.exited(100.0 * i + 1); delays.append(b.next_at - (100.0 * i + 1))
    check("quick deaths wait longer and longer", delays, [5, 10, 20, 40, 80, 160, 300, 300])
    check("broken after three", b.broken(), True)
    b.start(0.0); b.data(); b.exited(45.0)
    check("a long healthy run resets", (b.fails, b.next_at, b.broken()), (0, 47.0, False))
    b.start(0.0); b.data(); b.exited(5.0)
    check("data but died at once still counts as a failure", b.fails, 1)
    procs = []
    def spawn():
        p = FakeProc([sample_line(), "garbage", sample_line(pos=90)], on_line=lambda: setattr(c, "t", c.t + 20))
        procs.append(p); return p
    a, c = _app()
    a.spawn = spawn
    a.run_helper_once()
    check("helper run: lines read, process reaped, restart soon", (a.changes, procs[0].done, a.backoff.fails,
                                                                    a.backoff.next_at - c.t), (1, True, 0, 2))
    def refuse():
        raise OSError("blocked by policy")
    a.spawn = refuse
    for _ in range(3):
        c.t = a.backoff.next_at
        a.run_helper_once()
    check("a blocked PowerShell: three failures, longer waits", (a.backoff.fails, a.backoff.next_at - c.t, a.backoff.broken()),
          (3, 20, True))
    stuck = FakeProc([sample_line()] * 5)
    a.spawn = lambda: stuck
    a.stopping.set()
    a.run_helper_once()
    check("stopping: the helper is killed", stuck.killed, True)
    a2, _ = _app()
    a2.proc = FakeProc([])
    a2.stop()
    check("stop() kills a running helper", a2.proc.killed, True)
    check("the script travels as one argument", ('"' in PS_SCRIPT, all(ord(ch) < 128 for ch in PS_SCRIPT),
                                                 len(PS_SCRIPT) < 4000, "AsTask" in PS_SCRIPT), (False, True, True, True))
    # Spotify's window title
    check("Spotify titles", [parse_spotify_title(x) for x in ("Daft Punk - One More Time", "Queen - Bohemian Rhapsody - "
                             "Remastered 2011", "Spotify Premium", "Spotify", "spotify free", "", "GDI+ Window (Spotify.exe)",
                             "Advertisement", "  A  -  B ")],
          [("playing", "Daft Punk", "One More Time"), ("playing", "Queen", "Bohemian Rhapsody - Remastered 2011"),
           ("paused", "", ""), ("paused", "", ""), ("paused", "", ""), None, None, ("playing", "", "Advertisement"),
           ("playing", "A", "B")])
    check("best of several windows", (best_spotify(["Default IME", "Spotify Premium", "A - B"]),
                                      best_spotify(["MSCTFIME UI", "Spotify Premium"]), best_spotify([]), best_spotify(None)),
          (("playing", "A", "B"), ("paused", "", ""), None, None))
    win = ["Spotify Premium", "Muse - Uprising"]
    a, c = _app()
    a.titles = lambda: list(win)
    a.poll_window()
    s = a.snapshot()
    check("window fallback", (s["state"], s["app"], s["via"], s["status"], s["title"], s["artist"], s["frac"]),
          ("track", "SPOTIFY", "window", "playing", [("S", "UPRISING", 9)], [("S", "MUSE", 8)], -1.0))
    win[:] = ["Spotify Premium"]
    c.t += 2; a.poll_window()
    check("paused: the last song stays, paused", (a.snapshot()["status"], a.snapshot()["title"]),
          ("paused", [("S", "UPRISING", 9)]))
    win[:] = []
    c.t += 2; a.poll_window()
    check("Spotify closed: idle", a.snapshot()["state"], "idle")
    c.t += 30
    check("old window data is not shown", (a.poll_window(), a.snapshot()["state"]), (None, "idle"))
    a.titles = lambda: None
    a.poll_window()
    a.backoff.fails = 3
    check("no way to know: says so", a.snapshot()["state"], "nosource")
    a.feed(sample_line())
    check("the helper wins over the window", a.snapshot()["via"], "gsmtc")
    # keys
    sent = []
    a, c = _app()
    a.send = lambda vk: sent.append(vk) or True
    for k in ("F9", "F10", "F11", "F7"):
        a.on_key(k)
    check("media keys", sent, [0xB3, 0xB1, 0xB0])
    check("the footer names the last one", a.snapshot()["note"], "NEXT TRACK")
    c.t += NOTE_S + 0.1
    check("then it goes", a.snapshot()["note"], "")
    a.on_key("F8")
    check("big text", (a.big, a.snapshot()["note"]), (True, "BIG TEXT"))
    a.on_key("F8")
    check("and back", a.big, False)
    a.send = lambda vk: 1 / 0
    a.on_key("F9")
    check("a key that cannot be sent", a.snapshot()["note"], "COULD NOT SEND KEY")
    check("INS chords", ({k: v for k, v in INS_KEYS.items() if v}, keys_hint(0), keys_hint(1)),
          ({"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F8", "INS+SPACE": "F9"},
           "INS PLAY  INS+< > SKIP", "INS+ENTER BIG TEXT"))
    check("hints fit", [smooth_width(keys_hint(p), 7) <= X1 - X0 - 4 for p in (0, 1)], [True, True])
    # text: the kit typeface for Latin, the Windows font for the rest
    check("which text needs a font", [needs_font(x) for x in ("Beyoncé", "Ünïcödé", "夏夜", "さくら", "사랑", "Привет", "")],
          [False, False, True, True, True, True, False])
    check("fonts", [face_for(x) for x in ("夏夜", "さくら", "사랑")], ["Microsoft JhengHei", "Microsoft JhengHei", "Malgun Gothic"])
    check("accents dropped for the kit typeface", ascii_only("Beyoncé – Halo"), "BEYONCE HALO")
    a, c = _app(text=BoxText())
    lines = a.lines("夏夜晚風的約定夏夜晚風的約定", 13, 9, TW, 2)
    check("CJK wraps into two lines, the second cut", ([ln[0] for ln in lines], lines[1][1] <= TW), (["R", "R"], True))
    check("Latin stays in the kit typeface", a.lines("Hello Sun", 13, 9, TW, 2), [("S", "HELLO SUN", 9)])
    long = a.lines("A Very Long Song Title That Goes On And On", 13, 9, TW, 2)
    check("long Latin: two smaller lines, trimmed", (len(long), long[0][2], all(smooth_width(x[1], x[2]) <= TW for x in long),
                                                     long[1][1].endswith("..")), (2, 8, True, True))
    check("nothing drawable", a.lines("★★★", 13, 9, TW, 1), [("S", "?", 9)])
    check("words", wrap_words("ONE TWO THREE", 300, 8, 2), ["ONE TWO THREE"])
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    a, c = _app(text=Broken())
    check("a failing GDI falls back", (a.lines("夏夜", 13, 9, TW, 2), a.text), ([("S", "?", 9)], None))
    # drawing: every kind of screen stays inside the safe area
    shots = previews()
    check("sample screens", [(sn["state"], sn["big"], sn["status"], sn["app"]) for _, sn in shots],
          [("track", False, "playing", "SPOTIFY"), ("track", False, "paused", "MEDIA PLAYER"),
           ("track", True, "playing", "CHROME")])
    check("the sample's Chinese is drawn with glyphs", [x[0] for x in shots[1][1]["title"]], ["R", "R"])
    one = shots[0][1]
    extra = [dict(state="idle", big=False, hint=True, note="", phase=0), dict(state="idle", big=False, hint=False,
             note="PLAY / PAUSE", phase=0), dict(state="nosource", big=False, hint=False, note="", phase=0),
             dict(one, hint=True), dict(one, note="COULD NOT SEND KEY"), dict(one, frac=-1.0, el="", tot="", art=None,
             status="paused", album=[]), dict(one, big=True, frac=-1.0), dict(shots[1][1], big=True),
             dict(one, status="stopped", frac=1.0, el="1:00:00", tot="1:00:00", app="X" * 30),
             dict(shots[2][1], hint=True, phase=1)]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], sn["big"], sn.get("app"), y), True)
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
    print("nowplaying sim:", "ok" if ok else "FAILED")
    return ok
