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
# uses: net                          <- optional: adds http_json() and Poller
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

- `category`: `time`, `weather`, `finance`, `system`, `focus`, `info`, `dev`, `tools`, `games` or `pets`.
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
