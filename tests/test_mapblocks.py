"""Map blocks the stock parser drops: furniture, curtains, thresholds.

These bytes follow the published V1 layouts. Nothing here was read from a robot.
"""

from __future__ import annotations

import gzip
import struct

from mapblocks import parse_map_objects


def _map(*blocks: bytes) -> bytes:
    body = b"".join(blocks)
    header = b"rr" + struct.pack("<HIHHII", 20, 20 + len(body), 1, 0, 0, 1)
    return header + body


def _block(block_type: int, payload: bytes, count: int) -> bytes:
    extra = struct.pack("<H", count)
    return struct.pack("<HHI", block_type, 8 + len(extra), len(payload)) + extra + payload


def test_furniture_curtain_and_threshold_round_trip():
    corners = (1000, 2000, 3000, 2000, 3000, 4000, 1000, 4000)
    furniture = struct.pack("<8HHBBBBB", *corners, 0, 86, 4, 1, 1, 7)
    curtain = struct.pack("<10H", *corners, 1, 0)
    sill = struct.pack("<8H", *corners)
    raw = _map(
        _block(25, furniture, 1),
        _block(59, curtain, 1),
        _block(28, sill, 1),
    )
    found = {item["kind"]: item for item in parse_map_objects(raw)}
    assert found["furniture"]["mm"] == list(corners)
    assert found["furniture"]["type"] == 4
    assert found["furniture"]["id"] == 7
    assert found["furniture"]["edited"] is True
    assert "86% match" in found["furniture"]["title"]
    assert found["curtain"]["mm"] == list(corners)
    assert found["threshold"]["label"] == "Threshold"
    assert parse_map_objects(gzip.compress(raw))[0]["kind"] == "furniture"


def test_a_short_or_unknown_block_is_skipped():
    short = _block(25, b"\x00" * 10, 2)  # claims two furniture records, holds neither
    unknown = _block(99, b"\x01" * 16, 1)
    assert parse_map_objects(_map(short, unknown)) == []
    assert parse_map_objects(b"not a map") == []
