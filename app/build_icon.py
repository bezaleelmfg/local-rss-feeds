"""Generate a crisp 256x256 PNG-in-ICO icon for RSS Feed Studio using Python stdlib only."""

import math
import pathlib
import struct
import zlib

SIZE = 256


def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_png(width: int, height: int, rgba: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + png_chunk(b"IEND", b"")
    )


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    t = clamp((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def rounded_rect_sdf(x: float, y: float, cx: float, cy: float, hw: float, hh: float, r: float) -> float:
    dx = abs(x - cx) - (hw - r)
    dy = abs(y - cy) - (hh - r)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - r


def arc_sdf(x: float, y: float, cx: float, cy: float, radius: float, half_thick: float) -> float:
    dx = x - cx
    dy = cy - y  # up is positive
    if dx >= 0 and dy >= 0:
        d = abs(math.hypot(dx, dy) - radius) - half_thick
    else:
        # distance to endpoints (cx, cy - radius) and (cx + radius, cy)
        d1 = math.hypot(x - cx, y - (cy - radius)) - half_thick
        d2 = math.hypot(x - (cx + radius), y - cy) - half_thick
        d = min(d1, d2)
    return d


def render_icon() -> bytes:
    rgba = bytearray(SIZE * SIZE * 4)
    cx, cy = SIZE / 2.0, SIZE / 2.0
    hw, hh, rad = 116.0, 116.0, 56.0

    # RSS origin (bottom-left)
    ox, oy = 56.0, 200.0
    dot_x, dot_y, dot_r = 76.0, 180.0, 21.0

    for y in range(SIZE):
        for x in range(SIZE):
            px, py = x + 0.5, y + 0.5
            bg_d = rounded_rect_sdf(px, py, cx, cy, hw, hh, rad)
            bg_a = 1.0 - smoothstep(-1.2, 1.2, bg_d)
            if bg_a <= 0.0:
                continue

            # Diagonal warm gradient (#ff7a18 -> #f9532b -> #d92d6b)
            t = clamp(((px - 12.0) + (py - 12.0)) / (2.0 * 232.0))
            if t < 0.55:
                u = t / 0.55
                r = 255 + (249 - 255) * u
                g = 122 + (83 - 122) * u
                b = 24 + (43 - 24) * u
            else:
                u = (t - 0.55) / 0.45
                r = 249 + (217 - 249) * u
                g = 83 + (45 - 83) * u
                b = 43 + (107 - 43) * u

            # Subtle top glass shine
            if py < 128.0:
                shine = (1.0 - py / 128.0) * 0.22
                r = r + (255 - r) * shine
                g = g + (255 - g) * shine
                b = b + (255 - b) * shine

            # Foreground RSS dot & two quarter-circle arcs
            d_dot = math.hypot(px - dot_x, py - dot_y) - dot_r
            d_arc1 = arc_sdf(px, py, ox, oy, 80.0, 11.0)
            d_arc2 = arc_sdf(px, py, ox, oy, 130.0, 11.0)
            fg_d = min(d_dot, d_arc1, d_arc2)
            fg_a = 1.0 - smoothstep(-1.1, 1.1, fg_d)

            if fg_a > 0.0:
                r = r + (255 - r) * fg_a
                g = g + (255 - g) * fg_a
                b = b + (255 - b) * fg_a

            idx = (y * SIZE + x) * 4
            rgba[idx] = int(clamp(r, 0, 255))
            rgba[idx + 1] = int(clamp(g, 0, 255))
            rgba[idx + 2] = int(clamp(b, 0, 255))
            rgba[idx + 3] = int(clamp(bg_a * 255.0, 0, 255))

    png_data = make_png(SIZE, SIZE, rgba)
    # Build ICO header + 1 PNG image directory entry (0 means 256px)
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png_data), 6 + 16)
    return header + entry + png_data


if __name__ == "__main__":
    out = pathlib.Path(__file__).resolve().parent / "assets" / "icon.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(render_icon())
    print(f"Wrote {out} ({out.stat().st_size} bytes)")
