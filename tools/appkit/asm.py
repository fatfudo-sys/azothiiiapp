"""Assemble apps_src/<id>/app.py from apps_src/<id>/body.py and the shared parts in tools/appkit/parts.

The store ships one self-contained app.py per app. Apps built with this kit keep their own code in body.py;
drawing, settings, keyboard hook, screen link and main() come from the parts, so a fix there reaches every app.

A body is Python: a module docstring (it becomes the app's docstring), then optional directive lines
    # imports: math, random        extra stdlib modules
    # uses: net                    include parts/net.py (adds urllib.request)
then the app code: KEYS, REPEAT, class App, render(), previews(), sim().   See README.md in this folder.

An app with a pages.json next to its body.py is a host of pages (the carousel). Every page listed there is another
body -- apps_src/<host>/pages/<page>.py, or the body.py of the app of that name -- and is embedded as a function
`_page_<id>()` that runs the page's code and returns its namespace, so that many pages can live in one file.

Usage:  python3 tools/appkit/asm.py [--check] [--boards] ID [ID ...]      (--check: report stale app.py files, write nothing;
        --boards: also every carousel, the main one and the themed ones)
"""
import ast, io, json, os, pprint, re, sys, tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "apps_src")
BASE = ["argparse", "json", "math", "os", "queue", "struct", "subprocess", "sys", "tempfile", "threading", "time", "zlib"]
MAX_LINE = 132

def part(name):
    with open(os.path.join(HERE, "parts", name + ".py"), encoding="utf-8") as f:
        return f.read()

def parse_body(path):
    """A body file -> (docstring, extra imports, parts used, code)."""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    doc = ast.get_docstring(ast.parse(src), clean=False)
    if not doc or not src.startswith('"""'):
        raise SystemExit("%s must start with a module docstring" % path)
    lines = src.split('"""', 2)[2].lstrip("\n").split("\n")
    imports, uses = [], []
    while lines and lines[0].startswith("# "):
        m = re.match(r"# (imports|uses): (.*)", lines[0])
        if not m:
            break
        (imports if m.group(1) == "imports" else uses).extend(x.strip() for x in m.group(2).split(","))
        lines.pop(0)
    return doc, imports, uses, "\n".join(lines).strip("\n") + "\n"

def app_meta(app_id):
    try:
        with open(os.path.join(SRC, app_id, "app.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def host_of(app_id):
    """The app whose body and pages an app is made of: itself, or the "host" named in its app.json (a themed
    carousel is a pages.json of its own on top of the carousel's body)."""
    h = app_meta(app_id).get("host")
    return h if isinstance(h, str) and re.match(r"^[a-z0-9_]+$", h) else app_id

def boards():
    """Every app that is a carousel: the host itself and all the themed ones that use it."""
    out = []
    for d in sorted(os.listdir(SRC)):
        if os.path.isfile(os.path.join(SRC, d, "pages.json")) or host_of(d) != d:
            out.append(d)
    return out

def body_of(app_id):
    """The body an app is assembled from: its own body.py; the host's body.py for a themed carousel ("host" in its
    app.json); or -- for a carousel page published as an app of its own -- the page named by "source" in its
    app.json (e.g. "carousel/pages/rain.py"), so the code lives in one place."""
    own = os.path.join(SRC, app_id, "body.py")
    if os.path.exists(own):
        return own
    host = host_of(app_id)
    if host != app_id:
        return os.path.join(SRC, host, "body.py")
    src = app_meta(app_id).get("source", "")
    if not re.match(r"^[a-z0-9_]+/pages/[a-z0-9_]+\.py$", src):
        raise SystemExit("%s has no body.py and no valid \"source\" in app.json" % app_id)
    return os.path.join(SRC, *src.split("/"))

def page_path(host, page):
    """Where a page's code is: the host's pages folder, the body.py of the app of that name, or -- for a themed
    carousel -- the pages folder of the carousel it is made from."""
    own = os.path.join(SRC, host, "pages", page + ".py")
    if os.path.exists(own):
        return own
    alt = os.path.join(SRC, page, "body.py")
    parent = host_of(host)
    if not os.path.exists(alt) and parent != host:
        shared = os.path.join(SRC, parent, "pages", page + ".py")
        if os.path.exists(shared):
            return shared
    return alt

def page_function(page, code):
    """A page's code as a function returning its namespace. Lines inside a multi-line string are left as they are."""
    inside = set()
    for tok in tokenize.generate_tokens(io.StringIO(code).readline):
        if tok.end[0] > tok.start[0] and tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                                                           tokenize.DEDENT, tokenize.COMMENT, tokenize.ENDMARKER):
            inside.update(range(tok.start[0] + 1, tok.end[0] + 1))
    out = ["def _page_%s():" % re.sub(r"\W", "_", page),
           '    APP = "%s"' % page,
           "    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file"]
    for i, ln in enumerate(code.rstrip("\n").split("\n"), 1):
        out.append(ln if i in inside or not ln.strip() else "    " + ln)
    out.append("    return locals()")
    return "\n".join(out) + "\n"

def pages_block(host):
    """(code defining the embedded pages, their extra imports, the parts they use) for a host app; empty for others."""
    meta_path = os.path.join(SRC, host, "pages.json")
    if not os.path.exists(meta_path):
        return "", [], []
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    out, imports, uses = "", [], []
    for m in meta:
        _, imp, use, code = parse_body(page_path(host, m["id"]))
        imports += imp
        uses += [u for u in use if u not in uses]
        out += "\n" + page_function(m["id"], code)
    out += "\nPAGE_META = [\n" + "".join(
        "    " + pprint.pformat(m, width=124, sort_dicts=False).replace("\n", "\n    ") + ",\n" for m in meta) + "]\n"
    out += "PAGE_FUNCS = {\n" + "".join(
        '    "%s": _page_%s,\n' % (m["id"], re.sub(r"\W", "_", m["id"])) for m in meta) + "}\n"
    return out, imports, uses

def assemble(app_id, body_path=None):
    """The text of app.py for an app, or for any body file checked on its own (body_path)."""
    doc, imports, uses, body = parse_body(body_path or body_of(app_id))
    pages, page_imports, page_uses = ("", [], []) if body_path else pages_block(app_id)
    imports = imports + page_imports
    uses = uses + [u for u in page_uses if u not in uses]
    if "net" in uses:
        imports.append("urllib.request")
    out = '"""' + doc + '"""\n'
    lines = ["import"]
    for mod in sorted(set(BASE + imports)):                   # one import line, wrapped when a host needs many modules
        if len(lines[-1]) + len(mod) + 2 > MAX_LINE:
            lines.append("import")
        lines[-1] += (" " if lines[-1] == "import" else ", ") + mod
    out += "\n".join(lines) + "\n"
    out += "import ctypes, ctypes.wintypes as wt\n\n"
    out += part("head").replace("@APP@", app_id)
    for u in uses:
        out += part(u)
    if pages:
        out += "\n# ---------------------------------------------------------------- the pages\n"
        out += "# Each page is the code of one small app, wrapped in a function so that it has its own namespace.\n" + pages
    out += "\n# ---------------------------------------------------------------- the app\n" + body
    out += part("tail")
    limit = MAX_LINE + (4 if pages else 0)                    # embedded pages are indented one level
    for i, ln in enumerate(out.split("\n"), 1):
        if len(ln) > limit:
            raise SystemExit("%s: assembled line %d is %d characters (max %d): %s" % (app_id, i, len(ln), limit, ln[:60]))
    compile(out, app_id + "/app.py", "exec")
    return out

def main():
    args = sys.argv[1:]
    check = "--check" in args
    ids = [a for a in args if not a.startswith("--")]
    if "--boards" in args:
        ids += boards()
    if not ids:
        raise SystemExit(__doc__)
    stale = 0
    for app_id in ids:
        text = assemble(app_id)
        path = os.path.join(SRC, app_id, "app.py")
        if check:
            try:
                with open(path, encoding="utf-8", newline="") as f:
                    same = f.read().replace("\r\n", "\n") == text
            except OSError:
                same = False
            print("%-12s %s" % (app_id, "up to date" if same else "STALE: run asm.py without --check"))
            stale += not same
        else:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print("assembled %-12s %4d lines" % (app_id, text.count("\n")))
    sys.exit(1 if stale else 0)

if __name__ == "__main__":
    main()
