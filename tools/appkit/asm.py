"""Assemble apps_src/<id>/app.py from apps_src/<id>/body.py and the shared parts in tools/appkit/parts.

The store ships one self-contained app.py per app. Apps built with this kit keep their own code in body.py;
drawing, settings, keyboard hook, screen link and main() come from the parts, so a fix there reaches every app.

A body is Python: a module docstring (it becomes the app's docstring), then optional directive lines
    # imports: math, random        extra stdlib modules
    # uses: net                    include parts/net.py (adds urllib.request)
then the app code: KEYS, REPEAT, class App, render(), previews(), sim().   See README.md in this folder.

Usage:  python3 tools/appkit/asm.py [--check] ID [ID ...]      (--check: report stale app.py files, write nothing)
"""
import ast, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "apps_src")
BASE = ["argparse", "json", "os", "queue", "struct", "subprocess", "sys", "tempfile", "threading", "time", "zlib"]
MAX_LINE = 132

def part(name):
    with open(os.path.join(HERE, "parts", name + ".py"), encoding="utf-8") as f:
        return f.read()

def assemble(app_id):
    with open(os.path.join(SRC, app_id, "body.py"), encoding="utf-8") as f:
        src = f.read()
    doc = ast.get_docstring(ast.parse(src), clean=False)
    if not doc or not src.startswith('"""'):
        raise SystemExit("%s: body.py must start with a module docstring" % app_id)
    lines = src.split('"""', 2)[2].lstrip("\n").split("\n")
    imports, uses = [], []
    while lines and lines[0].startswith("# "):
        m = re.match(r"# (imports|uses): (.*)", lines[0])
        if not m:
            break
        (imports if m.group(1) == "imports" else uses).extend(x.strip() for x in m.group(2).split(","))
        lines.pop(0)
    body = "\n".join(lines).strip("\n") + "\n"
    if "net" in uses:
        imports.append("urllib.request")
    out = '"""' + doc + '"""\n'
    out += "import " + ", ".join(sorted(set(BASE + imports))) + "\n"
    out += "import ctypes, ctypes.wintypes as wt\n\n"
    out += part("head").replace("@APP@", app_id)
    for u in uses:
        out += part(u)
    out += "\n# ---------------------------------------------------------------- the app\n" + body
    out += part("tail")
    for i, ln in enumerate(out.split("\n"), 1):
        if len(ln) > MAX_LINE:
            raise SystemExit("%s: assembled line %d is %d characters (max %d): %s" % (app_id, i, len(ln), MAX_LINE, ln[:60]))
    compile(out, app_id + "/app.py", "exec")
    return out

def main():
    args = sys.argv[1:]
    check = "--check" in args
    ids = [a for a in args if not a.startswith("--")]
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
