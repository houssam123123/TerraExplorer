"""Record local telemetry and threshold transitions. No cloud-to-robot path."""
import threading
import uuid
import queue
import time
from .protocol import scan_payload
from .storage import now_ms, event_id

class Alerts:

    def __init__(self, thresholds):
        self.thresholds = thresholds
        self.active = {}

    def _check(self, code, value, trigger, clear, msg):
        if value is None:
            return []  # missing is not normal and not an alarm reading
        active = self.active.get(code, False)
        if not active and trigger(value):
            self.active[code] = True
            return [(code, "active", msg(value))]
        if active and clear(value):
            self.active[code] = False
            return [(code, "resolved", msg(value))]
        return []

    def scan(self, s):
        t = self.thresholds
        front = min((r.distance_cm for r in s.readings if abs(r.angle-90) <= 15 and r.distance_cm is not None), default=None)
        return (self._check("temperature", s.temperature, lambda v: v >= t["temperature_c"], lambda v: v < t["temperature_c"]-2, lambda v: f"Temperature {v:.1f} C")+
                self._check("humidity", s.humidity, lambda v: v >= t["humidity_pct"], lambda v: v < t["humidity_pct"]-5, lambda v: f"Humidite {v:.1f} %")+
                self._check("obstacle", front, lambda v: v <= t["obstacle_cm"], lambda v: v > t["obstacle_cm"]+5, lambda v: f"Obstacle frontal {v:.1f} cm"))

    def link(self, connected):
        if connected:
            restored = self.active.pop("link_lost", False)
            self.active["ever_connected"] = True
            return [("link_lost", "resolved", "Liaison Bluetooth retablie")] if restored else []
        if self.active.get("ever_connected") and not self.active.get("link_lost"):
            self.active["link_lost"] = True
            return [("link_lost", "active", "Liaison Bluetooth perdue")]
        return []

def make_record(session, simulated, kind, connected, detail=None, alerts=()):
    ms = now_ms()
    key = event_id(ms)
    event = {"kind": kind, "captured_at_ms": ms, "session_id": session, "simulated": simulated, "connected": connected}
    if kind == "scan":
        event["scan"] = scan_payload(detail)
    else:
        event["state"] = str(detail or "status")[: 60]
    alert_data = {}
    for code, state, message in alerts:
        aid = event_id(ms)
        alert_data[aid] = {"captured_at_ms": ms, "code": code, "state": state, "message": message[: 160], "event_id": key}
    return key, {"event": event, "alerts": alert_data}

class Processor(threading.Thread):

    def __init__(self, events, ui, store, halt, *, simulate, local, aws, thresholds, robot_id, scan_interval=60, heartbeat_interval=60):
        super().__init__(daemon=True, name="event-processor")
        self.events = events
        self.ui = ui
        self.store = store
        self.halt = halt
        self.simulate = simulate
        self.local = local
        self.aws = aws and not simulate
        self.robot_id = robot_id
        self.scan_interval = scan_interval
        self.heartbeat_interval = heartbeat_interval
        self.last_scan = -float("inf")
        self.last_heartbeat = -float("inf")
        self.alerts = Alerts(thresholds)
        self.session = uuid.uuid4().hex
        self.connected = False
        self.last_seq = None
        self.next_heartbeat = time.monotonic()+5

    def record(self, kind, detail, alerts=()):
        key, body = make_record(self.session, self.simulate, kind, self.connected, detail, alerts)
        try:
            body.update(robot_id=self.robot_id, event_id=key)
            targets = ["local"] if self.local else []
            now = time.monotonic()
            if self.aws:
                if alerts or (kind == "status" and detail != "heartbeat"):
                    targets.append("aws")
                elif kind == "scan" and now-self.last_scan >= self.scan_interval:
                    targets.append("aws")
                    self.last_scan = now
                elif kind == "status" and now-self.last_heartbeat >= self.heartbeat_interval:
                    targets.append("aws")
                    self.last_heartbeat = now
            self.store.add(key, body, targets)
        except Exception as e:
            self.ui.put(("storage_error", type(e).__name__+": "+str(e)))
        for alert in body["alerts"].values():
            self.ui.put(("alert", alert))

    def run(self):
        while not self.halt.is_set() or not self.events.empty():
            try:
                kind, value = self.events.get(timeout=.2)
            except queue.Empty:
                kind = None
            if kind == "link":
                connected = value["connected"]
                if connected and not self.connected:
                    self.session = uuid.uuid4().hex
                    self.last_seq = None
                self.connected = connected
                self.ui.put(("link", value))
                self.record("status", value["state"], self.alerts.link(self.connected))
            elif kind == "scan":
                if value.seq >= 0 and self.last_seq is not None and value.seq < self.last_seq:
                    self.session = uuid.uuid4().hex
                self.last_seq = value.seq if value.seq >= 0 else None
                self.ui.put(("scan", value))
                self.record("scan", value, self.alerts.scan(value))
            if time.monotonic() >= self.next_heartbeat and not self.halt.is_set():
                self.record("status", "heartbeat")
                self.next_heartbeat = time.monotonic()+5
