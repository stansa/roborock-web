"""Two simulated robots for trying the UI without hardware (`--demo`).

`demo-qx-revo-max` stands in for a QX Revo Max (roborock.vacuum.a294).
`demo-s7` stands in for an S7 (roborock.vacuum.a15). They are not dumps of
the real robots. The map is built as a genuine Roborock map binary and goes
through the same renderer as a live robot.
"""

from __future__ import annotations

import asyncio
import math
import struct
import time
from collections import deque
from typing import Any

from history import History, Run, estimate_model, freshness, grid_from_lines
from suspects import pin_name, suspects
from maprender import MapRenderer, RenderedMap
from robot import RoomNames, build_restriction_payload, clean_photo_id
from settings_codec import status_notices

W, H = 170, 124  # map size in 50mm blocks
TOP, LEFT = 450, 440
WALL, INSIDE = 0x01, 0xFF

ROOMS: dict[int, tuple[str, tuple[int, int, int, int]]] = {
    16: ("Living room", (4, 4, 92, 70)),
    17: ("Kitchen", (92, 4, 166, 50)),
    20: ("Hallway", (92, 50, 128, 120)),
    18: ("Bedroom", (4, 70, 64, 120)),
    19: ("Bathroom", (64, 70, 92, 120)),
    21: ("Office", (128, 50, 166, 120)),
}
# Door gaps (x0, y0, x1, y1) and which rooms they connect, with a pass-through point.
DOORS: list[tuple[tuple[int, int, int, int], int, int, tuple[float, float]]] = [
    ((91, 20, 93, 34), 16, 17, (91.5, 27)),
    ((91, 55, 93, 67), 16, 20, (91.5, 61)),
    ((40, 69, 55, 71), 16, 18, (47.5, 69.5)),
    ((91, 90, 93, 102), 19, 20, (91.5, 96)),
    ((127, 80, 129, 94), 20, 21, (127.5, 87)),
    ((98, 49, 124, 51), 17, 20, (111, 49.5)),
]
CHARGER = (30.0, 5.0)
DOCKED_POS = (30.0, 9.0)
SPEED = 26.0  # blocks per second, sped up for the demo

FAN = [("quiet", 101), ("balanced", 102), ("turbo", 103), ("max", 104), ("max_plus", 108), ("off", 105),
       ("smart_mode", 110), ("custom", 106)]
WATER = [("off", 200), ("low", 201), ("medium", 202), ("high", 203), ("smart_mode", 209), ("custom", 204)]
MOP = [("standard", 300), ("deep", 301), ("deep_plus", 303), ("fast", 304), ("smart_mode", 306), ("custom", 302)]
PRESETS = {
    "vacuum": (102, 200, 300),
    "vac_and_mop": (102, 202, 300),
    "mop": (105, 202, 300),
    "custom": (106, 204, 302),
    "smart_mode": (110, 209, 306),
}
S7_PRESETS = {
    "vacuum": (102, 200, 300),
    "vac_and_mop": (102, 202, 300),
    "mop": (105, 202, 300),
    "custom": (106, 204, 302),
}
S7_FAN = [("quiet", 101), ("balanced", 102), ("turbo", 103), ("max", 104), ("off", 105), ("custom", 106)]
S7_WATER = [("off", 200), ("mild", 201), ("standard", 202), ("intense", 203), ("custom", 204)]
S7_MOP = [("standard", 300), ("deep", 301), ("custom", 302)]


def _grid() -> bytearray:
    room_at = [[0] * W for _ in range(H)]
    for rid, (_, (x0, y0, x1, y1)) in ROOMS.items():
        for y in range(y0, y1):
            for x in range(x0, x1):
                room_at[y][x] = rid
    px = bytearray(W * H)
    for y in range(H):
        for x in range(W):
            rid = room_at[y][x]
            if not rid:
                continue
            edge = any(
                not (0 <= nx < W and 0 <= ny < H) or room_at[ny][nx] != rid
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
            )
            # Interior walls: only draw on one side so they stay 1 block thick.
            outer = any(
                not (0 <= nx < W and 0 <= ny < H) or room_at[ny][nx] == 0
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
            )
            inner = (x + 1 < W and room_at[y][x + 1] not in (0, rid)) or (
                y + 1 < H and room_at[y + 1][x] not in (0, rid)
            )
            px[y * W + x] = WALL if edge and (outer or inner) else (rid << 3) | 7
    for (x0, y0, x1, y1), *_ in DOORS:
        for y in range(y0, y1):
            for x in range(x0, x1):
                if room_at[y][x] and not _on_outer(room_at, x, y):
                    px[y * W + x] = (room_at[y][x] << 3) | 7
    # A sofa and a kitchen island, as the robot would see them.
    for (x0, y0, x1, y1) in ((20, 46, 58, 54), (118, 22, 146, 30)):
        for y in range(y0, y1):
            for x in range(x0, x1):
                if x in (x0, x1 - 1) or y in (y0, y1 - 1):
                    px[y * W + x] = 0x08
    return px


def _on_outer(room_at, x, y) -> bool:
    return any(
        not (0 <= nx < W and 0 <= ny < H) or room_at[ny][nx] == 0
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
    )


GRID = _grid()


def _carpets() -> bytes:
    """One byte per pixel, bit 1 = carpet: a living room rug and a bedroom rug."""
    sub = bytearray(W * H)
    for (x0, y0, x1, y1) in ((52, 12, 84, 34), (16, 86, 42, 104)):
        for y in range(y0, y1):
            for x in range(x0, x1):
                if GRID[y * W + x] & 7 == 7:
                    sub[y * W + x] = 1
    return bytes(sub)


CARPETS = _carpets()


def _mm(p: tuple[float, float]) -> tuple[int, int]:
    return int((LEFT + p[0]) * 50), int((TOP + p[1]) * 50)


def _block(btype: int, header_extra: bytes, data: bytes) -> bytes:
    return struct.pack("<HHI", btype, 8 + len(header_extra), len(data)) + header_extra + data


def _rect_mm(x0: float, y0: float, x1: float, y1: float) -> tuple[int, ...]:
    """Zone corners in the order the app uses: top-left, top-right, bottom-right, bottom-left."""
    return (*_mm((x0, y1)), *_mm((x1, y1)), *_mm((x1, y0)), *_mm((x0, y0)))


def build_map(
    robot: tuple[float, float],
    angle: float,
    path: list[tuple[float, float]],
    seq: int,
    grid: bytes = bytes(GRID),
    walls: list[tuple[int, ...]] = (),  # type: ignore[assignment]
    no_go: list[tuple[int, ...]] = (),  # type: ignore[assignment]
    no_mop: list[tuple[int, ...]] = (),  # type: ignore[assignment]
    carpets: bytes = CARPETS,
    *,
    mopping: bool = False,
    obstacles: list[tuple[int, int, int]] = (),  # type: ignore[assignment]
    no_carpet: list[tuple[int, ...]] = (),  # type: ignore[assignment]
    zones: list[tuple[int, int, int, int]] = (),  # type: ignore[assignment]
    goto: tuple[float, float] | None = None,
    goto_path: list[tuple[float, float]] = (),  # type: ignore[assignment]
    fixtures: bool = False,
) -> bytes:
    blocks = [
        _block(1, b"", struct.pack("<ii", *_mm(CHARGER))),
        _block(2, struct.pack("<iiii", TOP, LEFT, H, W), bytes(grid)),
        _block(17, b"", carpets),
    ]
    for btype, items, fmt in ((10, walls, "<4H"), (9, no_go, "<8H"), (12, no_mop, "<8H")):
        if items:
            blocks.append(_block(btype, struct.pack("<H", len(items)), b"".join(struct.pack(fmt, *i) for i in items)))
    if len(path) > 1:
        pts = b"".join(struct.pack("<hh", *_mm(p)) for p in path)
        blocks.append(_block(3, struct.pack("<III", len(path), 2, int(angle)), pts))
        # Which path points were mopped (the robot sends this as a mask over the path).
        blocks.append(_block(18, b"", bytes([1 if mopping else 0] * len(path))))
    if obstacles:
        blocks.append(_block(13, struct.pack("<H", len(obstacles)), b"".join(struct.pack("<5H", x, y, kind, 9, 10) for x, y, kind in obstacles)))
    if no_carpet:
        blocks.append(_block(19, struct.pack("<H", len(no_carpet)), b"".join(struct.pack("<8H", *a) for a in no_carpet)))
    if zones:
        blocks.append(_block(6, struct.pack("<H", len(zones)), b"".join(struct.pack("<4H", *z) for z in zones)))
    if goto:
        blocks.append(_block(7, b"", struct.pack("<HH", *_mm(goto))))
        if len(goto_path) > 1:
            pts = b"".join(struct.pack("<hh", *_mm(p)) for p in goto_path)
            blocks.append(_block(5, struct.pack("<III", len(goto_path), 2, 0), pts))
    if fixtures:
        blocks.extend(_fixture_blocks())
    blocks.append(_block(8, b"", struct.pack("<iii", *_mm(robot), int(angle))))
    body = b"".join(blocks)
    header = b"rr" + struct.pack("<HIHHII", 20, 20 + len(body), 1, 0, 0, seq)
    return header + body


def _furniture_record(rect: tuple[float, float, float, float], type_id: int, furniture_id: int) -> bytes:
    """One 23-byte furniture record: four corners, then percent, type, subtype, edit, id."""
    return struct.pack("<8HHBBBBB", *_rect_mm(*rect), 0, 86, type_id, 0, 0, furniture_id)


def _curtain_record(rect: tuple[float, float, float, float]) -> bytes:
    """One 20-byte curtain record: four corners, status, extra."""
    return struct.pack("<10H", *_rect_mm(*rect), 1, 0)


def _fixture_blocks() -> list[bytes]:
    """Sample objects a Q-series map carries and the stock parser used to drop.

    Positions match the sofa and island already painted into the floor, plus a
    curtain and two thresholds on doorways. The byte layouts are the published
    V1 ones (furniture 23 bytes, curtain 20 bytes, sills the same quad as a no-go).
    """
    furniture = b"".join((
        _furniture_record((20, 46, 58, 54), 4, 1),  # sofa
        _furniture_record((118, 22, 146, 30), 5, 2),  # kitchen island
    ))
    curtain = _curtain_record((90.4, 19, 93.6, 35))  # living room / kitchen doorway
    sill = struct.pack("<8H", *_rect_mm(88, 60, 96, 63))  # hallway door
    smart = struct.pack("<8H", *_rect_mm(40, 68, 55, 72))  # bedroom door
    low = struct.pack("<I8H", 0, *_rect_mm(132, 54, 148, 64))
    removed = struct.pack("<I8H", 0, *_rect_mm(150, 102, 164, 116))
    return [
        _block(25, struct.pack("<H", 2), furniture),
        _block(59, struct.pack("<H", 1), curtain),
        _block(28, struct.pack("<H", 1), sill),
        _block(31, struct.pack("<H", 1), smart),
        _block(52, struct.pack("<H", 1), low),
        _block(47, struct.pack("<H", 1), removed),
    ]


def _room_of(p: tuple[float, float]) -> int | None:
    for rid, (_, (x0, y0, x1, y1)) in ROOMS.items():
        if x0 <= p[0] < x1 and y0 <= p[1] < y1:
            return rid
    return None


def _route(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:
    """Walk through door points from a's room to b's room, around the furniture."""
    pts = _doors(a, b)
    out: list[tuple[float, float]] = []
    for p, q in zip([a, *pts], pts):
        out += _detour(p, q) + [q]
    return out


def _detour(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:
    """Corners to drive round when the straight line from a to b crosses furniture."""
    for ex0, ey0, ex1, ey1 in UNREACHABLE:
        x0, y0, x1, y1 = ex0 - 3, ey0 - 3, ex1 + 3, ey1 + 3  # keep the swath off it too
        steps = max(1, int(math.dist(a, b) * 2))
        if not any(x0 < a[0] + (b[0] - a[0]) * i / steps < x1 and y0 < a[1] + (b[1] - a[1]) * i / steps < y1
                   for i in range(steps + 1)):
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        sides: dict[bool, list[tuple[float, float]]] = {True: [], False: []}
        for c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            sides[dx * (c[1] - a[1]) - dy * (c[0] - a[0]) > 0].append(c)
        # Go round on whichever side is shorter, corners in the order you meet them.
        ways = [sorted(cs, key=lambda c: (c[0] - a[0]) * dx + (c[1] - a[1]) * dy) for cs in sides.values() if cs]
        return min(ways, key=lambda w: sum(math.dist(p, q) for p, q in zip([a, *w], [*w, b])))
    return []


def _doors(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:
    ra, rb = _room_of(a), _room_of(b)
    if ra is None or rb is None or ra == rb:
        return [b]
    prev: dict[int, tuple[int, tuple[float, float]] | None] = {ra: None}
    q = deque([ra])
    while q:
        r = q.popleft()
        for _, r1, r2, pt in DOORS:
            for x, y in ((r1, r2), (r2, r1)):
                if x == r and y not in prev:
                    prev[y] = (r, pt)
                    q.append(y)
    pts: list[tuple[float, float]] = [b]
    r = rb
    while prev.get(r):
        r, pt = prev[r]  # type: ignore[misc]
        pts.append(pt)
    return list(reversed(pts))


# Spots the robot can't get to: under the bed, the sofa and the kitchen island, the office desk.
UNREACHABLE: list[tuple[int, int, int, int]] = [(4, 96, 28, 120), (20, 46, 58, 54), (118, 22, 146, 30), (148, 102, 166, 120)]


# Things that stood on the floor for a while, for the Suspects view: (spot, from, to in hours
# ago). A laundry basket by the kitchen door that's gone now, a shopping bag at the far end of
# the kitchen that's still there, a beanbag in the living room that's gone (and has a name),
# and a bag dropped in the hallway once (one run isn't enough to be a suspect).
CLUTTER: list[tuple[tuple[int, int, int, int], float, float]] = [
    ((100, 8, 111, 19), 400, 150),
    ((148, 36, 158, 46), 130, 0),
    ((62, 28, 74, 40), 490, 300),
    ((100, 88, 108, 96), 150, 140),
]
CLUTTER_NAMES = [((68, 34), "Beanbag")]  # demo blocks, as the user would have named it


def _lane(x0: float, x1: float, a: float, b: float, y: float, clutter: list[tuple[int, int, int, int]] = ()) -> list[tuple[float, float]]:  # type: ignore[assignment]
    """One left-to-right lane from a to b at height y, inside a room spanning x0..x1, that
    stops short of what the robot can't reach by a wall and drives around the rest."""
    pts: list[tuple[float, float]] = []
    for ex0, ey0, ex1, ey1 in sorted([*UNREACHABLE, *clutter]):
        if not (ey0 - 3 < y < ey1 + 3 and ex0 < b and ex1 > a):
            continue
        if ex0 <= x0:  # against the left wall: start past it
            a = max(a, ex1 + 3)
        elif ex1 >= x1:  # against the right wall: stop before it
            b = min(b, ex0 - 3)
        elif ex0 - 3 > a:  # in the open: go round, on the nearer side
            yd = ey1 + 3 if ey1 - y < y - ey0 else ey0 - 3
            pts += [(a, y), (ex0 - 3, y), (ex0 - 3, yd), (ex1 + 3, yd), (ex1 + 3, y)]
            a = ex1 + 3
    return pts + [(a, y), (b, y)] if b > a else pts


def _lanes(rect: tuple[float, float, float, float], step: float = 4, clutter: list[tuple[int, int, int, int]] = ()) -> list[tuple[float, float]]:  # type: ignore[assignment]
    """Back-and-forth lanes over a room, the way the robot cleans one."""
    x0, y0, x1, y1 = rect
    pts: list[tuple[float, float]] = []
    y, flip = y0 + 3, False
    while y <= y1 - 3:
        row = _lane(x0, x1, x0 + 3, x1 - 3, y, clutter)
        pts.extend(reversed(row) if flip else row)
        y += step
        flip = not flip
    return pts


def _clean_path(rooms: list[int]) -> list[tuple[float, float]]:
    """A whole run: from the dock through the rooms, lane by lane, and back."""
    path: list[tuple[float, float]] = [DOCKED_POS]
    for rid in rooms:
        lanes = _lanes(ROOMS[rid][1])
        if lanes:
            path += _route(path[-1], lanes[0]) + lanes
    return path + _route(path[-1], DOCKED_POS) + [DOCKED_POS]


def _grid_lines(path: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Demo blocks (y up) to map grid blocks (y down)."""
    return [[(x, H - 1 - y) for x, y in path]]


def _area(rooms: list[int]) -> float:
    return round(sum((r[2] - r[0]) * (r[3] - r[1]) for r in (ROOMS[i][1] for i in rooms)) * 0.0025, 1)


# The last three weeks, newest first: (hours ago, rooms, mopped). The kitchen gets mopped
# most days; the office and the bedroom have been left a while, so they're due.
HISTORY: list[tuple[float, list[int], bool]] = [
    (3, [17], True), (27, [16, 20], False), (50, [17], True), (98, [16, 20, 19], True),
    (122, [17], True), (146, [21, 20], False), (170, [17, 16], False), (218, [18, 19], True),
    (242, [17], True), (266, [16, 20, 21], False), (314, [17, 19], True), (362, [16, 17, 20, 21, 19], True),
    (386, [17], True), (434, [16, 17, 20], False), (482, [16, 17, 20, 18, 19, 21], True),
]
# Before that, four more weeks of the usual: the kitchen every day, the living room and the
# hallway every other day, so there's enough history to tell clutter from the route.
HISTORY += [(24 * d + 3, [17, 16, 20] if d % 2 else [17], d % 2 == 0) for d in range(21, 49)]
INTERVALS = {17: 2, 16: 3, 20: 3, 21: 3, 18: 7, 19: 7}  # days between cleans, per room


def _history() -> tuple[History, list[tuple[float, float]]]:
    """Made-up history for the demo, plus the path of its last run (which the map shows)."""
    history = History(None)
    now = time.time()
    last: list[tuple[float, float]] = []
    for hours, rooms, mopped in reversed(HISTORY):
        last = _clean_path(rooms)
        clutter = [spot for spot, start, end in CLUTTER if start >= hours >= end]
        # Only the lanes count as cleaning; driving between rooms doesn't.
        lines = [line for rid in rooms for line in _grid_lines(_lanes(ROOMS[rid][1], clutter=clutter))]
        area = _area(rooms)
        # Mopping is slower, and the mop gets washed on the way: about 80 s per m² against 50.
        duration = int(150 + area * 80) if mopped else int(90 + area * 50)
        end = int(now - hours * 3600)
        history.add(Run(
            id=f"demo-{end}", begin=end - duration, end=end, duration=duration, area=area, complete=True,
            map_flag=0, source="demo", mode="vac_and_mop" if mopped else "vacuum",
            grid=grid_from_lines(lines, lines if mopped else [], LEFT, TOP + H - 1, W, H),
        ))
    history.created = history.runs[0].begin
    for rid, days in INTERVALS.items():
        history.set_interval(0, rid, days)
    for (x, y), name in CLUTTER_NAMES:
        history.name_suspect(0, LEFT + x, TOP + y, name)  # demo blocks (y up) to robot blocks
    return history, last


_SHOES_PNG: bytes | None = None


def _shoes_png() -> bytes:
    """A small stand-in image. The live robot sends a real photo block instead."""
    global _SHOES_PNG
    if _SHOES_PNG is None:
        import io

        from PIL import Image, ImageDraw

        img = Image.new("RGB", (160, 120), (36, 24, 64))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((28, 48, 132, 100), radius=16, fill=(245, 240, 232))
        draw.ellipse((40, 28, 72, 62), fill=(245, 240, 232))
        draw.ellipse((88, 28, 120, 62), fill=(245, 240, 232))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        _SHOES_PNG = buf.getvalue()
    return _SHOES_PNG


class DemoController:
    def __init__(self, profile: str = "qx") -> None:
        self.profile = profile
        qx = profile != "s7"
        self.duid = "demo-qx-revo-max" if qx else "demo-s7"
        self.label = "QX Revo Max (demo)" if qx else "S7 (demo)"
        self.model = "roborock.vacuum.a294" if qx else "roborock.vacuum.a15"
        self.product_name = "QX Revo Max" if qx else "S7"
        self.presets = PRESETS if qx else S7_PRESETS
        self.fan_options = FAN if qx else S7_FAN
        self.water_options = WATER if qx else S7_WATER
        self.mop_options = MOP if qx else S7_MOP
        self._renderer = MapRenderer()
        self._map: RenderedMap | None = None
        self._map_key: tuple | None = None
        self.state = "charging"
        self.battery = 100
        self.in_cleaning = "complete"
        self.fan, self.water, self.mop = self.presets["vac_and_mop"]
        self.repeat = 1  # passes when cleaning everywhere
        self.pos = DOCKED_POS
        self.angle = 90.0
        self.history, self.path = _history()
        self.error: str | None = None  # set with the demo_error action, to try the error help
        self.dock_error: str | None = None
        self._fresh: tuple[tuple, dict[str, Any]] | None = None
        self._sus: tuple[tuple, dict[str, Any]] | None = None
        self._run_begin = 0.0
        self._route: list[tuple[float, float]] = []
        self._route_kind = ""
        self._last_tick = time.monotonic()
        self._busy_until = 0.0
        self.clean_time = 0.0
        self.clean_area = 0.0
        carpet = {
            "enabled": True,
            "current_integral": 450,
            "current_high": 500,
            "current_low": 400,
            "stall_time": 10,
            "raw": {"enable": 1, "current_integral": 450, "current_high": 500, "current_low": 400, "stall_time": 10},
        }
        self.settings_state: dict[str, Any] = {
            "volume": 60,
            "dnd": {"enabled": True, "start": "22:00", "end": "08:00"},
            "child_lock": False,
            "led": True,
            "flow_led": None,
            "carpet_boost": True,
            "carpet_mode": carpet,
            "schedules": [{"id": "morning", "enabled": True, "cron": "0 8 * * 1,2,3,4,5"}],
            "room_modes": {
                "rooms": [{"segment": 16, "fan": 103, "water": 203 if qx else 203, "mop": 301, "repeat": 2,
                           "clean_then_mop": False}],
                "clean_then_mop": qx,
                "repeat": True,
            },
        }
        if qx:
            self.settings_state.update({
                "carpet_clean": {"code": 0, "value": "rise", "options": ["rise", "avoid", "ignore", "cross"]},
                "carpet_deep": {"enabled": False},
                "collision_avoid": {"enabled": True},
                "offpeak": {"enabled": False, "start": "00:00", "end": "07:00"},
                "dust_mode": {"value": "balanced", "options": ["smart", "light", "balanced", "max"]},
                "dust_frequency": {"value": "balanced", "options": ["off", "balanced", "high"], "binary": False},
                "wash_mode": {"value": "balanced", "options": ["light", "balanced", "deep", "smart"]},
                "smart_wash": {"enabled": True, "interval": 1200, "interval_options": [600, 900, 1200, 1500, 1800]},
                "mop_dryer": {
                    "enabled": True, "dry_time": 10800, "dry_time_options": [7200, 10800, 14400],
                    "on": {"cliff_on": 1, "cliff_off": 1, "count": 1, "dry_time": 10800, "dry_heating_film_time": 7200},
                    "off": {"cliff_on": 1, "cliff_off": 1, "count": 1},
                },
            })
        # Editable map state (the real robot keeps this on its side).
        self.grid = bytearray(GRID)
        self.names = {rid: name for rid, (name, _) in ROOMS.items()}
        self.nicknames = RoomNames(None)
        self.walls: list[tuple[int, ...]] = [(*_mm((92, 88)), *_mm((92, 104)))]  # bathroom door
        self.no_go: list[tuple[int, ...]] = [_rect_mm(150, 6, 162, 15)]  # pet bowls
        self.no_mop: list[tuple[int, ...]] = [_rect_mm(14, 84, 44, 106)]  # bedroom rug
        self._edit_rev = 0
        # Things the robot "spotted" on its last run: (x mm, y mm, obstacle type code).
        self.obstacles = [
            (*_mm((40, 40)), 0),  # cable by the sofa
            (*_mm((96, 63)), 2),  # shoes at the hallway door
            (*_mm((152, 40)), 1),  # pet waste in the kitchen
            (*_mm((50, 112)), 10),  # clothes in the bedroom
            # Bumps it couldn't name: strung along the wall by the bedroom door, and at the kitchen door.
            *((*_mm((x, 66)), 99) for x in (12, 15, 18, 22, 27, 31, 34)),
            *((*_mm((89, y)), 99) for y in (23, 27, 31)),
        ]
        self.no_carpet = [_rect_mm(74, 14, 84, 22)]  # "this corner of the rug isn't carpet"
        self.active_zone: tuple[int, int, int, int] | None = None
        self.goto_target: tuple[float, float] | None = None
        self.consumables = {
            "main_brush_work_time": 412000, "side_brush_work_time": 655000, "filter_work_time": 210000,
            "sensor_dirty_time": 99000, "strainer_work_times": 40, "cleaning_brush_work_times": 120,
            "dust_collection_work_times": 61,
        }

    # ---------- simulation ----------

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last_tick = now - self._last_tick, now
        if self._busy_until and now >= self._busy_until:
            self._busy_until = 0.0
            self.state = "charging"
        if self.state in ("charging", "charging_complete"):
            self.battery = min(100, self.battery + dt * 0.5)
            self.state = "charging_complete" if self.battery >= 100 else "charging"
            return
        if not self._route or self.state in ("paused", "idle", "error") or self.error:
            return
        step = SPEED * dt
        moved = 0.0
        while step > 0 and self._route:
            tx, ty = self._route[0]
            dx, dy = tx - self.pos[0], ty - self.pos[1]
            dist = math.hypot(dx, dy)
            if dist > 0.01:
                self.angle = math.degrees(math.atan2(dy, dx))
            if dist <= step:
                self.pos = (tx, ty)
                self._route.pop(0)
                step -= dist
                moved += dist
            else:
                self.pos = (self.pos[0] + dx / dist * step, self.pos[1] + dy / dist * step)
                moved += step
                step = 0
            self.path.append(self.pos)
        if self.state not in ("returning_home",):
            self.clean_time += dt * 6  # sped up like the motion
            self.clean_area += moved * 0.05 * 0.2
            self.battery = max(5, self.battery - dt * 0.12)
        if not self._route:
            self._arrived()

    def _arrived(self) -> None:
        self.goto_target = None
        if self._route_kind != "clean":
            self.active_zone = None
        if self._route_kind == "dock":
            self.pos, self.angle = DOCKED_POS, 90.0
            self.state = "charging"
            self.in_cleaning = "complete"
        elif self._route_kind == "goto":
            self.state = "idle"
        else:
            self._record_run()
            self._go_dock()

    def _mode_name(self) -> str:
        if self.fan == 110 or self.water == 209 or self.mop == 306:
            return "smart_mode"
        if self.fan == 106 or self.water == 204 or self.mop == 302:
            return "custom"
        if self.water == 200:
            return "vacuum"
        if self.fan == 105:
            return "mop"
        return "vac_and_mop"

    def _record_run(self) -> None:
        """Keep the run that just finished, like the real app does."""
        end = int(time.time())
        lines = _grid_lines(self.path)
        self.history.add(Run(
            id=f"demo-{end}", begin=int(self._run_begin), end=end, duration=int(self.clean_time),
            area=round(self.clean_area, 1), complete=True, map_flag=0, source="demo", mode=self._mode_name(),
            grid=grid_from_lines(lines, lines if self.water != 200 else [], LEFT, TOP + H - 1, W, H),
        ))

    def _set_passes(self, value: Any) -> None:
        if int(value) not in (1, 2):
            raise ValueError("Clean everywhere goes over the home once or twice")
        self.repeat = int(value)

    def _start(self, targets: list[tuple[float, float, float, float]], state: str, job: str) -> None:
        route: list[tuple[float, float]] = []
        cur = self.pos
        for rect in targets:
            snake = _lanes(rect)
            if not snake:
                continue
            route += _route(cur, snake[0]) + snake
            cur = snake[-1]
        self._route, self._route_kind = route, "clean"
        self.path = [self.pos]
        self._run_begin = time.time()
        self.active_zone = self.goto_target = None
        self.state, self.in_cleaning = state, job
        self.clean_time = self.clean_area = 0.0

    def _go_dock(self) -> None:
        self._route = _route(self.pos, DOCKED_POS) + [DOCKED_POS]
        self._route_kind = "dock"
        self.state = "returning_home"

    def _rendered(self) -> RenderedMap:
        key = (round(self.pos[0], 1), round(self.pos[1], 1), len(self.path), self._edit_rev, self.active_zone, self.goto_target)
        if self._map is None or key != self._map_key:
            path = self.path[:: max(1, len(self.path) // 1500)] + ([self.pos] if self.path else [])
            raw = build_map(
                self.pos, self.angle, path, len(self.path), self.grid, self.walls, self.no_go, self.no_mop,
                mopping=self.water != 200,
                obstacles=self.obstacles,
                no_carpet=self.no_carpet,
                zones=[self.active_zone] if self.active_zone else [],
                goto=self.goto_target,
                goto_path=[self.pos, *self._route] if self.goto_target else [],
                fixtures=self.profile != "s7",
            )
            self._map = self._renderer.render(raw)
            self._map_key = key
        assert self._map is not None
        return self._map

    # ---------- map editing ----------

    def _require_editable(self) -> None:
        if self.state not in ("charging", "charging_complete", "idle", "paused"):
            raise ValueError("Pause or dock the robot before editing the map")

    def _room_pixels(self, rid: int) -> list[int]:
        return [i for i, v in enumerate(self.grid) if v & 7 == 7 and v >> 3 == rid]

    def _room_rect(self, rid: int) -> tuple[float, float, float, float]:
        px = self._room_pixels(rid)
        if not px:
            raise ValueError(f"Room {rid} isn't on the map")
        xs, ys = [i % W for i in px], [i // W for i in px]
        return (min(xs), min(ys), max(xs) + 1, max(ys) + 1)

    def _merge(self, a: int, b: int) -> None:
        if a == b:
            raise ValueError("Pick two different rooms")
        pa, pb = set(self._room_pixels(a)), self._room_pixels(b)
        if not pa or not pb:
            raise ValueError("Room not found")
        # Rooms are separated by walls one block thick, so look two blocks out.
        steps = (1, -1, W, -W, 2, -2, 2 * W, -2 * W)
        if not any(i + d in pa for i in pb for d in steps):
            raise ValueError("Those rooms aren't next to each other")
        for i in pb:
            self.grid[i] = (a << 3) | 7
        self.names.pop(b, None)

    def _split(self, room: int, line: list[float]) -> None:
        ax, ay, bx, by = line
        ax, bx = ax / 50 - LEFT, bx / 50 - LEFT
        ay, by = ay / 50 - TOP, by / 50 - TOP
        px = self._room_pixels(room)
        if not px:
            raise ValueError("Room not found")
        used = {v >> 3 for v in self.grid if v & 7 == 7}
        new = next((n for n in range(16, 32) if n not in used), None)
        if new is None:
            raise ValueError("No room numbers left on this map")
        side = [i for i in px if (bx - ax) * (i // W - ay) - (by - ay) * (i % W - ax) > 0]
        if len(side) < 40 or len(px) - len(side) < 40:
            raise ValueError("Draw the line all the way across the room")
        for i in side:
            self.grid[i] = (new << 3) | 7

    # ---------- API (mirrors DeviceController) ----------

    async def status(self, force: bool = False) -> dict[str, Any]:
        self._tick()
        st = self.state
        phase = {
            "charging": "docked", "charging_complete": "docked", "paused": "paused", "idle": "idle",
            "returning_home": "returning", "emptying_the_bin": "dock", "washing_the_mop": "dock",
            "error": "error",
        }.get(st, "cleaning")
        mode = self._mode_name()
        qx = self.profile != "s7"
        return {
            "duid": self.duid, "name": self.label, "model": self.model, "product": self.product_name,
            "connected": True, "local": True, "state": st, "phase": phase,
            "links": {"local": True, "cloud": True, "ip": "192.168.1.42"},
            "job": self.in_cleaning != "complete", "job_type": self.in_cleaning,
            "battery": round(self.battery), "clean_time": int(self.clean_time),
            "clean_area": round(self.clean_area, 1), "clean_percent": None,
            "error": self.error, "dock_error": self.dock_error, "map_flag": 0,
            "mode": {
                "cleaning": mode, "cleaning_options": list(self.presets),
                "fan": self.fan, "fan_options": [{"code": c, "name": n} for n, c in self.fan_options],
                "water": self.water, "water_options": [{"code": c, "name": n} for n, c in self.water_options],
                "mop": self.mop, "mop_options": [{"code": c, "name": n} for n, c in self.mop_options],
                "repeat": self.repeat,
            },
            "dock": {
                "type": "qrevo_dock" if qx else "none",
                "can_empty": qx, "can_wash": qx, "can_dry": qx,
                "drying": False,
                "clean_water": "okay" if qx else None,
                "dirty_water": "okay" if qx else None,
                "dust_bag": "okay" if qx else None,
                # The QX stand-in reports a cleaning-solution bottle. The S7 does not.
                "clean_fluid": "okay" if qx else None,
            },
            "notices": status_notices(valley_electricity=qx),
            "capabilities": self.capabilities(),
            "spot_supported": True,
        }

    async def map(self, since: str | None = None, img: str | None = None) -> dict[str, Any]:
        self._tick()
        m = self._rendered()
        names = {**self.names, **self.nicknames.get(self.duid)}
        version = m.payload_version(names)
        if since and since == version:
            return {"available": True, "version": version, "unchanged": True}
        payload = m.as_payload(names, self.names, images=img != m.image_version)
        # The demo map binary has no photo block. Tag the shoes marker so the viewer
        # can be tried without inventing a protocol frame.
        for item in payload.get("obstacles") or []:
            if item.get("label") == "Shoes":
                item["photo"] = True
                item["photo_id"] = "demo-shoes"
                break
        payload.update(available=True, maps=[{"flag": 0, "name": "Home"}], current_map=0)
        return payload

    async def obstacle_photo(self, photo_id: str) -> tuple[bytes, str]:
        photo_id = clean_photo_id(photo_id)
        if photo_id != "demo-shoes":
            raise ValueError("Unknown photo")
        return _shoes_png(), "image/png"

    async def estimates(self) -> dict[str, Any]:
        return estimate_model(self.history)

    async def freshness(self) -> dict[str, Any]:
        self._tick()
        m = self._rendered()
        key = (self.history.rev, m.version, int(time.time() // 60))
        if self._fresh is None or self._fresh[0] != key:
            self._fresh = (key, await asyncio.to_thread(freshness, self.history, m, 0))
        return self._fresh[1]

    async def suspects(self) -> dict[str, Any]:
        self._tick()
        m = self._rendered()
        key = (self.history.rev, m.image_version)
        if self._sus is None or self._sus[0] != key:
            self._sus = (key, await asyncio.to_thread(suspects, self.history, m, 0))
        return self._sus[1]

    async def name_suspect(self, x: int, y: int, name: str) -> dict[str, Any]:
        pin_name(self.history, await self.suspects(), 0, x, y, name)
        return await self.suspects()

    # Cleaning Wrapped and the Freshness replay, worked out on demand.
    async def recap(self, days: int = 30) -> dict[str, Any]:
        from history import recap

        self._tick()
        return await asyncio.to_thread(recap, self.history, self._rendered(), 0, days)

    async def timelapse(self, days: int = 30) -> dict[str, Any]:
        from history import timelapse

        self._tick()
        return await asyncio.to_thread(timelapse, self.history, self._rendered(), 0, days)

    async def settings(self) -> dict[str, Any]:
        await asyncio.sleep(0.25)
        limits = {
            "main_brush_work_time": ("Main brush", 1080000, "s"), "side_brush_work_time": ("Side brush", 720000, "s"),
            "filter_work_time": ("Filter", 540000, "s"), "sensor_dirty_time": ("Sensors", 108000, "s"),
            "strainer_work_times": ("Dock strainer", 150, "uses"),
            "cleaning_brush_work_times": ("Dock brush", 300, "uses"),
            "dust_collection_work_times": ("Dust bag", 90, "uses"),
        }
        cons = []
        dock_parts = {"strainer_work_times", "cleaning_brush_work_times", "dust_collection_work_times"}
        for key, used in self.consumables.items():
            if self.profile == "s7" and key in dock_parts:
                continue
            name, limit, unit = limits[key]
            left = max(0, limit - used)
            cons.append({"key": key, "name": name, "unit": unit, "used": used, "limit": limit, "left": left,
                         "percent": round(100 * left / limit)})
        return {
            **self.settings_state,
            "consumables": cons,
            "summary": {
                "total_time": 412 * 3600, "total_area": 3184.5, "count": 157, "dust_collections": 61,
                "last": {"begin": int(time.time()) - 86400, "end": int(time.time()) - 86400 + 2900,
                         "duration": 2900, "area": 61.2, "complete": True,
                         "avoid_count": 4, "wash_count": 2 if self.profile != "s7" else None},
            },
            "routines": [{"id": 1, "name": "After dinner"}, {"id": 2, "name": "Kitchen quick mop"}],
            "network": {"ip": "192.168.1.42", "ssid": "Home", "rssi": -52},
            "device": {"duid": self.duid, "name": self.label, "model": self.model,
                       "product": self.product_name, "firmware": "02.18.52", "serial": "DEMO0000000000", "local": True},
            "connected": True,
            "capabilities": self.capabilities(),
        }

    def capabilities(self) -> dict[str, Any]:
        from types import SimpleNamespace

        from capabilities import capabilities_payload

        qx = self.profile != "s7"
        flags = {
            "is_smart_clean_mode_set_supported": qx,
            "is_water_slide_mode_supported": qx,
            "is_support_water_mode": True,
            "is_pure_clean_mop_supported": True,
            "is_customized_clean_supported": True,
            "is_clean_route_setting_supported": True,
            "is_clean_count_setting_supported": True,
            "is_max_plus_mode_supported": qx,
            "is_carpet_supported": qx,
            "is_carpet_deep_clean_supported": qx,
            "is_supported_drying": qx,
            "is_dust_collection_setting_supported": qx,
            "is_collect_dust_mode_supported": qx,
            "is_supported_valley_electricity": qx,
            "is_set_child_supported": True,
            "is_led_status_switch_supported": True,
            "is_flow_led_setting_supported": False,
            "is_avoid_collision_supported": qx,
            "is_two_gears_no_collision_supported": False,
            "is_multi_floor_supported": True,
            "is_support_backup_map": qx,
            "is_hot_wash_towel_supported": False,
            "is_clean_then_mop_mode_supported": qx,
            "is_custom_clean_mode_count_supported": True,
            "is_mop_shake_module_supported": not qx,
            "is_auto_collection_2_supported": qx,
            "is_room_name_supported": True,
            "is_mop_forbidden_supported": True,
        }
        features = SimpleNamespace(**flags, dock_features=SimpleNamespace(
            is_collectable=qx, is_washable=qx, is_dryable=qx,
        ))
        device = SimpleNamespace(
            duid=self.duid, name=self.label,
            product=SimpleNamespace(model=self.model, name=self.product_name),
        )
        return capabilities_payload(device, features)

    def _need(self, key: str) -> Any:
        value = self.settings_state.get(key)
        if value is None:
            raise ValueError("Not supported by this robot")
        return value

    async def action(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        self._tick()
        s = self.settings_state
        match name:
            case "start" | "resume":
                if name == "start" and "repeat" in params:
                    self._set_passes(params["repeat"])
                if self.state == "paused" and self._route:
                    self.state = "cleaning" if self.in_cleaning != "segment_clean_not_complete" else "segment_cleaning"
                else:
                    self._start([r for _, r in ROOMS.values()], "cleaning", "global_clean_not_complete")
            case "pause":
                if self.state not in ("charging", "charging_complete"):
                    self.state = "paused"
            case "stop":
                self._route, self.state, self.in_cleaning = [], "idle", "complete"
                self.active_zone = self.goto_target = None
            case "dock":
                self._go_dock()
            case "clean_rooms":
                ids = [int(r) for r in params.get("rooms", [])]
                if not ids:
                    raise ValueError("Pick at least one room")
                self._start([self._room_rect(i) for i in ids], "segment_cleaning", "segment_clean_not_complete")
            case "clean_zone":
                x0, y0, x1, y1 = (float(v) / 4 for v in params["rect"])
                # base px -> blocks (image rows are flipped)
                rect = (min(x0, x1), H - 1 - max(y0, y1), max(x0, x1), H - 1 - min(y0, y1))
                self._start([rect], "zoned_cleaning", "zone_clean_not_complete")
                self.active_zone = (*_mm((rect[0], rect[1])), *_mm((rect[2], rect[3])))
            case "goto":
                target = (float(params["x"]) / 4, H - 1 - float(params["y"]) / 4)
                self._route, self._route_kind = _route(self.pos, target) + [target], "goto"
                self.path = [self.pos]
                self.state = "going_to_target"
                self.goto_target = target
                self.active_zone = None
            case "set_repeat":
                self._set_passes(params["repeat"])
            case "set_cleaning_mode":
                if params["mode"] not in self.presets:
                    raise ValueError("Not supported by this robot")
                self.fan, self.water, self.mop = self.presets[params["mode"]]
            case "set_fan":
                self.fan = int(params["code"])
            case "set_water":
                self.water = int(params["code"])
            case "set_mop":
                self.mop = int(params["code"])
            case "empty_bin" | "stop_empty" | "wash_mop" | "stop_wash" | "dry_start" | "dry_stop":
                if self.profile == "s7":
                    raise ValueError("Not supported by this robot")
                if name == "empty_bin":
                    self.state, self._busy_until = "emptying_the_bin", time.monotonic() + 6
                elif name == "wash_mop":
                    self.state, self._busy_until = "washing_the_mop", time.monotonic() + 8
                elif name in ("stop_empty", "stop_wash"):
                    self.state, self._busy_until = "charging", 0.0
            case "set_volume":
                s["volume"] = int(params["value"])
            case "set_dnd":
                s["dnd"] = {"enabled": bool(params.get("enabled")), "start": params.get("start", "22:00"),
                            "end": params.get("end", "08:00")}
            case "set_child_lock" | "set_led" | "set_carpet_boost":
                key = name.removeprefix("set_")
                if s.get(key) is None:
                    raise ValueError("Not supported by this robot")
                s[key] = bool(params["on"])
                if key == "carpet_boost" and isinstance(s.get("carpet_mode"), dict):
                    from settings_codec import carpet_mode_update

                    updated = carpet_mode_update(
                        s["carpet_mode"].get("raw") or s["carpet_mode"], bool(params["on"])
                    )[0]
                    mode = s["carpet_mode"]
                    mode["raw"] = updated
                    mode["enabled"] = bool(updated.get("enable"))
                    for field in ("current_integral", "current_high", "current_low", "stall_time"):
                        if field in updated:
                            mode[field] = updated[field]
                    s[key] = mode["enabled"]
            case "set_mop_dryer":
                self._need("mop_dryer")["enabled"] = bool(params["on"])
            case "set_mop_dryer_time":
                dryer = self._need("mop_dryer")
                from types import SimpleNamespace

                from settings_codec import DRY_TIME_OPTIONS, dryer_setting_payload

                dry_time = int(params["dry_time"])
                if dry_time not in DRY_TIME_OPTIONS and dry_time != dryer.get("dry_time"):
                    raise ValueError("Unsupported drying duration")
                payload = dryer_setting_payload(
                    SimpleNamespace(
                        status=1 if dryer["enabled"] else 0,
                        on=SimpleNamespace(**dryer["on"]),
                        off=SimpleNamespace(**dryer["off"]),
                    ),
                    dry_time=dry_time,
                )
                dryer["dry_time"] = payload["on"]["dry_time"]
                dryer["on"] = payload["on"]
                dryer["enabled"] = payload["status"] == 1
            case "set_dust_mode":
                dust = self._need("dust_mode")
                if params["value"] not in dust["options"]:
                    raise ValueError("Unsupported auto-empty mode")
                dust["value"] = params["value"]
            case "set_dust_frequency":
                freq = self._need("dust_frequency")
                if params["value"] not in freq["options"]:
                    raise ValueError("Unsupported auto-empty frequency")
                freq["value"] = params["value"]
            case "set_wash_mode":
                wash = self._need("wash_mode")
                if params["value"] not in wash["options"]:
                    raise ValueError("Unsupported mop-wash mode")
                wash["value"] = params["value"]
            case "set_smart_wash":
                from settings_codec import smart_wash_update

                wash = self._need("smart_wash")
                payload = smart_wash_update(
                    wash["enabled"], wash.get("interval"),
                    enabled=bool(params["enabled"]) if "enabled" in params else None,
                    interval=int(params["interval"]) if "interval" in params else None,
                )
                wash["enabled"] = bool(payload["smart_wash"])
                wash["interval"] = payload["wash_interval"]
            case "set_carpet_clean":
                clean = self._need("carpet_clean")
                from settings_codec import CARPET_CODE, carpet_code

                code = int(params["code"]) if "code" in params else carpet_code(str(params["value"]))
                names = {n: c for n, c in CARPET_CODE.items()}
                if code not in names.values():
                    raise ValueError("Unsupported carpet mode")
                clean["code"] = code
                clean["value"] = next(name for name, number in names.items() if number == code)
            case "set_carpet_deep":
                self._need("carpet_deep")["enabled"] = bool(params["on"])
            case "set_collision_avoid":
                self._need("collision_avoid")["enabled"] = bool(params["on"])
            case "set_offpeak":
                window = self._need("offpeak")
                window["enabled"] = bool(params.get("enabled"))
                if params.get("start"):
                    window["start"] = params["start"]
                if params.get("end"):
                    window["end"] = params["end"]
            case "delete_schedule":
                schedules = self._need("schedules")
                s["schedules"] = [item for item in schedules if str(item["id"]) != str(params["id"])]
            case "set_room_mode":
                table = self._need("room_modes")
                segment = int(params["segment"])
                rooms = table["rooms"]
                current = next((room for room in rooms if room["segment"] == segment), None)
                if current is None and not all(k in params for k in ("fan", "water", "mop")):
                    raise ValueError("fan, water and mop are required for a new room")
                entry = dict(current or {"segment": segment, "repeat": 1, "clean_then_mop": False})
                for key in ("fan", "water", "mop", "repeat"):
                    if key in params:
                        entry[key] = int(params[key])
                if "clean_then_mop" in params:
                    if not table.get("clean_then_mop"):
                        raise ValueError("Not supported by this robot")
                    entry["clean_then_mop"] = bool(params["clean_then_mop"])
                if current is None:
                    rooms.append(entry)
                else:
                    current.update(entry)
            case "save_restrictions":
                self._require_editable()
                payload = build_restriction_payload(params.get("items", []))
                self.walls = [tuple(p[1:]) for p in payload if p[0] == 1]
                self.no_go = [tuple(p[1:]) for p in payload if p[0] == 0]
                self.no_mop = [tuple(p[1:]) for p in payload if p[0] == 2]
                self._edit_rev += 1
            case "merge_rooms":
                self._require_editable()
                a, b = (int(r) for r in params["rooms"])
                self._merge(a, b)
                self._edit_rev += 1
            case "split_room":
                self._require_editable()
                self._split(int(params["room"]), [float(v) for v in params["line"]])
                self._edit_rev += 1
            case "rename_room":
                name = " ".join(str(params.get("name", "")).split())[:30]
                self.nicknames.set(self.duid, int(params["room"]), name or None)
            case "set_room_interval":
                self.history.set_interval(0, int(params["room"]), int(params["days"]))
            case "reset_consumable":
                self.consumables[params["key"]] = 0
            case "demo_error":
                # Only in the demo: get stuck (or have the dock complain) to try the error help.
                if params.get("dock"):
                    self.dock_error = str(params.get("code") or "waste_water_tank_full")
                else:
                    self.error = str(params.get("code") or "wheels_suspended")
                    self.state = "error"
            case "resolve_error":
                self.error = self.dock_error = None
                if self.state == "error":
                    self.state = "paused" if self._route else "idle"
            case "locate" | "test_volume" | "run_routine" | "spot" | "select_map":
                pass
            case _:
                raise ValueError(f"Unknown action: {name}")
        return await self.status(force=True)


class DemoService:
    demo = True

    def __init__(self) -> None:
        self._ctrls = {"demo-qx-revo-max": DemoController("qx"), "demo-s7": DemoController("s7")}

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    def auth_state(self) -> dict[str, Any]:
        return {"demo": True, "logged_in": True, "email": "demo@example.com", "code_sent": False,
                "connecting": False, "error": None}

    async def request_code(self, email: str, send: bool = True) -> None:
        pass

    async def reconnect(self) -> None:
        pass

    async def login(self, code: str) -> None:
        pass

    async def logout(self) -> None:
        pass

    async def devices(self) -> list[dict[str, Any]]:
        return [
            {"duid": ctrl.duid, "name": ctrl.label, "model": ctrl.model, "product": ctrl.product_name,
             "supported": True, "connected": True}
            for ctrl in self._ctrls.values()
        ]

    async def controller(self, duid: str) -> DemoController:
        try:
            return self._ctrls[duid]
        except KeyError:
            raise KeyError(duid) from None
