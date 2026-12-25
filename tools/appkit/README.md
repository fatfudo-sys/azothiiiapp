# App kit

Most apps in this store are built from two pieces: a **body** (`apps_src/<id>/body.py`, the app's own code) and
the **shared parts** in `tools/appkit/parts/` (drawing, settings, keyboard hook, screen link, `main()`).
`asm.py` joins them into the single self-contained `apps_src/<id>/app.py` that the store publishes.

Edit `body.py` (or a part), never `app.py`: it is overwritten the next time the app is assembled.
The eleven original apps (cat, chicken, dino, keys, news, omni, pomodoro, shooter, stock, typing, weather) are
hand-written single files and do not use the kit.

```
python3 tools/appkit/check.py --out /some/folder ID [ID ...]   # assemble + all checks + contact sheet
python3 tools/appkit/asm.py --check ID [ID ...]                # is app.py up to date with body.py and the parts?
python3 -I tools/build_catalog.py --only ID [ID ...]           # publish to docs/ (screenshots, sha256, catalog)
```

`check.py` needs neither Windows nor the keyboard. For each app it validates `app.json`, assembles `app.py`,
runs `--sim`, renders `--preview` **with the network cut off**, writes `<out>/<id>_sheet.png` (the three
screenshots side by side: look at it), and runs the real main loop for one frame against `fake_mcp.py`.
If the app has `demo()` it also renders those frames into `<out>/<id>_demo.png` (animated) and
`<out>/<id>_demo_sheet.png` (side by side).

After changing a part, assemble and check **every** kit app, and raise the `version` in each `app.json`: the bytes
of every `app.py` change, and installed copies only update when the version goes up.

## The screen

- 160x86 pixels, 24-bit colour. Draw only inside the safe area `x = X0..X1` (21..139, 119 px wide); use `L`/`R`
  (23/137) as text margins. The strips beside it stay black.
- About 1.8 frames per second, because sending a frame blocks for ~0.55 s. Nothing can animate smoothly:
  design for glances. Games must be turn-based or step-timed.
- Keys only. The store starts apps **without arguments**, so every setting is changed with keys inside the app
  and saved.
- Text: **upper-case letters, digits and** `: - + . / % , ' ! ? $ = < > ( ) # & _ °  ▲ ▼` only (other characters
  are skipped), in a smooth rounded typeface at any size (see "The look"). About 17 characters fit between `L`
  and `R` at size 8. The older 5x7 pixel font (`draw_text`, 19 characters a line) and 3x5 digits (`draw_big`)
  still exist.
- Prefer a black background and a few strong colours. Anything shown for hours should not be a bright static
  block (the panel may be OLED).

## The look

Pages share one visual language, in the spirit of a smartwatch face: calm, round, a few strong colours on black.
`python3 tools/appkit/gallery.py OUT_DIR` draws the typeface, colours and shapes; `apps_src/clock/body.py`,
`apps_src/weathernow/body.py` and `apps_src/sysmon/body.py` are the reference pages.

- **Background** black. No boxes around the whole screen, no separator lines: group things with space or with a
  rounded card (`cv.rrect(x, y, w, h, 5, GRAY6)`).
- **Type**: the smooth rounded typeface for everything (`draw_smooth`, `csmooth`, `rsmooth`). Sizes are the height
  of capitals in pixels: 7 for captions and hints, 8 for labels and list text, 9-12 for values in rows, 16-32 for
  the one big number of the page. Weight 0.15 normally, 0.17 for titles and big numbers, never below size 7.
  `fit_size(text, width, sizes)` picks the largest size that fits. The old pixel font (`draw_text`) is only for
  dense tables where 19 characters must fit a line.
- **Colours**: text is `LABEL` (white), secondary text `LABEL2`, faint text and disabled things `GRAY2`; fills go
  from `GRAY3` to `GRAY6` (darkest, for cards and tracks). Each page has **one accent** from the system colours
  (`SYS_RED`, `SYS_ORANGE`, `SYS_YELLOW`, `SYS_GREEN`, `SYS_MINT`, `SYS_TEAL`, `SYS_CYAN`, `SYS_BLUE`, `SYS_INDIGO`,
  `SYS_PURPLE`, `SYS_PINK`) for its title and its main element. Meaning beats decoration: green = good / up,
  red = bad / down / alarm, orange = warning. A "track" behind a ring or bar is the colour divided by five
  (`tuple(v // 5 for v in colour)`) or `GRAY5`.
- **Layout**: `header(cv, "TITLE", accent, "right text")` on the top line (y 2-9), the content between y 13 and 74,
  `footer(cv, "F9 NEXT  F10 MODE")` for the key hint or a caption (y 77-83). While the hint shows it replaces a
  caption, never the content.
- **Shapes**: progress is a capsule (`bar(cv, x, y, w, h, fraction, colour)`) or a ring
  (`cv.ring(cx, cy, radius, thickness, colour, fraction)`, drawn over the same ring in the track colour);
  rounded rectangles for cards and buttons (`cv.rrect`), outlines for the selected item (`cv.rframe`), circles
  (`cv.dot`), charts as smooth lines (`cv.polyline(points, 1.5, colour)`). Corner radius 4-6 for cards.
- **Alerts** (a timer that ended): fill the safe area with the accent (`cv.rrect(X0, 0, X1 - X0 + 1, H, 8, accent)`)
  and draw the text in black.
- Games and pets may keep pixel sprites (`cv.sprite`) for their characters, with the numbers and labels in the
  smooth typeface.
- Everything stays inside x 21..139, and a snapshot must still change at most once a second: the smooth shapes
  are computed per pixel, so draw what is needed, not decoration.

## The body

```python
"""ROG AZOTH II <name>.

What it shows, in two or three plain sentences.
Keys (only these are swallowed, normal typing is untouched):
  F9 ...   F10 ...   F11 ...   F12 quit
Where the data comes from, if any.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, random          <- optional: extra stdlib modules, comma separated
# uses: net                          <- optional: adds http_json() and Poller (also viz, image; comma separated)
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}      # virtual-key code -> name queued for on_key()
REPEAT = ()                                         # key codes that may auto-repeat while held

class App:
    def __init__(self, ..., persist=True): ...      # must work with no arguments; no network, no Windows calls
    def start(self): ...                            # start background threads here (live mode only)
    def stop(self): ...                             # called on exit
    def on_key(self, key): ...                      # called on the main loop, never from the hook
    def snapshot(self): ...                         # -> dict: everything render() needs

def render(s): ...                                  # snapshot -> Canvas (pure: no clocks, no I/O)
def previews(): ...                                 # -> exactly 3 (file name, snapshot) pairs
def demo(): ...                                     # optional -> 8..32 snapshots: the store's animation
def sim(): ...                                      # logic checks; prints "<id> sim: ok", returns True/False
```

How it runs: `main()` (in `parts/tail.py`) creates `App()`, calls `start()`, then loops: hand queued keys to
`on_key`, take `snapshot()`, and **send a frame only when the snapshot differs from the last one sent**.
So a snapshot must be cheap, plain data (dicts, lists, numbers, strings), and must only change when the picture
should: round times to the second or minute you display, round percentages to whole numbers.

Rules that keep an app checkable and safe:

- **No Windows-only call at import time or in `__init__`.** `ctypes.windll` / `ctypes.WinDLL` / `winreg` /
  `winsound` do not exist elsewhere: reach them inside functions and catch `AttributeError`/`ImportError`/`OSError`,
  so `--preview`, `--sim` and `--selftest` run on any system. Away from Windows, show `--` instead of crashing.
- **Inject what varies**: take the clock (`now=time.time`, `today=datetime.date.today`, ...), the random generator
  and any reader of system values as constructor arguments, so `previews()` and `sim()` are deterministic.
- **`persist=False`** must make the app neither read nor write its save file (previews and checks use it).
- `previews()` builds its three snapshots from fixed sample data. No network, no real clock, no beeps.
  Pick three states that show what the app does (not three near-identical screens).
- `sim()` exercises the logic through the same functions the app uses: parsing with a trimmed real answer,
  key handling through `on_key`, edge cases (wrap-around, empty data, errors), and calls `render()` on every
  kind of snapshot including waiting/error states. Use a local `check(name, got, want)` helper like the existing apps.
- Lines are at most 132 characters. Standard library only. Comments say why, in English.

### The store's animation: `demo()`

The store shows every app moving. An app may define `demo()`, with **no parameters**, returning a list of **8..32
snapshots** (the same kind `render()` takes). They play in a loop at 2 frames per second, like the real screen, so 16
snapshots are 8 seconds. (A helper of yours that happens to be called `demo` but takes arguments is ignored.)

- Tell a small story: the normal page, something happening, the result, the other pages. Every frame should differ
  from the one before in a way you can see.
- The same rules as `previews()`: fixed sample data, `persist=False`, no network, no real clock, no random numbers
  that are not seeded. Running it twice must give the same pictures.
- Animated looks take the time from the snapshot (`t`), because `render()` has no clock. Live, keep `t` at whole
  seconds (`t = int(now)`), since a snapshot must not change more often than once a second.

```python
def demo():
    a = App(now=lambda: 0.0, persist=False)
    frames = []
    for i in range(16):
        if i == 8:
            a.on_key("F9")                                # half way through, show the other page
        frames.append(dict(a.snapshot(), t=i * 0.5))
    return frames
```

`app.py --demo DIR` writes the frames as `demo_00.png ...` (320x172), and nothing for an app without `demo()`.
`build_catalog.py` turns them into `docs/apps/<id>/<version>/demo.png`, an animated PNG, and puts its path in the
catalog entry as `"demo"`. An app without `demo()` gets one made from its three preview screenshots (1.5 s each).
`python3 -I tools/build_catalog.py --demos-only [--only ID ...]` (re)makes `demo.png` and the collections for apps
that are already published, without touching their `app.py`, version or sha256.

### Collections

`tools/collections.json` holds the themed lists of the store: `[{"id", "name": {"zh", "en"}, "tagline":
{"zh", "en"}, "apps": [ids]}]`. The catalog gets them as `"collections"`; ids that are not in the catalog are left
out, so an app may be listed before it is published. Keep the names and taglines neutral.

### Keys

- F9, F10, F11 are the app's keys; **F12 quits** and Ctrl+Alt+Q quits too (both handled by the kit).
- `QUIT_KEY = False` leaves F12 to other programs (Steam screenshot, browser dev tools). Quit is then INS+Esc,
  Ctrl+Alt+Q or the store's stop button. Use it with chord-only key names (`F13`...) so F9-F11 pass through too.
  Use fewer keys when the app needs fewer. Typical: F9 = next view/page, F10/F11 = next/previous or +/-.
- Only keys listed in `KEYS` are swallowed; everything else still reaches other programs. While Ctrl or Alt is
  held nothing is swallowed.
- A game may list letters, digits, arrows (0x25 left, 0x26 up, 0x27 right, 0x28 down), Enter (0x0D), Backspace
  (0x08), Space (0x20). Swallowing letters blocks typing elsewhere: offer F10 = pause that calls
  `typing_paused.set()` (only function keys are swallowed while it is set) and `typing_paused.clear()` to resume,
  as `apps_src/wordlock/body.py` does. Clear it in `stop()`.
- Show a one-line key hint for a few seconds after start and after each key press (`hint_until` pattern in the
  existing bodies), then give the space back to content.
- To observe every key press without swallowing it, define `def watch_key(vk): ...` at module level. It runs
  inside the hook: do nothing but count or `queue.put`.

### INS: the main way to control an app

INS works like a modifier: **only while INS is held** are the keys after it taken, so the app never gets in the way
of typing. The kit turns each INS chord into a key name the app already handles, so `on_key` does not change.

- A tap of INS on its own is `"INS"`; INS held + another key is `"INS+" + name`: `LEFT UP RIGHT DOWN ENTER SPACE
  BACKSPACE ESC DEL TAB`, digits `0`-`9` (main row and number pad) and letters `A`-`Z`.
- Defaults when the app says nothing: INS = F9, INS+ENTER = F10, INS+BACKSPACE = F11, INS+1/2/3 = F9/F10/F11,
  INS+arrows = the arrow keys, INS+ESC = quit. A default naming a key the app does not have is dropped.
- Map chords to fit the app with a module-level dict; `None` removes a default:

  ```python
  INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+BACKSPACE": None}
  ```

  Every value must be a name in `KEYS` (or `"QUIT"`); `--sim` checks this in every app.
- `INS+F11` and `INS+F12` are chords only for an app whose `INS_KEYS` names them (`apps_src/audiodev`); for every other app
  INS+F12 is not taken and F12 quits as always. An app using them needs chord-only key names (`F13`, `F14`) in `KEYS`.
- INS chords work whether or not `typing_paused` is set, and auto-repeat only for keys in `REPEAT`.
  Ctrl, Shift or Alt + INS (copy, paste) are never taken. F9-F12 keep working as spare keys.
- Key hints on screen name INS first, e.g. `INS NEXT  INS+> PAGE`. `app.json` `keys` lists the INS chords first and
  the F keys after them as spares (備用).

### Helpers available to the body (from `parts/head.py`)

- `Canvas()`: `pset(x, y, c)`, `rect(x, y, w, h, c)`, `frame(x, y, w, h, c)`, `line(x0, y0, x1, y1, c)`,
  `disc(cx, cy, r, c)`, `sprite(rows, x, y, ink, sc=1)` (rows of characters, `ink` maps a character to a colour).
- Smooth text: `draw_smooth(cv, s, x, y, size, color, weight=0.15)`, `csmooth(cv, s, y, size, color, weight, cx)`
  centred on `cx`, `rsmooth(cv, s, xr, y, size, color, weight)` right-aligned, `smooth_width(s, size, weight)`,
  `fit_size(s, max_width, sizes, weight)`; `header(cv, title, color, right)`, `footer(cv, s)`, `wrap_text(s, cols)`.
- Smooth shapes on the canvas: `cv.rrect(x, y, w, h, r, c)`, `cv.rframe(x, y, w, h, r, c, t)`, `cv.dot(cx, cy, r, c)`,
  `cv.polyline(points, thickness, c)`, `cv.ring(cx, cy, r, thickness, c, frac, start)`, `cv.blend(x, y, c, a)`;
  `bar(cv, x, y, w, h, frac, color, track)`. All take an optional opacity `a`.
- Pixel text (older): `draw_text(cv, s, x, y, sc, color)`, `ctext(cv, s, y, sc, color)` centred,
  `rtext(cv, s, xr, y, sc, color)` right-aligned, `text_width(s, sc)`.
- Big digits: `draw_big(cv, s, x, y, sc, color)`, `big_width(s, sc)`; `s` may contain digits and `: . -`.
- Constants: `W, H, X0, X1, CX, L, R`, `APP` (the id), the colours listed in "The look" (and the older
  `WHITE GRAY DIM BLACK RED GREEN CYAN AMBER`).
- `load_settings(defaults)` / `save_settings(d)`: one JSON file in the folder the store gives the app
  (`AZOTH_DATA`). A saved value is used only if it has the same type as its default; validate ranges yourself.
- `beep((frequency, ms), ...)`: plays on the PC without blocking; silent where `winsound` is missing.
- With `# uses: net`: `http_json(url)` and `Poller(fetch, every_seconds)` with `start()`, `poke()` and
  `get() -> (data, fetched_at, error_name, version)`. A failed fetch keeps the old data and backs off.

### Images

With `# uses: image` (`parts/image.py`):

- `load_image(src, w, h, fit="fill")` -> `h` rows of `w` `(r, g, b)`, or `None`; never raises. `src` is a file's path or
  its bytes; `fit` is `"fill"` (crop to fill) or `"fit"` (all of it, black bars). `load_frame(...)` is the same as
  bytes in the canvas's order (blue, green, red), ready to copy into `cv.px` row by row.
- On Windows GDI+ reads it (JPEG of any kind, PNG, GIF, BMP, TIFF) and scales it with bicubic filtering. Elsewhere,
  or when GDI+ fails, the standard library reads PNG (not interlaced), BMP (24/32 bits) and baseline JPEG
  (progressive JPEG gives `None`). A large JPEG is decoded at 1/8, 1/4 or 1/2 size (only as many pixels as `w x h`
  needs), so a 1280x720 webcam frame takes about 0.1 s. Both paths turn photos upright by their EXIF orientation.
- `read_exif(first_bytes)` -> `{"orientation": 1-8, "date": "YYYY:MM:DD HH:MM:SS"}` (keys only when found) from the
  start of a JPEG or PNG file (64 KB is enough), without decoding the picture.
- Decoding is slow-ish pure Python away from Windows: call it from a background thread and keep the scaled frame,
  not the file. Parts have no `sim()`: test pictures (PNG/BMP built in code, a small JPEG as base64) in the app's.

### Chinese text (`# uses: cjk`, `# imports: base64`)

`parts/cjk.py`: `words = Words(text)` then `words(zh, en, px)` gives an item that `cjk_draw(cv, item, x, y, color, align)`
draws; `cjk_wrap(s, cols)` splits a line. Running on Windows the text comes from the system font (`text=None`). For
previews and demo the body keeps an empty `CJK_GLYPHS = (\n)` block, returns `cjk_table(CJK_GLYPHS)` as `text`, lists
every sample string in `glyph_texts()` -> `[(px, text), ...]`, and `python3 tools/appkit/glyphs.py ID` fills the block.

### Omni's face (`# uses: omniface`)

`parts/omniface.py` holds OMNI's pixel faces and his drawing, shared by `apps_src/omni` and `apps_src/omnimood`:
`EXPR` (the game's 120+ faces, with `KW` words) and `EXPR_ALL` (the same plus the extra looks of Omni Moods; add new
faces only to `MOOD_SRC`, so the game's faces, words and random pokes stay as they are), `draw_face(cv, x, y, name)`
(24x16 pixels), `draw_omni(cv, x, y, face)` (the 44x57 sprite), `draw_face_big(cv, x, y, name, scale)` (every pixel
scale x scale) and `draw_omni_big(cv, x, y, face, scale=3, flash=False)` (head and ear pods, 112x74 at scale 3,
`omni_big_size(scale)`; `flash=True` lights the ear pods ROG red). Changing a face or the helmet changes both apps:
re-check and re-version both.

### A browser in the background (`# uses: cdp`)

`parts/cdp.py` drives a real Edge or Chrome over the DevTools protocol (stdlib only, hand-written WebSocket client, always on
127.0.0.1). `find_browser(prefer="auto")` -> path or `None` (env `AZOTH_BROWSER` wins); `b = Browser(path)`;
`b.start(profile_dir, visible=False, url, size=(960, 540), extra_args=(), gpu=False)`, then `goto(url)`, `key(name, down_ms)` and
`hold(name, ms)` (arrow keys), `click(x, y)`, `eval(js)`, `url()`, `title()`, `text()`, `screenshot(w, h, quality, clip)` (JPEG
bytes), `inject_css(css)`, `alive()`, `stop()` (safe twice; closes politely so the profile is saved, then kills the process tree).
Every call may raise `CdpError` / `CdpTimeout` / `CdpClosed` / `OSError`: wrap calls, and restart the browser with a back-off.
If the parent dies the browser is killed too (Linux: PR_SET_PDEATHSIG; Windows: a job object; elsewhere only `atexit` and
`stop()`). Test it against a local Chromium with `python3 tools/appkit/tests/test_cdp.py` (set `AZOTH_BROWSER` if needed); the
Windows-only parts (job object, taskkill, Edge paths) are untested. `apps_src/streetwalk` is the example.

An app with `KEYS = {}` and no `INS_KEYS` takes no keys at all: the kit installs no INS layer, so INS and every other key reach
other programs untouched; only F12 and Ctrl+Alt+Q still quit. Its `App` still needs an `on_key` (never called with a key).

### Network apps

- Free endpoints without keys or logins only. Send nothing personal. One request per refresh where possible;
  refresh no more often than the data changes.
- Keep the last good data, mark it `OLD` when it is too old, and show `NO DATA: <error>` only when there has
  never been any. Never block the main loop on the network: fetch in `Poller` (or a thread), read in `snapshot()`.
- Split fetching from parsing (`parse(json) -> plain data`) so `sim()` and `previews()` can feed a sample answer.
- Name the data source in the docstring and in `app.json` notes, with whatever credit its terms ask for.

## Visual styles (`# uses: viz`)

`parts/viz.py` holds looks that differ clearly from the kit's usual cards, so that apps need not all look alike. All
functions are pure: what moves takes a time `t` in seconds. Each has a docstring with its arguments and the measured
render time; a whole screen stays well inside the 0.5 s of one frame. Pick one look per app and keep text readable:
a busy background wants a solid card under the numbers. See them all with

```
python3 tools/appkit/viz_gallery.py OUT_DIR        # one PNG per example below, contact sheets, index.html, timings
python3 tools/appkit/viz_gallery.py --times        # one call of every viz_ function, in ms
```

Each example draws on a new `cv = Canvas()` at time `t`, and is run by the gallery as written here.

Seven-segment LCD (themes `lcd`, `led`, `vfd`, `amber`, `ice`):

```python
# style: lcd
viz_lcd_panel(cv, "lcd")
viz_lcd(cv, "12:45", None, 24, 34, "lcd", blink=int(t * 2) % 2 == 1)
ink = VIZ_LCD["lcd"][1]
draw_text(cv, "TUE 25 DEC", 29, 9, 1, ink)
rtext(cv, "23°C", 130, 9, 1, ink)
draw_text(cv, "ALARM 07:30", 29, 70, 1, ink)
```

The same readout as a glowing clock radio:

```python
# style: led
viz_lcd_panel(cv, "led")
viz_lcd(cv, "07:30", None, 20, 36, "led")
viz_lcd(cv, "25.12", None, 63, 14, "led")
```

Split-flap departure board (`progress` below 1 keeps the tiles turning):

```python
# style: flaps
p = min(1.0, t / 3.0)
draw_text(cv, "DEPARTURES", 26, 5, 1, SYS_YELLOW)
viz_flaps(cv, "TOKYO", 17, progress=p, seed=1)
viz_flaps(cv, "GATE B12", 38, progress=p, seed=2)
viz_flaps(cv, "ON TIME", 59, fg=SYS_GREEN, progress=p, seed=3)
```

Flip clock (`flip` 0..1 turns the card from the old value to the new one):

```python
# style: flipclock
viz_flip_clock(cv, "10", "09", old=("10", "08"), flip=min(1.0, 0.3 + t / 2.0))
csmooth(cv, "THURSDAY", 76, 7, GRAY1, 0.16)
```

Neon sign:

```python
# style: neon
viz_neon_frame(cv, 25, 5, 110, 76, SYS_PURPLE, 14)
viz_neon_text(cv, "OPEN", 17, 28, SYS_PINK, on=int(t * 2) % 7 != 6)
viz_neon_text(cv, "24 HOURS", 55, 13, SYS_CYAN, glow=4.0)
```

CRT terminal (`typed` = characters shown so far):

```python
# style: crt
viz_crt(cv, ["AZOTH OS 2.0", "> STATUS", "CPU  12%  OK", "MEM  48%  OK", "NET  UP", "> _"], t, typed=int(20 + t * 24))
```

Ink wash on paper, with a red seal:

```python
# style: inkwash
viz_paper(cv)
viz_inkwash(cv, t)
draw_smooth(cv, "STILL MIND", 27, 7, 9, (36, 32, 30), 0.14)
viz_seal(cv, 27, 20, "A", 17)
```

Blueprint with dimension lines:

```python
# style: blueprint
viz_blueprint(cv, t)
cv.rframe(40, 30, 80, 36, 5, (235, 244, 255), 1.2)
for i in range(6):
    cv.rframe(45 + i * 12, 36, 9, 9, 2, (170, 214, 255), 1.0)
cv.rframe(56, 52, 48, 9, 2, (170, 214, 255), 1.0)
viz_dimension(cv, 40, 119, 20, "310 MM")
draw_text(cv, "PLAN A-01", 27, 73, 1, (170, 214, 255))
```

Analog gauge / speedometer:

```python
# style: gauge
viz_gauge(cv, 80, 44, 38, 0.3 + 0.4 * min(1.0, t / 4.0), unit="KM/H", hi=240)
```

Radar sweep (blips = bearing and distance):

```python
# style: radar
viz_radar(cv, 63, 43, 39, t + 2.4, [(40, 0.7), (150, 0.45), (290, 0.82)])
for i, (name, v) in enumerate((("BRG", "040"), ("RNG", "12"), ("TGT", "3"))):
    draw_text(cv, name, 108, 14 + i * 22, 1, (40, 150, 80))
    draw_text(cv, v, 108, 23 + i * 22, 1, (130, 255, 170))
```

Concentric rings:

```python
# style: rings
g = min(1.0, t / 2.0 + 0.2)
viz_rings(cv, [(0.82 * g, SYS_PINK), (0.55 * g, SYS_GREEN), (0.68 * g, SYS_CYAN)], 57, 43, 33)
for i, (v, col) in enumerate((("82%", SYS_PINK), ("55%", SYS_GREEN), ("68%", SYS_CYAN))):
    rsmooth(cv, v, 135, 18 + i * 20, 11, col, 0.17)
```

Heatmap (`green`, `fire`, `ice`, `sakura`):

```python
# style: heatmap
weeks = [[viz_rand(w * 7 + d, 4) * (w + 4) / 19.0 for d in range(7)] for w in range(16)]
header(cv, "STREAK", SYS_GREEN, "42 DAYS")
viz_heatmap(cv, weeks, 25, 20, 6, 1, mark=(15, int(t) % 7))
footer(cv, "LAST 16 WEEKS")
```

Area chart:

```python
# style: area
data = [52 + 18 * viz_noise((i + t * 2) / 4.0, 8) + i * 0.7 for i in range(30)]
header(cv, "AZT", SYS_MINT, "+2.4%")
draw_smooth(cv, "%.1f" % data[-1], 23, 14, 18, LABEL, 0.16)
viz_area(cv, data, 23, 38, 115, 45, SYS_MINT)
```

Column chart:

```python
# style: bars
header(cv, "STEPS", SYS_ORANGE, "8,240")
week = [0.45, 0.7, 0.55, 0.9, 0.62, 0.35, 0.2 + 0.6 * min(1.0, t / 3.0)]
viz_bars(cv, week, 26, 16, 108, 66, SYS_ORANGE, 1.0, "MTWTFSS", mark=6)
```

Donut:

```python
# style: donut
viz_donut(cv, 58, 43, 35, [(46, SYS_BLUE), (28, SYS_PURPLE), (16, SYS_PINK), (10, GRAY3)], 11)
csmooth(cv, "46%", 37, 12, LABEL, 0.17, 58)
for i, (name, col) in enumerate((("APPS", SYS_BLUE), ("GAMES", SYS_PURPLE), ("MEDIA", SYS_PINK), ("FREE", GRAY2))):
    cv.dot(102, 22 + i * 14, 2.6, col)
    draw_text(cv, name, 108, 19 + i * 14, 1, LABEL2)
```

Isometric blocks:

```python
# style: iso
v = [[viz_noise(i * 1.9 + j * 3.1 + t * 0.4, 2) for j in range(4)] for i in range(4)]
hs = [[int(3 + 30 * v[i][j] ** 2) for j in range(4)] for i in range(4)]
cols = [[viz_ramp((SYS_INDIGO, SYS_PURPLE, SYS_PINK, SYS_ORANGE), v[i][j]) for j in range(4)] for i in range(4)]
viz_iso(cv, hs, cx=80, y=83, w=28, colors=cols)
draw_text(cv, "BLOCK CITY", 23, 3, 1, LABEL2)
```

Sky by the hour with parallax hills:

```python
# style: sky
viz_sky(cv, 17.6, t)
viz_hills(cv, t)
csmooth(cv, "17:36", 6, 15, LABEL, 0.15)
```

```python
# style: night
viz_sky(cv, 22.5, t)
viz_hills(cv, t, ((28, 36, 70), (18, 26, 48), (8, 14, 26)))
viz_stars(cv, t, 1, shooting=True, area=(21, 0, 119, 40))
```

Retro sunset grid:

```python
# style: synthwave
viz_synthwave(cv, t)
csmooth(cv, "19:45", 5, 12, LABEL, 0.17)
```

Particles (deterministic from `t`): rain, snow, stars, embers, confetti.

```python
# style: rain
viz_vgrad(cv, ((18, 24, 40), (40, 54, 80)))
viz_rain(cv, t + 1.0)
csmooth(cv, "RAIN 80%", 34, 14, LABEL, 0.17)
```

```python
# style: snow
viz_vgrad(cv, ((10, 18, 46), (48, 72, 116)))
viz_snow(cv, t + 3.0)
csmooth(cv, "-4°", 27, 26, LABEL, 0.16)
```

```python
# style: stars
viz_stars(cv, t + 0.8, 90, shooting=True)
csmooth(cv, "02:14", 34, 18, LABEL, 0.14)
```

```python
# style: embers
viz_embers(cv, t + 2.0)
csmooth(cv, "FOCUS", 18, 14, (255, 226, 190), 0.17)
csmooth(cv, "24:00", 40, 12, LABEL, 0.15)
```

```python
# style: confetti
viz_confetti(cv, t + 1.5)
cv.rrect(36, 27, 88, 32, 10, (18, 18, 24), 0.92)
csmooth(cv, "DONE!", 34, 18, SYS_YELLOW, 0.18)
```

LED dot matrix (`scroll` = columns moved):

```python
# style: dotmatrix
viz_dotmatrix(cv, "LINE 2", 5, SYS_ORANGE)
viz_dotmatrix(cv, "NEXT TRAIN TAIPEI 101", 33, SYS_RED, scroll=int(t * 12) + 8)
viz_dotmatrix(cv, "3 MIN", 61, SYS_GREEN)
```

Speech bubble with a pixel speaker:

```python
# style: bubble
cv.rect(X0, 0, VIZ_W, H, (70, 60, 130))
viz_bubble(cv, "Time for a glass of water!", h=48)
viz_sprite(cv, "cat", 30, 60 + int(t * 2) % 2, "gold", 2)
rtext(cv, "14:00", 134, 74, 1, LABEL)
```

Receipt / ticket:

```python
# style: ticket
viz_ticket(cv, "Day summary", [("Focus", "3H 20M"), ("Water", "6 CUPS"), ("Keys", "8,412")], ("Score", "92"))
```

Comic panel: focus lines and screen tone.

```python
# style: comic
cv.rect(X0, 0, VIZ_W, H, (250, 246, 236))
viz_halftone(cv, X0, 40, VIZ_W, 46, (255, 120, 150), 6)
viz_speedlines(cv, t)
csmooth(cv, "GO!!", 29, 28, (16, 14, 18), 0.2)
```

Esports scoreboard:

```python
# style: scoreboard
viz_scoreboard(cv, ("ALPHA", 12), ("BRAVO", 9), "Map 2 - Round 22", "Match point", t)
```

Pixel sprites with palettes (`VIZ_SPRITES`, `VIZ_PALETTES`, or your own rows and a dict):

```python
# style: sprites
cv.rect(X0, 0, VIZ_W, H, (26, 22, 46))
for i, (name, pal) in enumerate((("heart", "candy"), ("star", "gold"), ("coin", "gold"), ("ghost", "ghost"),
                                 ("slime", "leaf"), ("cat", "mono"), ("sword", "sky"), ("potion", "candy"))):
    x, y = 27 + (i % 4) * 29, 14 + (i // 4) * 36
    viz_sprite(cv, name, x, y - int(t * 2 + i) % 2 * 2, pal, 2, shadow=True)
```

Smaller tools used above and useful on their own: `viz_vgrad`, `viz_poly` (filled polygons), `viz_shade` /
`viz_scanlines`, `viz_dash`, `viz_barcode`, `viz_slant`, `viz_chevrons`, `viz_flip_card` (one card alone),
`viz_neon_path` (tubes along your own points), `viz_iso_block`, `viz_lcd_width`, `viz_dot_width`,
`viz_sprite_size`, `viz_rand` / `viz_noise` (repeatable randomness), `viz_mix` / `viz_ramp` (colours) and
`viz_clip` (blank the side strips).

## Pages and the carousel

`apps_src/carousel` is a **host**: one app that shows many pages in turn. Its `pages.json` lists them, and
`asm.py` embeds each page's code in the carousel's `app.py` (as a function, so every page has its own namespace
and its own settings file). The switching rules live in `apps_src/carousel/body.py` (`Rotor`); the user sets them
on the store page, the launcher writes them to `config.json` in the app's data folder, and the carousel reloads
that file within a second.

A page is a body like any other. It lives in `apps_src/carousel/pages/<id>.py`, or it is the `body.py` of a
published app with the same id (then the same code serves both). Glanceable things belong in the carousel as
pages; games and anything that needs letter keys stay stand-alone apps.

Extra rules for a page:

- `App(persist=False)` must work (all other arguments optional), and `persist=True` is how the carousel starts it.
- Only F9, F10 and F11. F6-F8 and F12 belong to the carousel. `REPEAT` still says which of the page's keys may repeat.
- No `global` statement (the page's code runs inside a function). Keep changing state in objects.
- A page that is not on screen still runs: its `snapshot()` is called about once a second. Keep it cheap.
- Optional `def attention(s):` takes a snapshot and returns True while the page should come to the front
  (a timer that ended, a low battery). Keep it short-lived or rare, and add an `"alert"` entry with a Chinese and
  English description to the page in `pages.json`; `"on"` is whether that alert starts switched on.
- A failing page is dropped and the others go on, but do not rely on it: catch what can fail.

```
python3 tools/appkit/check.py --out /some/folder carousel/<id>     # one page, checked on its own
python3 tools/appkit/check.py --out /some/folder carousel          # the host: runs every page's sim() inside it
```

`pages.json` entry: `{"id": "...", "name": {"zh": "...", "en": "..."}, "group": "<category>", "default": false}`,
plus `"alert": {"zh": "...", "en": "...", "on": true}` when the page defines `attention`. `default` pages are
switched on for a new user: keep that list short. After adding pages, raise the carousel's `version`.

## app.json

```json
{
  "id": "timer",
  "name": {"zh": "碼錶計時器", "en": "Timer"},
  "category": "time",
  "tagline": {"zh": "...", "en": "..."},
  "intro": {"zh": "...", "en": "..."},
  "keys": [["F9", "開始／暫停"], ["F12", "離開"]],
  "notes": {"zh": "...", "en": "..."},
  "version": "1.0.0",
  "network": false,
  "preview": {"mode": "dir", "ext": "png", "shots": ["1_a.png", "2_b.png", "3_c.png"]}
}
```

- `category`: `time`, `weather`, `finance`, `system`, `focus`, `info`, `dev`, `tools`, `games`, `pets`, `board`
  (the carousels) or `art` (視覺藝術: pictures and animations that are there to be looked at).
- Chinese text is Traditional Chinese as used in Taiwan; key descriptions are in Chinese.
- `tagline`: one short line. `intro`: what it shows and does, 2-4 sentences. `notes`: which keys are swallowed,
  data source and its limits, anything surprising.
- `network` is true when the app talks to the internet.
- Screenshot file names must match what `previews()` returns.
- `options` (optional): settings the user fills in on the store page (lists of accounts, an ID, a choice). The store
  shows a form and the launcher saves the answers as `config.json` in the app's data folder; the app reads them with
  `load_options(defaults)` (same merging as `load_settings`) and may call it every few seconds to pick up changes.

  ```json
  "options": [
    {"key": "accounts", "type": "lines", "label": {"zh": "追蹤的帳號", "en": "Accounts"},
     "help": {"zh": "一行一個，例如 bsky:example.bsky.social", "en": "One per line"}, "default": [], "max": 20},
    {"key": "client_id", "type": "text", "secret": true, "label": {"zh": "用戶端 ID", "en": "Client ID"}},
    {"key": "every", "type": "choice", "choices": [[5, "5 分鐘"], [15, "15 分鐘"]], "default": 15,
     "label": {"zh": "更新頻率", "en": "Refresh"}},
    {"key": "beep", "type": "bool", "default": true, "label": {"zh": "提示音", "en": "Beep"}}
  ]
  ```

  Types: `text`, `lines` (a list of strings, one per line), `choice`, `number` (`min`/`max`), `bool`. Defaults in
  the app must match the types here. Never ask for passwords; tokens the app obtains itself (e.g. a sign-in) are kept
  in the app's own save file, not in options.

## Before an app is published

1. `check.py` passes, and the contact sheet looks right: nothing outside the safe area, nothing overlapping or
   cut off, readable at a glance.
2. Network apps: one real fetch through the app's own fetch function returns sensible data.
3. `python3 -I tools/build_catalog.py --only <ids>`, then commit `apps_src/<id>/` and `docs/`.

What cannot be checked without the keyboard: the hook, the real screen service, and any Windows system call.
Keep those paths small and defensive.
