"""ROG AZOTH II Audio Devices.

The Windows default audio OUTPUT (speakers, headphones) and INPUT (microphone) on two cards: device name, the format the
device is set to ("48 kHz . 24 bit": sample rate and bit depth, NOT a live kbps, Windows has no such number), the volume as a
capsule and a percent, and MUTED in red. INS+F11 switches the default output to the next device, INS+F12 the input; the card
shows "-> new device" and "n / m" for a moment.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS+F11 next output device   INS+F12 next input device   INS+ESC quit   F12 alone still quits
  Spare keys (some keyboards send F11 / F12 as media functions): INS next output   INS+ENTER next input
  The two actions are the chord-only key names F13 (output) and F14 (input), so no other key is swallowed.
Where the data comes from: one hidden PowerShell helper (Windows PowerShell 5.1, no network) compiles a little C# against
the Windows Core Audio COM API (IMMDeviceEnumerator, IPropertyStore, IAudioEndpointVolume) and prints one JSON line every
2 seconds. Switching runs a second one-shot PowerShell that calls IPolicyConfig::SetDefaultEndpoint, an UNDOCUMENTED Windows
interface (the one tools such as nircmd use), for the console, multimedia and communications roles. Nothing is sent anywhere.
Device names in Chinese, Japanese or Korean are drawn with a Windows font (GDI), as in Now Playing.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, re, unicodedata
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # chord-only names (the keyboard has no F13/F14): F13 = output, F14 = input
REPEAT = ()
# INS+F11 / INS+F12 are chords only because they are named here (parts/tail.py); F12 alone is never taken and still quits
INS_KEYS = {"INS+F11": "F13", "INS+F12": "F14", "INS": "F13", "INS+ENTER": "F14"}
ACCENT = SYS_CYAN
FLOWS = ("out", "in")
LABELS = {"out": "OUT", "in": "IN"}              # short, so that the format fits beside it
LIVE_S = 8                             # helper data older than this: the helper is not answering
HINT_S, NOTE_S = 6, 3.0
MAX_TEXT, MAX_DEVICES = 120, 32
CARD_H, CARD_Y = 30, (12, 45)
TX0, TX1 = X0 + 5, X1 - 5              # text margins inside a card
ID_OK = re.compile(r"^[0-9A-Za-z{}.\-]{1,120}$")

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# C# is compiled by Add-Type. The script travels as -EncodedCommand (base64 of UTF-16), because C# needs double quotes.
# It is pure ASCII. Core Audio interfaces are declared by hand with the vtable in header order; every call that may fail
# returns its HRESULT ([PreserveSig]) so one broken device cannot stop the list. Non-ASCII is escaped as \uXXXX.
CS_CODE = r"""
using System;
using System.Text;
using System.Runtime.InteropServices;

[StructLayout(LayoutKind.Sequential)]
public struct AzKey { public Guid fmtid; public uint pid; }

[ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzProps {
  [PreserveSig] int GetCount(out uint count);
  [PreserveSig] int GetAt(uint i, out AzKey key);
  [PreserveSig] int GetValue(ref AzKey key, IntPtr pv);
}
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzDevice {
  [PreserveSig] int Activate(ref Guid iid, uint ctx, IntPtr prm, [MarshalAs(UnmanagedType.IUnknown)] out object obj);
  [PreserveSig] int OpenPropertyStore(uint access, out IAzProps props);
  [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
  [PreserveSig] int GetState(out uint state);
}
[ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzColl {
  [PreserveSig] int GetCount(out uint n);
  [PreserveSig] int Item(uint i, out IAzDevice dev);
}
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzEnum {
  [PreserveSig] int EnumAudioEndpoints(int flow, uint mask, out IAzColl coll);
  [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IAzDevice dev);
  [PreserveSig] int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string id, out IAzDevice dev);
}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
public class AzEnumClass { }
[ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzVol {
  [PreserveSig] int RegisterControlChangeNotify(IntPtr p);
  [PreserveSig] int UnregisterControlChangeNotify(IntPtr p);
  [PreserveSig] int GetChannelCount(out uint n);
  [PreserveSig] int SetMasterVolumeLevel(float db, IntPtr ctx);
  [PreserveSig] int SetMasterVolumeLevelScalar(float v, IntPtr ctx);
  [PreserveSig] int GetMasterVolumeLevel(out float db);
  [PreserveSig] int GetMasterVolumeLevelScalar(out float v);
  [PreserveSig] int SetChannelVolumeLevel(uint ch, float db, IntPtr ctx);
  [PreserveSig] int SetChannelVolumeLevelScalar(uint ch, float v, IntPtr ctx);
  [PreserveSig] int GetChannelVolumeLevel(uint ch, out float db);
  [PreserveSig] int GetChannelVolumeLevelScalar(uint ch, out float v);
  [PreserveSig] int SetMute([MarshalAs(UnmanagedType.Bool)] bool m, IntPtr ctx);
  [PreserveSig] int GetMute([MarshalAs(UnmanagedType.Bool)] out bool m);
}
// IPolicyConfig is undocumented. Only SetDefaultEndpoint (slot 11 after IUnknown) is called; the others are padding
// that keeps the vtable order of the Vista / Windows 7-11 interface.
[ComImport, Guid("f8679f50-850a-41cf-9c72-430f290290c8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzPolicy {
  [PreserveSig] int GetMixFormat(IntPtr name, IntPtr fmt);
  [PreserveSig] int GetDeviceFormat(IntPtr name, int def, IntPtr fmt);
  [PreserveSig] int ResetDeviceFormat(IntPtr name);
  [PreserveSig] int SetDeviceFormat(IntPtr name, IntPtr endpointFmt, IntPtr mixFmt);
  [PreserveSig] int GetProcessingPeriod(IntPtr name, int def, IntPtr defPeriod, IntPtr minPeriod);
  [PreserveSig] int SetProcessingPeriod(IntPtr name, IntPtr period);
  [PreserveSig] int GetShareMode(IntPtr name, IntPtr mode);
  [PreserveSig] int SetShareMode(IntPtr name, IntPtr mode);
  [PreserveSig] int GetPropertyValue(IntPtr name, int fx, IntPtr key, IntPtr pv);
  [PreserveSig] int SetPropertyValue(IntPtr name, int fx, IntPtr key, IntPtr pv);
  [PreserveSig] int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string name, int role);
  [PreserveSig] int SetEndpointVisibility(IntPtr name, int visible);
}
[ComImport, Guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")]
public class AzPolicyClass { }

public static class AzAudio {
  const char Q = (char)34;
  [DllImport("ole32.dll")] static extern int PropVariantClear(IntPtr pv);
  static string Esc(string s) {
    StringBuilder b = new StringBuilder();
    if (s == null) s = "";
    foreach (char c in s) {
      if (c == Q || c == (char)92) { b.Append((char)92); b.Append(c); }
      else if (c < 32 || c > 126) b.Append("\\u" + ((int)c).ToString("x4"));
      else b.Append(c);
    }
    return b.ToString();
  }
  static string Str(string s) { return Q + Esc(s) + Q; }
  static string Key(string k) { return Q + k + Q + ":"; }
  // read one property into a zeroed PROPVARIANT: a string (VT_LPWSTR 31) or the device format (VT_BLOB 65)
  static IntPtr Prop(IAzProps ps, string guid, uint pid) {
    IntPtr pv = Marshal.AllocCoTaskMem(24);
    for (int i = 0; i < 24; i++) Marshal.WriteByte(pv, i, 0);
    AzKey k = new AzKey(); k.fmtid = new Guid(guid); k.pid = pid;
    if (ps.GetValue(ref k, pv) != 0) { Marshal.FreeCoTaskMem(pv); return IntPtr.Zero; }
    return pv;
  }
  static void Done(IntPtr pv) { if (pv != IntPtr.Zero) { PropVariantClear(pv); Marshal.FreeCoTaskMem(pv); } }
  static string Name(IAzProps ps) {
    IntPtr pv = Prop(ps, "a45c254e-df1c-4efd-8020-67d146a850e0", 14);
    string r = "";
    if (pv != IntPtr.Zero) {
      if (Marshal.ReadInt16(pv) == 31) {
        IntPtr p = Marshal.ReadIntPtr(pv, 8);
        if (p != IntPtr.Zero) r = Marshal.PtrToStringUni(p);
      }
      Done(pv);
    }
    return r;
  }
  // PKEY_AudioEngine_DeviceFormat: a WAVEFORMATEX (or EXTENSIBLE) blob. rate at 4, bits at 14, valid bits at 18
  static void Fmt(IAzProps ps, out int rate, out int bits) {
    rate = 0; bits = 0;
    IntPtr pv = Prop(ps, "f19f064d-082c-4e27-bc73-6882a1bb8e4c", 0);
    if (pv == IntPtr.Zero) return;
    if (Marshal.ReadInt16(pv) == 65) {
      int cb = Marshal.ReadInt32(pv, 8);
      IntPtr p = Marshal.ReadIntPtr(pv, 8 + IntPtr.Size);
      if (p != IntPtr.Zero && cb >= 16) {
        rate = Marshal.ReadInt32(p, 4);
        bits = Marshal.ReadInt16(p, 14);
        if (cb >= 26 && (ushort)Marshal.ReadInt16(p, 0) == 0xFFFE) {
          int v = Marshal.ReadInt16(p, 18);
          if (v > 0) bits = v;
        }
      }
    }
    Done(pv);
  }
  static string Dev(IAzDevice d, string defId) {
    string id = ""; d.GetId(out id);
    string name = ""; int rate = 0, bits = 0;
    try {
      IAzProps ps;
      if (d.OpenPropertyStore(0, out ps) == 0 && ps != null) { name = Name(ps); Fmt(ps, out rate, out bits); }
    } catch (Exception) { }
    int vol = -1; bool mute = false;
    try {
      Guid iid = new Guid("5CDF2C82-841E-4546-9722-0CF74078229A"); object o;
      if (d.Activate(ref iid, 23, IntPtr.Zero, out o) == 0 && o != null) {
        IAzVol v = (IAzVol)o; float f; bool m;
        if (v.GetMasterVolumeLevelScalar(out f) == 0) vol = (int)Math.Round(f * 100.0);
        if (v.GetMute(out m) == 0) mute = m;
      }
    } catch (Exception) { }
    return "{" + Key("id") + Str(id) + "," + Key("name") + Str(name) + "," + Key("rate") + rate + "," + Key("bits") + bits +
      "," + Key("vol") + vol + "," + Key("mute") + (mute ? "true" : "false") + "," + Key("default") +
      (id == defId && id != "" ? "true" : "false") + "}";
  }
  static string Flow(int flow, IAzEnum e) {
    string defId = "";
    try { IAzDevice dd; if (e.GetDefaultAudioEndpoint(flow, 0, out dd) == 0 && dd != null) dd.GetId(out defId); }
    catch (Exception) { }
    StringBuilder b = new StringBuilder("{" + Key("devices") + "[");
    IAzColl c;
    if (e.EnumAudioEndpoints(flow, 1, out c) == 0 && c != null) {
      uint n; c.GetCount(out n); bool first = true;
      for (uint i = 0; i < n; i++) {
        IAzDevice d;
        if (c.Item(i, out d) != 0 || d == null) continue;
        try { string s = Dev(d, defId); if (!first) b.Append(','); b.Append(s); first = false; } catch (Exception) { }
      }
    }
    b.Append("]}");
    return b.ToString();
  }
  public static string State(string err) {
    IAzEnum e = (IAzEnum)new AzEnumClass();
    string x = (err == null || err == "") ? "" : "," + Key("swerr") + Str(err);
    return "{" + Key("out") + Flow(0, e) + "," + Key("in") + Flow(1, e) + x + "}";
  }
  // make a device the default for the console (0), multimedia (1) and communications (2) roles, then report the new state
  public static string Switch(string id) {
    string err = "";
    try {
      IAzPolicy p = (IAzPolicy)new AzPolicyClass();
      for (int role = 0; role < 3; role++) {
        int hr = p.SetDefaultEndpoint(id, role);
        if (hr != 0) { err = "SetDefaultEndpoint 0x" + hr.ToString("x8"); break; }
      }
    } catch (Exception ex) { err = ex.Message; }
    if (err == "") err = "";
    return State(err);
  }
}
"""

PS_HEAD = r"""
$ErrorActionPreference = 'Stop'
$src = @'
""" + CS_CODE + r"""
'@
try { Add-Type -TypeDefinition $src -Language CSharp }
catch {
  $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
  [Console]::Out.WriteLine('{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}')
  exit 1
}
"""

PS_HELPER = PS_HEAD + r"""
while ($true) {
  try { $j = [AzAudio]::State('') }
  catch {
    $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
    $j = '{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}'
  }
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
  Start-Sleep -Seconds 2
}
"""

PS_SWITCH = PS_HEAD + r"""
try { $j = [AzAudio]::Switch($target) }
catch {
  $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
  $j = '{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}'
}
[Console]::Out.WriteLine($j)
"""

def powershell_exe():
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return exe if os.path.exists(exe) else "powershell.exe"

def ps_command(script):
    """The argument list that runs a script hidden: -EncodedCommand is base64 of the UTF-16 text, so quotes are safe."""
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]

def spawn_helper():
    """Start the hidden PowerShell helper; its stdout gives one JSON line every 2 seconds. Raises away from Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    return subprocess.Popen(ps_command(PS_HELPER), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=0x08000000)       # CREATE_NO_WINDOW

def switch_script(dev_id):
    """The one-shot script for a device id; the id is checked first (only id characters), so nothing else gets in."""
    if not isinstance(dev_id, str) or not ID_OK.match(dev_id):
        raise ValueError("bad device id")
    return "$target = '%s'\n" % dev_id + PS_SWITCH

def run_switch(dev_id):
    """Make a device the default (all three roles) in a one-shot PowerShell; returns its output (one JSON line)."""
    if os.name != "nt":
        raise OSError("needs Windows")
    r = subprocess.run(ps_command(switch_script(dev_id)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=30, creationflags=0x08000000)
    return r.stdout.decode("utf-8", "replace")

# ---------------------------------------------------------------- parsing and device logic
def text_of(v, limit=MAX_TEXT):
    """A string field from the helper: None, numbers and odd values become text or ""; control characters go."""
    if v is None or isinstance(v, (dict, list)):
        return ""
    s = "".join(c if c >= " " and c != "\x7f" else " " for c in str(v))
    return " ".join(s.split())[:limit]

def int_of(v, lo, hi, default):
    """An integer field clamped to lo..hi; `default` when missing or not a finite number."""
    if isinstance(v, bool):
        return default
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return int(max(lo, min(hi, x))) if math.isfinite(x) else default

def parse_device(d):
    if not isinstance(d, dict):
        return None
    dev_id = text_of(d.get("id"), 200)
    if not dev_id:
        return None
    mute = d.get("mute")
    return dict(id=dev_id, name=text_of(d.get("name")) or "UNKNOWN DEVICE", rate=int_of(d.get("rate"), 0, 10 ** 7, 0),
                bits=int_of(d.get("bits"), 0, 64, 0), vol=int_of(d.get("vol"), -1, 100, -1),
                mute=mute is True or mute == 1 or mute == "true", default=d.get("default") is True)

def sort_key(d):
    return (d["name"].lower(), d["id"])

def parse_flow(f):
    """The "devices" of one direction -> a list sorted by name (the cycle order), duplicates and junk dropped."""
    out, seen = [], set()
    for d in (f.get("devices") if isinstance(f, dict) and isinstance(f.get("devices"), list) else [])[:MAX_DEVICES]:
        p = parse_device(d)
        if p and p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    return sorted(out, key=sort_key)

def parse_line(line):
    """One line from the helper -> {"out": [...], "in": [...], optional "swerr"}, {"err": text}, or None if unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if "out" in d or "in" in d:
        r = {"out": parse_flow(d.get("out")), "in": parse_flow(d.get("in"))}
        if d.get("swerr"):
            r["swerr"] = text_of(d.get("swerr"), 60)
        return r
    if "err" in d:
        return {"err": text_of(d.get("err"), 60) or "error"}
    return None

def next_device(devs):
    """(the device after the default one in name order, its 1-based place); the first when there is no default.
    None when the list is empty."""
    if not devs:
        return None
    idx = next((i for i, d in enumerate(devs) if d["default"]), -1)
    i = (idx + 1) % len(devs)
    return devs[i], i + 1

def fmt_rate(hz):
    if hz <= 0:
        return ""
    return ("%.3f" % (hz / 1000.0)).rstrip("0").rstrip(".") + " kHz"

def fmt_format(rate, bits):
    """"48 kHz . 24 bit" (a middle dot): the device's configured format; "--" when Windows gave neither number."""
    parts = [p for p in (fmt_rate(rate), "%d bit" % bits if bits > 0 else "") if p]
    return " \u00b7 ".join(parts) if parts else "--"

def show_format(s):
    """The format as the screen can draw it: capitals and a slash for the dot."""
    return s.upper().replace(" \u00b7 ", " / ")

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
        """True after three failures in a row: the error screen shows."""
        return self.fails >= 3

# ---------------------------------------------------------------- text (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
ELLIPSIS = chr(0x2026)
GDI_PX = 12                            # a GDI line as tall as the kit's size 9
GDI_MAX = 250                          # the GDI raster is 256 px wide at most
PAGE_S, NOTE_PAGE_S = 2.5, 1.5         # a long name shows its next part this often (a note, its first seconds, faster)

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
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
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

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def page_offset(total, width, t, period):
    """Pixels to shift a line that is `total` wide in a window of `width`, `t` seconds in: it shows one window-sized
    page (overlapping the last by 20 px) per `period` seconds and starts over. 0 when it fits."""
    if total <= width:
        return 0
    step = max(1, width - 20)
    pages = 1 + -(-(total - width) // step)
    return min(total - width, int(t // period) % pages * step)

def cut_chars(measure, text, width):
    """Text cut to at most `width` pixels, character by character, ending with an ellipsis when it was cut."""
    if measure(text) <= width:
        return text
    while text and measure(text + ELLIPSIS) > width:
        text = text[:-1]
    return text.rstrip() + ELLIPSIS

def trim(s, width, size, weight=0.16):
    """The text cut short (with ..) so that it is at most `width` pixels wide in the kit typeface."""
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, mono=time.monotonic, spawn=None, switch=None, text=None, thread=None):
        """mono: clock; spawn() -> a process whose stdout yields the helper's lines; switch(dev_id) -> the one-shot's
        output; thread(fn) runs fn in the background (a test runs it at once); text: a GdiText-like object for
        non-Latin names (None: made on Windows when first needed). Nothing is saved, so `persist` changes nothing."""
        self.mono, self.spawn, self.switch = mono, spawn or spawn_helper, switch or run_switch
        self.thread = thread or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.lock, self.stopping, self.threads, self.proc = threading.Lock(), threading.Event(), [], None
        self.backoff = Backoff()
        self.g, self.g_at, self.g_err = None, -1e9, ""           # the helper's last good state and when it came
        self.busy, self.notes = False, {}
        now = mono()
        self.hint_until = now + HINT_S
    def start(self):
        if not self.threads:
            th = threading.Thread(target=self._helper_loop, daemon=True)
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
        """One line from the helper (or from the switch one-shot): keep the state."""
        d = parse_line(raw)
        if d is None:
            return None
        self.backoff.data()
        with self.lock:
            if "err" in d:
                self.g_err = d["err"]
            else:
                self.g, self.g_at, self.g_err = d, self.mono(), ""
        return d
    def live(self, now):
        return self.g is not None and now - self.g_at < LIVE_S
    # ---- keys
    def note(self, flow, kind, text, pos=""):
        self.notes[flow] = (kind, text, pos, self.mono() + NOTE_S)
    def on_key(self, key):
        flow = {"F13": "out", "F14": "in"}.get(key)
        if flow is None:
            return
        now = self.mono()
        self.hint_until = 0.0
        with self.lock:
            devs = list(self.g[flow]) if self.live(now) else None
            busy = self.busy
        if devs is None:
            self.note(flow, "msg", "NO AUDIO INFO")
        elif not devs:
            self.note(flow, "msg", "NO DEVICE")
        elif len(devs) == 1:
            self.note(flow, "msg", "ONLY ONE DEVICE")
        elif busy:
            return                                              # the last switch is still running
        else:
            dev, place = next_device(devs)
            self.note(flow, "sw", dev["name"], "%d / %d" % (place, len(devs)))
            with self.lock:
                self.busy = True
            self.thread(lambda: self._do_switch(flow, dev["id"]))
    def _do_switch(self, flow, dev_id):
        """In the background: run the one-shot, show the state it reports at once (no waiting for the next 2 s turn)."""
        ok = False
        try:
            out = self.switch(dev_id)
            for ln in reversed(str(out).splitlines()):
                d = self.feed(ln)
                if d is not None:
                    ok = "err" not in d and "swerr" not in d
                    break
        except Exception:
            ok = False
        with self.lock:
            self.busy = False
        if not ok:
            self.note(flow, "msg", "SWITCH FAILED")
    # ---- what to show
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 100:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def line(self, s, width, sizes=(9, 8)):
        """A name as one drawable line (kind, data, size, pixel width): ("R", rows, px, w) through the Windows font when
        the kit typeface lacks its letters, else ("S", text, size, w): shrunk to size 8 until it fits. A line wider than
        `width` is not cut: render() shows it a page at a time (see page_offset)."""
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    t = cut_chars(lambda x: self.text.width(x, GDI_PX), s, GDI_MAX)
                    w, rows = self._raster(t, GDI_PX)
                    return ("R", rows, GDI_PX, w)
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(s) or "?"
        size = fit_size(a, width, sizes, 0.16)
        return ("S", a, size, int(smooth_width(a, size, 0.16)))
    def card(self, flow, now):
        w = TX1 - TX0 + 1
        note = self.notes.get(flow)
        note = note if note and now < note[3] else None
        base = dict(label=LABELS[flow], has=False, name=self.line("NO DEVICE", w), off=0, fmt="", vol=-1, mute=False, note=None)
        devs = self.g[flow]
        if note:
            if note[0] == "sw":
                it = self.line("-> " + note[1], w)
                base["note"] = ("sw", it, note[2], page_offset(it[3], w, now - (note[3] - NOTE_S), NOTE_PAGE_S))
            else:
                base["note"] = ("msg", self.line(note[1], w), "", 0)
        if not devs:
            return base
        dev = next((d for d in devs if d["default"]), None)
        if dev is None:
            return dict(base, has=True, name=self.line("NO DEFAULT DEVICE", w), fmt="--")
        it = self.line(dev["name"], w)
        return dict(base, has=True, name=it, off=page_offset(it[3], w, now, PAGE_S),
                    fmt=show_format(fmt_format(dev["rate"], dev["bits"])), vol=dev["vol"], mute=dev["mute"])
    def snapshot(self):
        now = self.mono()
        hint = now < self.hint_until
        with self.lock:
            if not self.live(now):
                return dict(state="failed" if self.backoff.broken() else "wait", hint=False, cards=())
            if not self.g["out"] and not self.g["in"]:
                return dict(state="none", hint=hint, cards=())
            return dict(state="ok", hint=hint, cards=(self.card("out", now), self.card("in", now)))

# ---------------------------------------------------------------- drawing
def speaker(cv, cx, cy, c):
    """A small loudspeaker, about 14 x 14 pixels, centred on (cx, cy)."""
    cv.rrect(cx - 7, cy - 3, 5, 7, 1, c)
    for i in range(6):
        h = 3 + i * 0.9
        cv.rect(cx - 3 + i, int(cy + 0.5 - h), 1, int(2 * h), c)

def draw_item(cv, item, x, y, color, weight=0.16):
    """One line from App.line() with its left edge at x: kit text, or a raster (its glyphs sit a little low in their box)."""
    if item[0] == "R":
        for dy, row in enumerate(item[1]):
            for dx, ch in enumerate(row):
                if ch != "0":
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)
    else:
        draw_smooth(cv, item[1], x, y + (9 - item[2]) // 2, item[2], color, weight)

def draw_line(cv, item, x, y, color, off=0):
    """A line in the text window x..TX1 of a card. One that is wider is drawn shifted by `off` on a scratch canvas
    (card colour) and only the window's columns are copied back: that clips it without touching the card's edges."""
    w = TX1 - x + 1
    if item[3] <= w:
        draw_item(cv, item, x, y, color)
        return
    tmp = Canvas()
    tmp.rect(0, y, W, 12, GRAY6)
    draw_item(tmp, item, x - off, y, color)
    for yy in range(y, y + 12):
        i = (yy * W + x) * 3
        cv.px[i:i + w * 3] = tmp.px[i:i + w * 3]

def fit_format(s, width):
    """The format text at size 7 in `width` pixels: with the dot as a slash, else tighter, else with one-letter units."""
    for t in (s, s.replace(" / ", " "), s.replace(" KHZ", "K").replace(" BIT", "B")):
        if smooth_width(t, 7, 0.15) <= width:
            return t
    return t

def draw_card(cv, c, y):
    cv.rrect(X0, y, X1 - X0 + 1, CARD_H, 5, GRAY6)
    draw_smooth(cv, c["label"], TX0, y + 3, 7, ACCENT, 0.17)
    note = c["note"]
    if note and note[0] == "sw":
        rsmooth(cv, note[2], TX1, y + 3, 7, ACCENT, 0.15)
        draw_line(cv, note[1], TX0, y + 12, ACCENT, note[3])
    elif note:
        draw_line(cv, note[1], TX0, y + 12, SYS_ORANGE)
    else:
        if c["has"]:
            lw = smooth_width(c["label"], 7, 0.17)
            rsmooth(cv, fit_format(c["fmt"], TX1 - TX0 - lw - 5), TX1, y + 3, 7, LABEL2, 0.15)
        draw_line(cv, c["name"], TX0, y + 12, LABEL if c["has"] else GRAY2, c["off"])
    if not c["has"]:
        return
    muted = c["mute"]
    bw = TX1 - TX0 - 36
    bar(cv, TX0, y + 24, bw, 4, 0.0 if c["vol"] < 0 else c["vol"] / 100.0, GRAY2 if muted else ACCENT, GRAY4)
    if muted:
        rsmooth(cv, "MUTED", TX1, y + 22, 7, SYS_RED, 0.17)
    else:
        rsmooth(cv, "--" if c["vol"] < 0 else "%d%%" % c["vol"], TX1, y + 22, 7, LABEL2 if c["vol"] >= 0 else GRAY2, 0.15)

def hint_text():
    a, b = ins_label("F13", {"INS+F11": "F13"}), ins_label("F14", {"INS+F12": "F14"})
    return "%s OUT %s IN" % (a, b)

def render(s):
    cv = Canvas()
    st = s["state"]
    if st != "ok":
        wait, failed = st == "wait", st == "failed"
        col = SYS_ORANGE if failed else GRAY2
        cv.ring(CX, 30, 17, 1.6, GRAY5)
        speaker(cv, CX - 1, 30, col)
        if st == "none":
            csmooth(cv, "NO AUDIO DEVICES", 54, 8, LABEL2, 0.16)
            csmooth(cv, "PLUG IN OR ENABLE ONE", 66, 7, GRAY2)
        else:
            csmooth(cv, "LOOKING" if wait else "NO AUDIO INFO", 54, 8, LABEL if wait else LABEL2, 0.16)
            csmooth(cv, "ONE MOMENT" if wait else "POWERSHELL NEEDED", 66, 7, GRAY2)
        if s["hint"]:
            footer(cv, "INS+ESC QUIT", GRAY1)
        return cv
    for c, y in zip(s["cards"], CARD_Y):
        draw_card(cv, c, y)
    if s["hint"]:
        footer(cv, hint_text(), GRAY1)
    return cv

# ---------------------------------------------------------------- sample screens and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def dev(n, name, rate=48000, bits=24, vol=50, mute=False, default=False):
    return dict(id="{0.0.0.00000000}.{%08d-aaaa-bbbb-cccc-000000000000}" % n, name=name, rate=rate, bits=bits, vol=vol,
                mute=mute, default=default)

def state_line(outs, ins, **extra):
    """A line as the helper prints it (json.dumps escapes non-ASCII as \\uXXXX, like the helper does)."""
    return json.dumps(dict({"out": {"devices": outs}, "in": {"devices": ins}}, **extra))

class BoxText:
    """For the checks: every character a full box, 12 px wide (CJK) or 6 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 6 for ch in s)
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

SET_A = ([dev(1, "Speakers (Realtek(R) Audio)", 48000, 24, 62, default=True),
          dev(2, "Headphones (USB Audio Device)", 96000, 24, 80),
          dev(3, "LG ULTRAGEAR (NVIDIA High Definition Audio)", 48000, 16, 40)],
         [dev(4, "Microphone (USB Audio Device)", 48000, 16, 71, default=True),
          dev(5, "Line In (Realtek(R) Audio)", 44100, 24, 55)])
SET_B = ([dev(6, "Headphones (ROG Delta S Wireless Gaming Headset Chat)", 192000, 32, 100, default=True),
          dev(7, "Speakers (Realtek(R) Audio)", 48000, 24, 20)],
         [dev(8, "Microphone Array (Intel(R) Smart Sound Technology for Digital Microphones)", 44100, 16, 100, default=True),
          dev(9, "Stereo Mix", 48000, 24, 0)])

def _app(lines, **kw):
    c = Clock()
    a = App(persist=False, mono=c, thread=lambda fn: fn(), **kw)
    for ln in lines:
        a.feed(ln)
    return a, c

def previews():
    a, c = _app([state_line(*SET_A)])
    one = a.snapshot()
    outs = [dict(d, mute=True, vol=35) if d["name"].startswith("Head") else d for d in SET_A[0]]
    ins = [dict(d, mute=True) if d["default"] else d for d in SET_A[1]]
    b, c2 = _app([state_line(outs, ins)], switch=lambda i: state_line(
        [dict(d, default=d["id"] == i) for d in outs], ins))
    b.on_key("F13")
    b.hint_until = 0.0
    two = b.snapshot()
    d, c3 = _app([state_line(*SET_B)])
    d.hint_until = 0.0
    three = d.snapshot()
    return [("1_normal.png", one), ("2_muted_switch.png", two), ("3_long_names.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the helper's lines
    t = parse_line(state_line(*SET_A))
    check("a full line", ([d["name"] for d in t["out"]], [d["default"] for d in t["out"]], t["in"][0]["vol"]),
          (["Headphones (USB Audio Device)", "LG ULTRAGEAR (NVIDIA High Definition Audio)", "Speakers (Realtek(R) Audio)"],
           [False, False, True], 55))
    t = parse_line(b'{"out":{"devices":[{"id":"x","name":"\\u626d\\u8072\\u5668","rate":"96000","bits":24.0,"vol":55.6,'
                   b'"mute":true,"default":true}]},"in":{"devices":[]}}')
    o = t["out"][0]
    check("escaped CJK, numbers as text, mute", (o["name"], o["rate"], o["bits"], o["vol"], o["mute"], t["in"]),
          ("\u626d\u8072\u5668", 96000, 24, 55, True, []))
    t = parse_line('\ufeff{"out":{"devices":[{"id":"a","name":null,"rate":-5,"bits":"x","vol":999,"mute":"no","default":1},'
                   '{"name":"no id"},"junk",{"id":"a","name":"dup"},{"id":"b","name":"  A\\n\\tB  ","vol":null}]}}')
    check("odd fields: defaults, clamps, junk and duplicates dropped, missing flow empty",
          ([(d["id"], d["name"], d["rate"], d["bits"], d["vol"], d["mute"], d["default"]) for d in t["out"]], t["in"]),
          ([("b", "A B", 0, 0, -1, False, False), ("a", "UNKNOWN DEVICE", 0, 0, 100, False, False)], []))
    check("unusable lines", [parse_line(x) for x in ("", "not json", "[1,2]", "42", '"x"', b"\xff\xfe", "{}", '{"foo":1}',
                                                       "null")], [None] * 9)
    check("junk flows", parse_line('{"out":5,"in":"x"}'), {"out": [], "in": []})
    check("an error line", parse_line('{"err":"Add-Type failed"}'), {"err": "Add-Type failed"})
    check("a switch error", parse_line(state_line([], [], swerr="SetDefaultEndpoint 0x80070005"))["swerr"],
          "SetDefaultEndpoint 0x80070005")
    check("many devices are capped", len(parse_flow({"devices": [dict(id=str(i)) for i in range(99)]})), MAX_DEVICES)
    # formats
    check("sample rates", [fmt_rate(x) for x in (44100, 48000, 96000, 192000, 22050, 8000, 0, -1)],
          ["44.1 kHz", "48 kHz", "96 kHz", "192 kHz", "22.05 kHz", "8 kHz", "", ""])
    check("formats", [fmt_format(*x) for x in ((48000, 24), (44100, 16), (96000, 32), (192000, 24), (0, 0), (48000, 0),
                                               (0, 16))],
          ["48 kHz \u00b7 24 bit", "44.1 kHz \u00b7 16 bit", "96 kHz \u00b7 32 bit", "192 kHz \u00b7 24 bit", "--", "48 kHz",
           "16 bit"])
    check("on screen", show_format(fmt_format(44100, 16)), "44.1 KHZ / 16 BIT")
    check("all of them are drawable", all(set(show_format(fmt_format(r, b))) <= DRAWABLE for r in (44100, 192000, 0)
                                          for b in (0, 16, 32)), True)
    # cycling
    d = [dict(x) for x in parse_flow({"devices": SET_A[0]})]
    check("order is by name", [x["name"][:4] for x in d], ["Head", "LG U", "Spea"])
    check("next after the default wraps to the first", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Head", 1))
    d[0]["default"], d[2]["default"] = True, False
    check("next in the middle", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("LG U", 2))
    d[0]["default"], d[1]["default"] = False, True
    check("next to the last", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Spea", 3))
    for x in d:
        x["default"] = False
    check("no default: the first", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Head", 1))
    check("one device cycles to itself, none gives None", (next_device(d[:1])[1], next_device([])), (1, None))
    tie = parse_flow({"devices": [dict(id="b", name="X"), dict(id="a", name="x")]})
    check("ties by id", [x["id"] for x in tie], ["a", "b"])
    # keys: the whole path with a fake helper and a fake one-shot
    sent = []
    def fake_switch(dev_id):
        sent.append(dev_id)
        def pick(devs):
            return [dict(x, default=x["id"] == dev_id) for x in devs] if dev_id in {y["id"] for y in devs} else devs
        fake_switch.state = (pick(fake_switch.state[0]), pick(fake_switch.state[1]))
        return state_line(*fake_switch.state)
    fake_switch.state = SET_A
    a, c = _app([state_line(*SET_A)], switch=fake_switch)
    s = a.snapshot()
    check("start", (s["state"], s["hint"], [x["name"][0] for x in s["cards"]], [x["label"] for x in s["cards"]]),
          ("ok", True, ["S", "S"], ["OUT", "IN"]))
    a.on_key("F13")
    s = a.snapshot()
    out = s["cards"][0]
    check("output switched: Windows asked for the id, the card follows", (sent, out["note"][2], out["name"][1], s["hint"]),
          (["{0.0.0.00000000}.{00000002-aaaa-bbbb-cccc-000000000000}"], "1 / 3", "HEADPHONES (USB AUDIO DEVICE)", False))
    check("the note names it", out["note"][1][1].startswith("-> HEADPHONES"), True)
    check("input is untouched", (s["cards"][1]["name"][1], s["cards"][1]["note"]), ("MICROPHONE (USB AUDIO DEVICE)", None))
    check("a long name is paged, not cut", (s["cards"][0]["name"][3] > TX1 - TX0 + 1, s["cards"][1]["name"][3] > TX1 - TX0 + 1,
                                            s["cards"][1]["name"][2]), (True, True, 8))
    a.on_key("F13")
    check("second press goes on from the new default", (a.snapshot()["cards"][0]["note"][2], len(sent)), ("2 / 3", 2))
    c.t += NOTE_S + 0.1
    check("the note goes away", a.snapshot()["cards"][0]["note"], None)
    a.on_key("F14")
    check("input cycles", (a.snapshot()["cards"][1]["note"][2], a.snapshot()["cards"][1]["name"][1]),
          ("1 / 2", "LINE IN (REALTEK(R) AUDIO)"))
    check("page offsets", [page_offset(*x) for x in ((100, 107, 0, 2.5), (150, 107, 0, 2.5), (150, 107, 2.5, 2.5),
                                                      (150, 107, 5, 2.5), (300, 107, 2.5, 2.5), (300, 107, 7.5, 2.5),
                                                      (300, 107, 10, 2.5))], [0, 0, 43, 0, 87, 193, 0])
    a.on_key("F9"); a.on_key("F12"); a.on_key("")
    check("other keys do nothing", len(sent), 3)
    # failures
    a, c = _app([state_line(*SET_A)], switch=lambda i: state_line(*SET_A, swerr="SetDefaultEndpoint 0x80070005"))
    a.on_key("F14")
    check("a failed switch says so", a.snapshot()["cards"][1]["note"][1][1], "SWITCH FAILED")
    check("... and the state it reported is kept", [d["default"] for d in a.g["in"]], [False, True])
    a, c = _app([state_line(*SET_A)], switch=lambda i: 1 / 0)
    a.on_key("F13")
    check("a one-shot that crashes", (a.snapshot()["cards"][0]["note"][1][1], a.busy), ("SWITCH FAILED", False))
    a, c = _app([state_line(*SET_A)], switch=lambda i: "garbage\r\n")
    a.on_key("F13")
    check("a one-shot that prints nothing usable", a.snapshot()["cards"][0]["note"][1][1], "SWITCH FAILED")
    later = []
    a, c = _app([state_line(*SET_A)], switch=lambda i: state_line(*SET_A))
    a.thread = later.append                                     # the one-shot is still running
    a.on_key("F13"); a.on_key("F13")
    check("a press while switching is ignored", (len(later), a.busy), (1, True))
    later[0]()
    check("done: free again", a.busy, False)
    # one device, no device, default removed
    single = ([dev(1, "Speakers", default=True)], [])
    a, c = _app([state_line(*single)])
    a.on_key("F13"); a.on_key("F14")
    s = a.snapshot()
    check("one device: no switch", (s["cards"][0]["note"][1][1], s["cards"][1]["note"][1][1], s["cards"][1]["has"],
                                    s["cards"][1]["name"][1]), ("ONLY ONE DEVICE", "NO DEVICE", False, "NO DEVICE"))
    nodef = ([dev(1, "B Speakers"), dev(2, "A Speakers")], [])
    a, c = _app([state_line(*nodef)], switch=lambda i: state_line(*nodef))
    check("no default device", a.snapshot()["cards"][0]["name"][1], "NO DEFAULT DEVICE")
    a.on_key("F13")
    check("... starts at the first", a.snapshot()["cards"][0]["note"][2], "1 / 2")
    a, c = _app([state_line(*SET_A)])
    a.feed(state_line(SET_A[0][1:], SET_A[1]))                  # the default output is unplugged
    check("default removed", (a.snapshot()["cards"][0]["name"][1], len(a.g["out"])), ("NO DEFAULT DEVICE", 2))
    a.feed(state_line([], []))
    check("no devices at all", a.snapshot()["state"], "none")
    # states: waiting, failed, stale
    a, c = _app([])
    check("loading", a.snapshot()["state"], "wait")
    a.on_key("F13")
    check("a key while loading is harmless", (a.busy, a.snapshot()["state"]), (False, "wait"))
    a.feed(state_line(*SET_A))
    check("data", a.snapshot()["state"], "ok")
    c.t += LIVE_S + 1
    check("silent helper: loading again", a.snapshot()["state"], "wait")
    a.backoff.fails = 3
    check("silent and broken: failed", a.snapshot()["state"], "failed")
    a.feed('{"err":"Add-Type failed"}')
    check("an error line alone shows no data", (a.snapshot()["state"], a.g_err), ("failed", "Add-Type failed"))
    # helper process, restart and back-off
    b = Backoff()
    delays = []
    for i in range(8):
        b.start(100.0 * i); b.exited(100.0 * i + 1); delays.append(b.next_at - (100.0 * i + 1))
    check("quick deaths wait longer and longer", delays, [5, 10, 20, 40, 80, 160, 300, 300])
    b.start(0.0); b.data(); b.exited(45.0)
    check("a long healthy run resets", (b.fails, b.next_at, b.broken()), (0, 47.0, False))
    a, c = _app([])
    procs = []
    def spawn():
        p = FakeProc([state_line(*SET_A), "garbage", state_line(*SET_B)], on_line=lambda: setattr(c, "t", c.t + 20))
        procs.append(p); return p
    a.spawn = spawn
    a.run_helper_once()
    check("helper run: lines read, process reaped, restart soon", (a.g["out"][0]["name"][:4], procs[0].done, a.backoff.fails,
                                                                    a.backoff.next_at - c.t), ("Head", True, 0, 2))
    def refuse():
        raise OSError("blocked by policy")
    a.spawn = refuse
    for _ in range(3):
        c.t = a.backoff.next_at
        a.run_helper_once()
    check("a blocked PowerShell: three failures, longer waits", (a.backoff.fails, a.backoff.next_at - c.t, a.backoff.broken()),
          (3, 20, True))
    stuck = FakeProc([state_line(*SET_A)] * 5)
    a.spawn = lambda: stuck
    a.stopping.set()
    a.run_helper_once()
    check("stopping: the helper is killed", stuck.killed, True)
    a2, _ = _app([])
    a2.proc = FakeProc([])
    a2.stop()
    check("stop() kills a running helper", a2.proc.killed, True)
    # the scripts
    cmd = ps_command(PS_HELPER)
    back = base64.b64decode(cmd[-1]).decode("utf-16-le")
    check("the helper script survives -EncodedCommand and is ASCII and short",
          (back == PS_HELPER, all(ord(ch) < 128 for ch in PS_HELPER + PS_SWITCH), len(cmd[-1]) < 30000, cmd[-2]),
          (True, True, True, "-EncodedCommand"))
    check("the script parts", [x in PS_HELPER for x in ("SetDefaultEndpoint", "EnumAudioEndpoints", "GetMute", "f19f064d",
                                                       "a45c254e", "f8679f50-850a-41cf-9c72-430f290290c8",
                                                       "870af99c-171d-4f9e-af0d-e63df40c2bc9", "Start-Sleep -Seconds 2")],
          [True] * 8)
    pad = CS_CODE.split("interface IAzPolicy")[1].split("SetDefaultEndpoint")[0]
    check("ten padding methods, then SetDefaultEndpoint (its own line counted too)", pad.count("[PreserveSig]"), 11)
    sw = switch_script("{0.0.0.00000000}.{abcdef01-aaaa-bbbb-cccc-000000000000}")
    check("the switch script starts with the id", sw.startswith("$target = '{0.0.0.00000000}."), True)
    bad = []
    for x in ("", "a'b", "x; calc", "a b", "{0.0.0}\n$x", "é", None, "a" * 200, "$(calc)"):
        try:
            switch_script(x); bad.append(x)
        except ValueError:
            pass
    check("ids with anything but id characters are refused", bad, [])
    if os.name != "nt":
        try:
            spawn_helper(); started = True
        except OSError:
            started = False
        check("away from Windows the helper cannot start (cleanly)", started, False)
    # text: kit typeface for Latin, Windows font for the rest
    check("which text needs a font", [needs_font(x) for x in ("Realtek(R) Audio", "Caf\u00e9", "\u626d\u8072\u5668",
                                                              "\u3055\u304f\u3089", "\uc0ac\ub791", "\u041c\u0438\u043a", "")],
          [False, False, True, True, True, True, False])
    check("fonts", [face_for(x) for x in ("\u626d", "\u3055", "\uc0ac")],
          ["Microsoft JhengHei", "Microsoft JhengHei", "Malgun Gothic"])
    a, c = _app([], text=BoxText())
    w = TX1 - TX0 + 1
    ln = a.line("\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8)", w)
    cjk = "\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8)"
    check("CJK uses the Windows font", (ln[0], ln[3]), ("R", BoxText().width(cjk, GDI_PX)))
    long = a.line("LG ULTRAGEAR (NVIDIA High Definition Audio) And More Words Here", w)
    check("long Latin: size 8, whole text kept",
          (long[0], long[2], long[3] > w, long[1].endswith("HERE")), ("S", 8, True, True))
    check("short stays big", a.line("Speakers", w)[:3], ("S", "SPEAKERS", 9))
    check("nothing drawable", a.line("\u2605\u2605", w)[:3], ("S", "?", 9))
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    a, c = _app([], text=Broken())
    check("a failing GDI falls back", (a.line("\u626d\u8072", w)[:3], a.text), (("S", "?", 9), None))
    # key table and hints
    check("the keys", (KEYS, INS_KEYS["INS+F11"], INS_KEYS["INS+F12"], INS_KEYS["INS"], INS_KEYS["INS+ENTER"], 0x7B in KEYS),
          ({0x7C: "F13", 0x7D: "F14"}, "F13", "F14", "F13", "F14", False))
    t = ins_table(KEYS, INS_KEYS)
    check("the table", t, {"INS": "F13", "INS+ENTER": "F14", "INS+F11": "F13", "INS+F12": "F14", "INS+ESC": "QUIT"})
    L = InsLayer(t)
    L.key_down(INS_VK)
    check("INS+F11 / INS+F12 give their names, F12 is swallowed with INS held",
          (L.key_down(0x7A)[:2], L.key_down(0x7B)[:2]), ((True, "F13"), (True, "F14")))
    L.key_up(0x7B); L.key_up(0x7A)
    check("a tap of INS is the spare", L.key_up(INS_VK)[:2], (True, None))
    L.key_down(INS_VK); L.key_down(INS_VK, False)
    check("INS alone: spare output; INS+ENTER: spare input", (InsLayer(t).table["INS"], L.key_down(0x0D)[1]), ("F13", "F14"))
    L2 = InsLayer(t)
    check("without INS, F12 is not taken (it quits)", L2.key_down(0x7B), (False, None, False))
    check("hint", (hint_text(), smooth_width(hint_text(), 7) <= X1 - X0 - 4), ("INS+F11 OUT INS+F12 IN", True))
    # drawing: every kind of screen stays inside the safe area, nothing is cut at the bottom
    shots = previews()
    avail = TX1 - TX0 - 21 - 5
    check("formats fit beside the label", all(smooth_width(fit_format(show_format(fmt_format(r, b)), avail), 7, 0.15) <= avail
                                              for r in (22050, 44100, 96000, 192000) for b in (16, 24, 32)), True)
    check("sample screens", [(sn["state"], [c["mute"] for c in sn["cards"]], [bool(c["note"]) for c in sn["cards"]])
                             for _, sn in shots],
          [("ok", [False, False], [False, False]), ("ok", [True, True], [True, False]), ("ok", [False, False], [False, False])])
    one = shots[0][1]
    extra = [dict(state="wait", hint=False, cards=()), dict(state="failed", hint=True, cards=()),
             dict(state="none", hint=False, cards=()), dict(state="none", hint=True, cards=()), dict(one, hint=True),
             dict(shots[1][1], hint=True), dict(one, cards=(dict(one["cards"][0], vol=-1), dict(one["cards"][1], vol=0))),
             dict(one, cards=(dict(one["cards"][0], vol=100, mute=True), dict(one["cards"][1], fmt="192 KHZ / 32 BIT")))]
    for st in ("one device", "no default"):
        a, c = _app([state_line(*(single if st == "one device" else nodef))])
        a.on_key("F13"); a.on_key("F14")
        extra.append(a.snapshot())
    a, c = _app([state_line(*SET_A)], text=BoxText())
    a.g["out"][0]["name"] = "\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8) \u6e2c\u8a66"
    for d_ in a.g["out"]:
        d_["default"] = d_ is a.g["out"][0]
    a.on_key("F13")
    extra.append(a.snapshot())
    check("CJK card is a raster", extra[-1]["cards"][0]["name"][0], "R")
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], y), True)
                break
    check("cards fit above the footer", CARD_Y[1] + CARD_H <= 76, True)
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
    print("audiodev sim:", "ok" if ok else "FAILED")
    return ok
