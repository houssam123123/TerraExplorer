import json
import math
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
from terraexplorer.protocol import Decoder, parse_line, scan_payload, Scan, Reading
from terraexplorer.mapping import Mapper, stable_distance, project
from terraexplorer.transport import Deadman, LinkWorker
from terraexplorer.simulation import SimDevice
from terraexplorer.storage import Store, OutboxFull
from terraexplorer.events import Alerts, make_record
from terraexplorer.cloud import MQTTWriter, Uploader, MQTTError
from terraexplorer.config import validate_aws, load_config, topic

LINE = "T2,9,123,-456,9000,-,-,15:750,90:320,165:-"
TH = {"temperature_c": 40, "humidity_pct": 85, "obstacle_cm": 20}


class ProtocolTests(unittest.TestCase):

    def test_fixed_units(self):
        s = parse_line(LINE)
        self.assertEqual((s.seq, s.x, s.y, s.heading), (9, .123, -.456, 90))
        self.assertIsNone(s.temperature)
        self.assertEqual(s.readings[0].distance_cm, 75)
        self.assertIsNone(s.readings[-1].distance_cm)

    def test_climate_and_payload(self):
        s = parse_line(LINE.replace(",-,-,", ",421,850,"))
        p = scan_payload(s)
        self.assertEqual(p["environment"]["temperature_c"], 42.1)
        self.assertEqual(p["environment"]["humidity_pct"], 85)
        self.assertFalse(p["ranges"]["a165"]["valid"])
        self.assertNotIn("distance_cm", p["ranges"]["a165"])
        missing = scan_payload(parse_line(LINE))["environment"]
        self.assertEqual(missing, {"temperature_available": False, "humidity_available": False})

    def test_legacy(self):
        self.assertEqual(parse_line("0.1,0,90,100,0,50").protocol, "legacy")
        self.assertIsNone(parse_line("0.1,0,90,100,0,50").temperature)

    def test_bad(self):
        for line in (LINE+",90:50", LINE.replace("320", "NaN"), LINE.replace("320", "5"), "bad", "T2,0,0,0,0,-,-,190:400"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_line(line)

    def test_fragmented_and_oversize(self):
        d = Decoder()
        raw = (LINE+"\n").encode()
        self.assertEqual(d.feed(raw[: 10]), [])
        self.assertEqual(len(d.feed(raw[10:])), 1)
        self.assertEqual(len(d.feed(b"x"*700+b"\n"+raw)), 1)

class MapTests(unittest.TestCase):

    def test_filter(self):
        self.assertEqual(stable_distance([100, 101, 300]), 100.5)
        self.assertIsNone(stable_distance([100, None, 300]))
        self.assertIsNone(stable_distance([None, 100, None]))

    def test_project(self):
        x, y = project(1, 2, 0, 90, 100)
        self.assertEqual((x, y), (2, 2))
        self.assertAlmostEqual(project(0, 0, 0, 180, 100)[1], 1)

    def test_cells_only_confirmed_and_reset(self):
        m = Mapper()
        s = parse_line(LINE)
        m.update(s)
        self.assertFalse(m.cells)
        m.update(s)
        self.assertEqual(len(m.cells), 2)
        m.update(parse_line(LINE.replace("T2,9,", "T2,1,")))
        self.assertFalse(m.cells)

class TransportTests(unittest.TestCase):

    def test_deadman_lease_and_reconnect(self):
        clock = [0]
        d = Deadman(clock=lambda: clock[0])
        self.assertFalse(d.set("F"))
        d.set_connected(True)
        d.set("F")
        self.assertEqual(d.take()[0], "F")
        clock[0] = .4
        self.assertEqual(d.take()[0], "S")
        d.set("L")
        d.set_connected(False)
        d.set_connected(True)
        self.assertEqual(d.take()[0], "S")

    def test_simulated_scan_missing_and_motion(self):
        t = [0]
        dev = SimDevice(clock=lambda: t[0])
        t[0] = 2.6
        scans = Decoder().feed(dev.read(dev.in_waiting))
        self.assertEqual(len(scans[0].readings), 11)
        self.assertIsNone(scans[0].temperature)
        dev.write(b"F")
        t[0] += 0.1
        _ = dev.in_waiting
        self.assertGreater(dev.x, 0)
        t[0] += 1
        _ = dev.in_waiting
        self.assertEqual(dev.command, "S")

    def test_one_port_and_stop(self):
        events = queue.Queue()
        halt = threading.Event()
        dead = Deadman()
        devices = []
        class Fake:
            def __init__(self):
                self.writes = []
                self.in_waiting = 0
                self.closed = False
            def write(self, b):
                self.writes.append(b)
                return len(b)
            def close(self):
                self.closed = True
        def create():
            d = Fake()
            devices.append(d)
            return d
        w = LinkWorker(create, events, dead, halt, settle=0, retry=.1)
        w.start()
        try:
            end = time.monotonic()+1
            while not dead.connected and time.monotonic() < end:
                time.sleep(.01)
            self.assertTrue(dead.connected)
            dead.set("F")
            time.sleep(.15)
            dead.set("S")
            time.sleep(.12)
            self.assertEqual(len(devices), 1)
            self.assertIn(b"F", devices[0].writes)
            self.assertEqual(devices[0].writes[-1], b"S")
        finally:
            halt.set()
            w.join(1)
        self.assertTrue(devices[0].closed)

    def test_disconnect_reconnect_does_not_resume(self):
        events = queue.Queue()
        halt = threading.Event()
        dead = Deadman()
        devices = []
        class Fake:
            def __init__(self):
                self.writes = []
                self.closed = False
                self.fail = False
            @property
            def in_waiting(self):
                if self.fail:
                    raise OSError("removed")
                return 0
            def write(self, b):
                self.writes.append(b)
                return len(b)
            def close(self):
                self.closed = True
        def create():
            if devices:
                self.assertTrue(devices[-1].closed)
            d = Fake()
            devices.append(d)
            return d
        w = LinkWorker(create, events, dead, halt, settle=0, retry=.03)
        w.start()
        try:
            end = time.monotonic()+1
            while not dead.connected and time.monotonic() < end:
                time.sleep(.005)
            dead.set("F")
            time.sleep(.08)
            devices[0].fail = True
            end = time.monotonic()+1
            while len(devices) < 2 and time.monotonic() < end:
                time.sleep(.005)
            time.sleep(.12)
            self.assertGreaterEqual(len(devices), 2)
            self.assertTrue(all(b == b"S" for b in devices[1].writes))
        finally:
            halt.set()
            w.join(1)

class EventTests(unittest.TestCase):

    def test_alerts_valid_missing_hysteresis(self):
        a = Alerts(TH)
        self.assertFalse(a.scan(parse_line(LINE)))
        s = Scan(1, 0, 0, 0, 42, 90, (Reading(90, 10),))
        self.assertEqual(len(a.scan(s)), 3)
        self.assertFalse(a.scan(s))
        self.assertFalse(a.scan(Scan(2, 0, 0, 0, None, None, (Reading(90, None),))))
        self.assertEqual(len(a.scan(Scan(3, 0, 0, 0, 35, 70, (Reading(90, 30),)))), 3)

    def test_link_alert(self):
        a = Alerts(TH)
        self.assertFalse(a.link(False))
        self.assertFalse(a.link(True))
        self.assertEqual(a.link(False)[0][0], "link_lost")
        self.assertFalse(a.link(False))
        self.assertEqual(a.link(True)[0][1], "resolved")

    def test_event_honesty(self):
        _, r = make_record("session", False, "scan", True, parse_line(LINE))
        self.assertFalse(r["event"]["scan"]["environment"]["temperature_available"])


class MQTTTests(unittest.TestCase):

    def test_config_and_topic(self):
        c = load_config(None)
        self.assertFalse(c["aws"]["enabled"])
        self.assertEqual(c["mqtt_local"]["host"], "127.0.0.1")
        self.assertEqual(topic("terraexplorer", "r", True), "terraexplorer/sim/r/events")
        with self.assertRaises(ValueError):
            validate_aws({**c["aws"], "endpoint": "example.com"}, Path("."))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"config.json"
            p.write_text('{"mqtt_local":{"host":"0.0.0.0"}}')
            with self.assertRaises(ValueError):
                load_config(p)

    def test_writer_publish_no_subscribe(self):
        sent = []
        class Result:
            rc = 0
            def is_published(self):
                return True
        class Fake:
            def connect(self, host, port, keepalive):
                self.on_connect(self, None, None, 0, None)
                return 0
            def publish(self, topic, payload, qos, retain):
                sent.append((topic, json.loads(payload), qos, retain))
                return Result()
            def disconnect(self):
                pass
            def loop(self, timeout):
                return 0
        w = MQTTWriter("127.0.0.1", 1883, "terraexplorer/r/events", "test", client_factory=Fake)
        key, r = make_record("s", False, "status", True, "heartbeat")
        w.send(key, r)
        w.close()
        self.assertEqual(sent, [("terraexplorer/r/events", r, 1, False)])

    def test_aws_simulation_refused_before_network(self):
        w = MQTTWriter("example.invalid", 8883, "r/events", "test", aws={}, client_factory=lambda: self.fail("network"))
        w.aws = {"enabled": True}
        _, body = make_record("s", True, "status", True, "heartbeat")
        with self.assertRaises(MQTTError):
            w.send("x", body)

    def test_outbox_independent_persistence_and_cap(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"test.sqlite3"
            s = Store(path, "target", 3)
            key, body = make_record("s", False, "status", True, "heartbeat")
            s.add(key, body, ["local", "aws"])
            s.mark_sent(key, "local")
            s = Store(path, "target", 3)
            self.assertIsNone(s.next_pending("local"))
            self.assertEqual(s.next_pending("aws"), (key, body))
            self.assertTrue(s.reserve_attempt("aws", "day", 2))
            self.assertTrue(s.reserve_attempt("aws", "day", 2))
            self.assertFalse(Store(path, "target", 3).reserve_attempt("aws", "day", 2))
            self.assertTrue(s.reserve_attempt("aws", "next", 2))
            with self.assertRaises(ValueError):
                Store(path, "other", 3)
            s.mark_sent(key, "aws")
            self.assertEqual(s.counts(), (1, {}))

    def test_outbox_full_keeps_pending(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d)/"test.sqlite3", "target", 1)
            s.add("a", {}, ["aws"])
            with self.assertRaises(OutboxFull):
                s.add("b", {}, ["local"])
            self.assertEqual(s.next_pending("aws")[0], "a")

    def test_uploader_retry_same_id(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d)/"test.sqlite3", "target", 3)
            s.add("same", {"event": {}}, ["aws", "local"])
            halt = threading.Event()
            ui = queue.Queue()
            ids = []
            class Fake:
                def send(self, k, b):
                    ids.append(k)
                    if len(ids) == 1:
                        raise MQTTError("offline")
                def idle(self):
                    pass
                def close(self):
                    pass
            u = Uploader(s, Fake(), "aws", ui, halt, max_backoff=1)
            u.start()
            try:
                end = time.monotonic()+4
                while s.next_pending("aws") and time.monotonic() < end:
                    time.sleep(.03)
                self.assertEqual(ids, ["same", "same"])
                self.assertIsNone(s.next_pending("aws"))
                self.assertIsNotNone(s.next_pending("local"))
            finally:
                halt.set()
                u.join(1)

    def test_processor_sampling_and_alert_priority(self):
        from terraexplorer.events import Processor
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d)/"test.sqlite3", "target")
            p = Processor(queue.Queue(), queue.Queue(), s, threading.Event(), simulate=False, local=True, aws=True, thresholds=TH, robot_id="r")
            p.record("scan", parse_line(LINE))
            p.record("scan", parse_line(LINE))
            p.record("scan", parse_line(LINE), [("obstacle", "active", "test")])
            self.assertEqual(s.counts(), (3, {"aws": 2, "local": 3}))
            self.assertEqual(s.next_pending("aws")[1]["robot_id"], "r")

    def test_dashboard_query_only_and_cache(self):
        from dashboard import aws_records, Cache
        calls = []
        class Table:
            def query(self, **kw):
                calls.append(kw)
                return {"Items": [{"event_id": "e"}]}
        cache = Cache(lambda: aws_records(Table(), "r"), "aws", "r")
        self.assertEqual(json.loads(cache.get())["records"], [{"event_id": "e"}])
        cache.get()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["Limit"], 50)
        self.assertEqual(calls[0]["ExpressionAttributeValues"], {":robot": "r"})

    def test_dashboard_cache_survives_failure(self):
        from dashboard import Cache
        calls = []
        def reader():
            calls.append(1)
            if len(calls) > 1:
                raise OSError("offline")
            return [{"event_id": "ok"}]
        c = Cache(reader, "aws", "r", interval=0)
        first = json.loads(c.get())
        second = json.loads(c.get())
        self.assertEqual(first["records"], second["records"])
        self.assertTrue(second["error"])
if __name__ == "__main__":
    unittest.main()
