"""Versioned bounded parser; all units converted to metres, degrees and cm."""
from dataclasses import dataclass
import math

MAX_LINE = 512

@dataclass(frozen=True)


class Reading:
    angle: int
    distance_cm: float | None

@dataclass(frozen=True)


class Scan:
    seq: int
    x: float
    y: float
    heading: float
    temperature: float | None
    humidity: float | None
    readings: tuple[Reading, ...]
    protocol: str = "T2"

def finite(s: str, lo: float, hi: float) -> float:
    f = float(s)
    if not math.isfinite(f) or not lo <= f <= hi:
        raise ValueError("value out of range")
    return f

def optional_int(s: str, lo: int, hi: int, divisor: int) -> float | None:
    if s == "-":
        return None
    n = int(s)
    if not lo <= n <= hi:
        raise ValueError("value out of range")
    return n / divisor

def parse_line(line: str) -> Scan:
    if len(line) > MAX_LINE:
        raise ValueError("frame too long")
    fields = line.strip().split(",")
    if fields[0] == "T2":
        if not 8 <= len(fields) <= 26:
            raise ValueError("invalid frame length")
        seq = int(fields[1])
        if not 0 <= seq <= 0xffffffff:
            raise ValueError("invalid sequence")
        x, y = (finite(s, -1e6, 1e6) / 1000 for s in fields[2: 4])
        heading = finite(fields[4], -18000, 18000) / 100
        temp = optional_int(fields[5], 0, 500, 10)
        hum = optional_int(fields[6], 0, 1000, 10)
        readings = []
        seen = set()
        for field in fields[7:]:
            a, d = field.split(":")
            angle = int(a)
            if not 0 <= angle <= 180 or angle in seen:
                raise ValueError("invalid or duplicate angle")
            seen.add(angle)
            readings.append(Reading(angle, optional_int(d, 20, 4000, 10)))
        return Scan(seq, x, y, heading, temp, hum, tuple(sorted(readings, key=lambda r: r.angle)))
    # Fallback to the previous TerraExplorer firmware, with no climate data.
    if len(fields) == 6:
        x, y = (finite(s, -1000, 1000) for s in fields[: 2])
        heading = finite(fields[2], -100000, 100000)
        distances = [finite(s, 0, 400) for s in fields[3:]]
        return Scan(-1, x, y, (heading+180)%360-180, None, None,
                    tuple(Reading(a, d if d >= 2 else None) for a, d in zip((150, 90, 30), distances)), "legacy")
    raise ValueError("unknown protocol")

class Decoder:

    def __init__(self):
        self.buffer = bytearray()
        self.discard = False

    def feed(self, data: bytes) -> list[Scan]:
        scans = []
        for byte in data:
            if byte == 10:
                if not self.discard:
                    try:
                        scans.append(parse_line(self.buffer.decode("ascii")))
                    except (ValueError, UnicodeError):
                        pass
                self.buffer.clear()
                self.discard = False
            elif not self.discard:
                if len(self.buffer) >= MAX_LINE:
                    self.buffer.clear()
                    self.discard = True
                else:
                    self.buffer.append(byte)
        return scans

def scan_payload(s: Scan) -> dict:
    env = {"temperature_available": s.temperature is not None,
           "humidity_available": s.humidity is not None}
    if s.temperature is not None:
        env["temperature_c"] = s.temperature
    if s.humidity is not None:
        env["humidity_pct"] = s.humidity
    ranges = {}
    for r in s.readings:
        item = {"angle_deg": r.angle, "valid": r.distance_cm is not None}
        if r.distance_cm is not None:
            item["distance_cm"] = r.distance_cm
        ranges[f"a{r.angle:03d}"] = item
    return {"sequence": s.seq, "protocol": s.protocol, "estimated_pose": True,
            "x_m": s.x, "y_m": s.y, "heading_deg": s.heading,
            "environment": env, "ranges": ranges}
