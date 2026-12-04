"""Schema-less protobuf reading, enough for Antigravity's conversation blobs."""

from __future__ import annotations

from typing import Any, Iterator

from .util import to_iso

def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        byte = buf[i]
        i += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, i
        if shift > 70:
            raise ValueError("varint too long")


def pb_fields(buf: bytes) -> Iterator[tuple[int, int, Any]]:
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wire = key >> 3, key & 7
        if num == 0:
            raise ValueError("field 0")
        if wire == 0:
            val, i = _varint(buf, i)
            yield num, wire, val
        elif wire == 1:
            i += 8
        elif wire == 5:
            i += 4
        elif wire == 2:
            size, i = _varint(buf, i)
            if i + size > len(buf):
                raise ValueError("truncated bytes")
            yield num, wire, buf[i : i + size]
            i += size
        else:
            raise ValueError(f"unsupported wire type {wire}")


def pb_get(buf: bytes, path: tuple[int, ...]) -> list[bytes]:
    """Follow a field-number path; intermediate levels are messages, the leaf is raw bytes."""
    current = [buf]
    for num in path:
        nxt: list[bytes] = []
        for chunk in current:
            try:
                nxt.extend(v for n, w, v in pb_fields(chunk) if n == num and w == 2)
            except ValueError:
                continue
        current = nxt
    return current


def pb_timestamp(buf: bytes, path: tuple[int, ...]) -> str:
    """Read a google.protobuf.Timestamp (field 1 = seconds) at path as ISO 8601."""
    for value in pb_get(buf, path):
        try:
            seconds = next((v for n, w, v in pb_fields(value) if n == 1 and w == 0), 0)
        except ValueError:
            continue
        if 1_000_000_000 < seconds < 4_000_000_000:
            return to_iso(seconds)
    return ""


def pb_str(buf: bytes, path: tuple[int, ...]) -> str:
    for value in pb_get(buf, path):
        text = value.decode("utf-8", errors="replace")
        if text.strip():
            return text
    return ""
