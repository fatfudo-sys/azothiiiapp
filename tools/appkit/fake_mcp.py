"""A stand-in for "ROG MCP Service.exe --stdio" (dev only): answers the handshake and accepts 160x86 24-bit BMP frames."""
import json, struct, sys, os
log = open(os.environ.get("FAKE_MCP_LOG", os.devnull), "a")
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if m["method"] == "initialize":
        r = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "fake", "version": "0"}}
    else:
        a = m["params"]["arguments"]; b = open(a["imagePath"], "rb").read()
        w, h, planes, bpp = struct.unpack("<iiHH", b[18:30])
        good = m["params"]["name"] == "display_show_image" and a["model"] == "M708" and b[:2] == b"BM" and (w, h, bpp) == (160, 86, 24) and len(b) == 54 + 160 * 86 * 3
        log.write("frame %s %dx%d %dbpp %s\n" % (m["params"]["name"], w, h, bpp, "ok" if good else "BAD")); log.flush()
        r = {"content": [{"type": "text", "text": "Success" if good else "Error: bad frame"}]}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}) + "\n"); sys.stdout.flush()
