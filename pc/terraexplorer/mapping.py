"""A conservative endpoint confidence grid, not SLAM or a certified occupancy map."""
from collections import deque
from statistics import median
import math
from .protocol import Scan

def stable_distance(samples):
    valid = [d for d in samples if d is not None and 2 <= d <= 400]
    if len(valid) < 2:
        return None
    centre = median(valid)
    close = [d for d in valid if abs(d-centre) <= max(8, centre*.12)]
    return median(close) if len(close) >= 2 else None

def project(x, y, heading, servo_angle, cm):
    a = math.radians(heading+servo_angle-90)
    return x+cm/100*math.cos(a), y+cm/100*math.sin(a)

class Mapper:

    def __init__(self, cell_size=.10):
        self.cell_size = cell_size
        self.clear()

    def clear(self):
        self.cells = {}
        self.trail = deque(maxlen=1500)
        self.history = {}
        self.pose = None
        self.sample_pose = None
        self.latest = None
        self.confirmed = {}
        self.previous_seq = None

    def moved(self):
        self.history.clear()
        self.sample_pose = None
        self.confirmed.clear()

    def update(self, s: Scan):
        if s.seq >= 0 and self.previous_seq is not None and s.seq < self.previous_seq:
            self.clear()  # firmware reboot: new origin, never mix without relocalisation
        self.previous_seq = s.seq if s.seq >= 0 else None
        if self.sample_pose is None or math.hypot(s.x-self.sample_pose[0], s.y-self.sample_pose[1]) > .04 or abs((s.heading-self.sample_pose[2]+180)%360-180) > 4:
            self.moved()
            self.sample_pose = (s.x, s.y, s.heading)
        self.pose = (s.x, s.y, s.heading)
        self.latest = s
        if not self.trail or math.hypot(s.x-self.trail[-1][0], s.y-self.trail[-1][1]) > .04:
            self.trail.append((s.x, s.y))
        self.confirmed = {}
        for r in s.readings:
            h = self.history.setdefault(r.angle, deque(maxlen=3))
            h.append(r.distance_cm)
            d = stable_distance(h)
            if d is not None and r.distance_cm is not None and abs(r.distance_cm-d) <= max(8, d*.12):
                self.confirmed[r.angle] = d
                px, py = project(*self.pose, r.angle, d)
                cell = (round(px/self.cell_size), round(py/self.cell_size))
                self.cells[cell] = min(5, self.cells.get(cell, 0)+1)
        while len(self.cells) > 5000:
            del self.cells[next(iter(self.cells))]
