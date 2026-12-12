"""Decoder and renderer for the cloud map of Dreame-built vacuums (S10+).

Map file format (after download):
  text --(url-safe base64)--> [optional AES-256-CBC] --(zlib)--> binary frame

Binary frame:
  27-byte little-endian header, ``width * height`` pixel bytes (row-major),
  then a UTF-8 JSON trailer with rooms ("seg_inf"), robot path ("tr"),
  virtual walls / no-go zones ("vw") and, for live frames, the saved map
  ("rism") encoded the same way.

This module has no Home Assistant dependency so it can be tested on its own.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

_LOGGER = logging.getLogger(__name__)

HEADER_SIZE = 27
NO_POSITION = 32767

# Pixel classes produced by the decoder (room ids are 1..63)
PX_OUTSIDE = 0
PX_WALL = -1
PX_FLOOR = -2

ROOM_TYPE_NAMES = {
    1: "Living Room",
    2: "Primary Bedroom",
    3: "Study",
    4: "Kitchen",
    5: "Dining Hall",
    6: "Bathroom",
    7: "Balcony",
    8: "Corridor",
    9: "Utility Room",
    10: "Closet",
    11: "Meeting Room",
    12: "Office",
    13: "Fitness Area",
    14: "Recreation Area",
    15: "Secondary Bedroom",
}

# iOS-inspired pastel tints of the system colours
ROOM_COLORS = [
    (122, 178, 255), (255, 191, 102), (125, 219, 150), (255, 145, 138),
    (196, 156, 240), (106, 210, 230), (255, 214, 102), (255, 155, 196),
    (150, 190, 255), (170, 222, 120), (175, 175, 190), (255, 170, 120),
]
COLOR_FLOOR = (209, 209, 214)   # systemGray4
COLOR_WALL = (72, 72, 74)       # systemGray (dark)
COLOR_PATH = (255, 255, 255, 220)
COLOR_NO_GO = (255, 59, 48)     # systemRed
COLOR_NO_MOP = (0, 122, 255)    # systemBlue
COLOR_CHARGER = (52, 199, 89)   # systemGreen
COLOR_ROBOT = (255, 255, 255)

_PATH_RE = re.compile(r"(?P<op>[MWSLl])(?P<x>-?\d+),(?P<y>-?\d+)")


class MapDecodeError(Exception):
    """The map file could not be decoded."""


@dataclass
class Room:
    id: int
    name: str
    pixels: int = 0
    center: tuple[float, float] | None = None  # image px
    rects: list[list[int]] = field(default_factory=list)  # image px [x, y, w, h]

    def as_dict(self, grid_mm: int) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "area_m2": round(self.pixels * (grid_mm / 1000) ** 2, 1),
            "center": [round(self.center[0], 1), round(self.center[1], 1)]
            if self.center
            else None,
            "rects": self.rects,
        }


@dataclass
class Frame:
    map_id: int
    frame_id: int
    frame_type: str
    robot: tuple[int, int, int] | None
    charger: tuple[int, int, int] | None
    grid: int
    width: int
    height: int
    left: int
    top: int
    pixels: bytes
    data: dict[str, Any]


@dataclass
class VacuumMap:
    """Decoded, rendered map plus everything the card needs."""

    image: bytes
    image_width: int
    image_height: int
    frame: Frame
    rooms: dict[int, Room]
    path: list[list[tuple[int, int]]]
    no_go: list[list[int]]
    no_mop: list[list[int]]
    walls: list[list[int]]
    calibration: dict[str, float]
    active_rooms: list[int]

    def mm_to_px(self, x: float, y: float) -> tuple[float, float]:
        return _mm_to_px(self.calibration, x, y)

    def attributes(self) -> dict[str, Any]:
        cal = self.calibration
        points = []
        for vx, vy in ((cal["left"], cal["top"]),
                       (cal["left"] + 1000 * cal["grid"], cal["top"]),
                       (cal["left"], cal["top"] + 1000 * cal["grid"])):
            mx, my = self.mm_to_px(vx, vy)
            points.append({"vacuum": {"x": vx, "y": vy},
                           "map": {"x": round(mx, 2), "y": round(my, 2)}})
        robot = self.frame.robot
        charger = self.frame.charger
        return {
            "map_id": self.frame.map_id,
            "frame_id": self.frame.frame_id,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "calibration": cal,
            "calibration_points": points,
            "rooms": [r.as_dict(self.frame.grid) for r in self.rooms.values()],
            "active_rooms": self.active_rooms,
            "robot": self._pos(robot),
            "charger": self._pos(charger),
            "no_go_zones": self.no_go,
            "no_mop_zones": self.no_mop,
            "virtual_walls": self.walls,
        }

    def _pos(self, pos: tuple[int, int, int] | None) -> dict[str, Any] | None:
        if not pos:
            return None
        px, py = self.mm_to_px(pos[0], pos[1])
        return {"x": pos[0], "y": pos[1], "angle": pos[2],
                "px": round(px, 1), "py": round(py, 1)}


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------
def split_object_name(value: str) -> tuple[str, str | None]:
    """Object names may carry the AES key after a comma: ``name,key``."""
    value = value.strip()
    if value.startswith("["):
        try:
            value = json.loads(value)[0]
        except (ValueError, IndexError, TypeError):
            pass
    parts = str(value).split(",")
    return parts[0], (parts[1] if len(parts) > 1 and parts[1] else None)


def decode_payload(text: str, key: str | None = None, iv: str | None = None) -> bytes:
    """base64 (url-safe variant) -> optional AES -> zlib."""
    text = text.strip().replace("_", "/").replace("-", "+")
    text += "=" * (-len(text) % 4)
    try:
        raw = base64.b64decode(text)
    except (ValueError, TypeError) as err:
        raise MapDecodeError(f"map is not base64: {err}") from err

    if key and iv:
        raw = _aes_decrypt(raw, key, iv)
    try:
        return zlib.decompress(raw)
    except zlib.error as err:
        if key and not iv:
            raise MapDecodeError(
                "map file is encrypted; set the map AES IV in the integration "
                "options (see README)"
            ) from err
        raise MapDecodeError(f"map is not zlib data: {err}") from err


def _aes_decrypt(raw: bytes, key: str, iv: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    aes_key = hashlib.sha256(key.encode()).hexdigest()[0:32].encode("utf8")
    iv_bytes = iv.encode("utf8")[:16].ljust(16, b"\0")
    decryptor = Cipher(algorithms.AES(aes_key), modes.CBC(iv_bytes)).decryptor()
    out = decryptor.update(raw) + decryptor.finalize()
    pad = out[-1] if out else 0
    if 0 < pad <= 16 and out.endswith(bytes([pad]) * pad):
        out = out[:-pad]
    return out


def parse_frame(raw: bytes) -> Frame:
    if len(raw) < HEADER_SIZE:
        raise MapDecodeError("map frame is too short")
    (map_id, frame_id, frame_type, rx, ry, ra, cx, cy, ca,
     grid, width, height, left, top) = struct.unpack("<hhbhhhhhhhhhhh", raw[:HEADER_SIZE])
    if width < 0 or height < 0 or grid <= 0:
        raise MapDecodeError(f"bad map header ({width}x{height}, grid {grid})")
    end = HEADER_SIZE + width * height
    if len(raw) < end:
        raise MapDecodeError("map frame is truncated")
    pixels = raw[HEADER_SIZE:end]
    data: dict[str, Any] = {}
    trailer = raw[end:].strip(b"\x00")
    if trailer:
        try:
            data = json.loads(trailer.decode("utf8", "replace"))
        except ValueError:
            _LOGGER.debug("Map JSON trailer could not be parsed")
    if isinstance(data.get("origin"), list) and len(data["origin"]) == 2:
        left, top = int(data["origin"][0]), int(data["origin"][1])

    robot = None if rx == NO_POSITION or data.get("nr") else (rx, ry, ra)
    charger = None if cx == NO_POSITION or data.get("nc") else (cx, cy, ca)
    return Frame(map_id, frame_id, chr(frame_type & 0xFF) if frame_type > 0 else "?",
                 robot, charger, grid, width, height, left, top, pixels, data)


def classify_pixels(frame: Frame) -> list[int]:
    """Turn raw pixel bytes into PX_* classes or room ids."""
    data = frame.data
    out = [PX_OUTSIDE] * len(frame.pixels)
    if data.get("fsm") == 1:
        mode = "frame"
    elif data.get("ris") in (0, 1):
        mode = "live"
    elif data.get("ris") == 2:
        mode = "live_saved"
    elif frame.data.get("seg_inf") or frame.data.get("sa") is not None:
        mode = "segments"
    else:
        mode = "live"

    for i, p in enumerate(frame.pixels):
        if not p:
            continue
        if mode == "segments":
            seg = p & 0x3F
            if p & 0x80:
                out[i] = PX_WALL if seg == 0 else seg
            elif seg:
                out[i] = seg
        elif mode == "frame":
            seg = p >> 2
            if 0 < seg < 64:
                out[i] = PX_WALL if seg == 63 else PX_FLOOR if seg >= 61 else seg
            else:
                t = p & 0x03
                out[i] = PX_WALL if t == 2 else PX_FLOOR if t in (1, 3) else PX_OUTSIDE
        elif mode == "live_saved":
            seg = p & 0x3F
            out[i] = PX_WALL if seg == 2 else PX_FLOOR if seg else PX_OUTSIDE
        else:  # live
            t = p & 0x3F
            out[i] = PX_WALL if t == 2 else PX_FLOOR if t in (1, 3) else (
                PX_FLOOR if t else PX_OUTSIDE)
    return out


def _room_names(data: dict[str, Any]) -> dict[int, str]:
    names: dict[int, str] = {}
    seg_inf = data.get("seg_inf")
    if not isinstance(seg_inf, dict):
        return names
    for key, info in seg_inf.items():
        try:
            seg_id = int(key)
        except ValueError:
            continue
        name = None
        if isinstance(info, dict):
            raw_name = info.get("name")
            if raw_name:
                try:
                    name = base64.b64decode(raw_name).decode("utf8").strip()
                except (ValueError, UnicodeDecodeError):
                    name = str(raw_name)
            if not name:
                name = ROOM_TYPE_NAMES.get(info.get("type"))
        names[seg_id] = name or f"Room {seg_id}"
    return names


def _parse_path(value: Any) -> list[list[tuple[int, int]]]:
    if not isinstance(value, str):
        return []
    lines: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    last = (0, 0)
    for m in _PATH_RE.finditer(value):
        x, y = int(m.group("x")), int(m.group("y"))
        op = m.group("op")
        if op in ("L", "l"):
            point = (last[0] + x, last[1] + y)
        else:
            point = (x, y)
        if op == "M" and current:
            lines.append(current)
            current = []
        current.append(point)
        last = point
    if current:
        lines.append(current)
    return lines


def _rects(value: Any) -> list[list[int]]:
    out = []
    for item in value or []:
        if isinstance(item, list) and len(item) >= 4:
            x0, y0, x1, y1 = (int(v) for v in item[:4])
            out.append([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)])
    return out


def decode_map(text: str, key: str | None = None, iv: str | None = None,
               saved_map_cache: Frame | None = None) -> tuple[Frame, Frame | None]:
    """Decode a downloaded map file into (live frame, saved frame or None)."""
    frame = parse_frame(decode_payload(text, key, iv))
    saved = saved_map_cache
    rism = frame.data.get("rism")
    if isinstance(rism, str) and rism:
        try:
            saved = parse_frame(decode_payload(rism, key, iv))
        except MapDecodeError as err:
            _LOGGER.debug("Saved map (rism) could not be decoded: %s", err)
    return frame, saved


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _mm_to_px(cal: dict[str, float], x: float, y: float) -> tuple[float, float]:
    col = (x - cal["left"]) / cal["grid"]
    row = (y - cal["top"]) / cal["grid"]
    return ((col - cal["crop_x"]) * cal["scale"],
            (cal["height"] - row - cal["crop_y"]) * cal["scale"])


def render_map(frame: Frame, saved: Frame | None = None, *,
               target_size: int = 1024, selected_rooms: list[int] | None = None) -> VacuumMap:
    """Render to PNG and compute room geometry in image pixel coordinates."""
    from PIL import Image, ImageDraw

    # Segments come from the frame itself when it has them, otherwise from
    # the saved map; robot position and path always come from the live frame.
    base = frame
    if saved is not None and not frame.data.get("seg_inf") and saved.data.get("seg_inf"):
        base = saved
    classes = classify_pixels(base)
    w, h = base.width, base.height

    # Bounding box of content (in flipped image rows), with a small margin
    xs, ys = [], []
    for i, c in enumerate(classes):
        if c != PX_OUTSIDE:
            xs.append(i % w)
            ys.append(h - 1 - i // w)
    if xs:
        margin = 3
        x0, x1 = max(min(xs) - margin, 0), min(max(xs) + margin + 1, w)
        y0, y1 = max(min(ys) - margin, 0), min(max(ys) + margin + 1, h)
    else:
        x0, x1, y0, y1 = 0, max(w, 1), 0, max(h, 1)
    cw, ch = x1 - x0, y1 - y0
    scale = max(1, min(12, target_size // max(cw, ch, 1)))

    cal = {"left": base.left, "top": base.top, "grid": base.grid,
           "height": h, "crop_x": x0, "crop_y": y0, "scale": scale}

    # Base raster at map resolution, then nearest-neighbour upscale
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    px = img.load()
    rooms: dict[int, Room] = {}
    names = _room_names(base.data)
    for i, c in enumerate(classes):
        if c == PX_OUTSIDE:
            continue
        col, row = i % w, h - 1 - i // w
        if not (x0 <= col < x1 and y0 <= row < y1):
            continue
        if c == PX_WALL:
            color = COLOR_WALL
        elif c == PX_FLOOR:
            color = COLOR_FLOOR
        else:
            color = ROOM_COLORS[(c - 1) % len(ROOM_COLORS)]
            room = rooms.get(c)
            if room is None:
                room = rooms[c] = Room(c, names.get(c, f"Room {c}"))
            room.pixels += 1
        px[col - x0, row - y0] = (*color, 255)

    _room_geometry(classes, w, h, x0, y0, x1, y1, scale, rooms)

    img = img.resize((cw * scale, ch * scale), Image.NEAREST)
    draw = ImageDraw.Draw(img, "RGBA")

    def to_px(x: float, y: float) -> tuple[float, float]:
        return _mm_to_px(cal, x, y)

    vw = frame.data.get("vw") or (saved.data.get("vw") if saved else None) or {}
    no_go = _rects(vw.get("rect"))
    no_mop = _rects(vw.get("mop"))
    walls = _rects(vw.get("line"))
    for zones, color in ((no_go, COLOR_NO_GO), (no_mop, COLOR_NO_MOP)):
        for zx0, zy0, zx1, zy1 in zones:
            a, b = to_px(zx0, zy0), to_px(zx1, zy1)
            box = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
            draw.rectangle(box, fill=(*color, 60), outline=(*color, 220), width=2)
    for lx0, ly0, lx1, ly1 in walls:
        draw.line([to_px(lx0, ly0), to_px(lx1, ly1)], fill=(*COLOR_NO_GO, 255), width=3)

    path = _parse_path(frame.data.get("tr"))
    for line in path:
        if len(line) > 1:
            draw.line([to_px(*p) for p in line], fill=COLOR_PATH,
                      width=max(1, scale // 3), joint="curve")

    r = max(5, scale * 2)
    if frame.charger:
        cx, cy = to_px(frame.charger[0], frame.charger[1])
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*COLOR_CHARGER, 255),
                     outline=(255, 255, 255, 255), width=2)
    if frame.robot:
        import math

        rx, ry = to_px(frame.robot[0], frame.robot[1])
        rr = r * 1.3
        draw.ellipse([rx - rr, ry - rr, rx + rr, ry + rr], fill=(*COLOR_ROBOT, 255),
                     outline=(*COLOR_NO_MOP, 255), width=max(2, scale // 2))
        ang = math.radians(frame.robot[2])
        draw.line([(rx, ry), (rx + math.cos(ang) * rr, ry - math.sin(ang) * rr)],
                  fill=(*COLOR_NO_MOP, 255), width=max(2, scale // 2))

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)

    active = []
    for item in frame.data.get("sa") or []:
        if isinstance(item, list) and item:
            active.append(int(item[0]))
    if selected_rooms:
        active = selected_rooms

    return VacuumMap(
        image=buf.getvalue(), image_width=img.width, image_height=img.height,
        frame=frame, rooms=dict(sorted(rooms.items())), path=path, no_go=no_go,
        no_mop=no_mop, walls=walls, calibration=cal, active_rooms=active,
    )


def _room_geometry(classes, w, h, x0, y0, x1, y1, scale, rooms: dict[int, Room]) -> None:
    """Merge each room's pixels into rectangles (for hit-testing in the card)."""
    open_rects: dict[tuple[int, int, int], list[int]] = {}
    sums: dict[int, list[float]] = {rid: [0.0, 0.0, 0] for rid in rooms}
    for row in range(y0, y1):
        src_row = h - 1 - row
        runs: list[tuple[int, int, int]] = []
        start, current = None, None
        for col in range(x0, x1 + 1):
            c = classes[src_row * w + col] if col < x1 else None
            rid = c if (c is not None and c > 0 and c in rooms) else None
            if rid != current:
                if current is not None:
                    runs.append((start, col, current))
                start, current = col, rid
            if rid is not None:
                s = sums[rid]
                s[0] += col + 0.5
                s[1] += row + 0.5
                s[2] += 1
        next_open: dict[tuple[int, int, int], list[int]] = {}
        for run in runs:
            rect = open_rects.pop(run, None)
            if rect is None:
                rect = [run[0], row, run[1] - run[0], 0]
                rooms[run[2]].rects.append(rect)
            rect[3] += 1
            next_open[run] = rect
        open_rects = next_open
    for rid, room in rooms.items():
        room.rects = [[(x - x0) * scale, (y - y0) * scale, rw * scale, rh * scale]
                      for x, y, rw, rh in room.rects]
        s = sums[rid]
        if s[2]:
            room.center = ((s[0] / s[2] - x0) * scale, (s[1] / s[2] - y0) * scale)


def px_to_mm(cal: dict[str, float], px: float, py: float) -> tuple[int, int]:
    """Inverse of the renderer transform (image px -> robot mm)."""
    col = px / cal["scale"] + cal["crop_x"]
    row = cal["height"] - (py / cal["scale"] + cal["crop_y"])
    return int(col * cal["grid"] + cal["left"]), int(row * cal["grid"] + cal["top"])
