"""Assemble and check apps built with the kit, without Windows and without the keyboard.

For every ID: validate app.json, assemble app.py, run `--sim`, render `--preview` (with the network cut off: previews
and checks must not need it), make a contact sheet of the screenshots, and run the real main loop for one frame
against a stand-in for the ROG MCP Service. An app with demo() also has its frames rendered (`--demo`): 8..32 of
them, written as DIR/<id>_demo.png (animated, as the store shows it) and DIR/<id>_demo_sheet.png (all side by side).

A page of a host app (the carousel) is checked on its own, as if it were an app: write it as HOST/PAGE.
It must also fit the host: start with App(persist=False), use only F9-F11, and have no `global` statement.

Usage:  python3 tools/appkit/check.py [--out DIR] ID|HOST/PAGE [...]
        contact sheets are written to DIR/<id>_sheet.png (default: a temp folder, printed at the end)
"""
import json, os, re, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import apng
import asm

CATEGORIES = ("time", "weather", "finance", "system", "focus", "info", "dev", "tools", "games", "pets", "board", "art")
NO_NET = {"http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
          "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}

def png_size(path):
    with open(path, "rb") as f:
        b = f.read(32)
    return struct.unpack(">II", b[16:24]) if b[:8] == b"\x89PNG\r\n\x1a\n" else (0, 0)

def check_meta(app_id, m):
    bad = []
    if m.get("id") != app_id: bad.append("id does not match the folder")
    for k in ("name", "tagline", "intro", "notes"):
        if not (isinstance(m.get(k), dict) and m[k].get("zh") and m[k].get("en")): bad.append(k + " needs zh and en")
    if m.get("category") not in CATEGORIES: bad.append("category must be one of " + ", ".join(CATEGORIES))
    if not re.match(r"^[0-9]+\.[0-9]+\.[0-9]+$", str(m.get("version"))): bad.append("version must be x.y.z")
    if type(m.get("network")) is not bool: bad.append("network must be true or false")
    keys = m.get("keys")
    if not (isinstance(keys, list) and keys and all(isinstance(k, list) and len(k) == 2 for k in keys)):
        bad.append("keys must be a list of [key, description]")
    pv = m.get("preview") or {}
    if pv.get("mode") != "dir" or pv.get("ext") != "png" or len(pv.get("shots") or []) != 3:
        bad.append('preview must be {"mode": "dir", "ext": "png", "shots": [three files]}')
    return bad

def stand_in(out):
    """An executable that behaves like "ROG MCP Service.exe --stdio" for one app run."""
    fake = os.path.join(HERE, "fake_mcp.py")
    if os.name == "nt":
        path = os.path.join(out, "fake_mcp.cmd")
        with open(path, "w") as f:
            f.write('@"%s" -I "%s" %%*\n' % (sys.executable, fake))
    else:
        path = os.path.join(out, "fake_mcp")
        with open(path, "w") as f:
            f.write('#!/bin/sh\nexec "%s" -I "%s" "$@"\n' % (sys.executable, fake))
        os.chmod(path, 0o755)
    return path

PAGE_FIT = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("page", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
a = m.App(persist=False)
s = a.snapshot(); m.render(s)
assert all(0x78 <= k <= 0x7A for k in m.KEYS), "a page may only use F9, F10 and F11"
assert len(m.previews()) == 3, "previews() must return exactly three screens"
if hasattr(m, "attention"):
    assert m.attention(s) in (True, False), "attention() must answer True or False"
    for _, p in m.previews():
        assert m.attention(p) in (True, False), "attention() must work on every snapshot"
a.on_key("F9"); m.render(a.snapshot())
"""

def check_demo(app_id, app, out, env):
    """Render demo() and make the animation and a frame sheet of it. Returns (number of frames, error text)."""
    d = os.path.join(out, app_id + "_demo")
    shutil.rmtree(d, ignore_errors=True)
    r = subprocess.run([sys.executable, "-I", app, "--demo", d], capture_output=True, text=True, timeout=180, env=env)
    if r.returncode != 0:
        return 0, "--demo failed:\n" + (r.stdout + r.stderr)[-1500:]
    names = sorted(os.listdir(d), key=lambda n: (len(n), n)) if os.path.isdir(d) else []
    if not 8 <= len(names) <= 32:
        return 0, "demo() must return 8..32 snapshots, got %d" % len(names)
    frames = [apng.read_png(os.path.join(d, n)) for n in names]
    if any(f[:2] != (320, 172) for f in frames):
        return 0, "demo frames are not 320x172"
    apng.write_apng(os.path.join(out, app_id + "_demo.png"), 320, 172, [f[2] for f in frames], 500)
    gap, rows = b"\x40\x40\x40" * 6, []
    blank = [b"\x40\x40\x40" * 320] * 172
    for i in range(0, len(frames), 4):
        line = [f[2] for f in frames[i:i + 4]]
        line += [blank] * (4 - len(line))
        rows += [gap.join(p[y] for p in line) for y in range(172)] + [b"\x40\x40\x40" * (320 * 4 + 18)] * 6
    import sheet
    sheet.write_png(os.path.join(out, app_id + "_demo_sheet.png"), 320 * 4 + 18, len(rows), rows)
    return len(names), ""

def check(app_id, out):
    host, _, page = app_id.partition("/")
    if page:                                                  # a page of a host app, checked as a stand-alone app
        body = asm.page_path(host, page)
        with open(body, encoding="utf-8") as f:
            if re.search(r"^\s*global\s", f.read(), re.M):
                return "a page must not use `global`: inside the host its code runs in a function"
        text = asm.assemble(page, body_path=body)
        app_id = page
        app = os.path.join(out, page + "_app.py")
        meta = None
    else:
        d = os.path.join(asm.SRC, app_id)
        with open(os.path.join(d, "app.json"), encoding="utf-8") as f:
            meta = json.load(f)
        bad = check_meta(app_id, meta)
        if bad:
            return "app.json: " + "; ".join(bad)
        text = asm.assemble(app_id)
        app = os.path.join(d, "app.py")
    with open(app, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    quiet = dict(os.environ, **NO_NET)
    quiet.pop("AZOTH_DATA", None)
    r = subprocess.run([sys.executable, "-I", app, "--sim"], capture_output=True, text=True, timeout=180, env=quiet)
    if r.returncode != 0:
        return "--sim failed:\n" + (r.stdout + r.stderr)[-1500:]
    shots = os.path.join(out, app_id)
    shutil.rmtree(shots, ignore_errors=True)
    r = subprocess.run([sys.executable, "-I", app, "--preview", shots], capture_output=True, text=True, timeout=180, env=quiet)
    if r.returncode != 0:
        return "--preview failed:\n" + (r.stdout + r.stderr)[-1500:]
    if meta:
        files = [os.path.join(shots, s) for s in meta["preview"]["shots"]]
    else:
        files = sorted(os.path.join(shots, f) for f in os.listdir(shots) if f.endswith(".png"))
        if len(files) != 3:
            return "a page must write exactly three screenshots, found %d" % len(files)
        r = subprocess.run([sys.executable, "-I", "-c", PAGE_FIT, app], capture_output=True, text=True, timeout=120, env=quiet)
        if r.returncode != 0:
            return "does not fit the host:\n" + (r.stdout + r.stderr)[-1200:]
    for p in files:
        if not os.path.exists(p) or png_size(p) != (640, 344):
            return "screenshot %s is missing or not 640x344" % os.path.basename(p)
    import sheet
    sheet.write_sheet(os.path.join(out, app_id + "_sheet.png"), files)
    demo = 0
    if re.search(r"^def demo\(\s*\)\s*(?:->[^\n]*)?:", text, re.M):
        demo, err = check_demo(app_id, app, out, quiet)
        if err:
            return err
    data = tempfile.mkdtemp(prefix="azoth_data_", dir=out)
    log = os.path.join(out, app_id + "_frames.log")
    if os.path.exists(log):
        os.remove(log)
    env = dict(os.environ, AZOTH_DATA=data, ROG_MCP_EXE=stand_in(out), FAKE_MCP_LOG=log)
    try:
        r = subprocess.run([sys.executable, "-I", app, "--selftest", "1"], capture_output=True, text=True, timeout=60,
                           env=env, cwd=data)
        frames = open(log).read().splitlines() if os.path.exists(log) else []
    except subprocess.TimeoutExpired:
        return "--selftest 1 did not finish in 60 s"
    finally:
        shutil.rmtree(data, ignore_errors=True)
    if r.returncode != 0 or not frames or any(not f.endswith(" ok") for f in frames):
        return "--selftest failed (frames: %s):\n%s" % (frames, (r.stdout + r.stderr)[-1500:])
    print("ok   %-12s sim, 3 screenshots, main loop%s%s (%d lines)" % (app_id, "" if meta else ", fits the host",
          ", demo of %d frames" % demo if demo else "", text.count("\n")))
    return ""

def main():
    args = sys.argv[1:]
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1]
        del args[i:i + 2]
    if not args:
        raise SystemExit(__doc__)
    out = os.path.abspath(out or tempfile.mkdtemp(prefix="azoth_check_"))
    os.makedirs(out, exist_ok=True)
    failed = 0
    for app_id in args:
        try:
            err = check(app_id, out)
        except SystemExit as e:
            err = str(e)
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, e)
        if err:
            failed += 1
            print("FAIL %-12s %s" % (app_id, err))
    print("contact sheets: %s%s<id>_sheet.png" % (out, os.sep))
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
