"""Read the screenshots' PNGs and write animated PNGs (APNG) by hand, with the standard library only.

    w, h, rows = read_png(path)                 8 bit RGB or RGBA, not interlaced; rows are RGB bytes
    w, h, rows = shrink(w, h, rows, 2)          every 2nd pixel: exact for pictures that were blown up 4x
    write_apng(path, w, h, [rows, ...], 500)    loops for ever, 500 ms per frame (or one delay per frame)

Layout of the file: IHDR, acTL, fcTL + IDAT (first frame, whole picture), then fcTL + fdAT per further frame, IEND.
fcTL and fdAT share one sequence number that starts at 0. A later frame holds only the rectangle that changed
(dispose NONE, blend SOURCE: the rest of the previous picture stays), and equal neighbours are one longer frame.
Used by build_catalog.py (demo.png in the store), check.py and viz_gallery.py.
"""
import os, struct, zlib

MAGIC = b"\x89PNG\r\n\x1a\n"

def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

def read_png(path):
    """(width, height, [one bytes of RGB per line])."""
    with open(path, "rb") as f:
        b = f.read()
    if b[:8] != MAGIC:
        raise ValueError("%s is not a PNG" % path)
    pos, idat, head = 8, [], None
    while pos + 8 <= len(b):
        n, kind = struct.unpack(">I4s", b[pos:pos + 8])
        data = b[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", data)
        elif kind == b"IDAT":
            idat.append(data)
        elif kind == b"IEND":
            break
    if not head or head[2] != 8 or head[3] not in (2, 6) or head[6] != 0:
        raise ValueError("%s: only 8 bit RGB / RGBA PNGs without interlace are read" % path)
    w, h, bpp = head[0], head[1], 3 if head[3] == 2 else 4
    raw, stride = zlib.decompress(b"".join(idat)), w * bpp
    rows, prev = [], bytes(stride)
    for y in range(h):
        kind, line = raw[y * (stride + 1)], raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        if kind:
            out = bytearray(line)
            for i in range(stride):
                a = out[i - bpp] if i >= bpp else 0
                up = prev[i]
                if kind == 1:
                    p = a
                elif kind == 2:
                    p = up
                elif kind == 3:
                    p = (a + up) >> 1
                elif kind == 4:
                    c = prev[i - bpp] if i >= bpp else 0
                    pa, pb, pc = abs(up - c), abs(a - c), abs(a + up - 2 * c)
                    p = a if pa <= pb and pa <= pc else up if pb <= pc else c
                else:
                    raise ValueError("%s: unknown filter %d" % (path, kind))
                out[i] = (out[i] + p) & 255
            line = bytes(out)
        rows.append(line)
        prev = line
    if bpp == 4:                                              # drop the alpha channel
        rows = [b"".join(r[i:i + 3] for i in range(0, stride, 4)) for r in rows]
    return w, h, rows

def shrink(w, h, rows, k):
    """Every k-th pixel of every k-th line."""
    nw, nh = w // k, h // k
    return nw, nh, [b"".join(rows[y * k][x * k * 3:x * k * 3 + 3] for x in range(nw)) for y in range(nh)]

def _pack(lines):
    """Compressed image data of equally long lines: without a filter, or with "Up" when that is smaller."""
    plain = zlib.compress(b"".join(b"\x00" + r for r in lines), 9)
    prev, filtered = bytes(len(lines[0])), []
    for r in lines:
        filtered.append(b"\x02" + bytes((a - b) & 255 for a, b in zip(r, prev)))
        prev = r
    up = zlib.compress(b"".join(filtered), 9)
    return up if len(up) < len(plain) else plain

def _changed(old, new, w):
    """(x, y, width, height) of the smallest rectangle outside which two pictures are equal."""
    ys = [y for y in range(len(new)) if old[y] != new[y]]
    if not ys:
        return 0, 0, 1, 1
    x0, x1 = w, 0
    for y in ys:
        a, b = old[y], new[y]
        left = next(i for i in range(w) if a[i * 3:i * 3 + 3] != b[i * 3:i * 3 + 3])
        right = next(i for i in range(w - 1, -1, -1) if a[i * 3:i * 3 + 3] != b[i * 3:i * 3 + 3])
        x0, x1 = min(x0, left), max(x1, right)
    return x0, ys[0], x1 - x0 + 1, ys[-1] - ys[0] + 1

def write_apng(path, w, h, frames, delay_ms=500, plays=0):
    """Write frames (each a list of h RGB lines) as an APNG that plays `plays` times (0 = for ever).
    delay_ms is one number, or one per frame. Returns the number of frames stored."""
    if not frames:
        raise ValueError("no frames")
    delays = list(delay_ms) if isinstance(delay_ms, (list, tuple)) else [delay_ms] * len(frames)
    if len(delays) != len(frames) or any(len(f) != h or any(len(r) != w * 3 for r in f) for f in frames):
        raise ValueError("every frame needs a delay and must be %dx%d" % (w, h))
    kept = []                                                 # [picture, milliseconds]
    for picture, ms in zip(frames, delays):
        if kept and kept[-1][0] == picture and kept[-1][1] + ms <= 65535:
            kept[-1][1] += ms
        else:
            kept.append([picture, ms])
    out = [MAGIC, chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)),
           chunk(b"acTL", struct.pack(">II", len(kept), plays))]
    seq, prev = 0, None
    for picture, ms in kept:
        x, y, fw, fh = (0, 0, w, h) if prev is None else _changed(prev, picture, w)
        out.append(chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, fw, fh, x, y, ms, 1000, 0, 0)))
        seq += 1
        data = _pack([r[x * 3:(x + fw) * 3] for r in picture[y:y + fh]])
        if prev is None:
            out.append(chunk(b"IDAT", data))                  # the first frame is also what old viewers show
        else:
            out.append(chunk(b"fdAT", struct.pack(">I", seq) + data))
            seq += 1
        prev = picture
    out.append(chunk(b"IEND", b""))
    with open(path + ".tmp", "wb") as f:
        f.write(b"".join(out))
    os.replace(path + ".tmp", path)
    return len(kept)
