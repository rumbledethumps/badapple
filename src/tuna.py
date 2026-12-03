#!/usr/bin/env python3
"""Tuna: hand-tune each frame's gray.

    python3 src/tuna.py data/sm8628149-512x384.mp4

then open http://localhost:8765/. The page shows a frame's source and its
result side by side, with a timeline of the frames' settings below. Each
frame has four: from and to, the source bytes between which gray is real,
the opening, and the line, the source byte at and above which a pixel is
white where the gray is not real. They start as the encoder's own: 0, 255,
the opening by motion, and 127. Edits are saved to src/tuna.json, a frame a line.

The source frames are kept in data/tuna/frames.u8 after the first run.
"""

import argparse
import http.server
import io
import json
import os
import sys
import urllib.parse

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import encode as E  # noqa: E402
import encode_exact as X  # noqa: E402

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tuna.html")


def frame_cache(video, path):
    """The video's frames as bytes, decoded once into path."""
    if not os.path.exists(path):
        print("Decoding the frames once, into", path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as f:
            for img in E.read_frames(video):
                f.write(np.round(img * 255).astype(np.uint8).tobytes())
        os.replace(path + ".part", path)
    return np.memmap(path, np.uint8, "r").reshape(-1, E.SRC_H, E.SRC_W)


def save(path, frames):
    text = "[\n" + ",\n".join(json.dumps(f, separators=(",", ":")) for f in frames) + "\n]\n"
    with open(path + ".part", "w") as f:
        f.write(text)
    os.replace(path + ".part", path)


def png(a):
    out = io.BytesIO()
    Image.fromarray(a).save(out, "PNG", compress_level=1)
    return out.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--tuna", default="src/tuna.json")
    ap.add_argument("--cache", default="data/tuna/frames.u8")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    enc = X.make_parser().parse_args([args.video])

    frames = frame_cache(args.video, args.cache)
    if not os.path.exists(args.tuna):
        print("Starting", args.tuna, "from the opening by motion")
        openings = X.motion_openings(enc, 0, None)
        save(args.tuna, [[enc.gray_lo, enc.gray_hi, o, enc.edge] for o in openings])
    tuning = json.load(open(args.tuna))
    if any(len(f) == 3 for f in tuning):
        save(args.tuna, [f + [enc.edge] if len(f) == 3 else f for f in tuning])
    count = len(frames)

    class Handler(http.server.BaseHTTPRequestHandler):
        def send(self, body, kind, code=200):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = {k: int(v[0]) for k, v in urllib.parse.parse_qs(url.query).items()}
            part = url.path.strip("/").split("/")
            if url.path == "/":
                self.send(open(PAGE, "rb").read(), "text/html; charset=utf-8")
            elif url.path == "/tuna.json":
                self.send(open(args.tuna, "rb").read(), "application/json")
            elif len(part) == 2 and part[0] in ("src", "out") and part[1].isdigit() and int(part[1]) < count:
                img = frames[int(part[1])] / 255.0
                if part[0] == "src":
                    big = Image.fromarray(np.asarray(frames[int(part[1])])).resize((X.W, X.H), Image.BILINEAR)
                    self.send(png(np.asarray(big)), "image/png")
                else:
                    px = X.composite(img, q["lo"] / 255, q["hi"] / 255, q["open"], q["edge"] / 255,
                                     enc.grad, enc.levels, enc.gamma)
                    self.send(png(px.astype(np.uint8) * 255), "image/png")
            else:
                self.send(b"Not found", "text/plain", 404)

        def do_POST(self):
            if self.path != "/tuna.json":
                return self.send(b"Not found", "text/plain", 404)
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            ok = len(data) == count and all(
                len(f) == 4 and all(isinstance(v, int) for v in f) for f in data)
            if not ok:
                return self.send(b"Expected a [from, to, opening, line] for each frame", "text/plain", 400)
            save(args.tuna, data)
            self.send(b"Saved", "text/plain")

        def log_message(self, *a):
            pass

    print(f"{count} frames. Open http://localhost:{args.port}/")
    http.server.ThreadingHTTPServer(("localhost", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
