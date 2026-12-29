"""Hardware-free simulated serial device. Never represents real measurements."""
import math
import time

class SimDevice:

    def __init__(self, climate=False, clock=time.monotonic):
        self.climate = climate
        self.clock = clock
        self.last = self.last_command = self.last_scan = clock()
        self.x = self.y = self.heading = 0.0
        self.command = "S"
        self.seq = 0
        self.buffer = bytearray()
        self.closed = False

    def _step(self):
        now = self.clock()
        dt = min(.15, max(0, now-self.last))
        self.last = now
        if now-self.last_command > .75:
            self.command = "S"
        v, w = {"F": (.176, 0), "B": (-.176, 0), "L": (0, 1.96), "R": (0, -1.96),
             "G": (.157, .65), "H": (.157, -.65), "J": (-.157, -.65), "I": (-.157, .65)}.get(self.command, (0, 0))
        self.heading = (self.heading+math.degrees(w*dt)+180)%360-180
        a = math.radians(self.heading)
        self.x = max(-2.8, min(2.8, self.x+v*math.cos(a)*dt))
        self.y = max(-1.8, min(1.8, self.y+v*math.sin(a)*dt))
        if self.command != "S":
            self.last_scan = now
        elif now-self.last_scan >= 2.5:
            self.last_scan = now
            self.seq += 1
            self.buffer.extend(self._frame())

    def _frame(self):
        fields = ["T2", str(self.seq), str(round(self.x*1000)), str(round(self.y*1000)), str(round(self.heading*100)),
                str(round(260+15*math.sin(self.x))) if self.climate else "-",
                str(round(530+30*math.sin(self.y))) if self.climate else "-"]
        # Rectangular 6 m x 4 m test room; no actual world or sensor.
        for angle in range(15, 166, 15):
            a = math.radians(self.heading+angle-90)
            dx, dy = math.cos(a), math.sin(a)
            candidates = []
            if abs(dx) > 1e-9:
                candidates.append(((3 if dx > 0 else -3)-self.x)/dx)
            if abs(dy) > 1e-9:
                candidates.append(((2 if dy > 0 else -2)-self.y)/dy)
            d = min((v for v in candidates if v >= 0), default=99)
            fields.append(f"{angle}:{round(d*1000)}" if .02 <= d <= 4 else f"{angle}:-")
        return (",".join(fields)+"\n").encode("ascii")
    @property

    def in_waiting(self):
        self._step()
        return len(self.buffer)

    def read(self, n):
        result = bytes(self.buffer[: n])
        del self.buffer[: n]
        return result

    def write(self, raw):
        if self.closed:
            raise OSError("closed")
        self._step()
        for c in raw.decode("ascii"):
            if c in "FBLRGHJIS":
                self.command = c
                self.last_command = self.clock()
        return len(raw)

    def close(self):
        self.command = "S"
        self.closed = True
