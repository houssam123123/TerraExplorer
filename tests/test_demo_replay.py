import json
import unittest
from dashboard import demo_records, Cache, aws_records

class DemoReplayTests(unittest.TestCase):

    def test_two_fictitious_sessions_and_temporal_consistency(self):
        now = 1770000000000
        rows = demo_records("rover", now)
        self.assertEqual(len(rows), 18)
        self.assertEqual({r["event"]["session_id"] for r in rows}, {"demo-session-A", "demo-session-B"})
        times = [r["event"]["captured_at_ms"] for r in rows]
        self.assertEqual(times, sorted(times))
        self.assertTrue(all(r["event"]["simulated"] is True and r["robot_id"] == "rover" for r in rows))
        self.assertEqual(len({r["event_id"] for r in rows}), len(rows))
        self.assertTrue(all(r["event_id"].startswith(str(r["event"]["captured_at_ms"])) for r in rows))
        for r in rows:
            for a in r["alerts"].values():
                self.assertEqual(a["event_id"], r["event_id"])
                self.assertEqual(a["captured_at_ms"], r["event"]["captured_at_ms"])
        scans = [r["event"]["scan"] for r in rows if r["event"]["kind"] == "scan"]
        self.assertTrue(any(s["environment"]["temperature_available"] for s in scans))
        self.assertTrue(any(not s["environment"]["temperature_available"] and "temperature_c" not in s["environment"] for s in scans))
        self.assertTrue(any(not any(r["valid"] for r in s["ranges"].values()) for s in scans))
        self.assertTrue(any(r["event"]["kind"] == "status" and "scan" not in r["event"] and r["event"]["connected"] for r in rows))

    def test_cache_demo_times_remain_stable(self):
        data = demo_records("robot", 1770000000000)
        c = Cache(lambda: data, "demo", "robot", True, interval=0)
        a = json.loads(c.get())
        b = json.loads(c.get())
        self.assertEqual(a["records"], b["records"])
        self.assertEqual(a["limit"], 50)
        self.assertIsInstance(a["read_at_ms"], int)

    def test_failed_read_preserves_last_success_timestamp_and_data(self):
        calls = []
        def reader():
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("private credential must not appear")
            return demo_records("rover", 1770000000000)
        c = Cache(reader, "aws", "rover", interval=0)
        a = json.loads(c.get())
        b = json.loads(c.get())
        self.assertEqual(a["records"], b["records"])
        self.assertEqual(a["read_at_ms"], b["read_at_ms"])
        self.assertEqual(b["error"], "Lecture impossible (RuntimeError)")

    def test_first_failure_not_fresh_or_filled(self):
        def fail():
            raise OSError()
        obj = json.loads(Cache(fail, "aws", "r").get())
        self.assertIsNone(obj["read_at_ms"])
        self.assertEqual(obj["records"], [])
        self.assertIsNotNone(obj["error"])

    def test_aws_query_limit_does_not_paginate(self):
        calls = []
        class Table:
            def query(self, **kw):
                calls.append(kw)
                return {"Items": [{"event_id": "e"}], "LastEvaluatedKey": {"event_id": "e"}}
        cache = Cache(lambda: aws_records(Table(), "r"), "aws", "r")
        for _ in range(30):
            cache.get()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["Limit"], 50)
        self.assertFalse(calls[0]["ConsistentRead"])
        self.assertNotIn("ExclusiveStartKey", calls[0])
if __name__ == "__main__":
    unittest.main()
