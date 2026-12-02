"""Put screenshots side by side in one PNG, for reviewing an app's three preview screens at a glance.

Usage:  python3 tools/appkit/sheet.py OUT.png SHOT.png [SHOT.png ...]
"""
import struct, sys, zlib

def read_png(path):
    """(width, height, rows of RGB bytes) of an 8-bit RGB PNG without filtering, as the apps write them."""
    with open(path, "rb") as f:
        b = f.read()
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(b):
        n, t = struct.unpack(">I4s", b[pos:pos + 8])
        d = b[pos + 8:pos + 8 + n]
        pos += 12 + n
        if t == b"IHDR":
            w, h = struct.unpack(">II", d[:8])
        elif t == b"IDAT":
            idat += d
    raw = zlib.decompress(idat)
    return w, h, [raw[y * (w * 3 + 1) + 1:(y + 1) * (w * 3 + 1)] for y in range(h)]

def write_png(path, w, h, rows):
    raw = b"".join(b"\x00" + r for r in rows)
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

def write_sheet(out, files, gap=8):
    imgs = [read_png(f) for f in files]
    h = imgs[0][1]
    sep = b"\x40\x40\x40" * gap
    write_png(out, sum(i[0] for i in imgs) + gap * (len(imgs) - 1), h, [sep.join(i[2][y] for i in imgs) for y in range(h)])

if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    write_sheet(sys.argv[1], sys.argv[2:])
