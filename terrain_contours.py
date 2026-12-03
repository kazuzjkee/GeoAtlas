"""MVT v2.1 vector tile encoder/decoder and WGS84 geodesic helpers for GeoAtlas."""
from __future__ import annotations

import gzip
import math
import struct
from typing import Iterable, Sequence

WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_B = WGS84_A * (1.0 - WGS84_F)
WGS84_AUTHALIC_R = 6371007.180918475


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    v = int(value)
    while True:
        byte = v & 0x7F
        v >>= 7
        if v:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _zigzag(n: int) -> int:
    return (n << 1) ^ (n >> 63)


def _field_varint(field_num: int, value: int) -> bytes:
    return _encode_varint((field_num << 3) | 0) + _encode_varint(value)


def _field_bytes(field_num: int, payload: bytes) -> bytes:
    return _encode_varint((field_num << 3) | 2) + _encode_varint(len(payload)) + payload


def _encode_linestrings_geom(lines: Sequence[Sequence[tuple[int, int]]]) -> list[int]:
    cmds: list[int] = []
    cx = 0
    cy = 0
    for pts in lines:
        if len(pts) < 2:
            continue
        # Filter consecutive duplicate integer coordinates
        dedup: list[tuple[int, int]] = []
        for px, py in pts:
            ix, iy = int(px), int(py)
            if not dedup or (ix != dedup[-1][0] or iy != dedup[-1][1]):
                dedup.append((ix, iy))
        if len(dedup) < 2:
            continue
        x0, y0 = dedup[0]
        cmds.append((1 & 0x7) | (1 << 3))  # MoveTo(1)
        cmds.append(_zigzag(x0 - cx))
        cmds.append(_zigzag(y0 - cy))
        cx, cy = x0, y0
        cmds.append((2 & 0x7) | ((len(dedup) - 1) << 3))  # LineTo(n-1)
        for px, py in dedup[1:]:
            cmds.append(_zigzag(px - cx))
            cmds.append(_zigzag(py - cy))
            cx, cy = px, py
    return cmds


def encode_mvt_tile(
    layer_name: str,
    features: Iterable[tuple[int, Sequence[Sequence[tuple[int, int]]], dict[str, int | float | str | bool]]],
    extent: int = 4096,
    compress: bool = True,
) -> bytes:
    """Encode line features into a Mapbox Vector Tile v2.1 binary payload."""
    keys: list[str] = []
    key_idx: dict[str, int] = {}
    values: list[tuple[str, int | float | str | bool]] = []
    val_idx: dict[tuple[str, object], int] = {}
    feat_blobs: list[bytes] = []

    for fid, lines, props in features:
        geom = _encode_linestrings_geom(lines)
        if not geom:
            continue
        tags: list[int] = []
        for k, v in props.items():
            if k not in key_idx:
                key_idx[k] = len(keys)
                keys.append(k)
            if isinstance(v, bool):
                vkey = ("bool", v)
            elif isinstance(v, int):
                vkey = ("int", v)
            elif isinstance(v, float):
                vkey = ("double", v)
            else:
                vkey = ("str", str(v))
            if vkey not in val_idx:
                val_idx[vkey] = len(values)
                values.append(vkey)
            tags.append(key_idx[k])
            tags.append(val_idx[vkey])

        parts = [_field_varint(1, fid)]
        if tags:
            tags_bytes = b"".join(_encode_varint(t) for t in tags)
            parts.append(_field_bytes(2, tags_bytes))
        parts.append(_field_varint(3, 2))  # GeomType.LINESTRING = 2
        geom_bytes = b"".join(_encode_varint(g) for g in geom)
        parts.append(_field_bytes(4, geom_bytes))
        feat_blobs.append(_field_bytes(2, b"".join(parts)))

    if not feat_blobs:
        return gzip.compress(b"", mtime=0) if compress else b""

    layer_parts = [
        _field_varint(15, 2),  # version = 2
        _field_bytes(1, layer_name.encode("utf-8")),
        *feat_blobs,
    ]
    for k in keys:
        layer_parts.append(_field_bytes(3, k.encode("utf-8")))
    for vtype, v in values:
        if vtype == "str":
            vblob = _field_bytes(1, str(v).encode("utf-8"))
        elif vtype == "double":
            vblob = _encode_varint((3 << 3) | 1) + struct.pack("<d", float(v))
        elif vtype == "int":
            vblob = _field_varint(6, _zigzag(int(v)))
        else:
            vblob = _field_varint(7, 1 if v else 0)
        layer_parts.append(_field_bytes(4, vblob))
    layer_parts.append(_field_varint(5, extent))

    raw = _field_bytes(3, b"".join(layer_parts))
    return gzip.compress(raw, mtime=0) if compress else raw


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    res = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        res |= (b & 0x7F) << shift
        if not (b & 0x80):
            return res, pos
        shift += 7


def _unzigzag(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def decode_mvt_tile(data: bytes) -> dict:
    """Minimal MVT v2 decoder for verifying generated vector tiles in tests."""
    raw = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
    if not raw:
        return {"layers": []}
    pos = 0
    layers = []
    while pos < len(raw):
        tag, pos = _read_varint(raw, pos)
        fn, wt = tag >> 3, tag & 7
        if wt == 2:
            ln, pos = _read_varint(raw, pos)
            sub = raw[pos:pos + ln]
            pos += ln
            if fn == 3:
                layers.append(_decode_layer(sub))
        elif wt == 0:
            _, pos = _read_varint(raw, pos)
    return {"layers": layers}


def _decode_layer(buf: bytes) -> dict:
    pos = 0
    name = ""
    extent = 4096
    keys: list[str] = []
    vals: list[object] = []
    raw_feats: list[bytes] = []
    while pos < len(buf):
        tag, pos = _read_varint(buf, pos)
        fn, wt = tag >> 3, tag & 7
        if wt == 0:
            v, pos = _read_varint(buf, pos)
            if fn == 5:
                extent = v
        elif wt == 2:
            ln, pos = _read_varint(buf, pos)
            sub = buf[pos:pos + ln]
            pos += ln
            if fn == 1:
                name = sub.decode("utf-8")
            elif fn == 2:
                raw_feats.append(sub)
            elif fn == 3:
                keys.append(sub.decode("utf-8"))
            elif fn == 4:
                vals.append(_decode_value(sub))
    features = [_decode_feature(fb, keys, vals) for fb in raw_feats]
    return {"name": name, "extent": extent, "features": features}


def _decode_value(buf: bytes) -> object:
    pos = 0
    while pos < len(buf):
        tag, pos = _read_varint(buf, pos)
        fn, wt = tag >> 3, tag & 7
        if wt == 2 and fn == 1:
            ln, pos = _read_varint(buf, pos)
            return buf[pos:pos + ln].decode("utf-8")
        if wt == 1 and fn == 3:
            return struct.unpack("<d", buf[pos:pos + 8])[0]
        if wt == 0:
            v, pos = _read_varint(buf, pos)
            if fn == 6:
                return _unzigzag(v)
            if fn == 7:
                return bool(v)
    return None


def _decode_feature(buf: bytes, keys: list[str], vals: list[object]) -> dict:
    pos = 0
    fid = 0
    geom_type = 0
    tags_raw: list[int] = []
    geom_raw: list[int] = []
    while pos < len(buf):
        tag, pos = _read_varint(buf, pos)
        fn, wt = tag >> 3, tag & 7
        if wt == 0:
            v, pos = _read_varint(buf, pos)
            if fn == 1:
                fid = v
            elif fn == 3:
                geom_type = v
        elif wt == 2:
            ln, pos = _read_varint(buf, pos)
            sub = buf[pos:pos + ln]
            pos += ln
            sp = 0
            arr: list[int] = []
            while sp < len(sub):
                val, sp = _read_varint(sub, sp)
                arr.append(val)
            if fn == 2:
                tags_raw = arr
            elif fn == 4:
                geom_raw = arr
    props = {keys[tags_raw[i]]: vals[tags_raw[i + 1]] for i in range(0, len(tags_raw), 2)}
    lines: list[list[tuple[int, int]]] = []
    i = 0
    cx, cy = 0, 0
    cur: list[tuple[int, int]] = []
    while i < len(geom_raw):
        cmd_int = geom_raw[i]
        i += 1
        cmd = cmd_int & 0x7
        cnt = cmd_int >> 3
        if cmd == 1:
            for _ in range(cnt):
                if cur:
                    lines.append(cur)
                cx += _unzigzag(geom_raw[i])
                cy += _unzigzag(geom_raw[i + 1])
                i += 2
                cur = [(cx, cy)]
        elif cmd == 2:
            for _ in range(cnt):
                cx += _unzigzag(geom_raw[i])
                cy += _unzigzag(geom_raw[i + 1])
                i += 2
                cur.append((cx, cy))
        elif cmd == 7:
            if cur:
                cur.append(cur[0])
    if cur:
        lines.append(cur)
    return {"id": fid, "type": geom_type, "properties": props, "lines": lines}


def geodesic_distance_and_azimuth(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float, float]:
    """WGS84 Vincenty inverse solution returning (distance_m, forward_az_deg, back_az_deg)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    u1 = math.atan((1.0 - WGS84_F) * math.tan(phi1))
    u2 = math.atan((1.0 - WGS84_F) * math.tan(phi2))
    dlon = math.radians(lon2 - lon1)
    if abs(lat1 - lat2) < 1e-12 and abs(lon1 - lon2) < 1e-12:
        return 0.0, 0.0, 180.0

    sin_u1, cos_u1 = math.sin(u1), math.cos(u1)
    sin_u2, cos_u2 = math.sin(u2), math.cos(u2)
    lam = dlon
    for _ in range(100):
        sin_lam, cos_lam = math.sin(lam), math.cos(lam)
        sin_sigma = math.hypot(cos_u2 * sin_lam, cos_u1 * sin_u2 - sin_u1 * cos_u2 * cos_lam)
        if sin_sigma == 0.0:
            return 0.0, 0.0, 180.0
        cos_sigma = sin_u1 * sin_u2 + cos_u1 * cos_u2 * cos_lam
        sigma = math.atan2(sin_sigma, cos_sigma)
        sin_alpha = cos_u1 * cos_u2 * sin_lam / sin_sigma
        cos2_alpha = 1.0 - sin_alpha * sin_alpha
        cos_2sigma_m = cos_sigma - 2.0 * sin_u1 * sin_u2 / cos2_alpha if cos2_alpha != 0.0 else 0.0
        c = (WGS84_F / 16.0) * cos2_alpha * (4.0 + WGS84_F * (4.0 - 3.0 * cos2_alpha))
        lam_prev = lam
        lam = dlon + (1.0 - c) * WGS84_F * sin_alpha * (
            sigma + c * sin_sigma * (cos_2sigma_m + c * cos_sigma * (-1.0 + 2.0 * cos_2sigma_m * cos_2sigma_m))
        )
        if abs(lam - lam_prev) < 1e-12:
            break

    u2_sq = cos2_alpha * (WGS84_A * WGS84_A - WGS84_B * WGS84_B) / (WGS84_B * WGS84_B)
    big_a = 1.0 + (u2_sq / 16384.0) * (4096.0 + u2_sq * (-768.0 + u2_sq * (320.0 - 175.0 * u2_sq)))
    big_b = (u2_sq / 1024.0) * (256.0 + u2_sq * (-128.0 + u2_sq * (74.0 - 47.0 * u2_sq)))
    delta_sigma = big_b * sin_sigma * (
        cos_2sigma_m
        + (big_b / 4.0)
        * (
            cos_sigma * (-1.0 + 2.0 * cos_2sigma_m * cos_2sigma_m)
            - (big_b / 6.0) * cos_2sigma_m * (-3.0 + 4.0 * sin_sigma * sin_sigma) * (-3.0 + 4.0 * cos_2sigma_m * cos_2sigma_m)
        )
    )
    dist = WGS84_B * big_a * (sigma - delta_sigma)
    az1 = math.degrees(math.atan2(cos_u2 * math.sin(lam), cos_u1 * sin_u2 - sin_u1 * cos_u2 * math.cos(lam))) % 360.0
    az2 = (math.degrees(math.atan2(cos_u1 * math.sin(lam), -sin_u1 * cos_u2 + cos_u1 * sin_u2 * math.cos(lam))) + 180.0) % 360.0
    return dist, az1, az2


def geodesic_polyline_length_m(coords: Sequence[tuple[float, float]]) -> float:
    """Total WGS84 geodesic length in meters for [(lat, lon), ...]."""
    total = 0.0
    for i in range(len(coords) - 1):
        d, _, _ = geodesic_distance_and_azimuth(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
        total += d
    return total


def _authalic_lat_rad(lat_deg: float) -> float:
    e2 = WGS84_F * (2.0 - WGS84_F)
    phi = math.radians(lat_deg)
    return phi - (e2 / 3.0 + 31.0 * e2 * e2 / 180.0) * math.sin(2.0 * phi)


def geodesic_polygon_area_m2_and_perimeter_m(coords: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Geodesic area (m^2) on WGS84 authalic sphere and WGS84 Vincenty perimeter (m)."""
    if len(coords) < 3:
        return 0.0, 0.0
    ring = list(coords)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    perimeter = geodesic_polyline_length_m(ring)
    total = 0.0
    for i in range(len(ring) - 1):
        lat1, lon1 = _authalic_lat_rad(ring[i][0]), math.radians(ring[i][1])
        lat2, lon2 = _authalic_lat_rad(ring[i + 1][0]), math.radians(ring[i + 1][1])
        total += (lon2 - lon1) * (2.0 + math.sin(lat1) + math.sin(lat2))
    area = abs(total * (WGS84_AUTHALIC_R ** 2) / 2.0)
    return area, perimeter
