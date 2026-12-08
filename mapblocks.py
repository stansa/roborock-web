"""Map objects the stock Roborock parser drops.

vacuum-map-parser-roborock reads walls, zones, obstacles and the floor image,
then logs every other block as unknown and throws it away. The V1 map format
still carries those blocks. The layouts below follow the public v1 parser in
copystring/ioBroker.roborock (`src/lib/map/v1/MapParser.ts`): a uint16 count in
the block header, then fixed-size records. Coordinates are the same unsigned
16-bit millimetres the wall and zone parser already uses, so an object lands
on the same spot as a no-go zone with the same numbers.

A block whose length does not fit its record size is skipped. Guessing a
shorter or longer record would draw furniture in the wrong room.
"""

from __future__ import annotations

import gzip
import struct
from typing import Any

# Block types this reader draws. Names match the ioBroker v1 parser and, where
# it names them, the openHAB miIO map parser (door zones, cliff zones).
FURNITURE = 25
CURTAIN = 59  # app workermapparser type "curtain"
DOOR_SILL = 28
SMART_DOOR_SILL = 31
CLIFF = 30
CUSTOM_CARPET = 22
DIRTY = 42
ERASED = 47
LOW_SPACE = 52
MISSED = 60

_QUAD = 16  # four corners, x and y, uint16 each
_FURNITURE = 23
_CURTAIN = 20
_DIRTY = 18


def parse_map_objects(raw: bytes) -> list[dict[str, Any]]:
    """Furniture, curtains, thresholds and the other documented overlays.

    `raw` is the same buffer the stock parser accepts: an `rr` map, or that
    map gzip-compressed. Returns records in device millimetres. Empty when
    the buffer is not a V1 map.
    """
    data = _unwrap(raw)
    if data is None:
        return []
    objects: list[dict[str, Any]] = []
    for block_type, header, body in _blocks(data):
        objects.extend(_decode(block_type, header, body))
    return objects


def _unwrap(raw: bytes) -> bytes | None:
    if len(raw) >= 2 and raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError):
            return None
    if len(raw) < 20 or raw[:2] != b"rr":
        return None
    return raw


def _blocks(raw: bytes):
    header_length = struct.unpack_from("<H", raw, 2)[0]
    pos = header_length
    while pos + 8 <= len(raw):
        block_type, block_header, block_length = struct.unpack_from("<HHI", raw, pos)
        if block_header < 8 or pos + block_header + block_length > len(raw):
            break
        header = raw[pos : pos + block_header]
        body = raw[pos + block_header : pos + block_header + block_length]
        yield block_type, header, body
        pos += block_header + block_length


def _count(header: bytes) -> int:
    if len(header) < 10:
        return 0
    return struct.unpack_from("<H", header, 8)[0]


def _quads(header: bytes, body: bytes) -> list[tuple[int, ...]]:
    count = _count(header)
    if count <= 0 or count * _QUAD > len(body):
        return []
    return [struct.unpack_from("<8H", body, i * _QUAD) for i in range(count)]


def _zone(kind: str, label: str, mm: tuple[int, ...], **extra: Any) -> dict[str, Any]:
    item = {"kind": kind, "label": label, "title": label, "mm": [int(v) for v in mm]}
    item.update(extra)
    return item


def _decode(block_type: int, header: bytes, body: bytes) -> list[dict[str, Any]]:
    if block_type == FURNITURE:
        return _furniture(header, body)
    if block_type == CURTAIN:
        return _curtains(header, body)
    if block_type == DOOR_SILL:
        return [_zone("threshold", "Threshold", mm) for mm in _quads(header, body)]
    if block_type == SMART_DOOR_SILL:
        return [_zone("smart_threshold", "Smart sill", mm) for mm in _quads(header, body)]
    if block_type == CLIFF:
        return [_zone("cliff", "Cliff", mm) for mm in _quads(header, body)]
    if block_type == CUSTOM_CARPET:
        return [_zone("custom_carpet", "Carpet", mm) for mm in _quads(header, body)]
    if block_type == DIRTY:
        return _dirty(header, body)
    if block_type == ERASED:
        return _typed_quads(header, body, 4, "erased", "Removed")
    if block_type == LOW_SPACE:
        return _typed_quads(header, body, 4, "low_space", "Low space")
    if block_type == MISSED:
        return _missed(header, body)
    return []


def _furniture(header: bytes, body: bytes) -> list[dict[str, Any]]:
    count = _count(header)
    if count <= 0 or count * _FURNITURE > len(body):
        return []
    out = []
    for i in range(count):
        base = i * _FURNITURE
        corners = struct.unpack_from("<8H", body, base)
        _x_real, percent, type_id, subtype, edited, furniture_id = struct.unpack_from("<HBBBBB", body, base + 16)
        bits = [f"type {type_id}"]
        if subtype:
            bits.append(f"subtype {subtype}")
        if percent <= 100:
            bits.append(f"{percent}% match")
        if edited:
            bits.append("edited in the Roborock app")
        title = "Furniture · " + " · ".join(bits)
        out.append(_zone(
            "furniture", "Furniture", corners,
            title=title, type=type_id, subtype=subtype, id=furniture_id,
            confidence=percent, edited=bool(edited),
        ))
    return out


def _curtains(header: bytes, body: bytes) -> list[dict[str, Any]]:
    count = _count(header)
    if count <= 0 or count * _CURTAIN > len(body):
        return []
    out = []
    for i in range(count):
        base = i * _CURTAIN
        corners = struct.unpack_from("<8H", body, base)
        status, _extra = struct.unpack_from("<HH", body, base + 16)
        title = "Curtain" if status == 0 else f"Curtain · status {status}"
        out.append(_zone("curtain", "Curtain", corners, title=title, status=status))
    return out


def _dirty(header: bytes, body: bytes) -> list[dict[str, Any]]:
    count = _count(header)
    if count <= 0 or count * _DIRTY > len(body):
        return []
    out = []
    for i in range(count):
        base = i * _DIRTY
        kind_id = struct.unpack_from("<H", body, base)[0]
        corners = struct.unpack_from("<8H", body, base + 2)
        title = "Dirty area" if kind_id == 0 else f"Dirty area · type {kind_id}"
        out.append(_zone("dirty", "Dirty", corners, title=title, type=kind_id))
    return out


def _typed_quads(header: bytes, body: bytes, type_bytes: int, kind: str, label: str) -> list[dict[str, Any]]:
    """Records that start with an integer type, then four corners."""
    count = _count(header)
    if count <= 0 or len(body) % count != 0:
        return []
    stride = len(body) // count
    if stride < type_bytes + _QUAD:
        return []
    out = []
    for i in range(count):
        base = i * stride
        type_id = int.from_bytes(body[base : base + type_bytes], "little")
        corners = struct.unpack_from("<8H", body, base + type_bytes)
        title = label if type_id == 0 else f"{label} · type {type_id}"
        out.append(_zone(kind, label, corners, title=title, type=type_id))
    return out


def _missed(header: bytes, body: bytes) -> list[dict[str, Any]]:
    """Missed-clean areas. The quad starts 12 bytes into each record."""
    count = _count(header)
    if count <= 0 or len(body) % count != 0:
        return []
    stride = len(body) // count
    if stride < 12 + _QUAD:
        return []
    return [
        _zone("missed", "Missed", struct.unpack_from("<8H", body, i * stride + 12))
        for i in range(count)
    ]
