"""ROG AZOTH II ROG devices.

Lists the ASUS / ROG products plugged into this PC by USB (USB vendor ID 0B05), one card per device with an icon
for its kind (keyboard, mouse, audio, other), its name and its VID:PID, or all of them as a list. A device that
appears is marked NEW for a few seconds, one that is unplugged REMOVED. A keyboard with several USB interfaces
counts once. The list is read again every 3 seconds.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next device   INS+ENTER card / list view   INS+LEFT previous device   INS+ESC quit
  Spare keys: F9 next   F10 card / list   F11 previous   F12 quit
The device list comes from Windows (setupapi SetupDiGetClassDevsW / SetupDiEnumDeviceInfo /
SetupDiGetDeviceRegistryPropertyW / SetupDiGetDevicePropertyW, cfgmgr32 CM_Get_Parent / CM_Get_Device_IDW).
Nothing is sent anywhere. Names come from a short table of IDs in the public usb.ids list, else from what the
device or Windows calls it; an unknown model is shown as ASUS DEVICE <PID>.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+LEFT": "F11", "INS+RIGHT": "F9", "INS+BACKSPACE": None}
ASUS_VID = 0x0B05
EVERY_S = 3.0                       # how often the device list is read again
FLASH_S = 8.0                       # how long NEW / REMOVED stay on a card
ACCENT = SYS_RED

# ASUS products whose USB product ID is listed in the public usb.ids database (linux-usb.org, vendor 0b05).
# Only entries named there are used; everything else is named by the device itself or by Windows.
KNOWN = {0x17C2: "ROG SPITFIRE", 0x1743: "XONAR U1", 0x17A0: "XONAR U3", 0x17F5: "XONAR U5",
         0x17C9: "USB-AC53 WI-FI", 0x17D2: "USB-AC56 WI-FI", 0x17EB: "USB-AC55 WI-FI", 0x1817: "USB-AC68 WI-FI",
         0x1784: "USB-N13 WI-FI", 0x179D: "USB-N53 WI-FI", 0x17E8: "USB-N14 WI-FI", 0x18F0: "USB-N10 NANO WI-FI"}
# words that make a name a guess at the device's kind
KIND_WORDS = (("keyboard", ("KEYBOARD", "AZOTH", "FALCHION", "CLAYMORE", "SCOPE", "FLARE", "KEYPAD")),
              ("mouse", ("MOUSE", "GLADIUS", "KERIS", "HARPE", "SPATHA", "CHAKRAM", "PUGIO", "IMPACT", "SICA")),
              ("audio", ("HEADSET", "DELTA", "CETRA", "FUSION", "THETA", "XONAR", "AUDIO", "CLAVIS", "HEADPHONE")))
KIND_ORDER = ("keyboard", "mouse", "audio", "other")
# what Windows calls a device when it knows nothing better: not worth showing as a name
GENERIC = ("USB INPUT DEVICE", "USB COMPOSITE DEVICE", "HID-COMPLIANT", "USB DEVICE", "GENERIC", "UNKNOWN",
           "USB AUDIO DEVICE", "USB MASS STORAGE", "USB SERIAL", "WINUSB", "USB HUB")
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")

def clean(name):
    """A device name in the characters the screen can draw, upper case, at most 40 characters."""
    s = "".join(c if c in ALLOWED else " " for c in str(name).upper())
    return " ".join(s.split())[:40].strip()

def is_generic(name):
    n = clean(name)
    return not n or any(g in n for g in GENERIC)

def vid_pid(text):
    """(vid, pid) from a hardware or instance ID such as USB\\VID_0B05&PID_1A2B&MI_00, or None."""
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", str(text).upper())
    return (int(m.group(1), 16), int(m.group(2), 16)) if m else None

def interface_no(inst):
    m = re.search(r"&MI_([0-9A-F]{2})", str(inst).upper())
    return int(m.group(1), 16) if m else -1

def class_kind(compat):
    """The kind a USB interface class says: boot keyboard / boot mouse (HID class 03, subclass 01, protocol 1/2),
    audio (class 01); None for anything else."""
    for c in compat:
        u = c.upper()
        if "CLASS_03&SUBCLASS_01&PROT_01" in u:
            return "keyboard"
        if "CLASS_03&SUBCLASS_01&PROT_02" in u:
            return "mouse"
        if "CLASS_01" in u:
            return "audio"
    return None

def name_kind(name):
    n = clean(name)
    for kind, words in KIND_WORDS:
        if any(w in n for w in words):
            return kind
    return None

def group_devices(raw):
    """Raw device entries -> one dict per physical ASUS device: key, vid, pid, name, kind; sorted by kind and name.
    A raw entry is dict(inst, parent, hw, compat, desc, friendly, bus): the interfaces of a composite device
    (instance IDs with &MI_xx) are grouped under their parent; without a parent, under VID and PID."""
    groups = {}
    for e in raw:
        ids = vid_pid(e.get("inst", "")) or next((v for v in map(vid_pid, e.get("hw") or ()) if v), None)
        if not ids or ids[0] != ASUS_VID:
            continue
        inst = str(e.get("inst", "")).upper()
        mi = interface_no(inst)
        if mi < 0:
            key = inst
        elif e.get("parent") and vid_pid(e["parent"]) == ids:
            key = str(e["parent"]).upper()
        else:
            key = "USB\\VID_%04X&PID_%04X" % ids
        groups.setdefault(key, (ids, []))[1].append((mi, e))
    out = []
    for key, (ids, members) in groups.items():
        members.sort(key=lambda m: m[0])                       # the composite device itself (-1) first, then MI_00 ...
        name = KNOWN.get(ids[1], "")
        if not name:
            for _, e in members:
                name = next((clean(n) for n in (e.get("bus"), e.get("friendly"), e.get("desc")) if n and not is_generic(n)), "")
                if name:
                    break
        name = name or "ASUS DEVICE %04X" % ids[1]
        kind = name_kind(name) or next((k for k in (class_kind(e.get("compat") or ()) for _, e in members) if k), None)
        out.append(dict(key=key, vid=ids[0], pid=ids[1], name=name, kind=kind or "other"))
    out.sort(key=lambda d: (KIND_ORDER.index(d["kind"]), d["name"], d["key"]))
    return out

# ---------------------------------------------------------------- reading the device list
U32 = ctypes.c_uint32
class GUID(ctypes.Structure):
    _fields_ = [("Data1", U32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_uint8 * 8)]
class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [("cbSize", U32), ("ClassGuid", GUID), ("DevInst", U32), ("Reserved", ctypes.c_size_t)]
class DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", U32)]
DIGCF_PRESENT, DIGCF_ALLCLASSES = 0x2, 0x4
SPDRP_DEVICEDESC, SPDRP_HARDWAREID, SPDRP_COMPATIBLEIDS, SPDRP_FRIENDLYNAME = 0x0, 0x1, 0x2, 0xC
ERROR_NO_MORE_ITEMS, CR_SUCCESS = 259, 0
# DEVPKEY_Device_BusReportedDeviceDesc {540b947e-8b40-45bc-a8a2-6a0b894cbda2}, 4: the product string the device reports
BUS_DESC = (0x540B947E, 0x8B40, 0x45BC, (0xA8, 0xA2, 0x6A, 0x0B, 0x89, 0x4C, 0xBD, 0xA2), 4)

def win_usb_raw():
    """Present devices of the USB enumerator, as raw entries (only those with the ASUS vendor ID are looked at)."""
    sa = ctypes.WinDLL("setupapi", use_last_error=True)
    cm = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    P, VP = ctypes.POINTER, ctypes.c_void_p
    sa.SetupDiGetClassDevsW.argtypes = [VP, ctypes.c_wchar_p, VP, U32]
    sa.SetupDiGetClassDevsW.restype = VP
    sa.SetupDiEnumDeviceInfo.argtypes = [VP, U32, P(SP_DEVINFO_DATA)]
    sa.SetupDiEnumDeviceInfo.restype = ctypes.c_int
    sa.SetupDiGetDeviceInstanceIdW.argtypes = [VP, P(SP_DEVINFO_DATA), ctypes.c_wchar_p, U32, P(U32)]
    sa.SetupDiGetDeviceInstanceIdW.restype = ctypes.c_int
    sa.SetupDiGetDeviceRegistryPropertyW.argtypes = [VP, P(SP_DEVINFO_DATA), U32, P(U32), VP, U32, P(U32)]
    sa.SetupDiGetDeviceRegistryPropertyW.restype = ctypes.c_int
    sa.SetupDiGetDevicePropertyW.argtypes = [VP, P(SP_DEVINFO_DATA), P(DEVPROPKEY), P(U32), VP, U32, P(U32), U32]
    sa.SetupDiGetDevicePropertyW.restype = ctypes.c_int
    sa.SetupDiDestroyDeviceInfoList.argtypes = [VP]
    sa.SetupDiDestroyDeviceInfoList.restype = ctypes.c_int
    cm.CM_Get_Parent.argtypes = [P(U32), U32, U32]
    cm.CM_Get_Parent.restype = U32
    cm.CM_Get_Device_IDW.argtypes = [U32, ctypes.c_wchar_p, U32, U32]
    cm.CM_Get_Device_IDW.restype = U32
    key = DEVPROPKEY(GUID(BUS_DESC[0], BUS_DESC[1], BUS_DESC[2], (ctypes.c_uint8 * 8)(*BUS_DESC[3])), BUS_DESC[4])
    h = sa.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if h is None or h == ctypes.c_void_p(-1).value:                   # INVALID_HANDLE_VALUE
        raise OSError("SetupDiGetClassDevsW failed")
    buf = ctypes.create_string_buffer(4096)
    ids = ctypes.create_unicode_buffer(512)

    def reg(d, code):
        typ, need = U32(), U32()
        if not sa.SetupDiGetDeviceRegistryPropertyW(h, ctypes.byref(d), code, ctypes.byref(typ),
                                                    ctypes.cast(buf, VP), len(buf), ctypes.byref(need)):
            return []
        text = buf.raw[:min(need.value, len(buf))].decode("utf-16-le", "ignore")   # REG_SZ or REG_MULTI_SZ
        return [p for p in text.split("\0") if p]

    out = []
    try:
        for i in range(4096):
            d = SP_DEVINFO_DATA()
            d.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)       # must be set, or every call fails
            if not sa.SetupDiEnumDeviceInfo(h, i, ctypes.byref(d)):
                break                                       # ERROR_NO_MORE_ITEMS (or a failure: stop either way)
            if not sa.SetupDiGetDeviceInstanceIdW(h, ctypes.byref(d), ids, len(ids), None):
                continue
            inst = ids.value
            if "VID_0B05" not in inst.upper():
                continue
            parent = ""
            if "&MI_" in inst.upper():
                p = U32()
                if cm.CM_Get_Parent(ctypes.byref(p), d.DevInst, 0) == CR_SUCCESS and \
                        cm.CM_Get_Device_IDW(p.value, ids, len(ids), 0) == CR_SUCCESS:
                    parent = ids.value
            typ, need, bus = U32(), U32(), ""
            if sa.SetupDiGetDevicePropertyW(h, ctypes.byref(d), ctypes.byref(key), ctypes.byref(typ),
                                            ctypes.cast(buf, VP), len(buf), ctypes.byref(need), 0) and typ.value == 0x12:
                bus = buf.raw[:min(need.value, len(buf))].decode("utf-16-le", "ignore").split("\0")[0]
            out.append(dict(inst=inst, parent=parent, hw=reg(d, SPDRP_HARDWAREID), compat=reg(d, SPDRP_COMPATIBLEIDS),
                            desc=(reg(d, SPDRP_DEVICEDESC) or [""])[0], friendly=(reg(d, SPDRP_FRIENDLYNAME) or [""])[0],
                            bus=bus))
    finally:
        sa.SetupDiDestroyDeviceInfoList(h)
    return out

def sys_usb_raw(root="/sys/bus/usb/devices"):
    """The same raw entries from Linux's USB files (used for checks away from Windows)."""
    def rd(*p):
        try:
            with open(os.path.join(root, *p), encoding="utf-8", errors="ignore") as f:
                return f.read().strip()
        except OSError:
            return ""
    out = []
    names = sorted(os.listdir(root))
    for n in names:
        if ":" in n or not rd(n, "idVendor"):
            continue
        try:
            vid, pid = int(rd(n, "idVendor"), 16), int(rd(n, "idProduct"), 16)
        except ValueError:
            continue
        compat = ["USB\\Class_%s&SubClass_%s&Prot_%s" % (rd(i, "bInterfaceClass").upper(), rd(i, "bInterfaceSubClass").upper(),
                                                         rd(i, "bInterfaceProtocol").upper())
                  for i in names if i.startswith(n + ":")]
        out.append(dict(inst="USB\\VID_%04X&PID_%04X\\%s" % (vid, pid, rd(n, "serial") or n), parent="", hw=[],
                        compat=compat, desc="", friendly="", bus=rd(n, "product")))
    return out

# what the screen shows where neither Windows nor Linux's USB files are there (this happens only in checks)
DEMO_RAW = [dict(inst="USB\\VID_0B05&PID_1A85\\DEMO1", parent="", hw=[], compat=[], desc="USB Composite Device",
                 friendly="", bus="ROG AZOTH II"),
            dict(inst="USB\\VID_0B05&PID_1A85&MI_00\\7&1&0&0000", parent="USB\\VID_0B05&PID_1A85\\DEMO1", hw=[],
                 compat=["USB\\Class_03&SubClass_01&Prot_01"], desc="USB Input Device", friendly="", bus="ROG AZOTH II"),
            dict(inst="USB\\VID_0B05&PID_1ACE\\DEMO2", parent="", hw=[], compat=["USB\\Class_03&SubClass_01&Prot_02"],
                 desc="USB Input Device", friendly="", bus="ROG Harpe Ace")]

def read_usb():
    """(raw entries, source): source is "win", "sys" or "demo". Raises when Windows cannot be asked."""
    if os.name == "nt":
        return win_usb_raw(), "win"
    if os.path.isdir("/sys/bus/usb/devices"):
        return sys_usb_raw(), "sys"
    return [dict(e) for e in DEMO_RAW], "demo"

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, reader=read_usb, now=time.monotonic):
        self.persist, self.reader, self.now = persist, reader, now
        d = {"view": 0}
        self.s = load_settings(d) if persist else d
        self.s["view"] = 1 if self.s["view"] else 0
        self.lock = threading.Lock()
        self.devs, self.gone, self.fresh = [], {}, {}        # gone: key -> (device, until); fresh: key -> until
        self.read, self.err, self.source = False, False, ""
        self.sel_key = None
        self.hint_until = now() + 8
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self): pass
    def _run(self):
        while True:
            self.tick()
            time.sleep(EVERY_S)
    def tick(self):
        try:
            raw, source = self.reader()
            devs = group_devices(raw)
        except Exception:
            with self.lock:
                self.err = True
            return
        t = self.now()
        with self.lock:
            old = {d["key"]: d for d in self.devs}
            new = {d["key"] for d in devs}
            if self.read:                                      # the first reading is not news
                for d in devs:
                    if d["key"] not in old:
                        self.fresh[d["key"]] = t + FLASH_S
                        self.gone.pop(d["key"], None)
                        self.sel_key = d["key"]                # show what was just plugged in
                for k, d in old.items():
                    if k not in new:
                        self.gone[k] = (d, t + FLASH_S)
            self.devs, self.read, self.err, self.source = devs, True, False, source
    def items(self, t):
        """The cards: devices present, then the ones just unplugged; each with its NEW / REMOVED tag."""
        for k in [k for k, (d, until) in self.gone.items() if until <= t]:
            del self.gone[k]
        for k in [k for k, until in self.fresh.items() if until <= t]:
            del self.fresh[k]
        out = [dict(d, tag="NEW" if d["key"] in self.fresh else "") for d in self.devs]
        out += [dict(d, tag="REMOVED") for d, _ in self.gone.values()]
        return out
    def _index(self, items):
        keys = [d["key"] for d in items]
        return keys.index(self.sel_key) if self.sel_key in keys else 0
    def on_key(self, key):
        with self.lock:
            items = self.items(self.now())
            if key in ("F9", "F11") and items:
                i = (self._index(items) + (1 if key == "F9" else -1)) % len(items)
                self.sel_key = items[i]["key"]
            elif key == "F10":
                self.s["view"] ^= 1
                if self.persist:
                    save_settings(self.s)
        self.hint_until = self.now() + 5
    def snapshot(self):
        t = self.now()
        with self.lock:
            items = self.items(t)
            sel = self._index(items)
            count = len(self.devs)
            read, err, demo = self.read, self.err, self.source == "demo"
        rows = tuple((d["name"], "%04X:%04X" % (d["vid"], d["pid"]), d["kind"], d["tag"]) for d in items)
        return dict(view=self.s["view"], sel=sel, count=count, items=rows, read=read, err=err, demo=demo,
                    hint=t < self.hint_until)

# ---------------------------------------------------------------- drawing
KIND_COL = {"keyboard": SYS_RED, "mouse": SYS_ORANGE, "audio": SYS_PURPLE, "other": SYS_TEAL}
KIND_TEXT = {"keyboard": "KEYBOARD", "mouse": "MOUSE", "audio": "AUDIO", "other": "USB DEVICE"}

def dim(c):
    return tuple(v // 5 for v in c)

def icon(cv, kind, cx, cy, c):
    """A small generic picture of the kind of device, about 22 px wide, centred on (cx, cy)."""
    if kind == "keyboard":
        cv.rrect(cx - 11, cy - 7, 22, 14, 3, c)
        for row, (n, x0) in enumerate(((5, cx - 9), (5, cx - 8), (4, cx - 7))):
            for k in range(n):
                cv.rect(x0 + k * 4, cy - 5 + row * 3, 2, 2, BLACK)
        cv.rect(cx - 5, cy + 4, 10, 1, BLACK)
    elif kind == "mouse":
        cv.rrect(cx - 7, cy - 10, 14, 20, 7, c)
        cv.rect(cx, cy - 10, 1, 7, BLACK)
        cv.rrect(cx - 1, cy - 7, 3, 4, 1.5, BLACK)
    elif kind == "audio":
        cv.ring(cx, cy + 1, 8, 2.2, c, 0.5, 180)
        cv.rrect(cx - 10, cy, 5, 9, 2, c)
        cv.rrect(cx + 5, cy, 5, 9, 2, c)
    else:                                                       # a USB plug
        cv.rrect(cx - 6, cy - 2, 12, 12, 2, c)
        cv.rrect(cx - 4, cy - 9, 8, 7, 1, c)
        cv.rect(cx - 2, cy - 7, 1, 2, BLACK)
        cv.rect(cx + 1, cy - 7, 1, 2, BLACK)

def name_lines(name, width):
    """(size, lines) to draw a device name in `width` px: one line at 10 or 8, else two lines at 8."""
    for size in (10, 8):
        if smooth_width(name, size) <= width:
            return size, [name]
    lines, cur = [], ""
    for word in name.split():
        trial = (cur + " " + word).strip()
        if smooth_width(trial, 8) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    lines.append(cur)
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])]
    if smooth_width(lines[-1], 8) > width:
        t = lines[-1]
        while t and smooth_width(t + "..", 8) > width:
            t = t[:-1]
        lines[-1] = t.rstrip() + ".."
    if smooth_width(lines[0], 8) > width:
        t = lines[0]
        while t and smooth_width(t, 8) > width:
            t = t[:-1]
        lines[0] = t
    return 8, lines

def fit_text(s, width, size):
    while s and smooth_width(s, size) > width:
        s = s[:-1]
    return s

def pill(cv, text, xr, y, colour):
    w = int(smooth_width(text, 7)) + 7
    cv.rrect(xr - w, y, w, 11, 5.5, colour)
    draw_smooth(cv, text, xr - w + 4, y + 2, 7, BLACK, 0.17)

def render(s):
    cv = Canvas()
    n, items = s["count"], s["items"]
    title = "%d ROG DEVICE%s" % (n, "" if n == 1 else "S") if s["read"] else "ROG DEVICES"
    right = ("DEMO" if s["demo"] else "") if not items else "%d/%d" % (s["sel"] + 1, len(items))
    header(cv, title, ACCENT, right)
    if not s["read"]:
        csmooth(cv, "--" if s["err"] else "LOOKING", 36, 9, LABEL2 if s["err"] else LABEL, 0.16)
        if s["err"]:
            csmooth(cv, "CANNOT READ DEVICES", 52, 7, GRAY1)
        return cv
    if not items:
        icon(cv, "other", CX, 30, GRAY3)
        csmooth(cv, "NO ROG DEVICES", 46, 9, LABEL, 0.16)
        csmooth(cv, "PLUG ONE IN BY USB", 60, 7, LABEL2)
        if s["hint"]:
            footer(cv, "INS+ESC QUIT")
        return cv
    if s["view"] == 0:
        name, ids, kind, tag = items[s["sel"]]
        gone = tag == "REMOVED"
        col = GRAY2 if gone else KIND_COL[kind]
        cv.rrect(L, 14, R - L + 1, 59, 6, GRAY6)
        cv.dot(L + 17, 43, 14, dim(col))
        icon(cv, kind, L + 17, 43, col)
        tx = L + 37
        size, lines = name_lines(name, R - 3 - tx)
        y = 38 - (len(lines) * (size + 4)) // 2
        for ln in lines:
            draw_smooth(cv, ln, tx, y, size, GRAY1 if gone else LABEL, 0.16)
            y += size + 4
        draw_smooth(cv, ids, tx, 52, 7, LABEL2)
        if tag:                                                 # the news replaces the kind for a few seconds
            pill(cv, tag, tx - 3 + int(smooth_width(tag, 7)) + 7, 60, SYS_GREEN if tag == "NEW" else SYS_RED)
        else:
            draw_smooth(cv, KIND_TEXT[kind], tx, 62, 7, GRAY2)
        if s["hint"]:
            footer(cv, "%s NEXT  %s LIST" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
        elif len(items) > 1:                                    # where this card is among the others
            k = min(len(items), 12)
            first = max(0, min(s["sel"] - k // 2, len(items) - k))
            x0 = CX - (k - 1) * 4
            for i in range(k):
                on = first + i == s["sel"]
                cv.dot(x0 + i * 8, 80, 2.2 if on else 1.6, LABEL if on else GRAY3)
        return cv
    rows = 5 if not s["hint"] else 4
    first = max(0, min(s["sel"] - rows // 2, len(items) - rows))
    for i, (name, ids, kind, tag) in enumerate(items[first:first + rows]):
        y = 14 + i * 12
        idx = first + i
        if idx == s["sel"]:
            cv.rrect(L - 1, y - 1, R - L + 3, 12, 4, GRAY5)
        gone = tag == "REMOVED"
        cv.dot(L + 4, y + 5, 2.5, GRAY2 if gone else KIND_COL[kind])
        rw = smooth_width(ids[5:], 7)
        draw_smooth(cv, fit_text(name, R - L - 18 - rw, 8), L + 10, y + 1, 8,
                    GRAY2 if gone else SYS_GREEN if tag == "NEW" else LABEL, 0.15)
        rsmooth(cv, "GONE" if gone else ids[5:], R - 1, y + 2, 7, SYS_RED if gone else LABEL2)
    if s["hint"]:
        footer(cv, "%s NEXT  %s CARDS" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    return cv

# ---------------------------------------------------------------- previews and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE = DEMO_RAW + [
    dict(inst="USB\\VID_0B05&PID_1A52&MI_00\\8&2&0&0000", parent="USB\\VID_0B05&PID_1A52\\ABC", hw=[],
         compat=["USB\\Class_01&SubClass_01&Prot_00"], desc="USB Audio Device", friendly="", bus="ROG Delta S"),
    dict(inst="USB\\VID_0B05&PID_1A52\\ABC", parent="", hw=[], compat=[], desc="USB Composite Device", friendly="",
         bus=""),
    dict(inst="USB\\VID_0B05&PID_19AF\\5&3", parent="", hw=[], compat=["USB\\Class_FF&SubClass_00&Prot_00"],
         desc="USB Input Device", friendly="", bus="")]

def _demo(raw, view=0, sel=0, later=None, hint=False):
    c = Clock()
    feed = [raw] + ([later] if later is not None else [])
    a = App(persist=False, reader=lambda: (feed.pop(0) if len(feed) > 1 else feed[0], "win"), now=c)
    a.tick()
    if later is not None:
        c.t += 3; a.tick()
    a.s["view"] = view
    items = a.items(c.t)
    if items and not later:
        a.sel_key = items[sel % len(items)]["key"]
    if not hint:
        a.hint_until = 0
    return a

def previews():
    one = _demo(SAMPLE).snapshot()
    two = _demo(SAMPLE, view=1, sel=1).snapshot()
    plugged = SAMPLE + [dict(inst="USB\\VID_0B05&PID_1B2C\\X9", parent="", hw=[], compat=["USB\\Class_03&SubClass_01&Prot_02"],
                             desc="USB Input Device", friendly="", bus="ROG Keris II Ace")]
    three = _demo(SAMPLE, later=plugged).snapshot()
    return [("1_card.png", one), ("2_list.png", two), ("3_new.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("SP_DEVINFO_DATA size", ctypes.sizeof(SP_DEVINFO_DATA), 32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    check("DEVPROPKEY size", ctypes.sizeof(DEVPROPKEY), 20)
    check("vid/pid", vid_pid("USB\\VID_0b05&PID_1a2b&REV_0100"), (0x0B05, 0x1A2B))
    check("no ids", vid_pid("HID\\Something"), None)
    check("interface", (interface_no("USB\\VID_0B05&PID_1A2B&MI_02\\7&X"), interface_no("USB\\VID_0B05&PID_1A2B\\S")), (2, -1))
    check("clean", clean("ROG® Azoth II (Wireless) – 2.4GHz"), "ROG AZOTH II (WIRELESS) 2.4GHZ")
    check("generic", (is_generic("USB Input Device"), is_generic("HID-compliant mouse"), is_generic("ROG Harpe")),
          (True, True, False))
    d = group_devices(SAMPLE)
    check("grouped: interfaces count once", [(x["name"], x["kind"], "%04X" % x["pid"]) for x in d],
          [("ROG AZOTH II", "keyboard", "1A85"), ("ROG HARPE ACE", "mouse", "1ACE"), ("ROG DELTA S", "audio", "1A52"),
           ("ASUS DEVICE 19AF", "other", "19AF")])
    other = group_devices([dict(inst="USB\\VID_046D&PID_C52B\\1", hw=[], compat=[], bus="Unifying")])
    check("other vendors are left out", other, [])
    known = group_devices([dict(inst="USB\\VID_0B05&PID_17F5\\1", hw=[], compat=[], bus="", desc="USB Audio Device")])
    check("known pid table", (known[0]["name"], known[0]["kind"]), ("XONAR U5", "audio"))
    noparent = group_devices([dict(inst="USB\\VID_0B05&PID_1111&MI_00\\7&A&0&0000", parent="", hw=[],
                                   compat=["USB\\Class_03&SubClass_01&Prot_02"], bus=""),
                              dict(inst="USB\\VID_0B05&PID_1111&MI_01\\7&A&0&0001", parent="", hw=[], compat=[], bus="")])
    check("interfaces without a parent group by vid/pid", [(x["name"], x["kind"]) for x in noparent],
          [("ASUS DEVICE 1111", "mouse")])
    by_hw = group_devices([dict(inst="USB\\ODD\\1", hw=["USB\\VID_0B05&PID_2222&REV_0001"], compat=[], bus="ROG Strix Scope")])
    check("vid/pid from the hardware id", (by_hw[0]["pid"], by_hw[0]["kind"]), (0x2222, "keyboard"))
    # NEW and REMOVED, and the selection following a new device
    c = Clock()
    feed = [SAMPLE]
    a = App(persist=False, reader=lambda: (feed[0], "win"), now=c)
    check("before the first reading", (a.snapshot()["read"], a.snapshot()["items"]), (False, ()))
    a.tick()
    s = a.snapshot()
    check("first reading has no NEW", (s["count"], [r[3] for r in s["items"]]), (4, ["", "", "", ""]))
    a.on_key("F9"); a.on_key("F9")
    check("next", a.snapshot()["sel"], 2)
    a.on_key("F11")
    check("previous", a.snapshot()["sel"], 1)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    check("wraps around", a.snapshot()["sel"], 0)
    feed[0] = SAMPLE[2:]                                     # the keyboard is unplugged
    c.t += 3; a.tick()
    s = a.snapshot()
    check("removed shows at the end", (s["count"], s["items"][-1][0], s["items"][-1][3]), (3, "ROG AZOTH II", "REMOVED"))
    render(s)
    c.t += FLASH_S
    check("removed goes away", len(a.snapshot()["items"]), 3)
    feed[0] = SAMPLE                                         # plugged in again
    c.t += 3; a.tick()
    s = a.snapshot()
    check("new is marked and selected", (s["items"][s["sel"]][0], s["items"][s["sel"]][3]), ("ROG AZOTH II", "NEW"))
    c.t += FLASH_S
    check("new mark ends", a.snapshot()["items"][0][3], "")
    a.on_key("F10")
    check("list view", a.snapshot()["view"], 1)
    render(a.snapshot())
    def broken():
        raise OSError("no")
    b = App(persist=False, reader=broken, now=c)
    b.tick()
    check("a failed reading keeps going", (b.snapshot()["err"], b.snapshot()["read"]), (True, False))
    render(b.snapshot())
    feed[0] = []
    a.tick()
    a.on_key("F9")
    render(a.snapshot()); render(dict(a.snapshot(), view=0))
    many = [dict(inst="USB\\VID_0B05&PID_%04X\\%d" % (0x1A00 + i, i), hw=[], compat=[], bus="ROG Thing %d" % i)
            for i in range(15)]
    m = _demo(many, sel=14)
    render(m.snapshot()); render(dict(m.snapshot(), view=1)); render(dict(m.snapshot(), hint=True))
    check("long name fits", all(smooth_width(ln, sz) <= 76 for sz, lns in
                                [name_lines("ROG STRIX SCOPE II 96 WIRELESS GAMING KEYBOARD EDITION", 76)] for ln in lns), True)
    if os.name == "nt":                                      # on Windows: one real reading must work
        raw, src = read_usb()
        check("windows reading", (src, isinstance(raw, list)), ("win", True))
    else:
        raw, src = read_usb()
        check("reading away from Windows", src in ("sys", "demo") and isinstance(raw, list), True)
    for _, sn in previews():
        render(sn)
    print("rogdevices sim:", "ok" if ok else "FAILED")
    return ok
