"""Team 3 frame format + CRC-16 validation (COM-008, ICD design decision 2).

A frame on the simulated RF link is a JSON string:
    {"body": {...}, "crc": "29B1"}
The CRC-16/CCITT-FALSE is computed over the canonical JSON of the body. Any bit that
changes in transit makes the CRC mismatch (or breaks the JSON) and the frame is dropped.
"""
import json
import time
import uuid

FRAME_TYPES = {"HB", "CMD", "ACK", "NACK", "TLM", "SYNC", "EVT", "EVT_ACK"}


class InvalidFrame(Exception):
    pass


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _canonical(body: dict) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def make_body(ftype, src, dst, seq, payload=None, prio=2, msg_id=None, ts=None):
    if ftype not in FRAME_TYPES:
        raise ValueError(f"unknown frame type {ftype}")
    return {
        "type": ftype,
        "src": src,
        "dst": dst,
        "seq": seq,
        "ts": time.time() if ts is None else ts,
        "msg_id": msg_id or uuid.uuid4().hex[:12],
        "prio": prio,
        "payload": payload or {},
    }


def encode(body: dict) -> str:
    crc = crc16_ccitt(_canonical(body))
    return json.dumps({"body": body, "crc": f"{crc:04X}"}, separators=(",", ":"))


def decode(raw) -> dict:
    """Return the body if the frame is intact, else raise InvalidFrame."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode()
        except UnicodeDecodeError as e:
            raise InvalidFrame("not utf-8") from e
    try:
        frame = json.loads(raw)
        body, crc = frame["body"], frame["crc"]
    except (ValueError, KeyError, TypeError) as e:
        raise InvalidFrame("malformed frame") from e
    if not isinstance(body, dict) or not isinstance(crc, str):
        raise InvalidFrame("malformed frame")
    if f"{crc16_ccitt(_canonical(body)):04X}" != crc.upper():
        raise InvalidFrame("CRC mismatch")
    for key in ("type", "src", "dst", "seq", "ts", "msg_id", "payload"):
        if key not in body:
            raise InvalidFrame(f"missing field {key}")
    if body["type"] not in FRAME_TYPES:
        raise InvalidFrame(f"unknown type {body['type']}")
    return body
