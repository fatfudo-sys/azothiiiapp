"""Build the store: apps_src/<id>/{app.py,app.json} -> docs/apps/<id>/<version>/app.py + screenshots + docs/catalog.json.

Usage:  python -I tools/build_catalog.py [--only ID ...]
Needs Python 3 (stdlib only). Network apps (stock, news, weather) fetch live data for their screenshots.
The build FAILS if any file that would be published contains a personal string: an e-mail address, a
C:\\Users\\<name> path, or any term listed (one per line) in tools/privacy_terms.local.txt (git-ignored).
"""
import argparse, datetime, hashlib, json, os, re, shutil, struct, subprocess, sys, tempfile, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC, SITE = os.path.join(ROOT, "apps_src"), os.path.join(ROOT, "docs")
LAUNCHER = os.path.join(ROOT, "launcher", "azoth_launcher.py")
W, H, SCALE = 160, 86, 4

def bmp_to_png(src, dst):
    b = open(src, "rb").read()
    off = struct.unpack("<I", b[10:14])[0]
    w, h = struct.unpack("<ii", b[18:26])
    rows = [b[off + y * w * 3: off + (y + 1) * w * 3] for y in range(h)][::-1]
    raw = bytearray()
    for r in rows:
        line = bytearray()
        for x in range(w):
            bb, g, rr = r[x * 3:x * 3 + 3]
            line += bytes((rr, g, bb)) * SCALE
        raw += (b"\x00" + bytes(line)) * SCALE
    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(dst, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w * SCALE, h * SCALE, 8, 2, 0, 0, 0))
                + ch(b"IDAT", zlib.compress(bytes(raw))) + ch(b"IEND", b""))

def png_size(path):
    b = open(path, "rb").read(32)
    return struct.unpack(">II", b[16:24])

def privacy_terms():
    p = os.path.join(ROOT, "tools", "privacy_terms.local.txt")
    terms = [t.strip() for t in open(p, encoding="utf-8").read().splitlines() if t.strip()] if os.path.exists(p) else []
    if not terms:
        print("WARNING: tools/privacy_terms.local.txt is missing/empty: only generic checks are active")
    return terms

GENERIC = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), re.compile(r"[A-Za-z]:\\Users\\(?!\*)[^\\\s\"']+", re.I)]

def scan_text(label, text, terms):
    bad = []
    for t in terms:
        if t.lower() in text.lower():
            bad.append("term from privacy_terms.local.txt")
    for rx in GENERIC:
        m = rx.search(text)
        if m:
            bad.append("matches %s" % rx.pattern[:30])
    if bad:
        raise SystemExit("PRIVACY CHECK FAILED in %s: %s" % (label, "; ".join(sorted(set(bad)))))

def make_shots(app_id, meta, app_py, outdir, extra=()):
    """Run the app's --preview and publish the screenshots it lists (plus `extra` files, copied under their own names)."""
    pv = meta["preview"]
    tmp = tempfile.mkdtemp(prefix="azoth_shots_")
    env = dict(os.environ, AZOTH_DATA=tmp, PYTHONIOENCODING="utf-8")
    try:
        if pv["mode"] == "dir":
            target = os.path.join(tmp, "out"); os.makedirs(target)
        else:
            target = os.path.join(tmp, "shot." + pv["ext"])
        r = subprocess.run([sys.executable, "-I", app_py, "--preview", target], env=env, capture_output=True,
                           text=True, timeout=120)
        if r.returncode != 0:
            raise SystemExit("preview failed for %s:\n%s" % (app_id, (r.stdout + r.stderr)[-800:]))
        files = [os.path.join(target, f) for f in (meta["preview"].get("shots") or sorted(os.listdir(target))[:3])] \
            if pv["mode"] == "dir" else [target]
        names = []
        for i, f in enumerate(files, 1):
            name = "shot%d.png" % i
            dst = os.path.join(outdir, name)
            if f.lower().endswith(".bmp"):
                bmp_to_png(f, dst)
            else:
                shutil.copyfile(f, dst)
            w, h = png_size(dst)
            if (w, h) != (W * SCALE, H * SCALE):
                raise SystemExit("%s: screenshot %s is %dx%d, expected %dx%d" % (app_id, name, w, h, W * SCALE, H * SCALE))
            names.append(name)
        for name in extra:
            shutil.copyfile(os.path.join(target, name), os.path.join(outdir, name))
            if png_size(os.path.join(outdir, name)) != (W * SCALE, H * SCALE):
                raise SystemExit("%s: %s has the wrong size" % (app_id, name))
        return names
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def vkey(v):
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", v))

def prune(folder):
    """Keep the two newest published versions (the current one and the one a cached catalog may still point to)."""
    for old in sorted(os.listdir(folder), key=vkey, reverse=True)[2:]:
        shutil.rmtree(os.path.join(folder, old), ignore_errors=True)

def publish_launcher(terms):
    """Copy the launcher to docs/launcher/<VERSION>/ and return its catalog entry: running launchers update themselves to it."""
    code = open(LAUNCHER, "rb").read().replace(b"\r\n", b"\n")      # published bytes must not depend on git's autocrlf
    text = code.decode("utf-8")
    scan_text("launcher/azoth_launcher.py", text, terms)
    m = re.search(r'^VERSION = "([0-9A-Za-z.\-]{1,24})"', text, re.M)
    if not m:
        raise SystemExit('launcher: no VERSION = "x.y.z" line found')
    ver, sha = m.group(1), hashlib.sha256(code).hexdigest()
    out = os.path.join(SITE, "launcher", ver)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "azoth_launcher.py"), "wb") as f:
        f.write(code)
    prune(os.path.join(SITE, "launcher"))
    print("launcher  v%s  sha256 %s" % (ver, sha[:12]))
    return {"version": ver, "file": "launcher/%s/azoth_launcher.py" % ver, "sha256": sha, "size": len(code)}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="build only these app ids (catalog keeps the others from the old catalog)")
    ap.add_argument("--no-apps", action="store_true", help="build no app at all: only republish the launcher")
    a = ap.parse_args()
    terms = privacy_terms()
    cat_path = os.path.join(SITE, "catalog.json")
    old = {x["id"]: x for x in json.load(open(cat_path, encoding="utf-8"))["apps"]} if os.path.exists(cat_path) else {}
    apps = {}
    ids = sorted(d for d in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, d, "app.json")))
    for app_id in ids:
        if a.no_apps or (a.only and app_id not in a.only):
            if app_id in old: apps[app_id] = old[app_id]
            continue
        d = os.path.join(SRC, app_id)
        meta = json.load(open(os.path.join(d, "app.json"), encoding="utf-8"))
        assert meta["id"] == app_id, "id mismatch in " + d
        code = open(os.path.join(d, "app.py"), "rb").read().replace(b"\r\n", b"\n")   # same bytes whatever git's autocrlf
        scan_text(app_id + "/app.py", code.decode("utf-8"), terms)
        scan_text(app_id + "/app.json", json.dumps(meta, ensure_ascii=False), terms)
        out = os.path.join(SITE, "apps", app_id, meta["version"])
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "app.py"), "wb") as f:
            f.write(code)
        # an app made of pages (the carousel) lists them in pages.json; each page gets a thumbnail for the store page
        pages = []
        if os.path.exists(os.path.join(d, "pages.json")):
            pages = json.load(open(os.path.join(d, "pages.json"), encoding="utf-8"))
            scan_text(app_id + "/pages.json", json.dumps(pages, ensure_ascii=False), terms)
        shots = make_shots(app_id, meta, os.path.join(d, "app.py"), out, ["page_%s.png" % p["id"] for p in pages])
        prune(os.path.join(SITE, "apps", app_id))
        base = "apps/%s/%s/" % (app_id, meta["version"])
        apps[app_id] = {
            "id": app_id, "name": meta["name"], "category": meta["category"], "tagline": meta["tagline"],
            "intro": meta["intro"], "keys": meta["keys"], "notes": meta.get("notes", {}),
            "version": meta["version"], "network": meta["network"],
            "file": base + "app.py", "sha256": hashlib.sha256(code).hexdigest(), "size": len(code),
            "shots": [base + n for n in shots],
        }
        if meta.get("options"):
            apps[app_id]["options"] = meta["options"]                 # the store shows a settings form for these
        if pages:
            apps[app_id]["pages"] = [dict(p, shot=base + "page_%s.png" % p["id"]) for p in pages]
        print("built %-9s v%s  %d shots  sha256 %s" % (app_id, meta["version"], len(shots), apps[app_id]["sha256"][:12]))
    # an app that is also a page of a carousel says which carousels have it (the store shows a 輪播 tag)
    for a in apps.values():
        a.pop("in_boards", None)
    for a in apps.values():
        for pg in a.get("pages", []):
            if pg["id"] in apps and pg["id"] != a["id"]:
                apps[pg["id"]].setdefault("in_boards", []).append(a["id"])
    catalog = {"schema": 1, "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "launcher": publish_launcher(terms), "apps": [apps[k] for k in sorted(apps)]}
    text = json.dumps(catalog, ensure_ascii=False, indent=1)
    scan_text("catalog.json", text, terms)
    with open(cat_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    print("catalog.json: %d apps" % len(apps))
    # the store's own files are fetched with a version in the address, so a browser never keeps an old copy
    index = os.path.join(SITE, "index.html")
    if os.path.exists(index):
        html = open(index, encoding="utf-8").read()
        for name in ("store.js", "store.css"):
            v = hashlib.sha256(open(os.path.join(SITE, name), "rb").read()).hexdigest()[:8]
            html = re.sub(r'(%s)(\?v=[0-9a-f]+)?"' % re.escape(name), r'\1?v=%s"' % v, html)
        with open(index, "w", encoding="utf-8", newline="\n") as f:
            f.write(html)

if __name__ == "__main__":
    main()
