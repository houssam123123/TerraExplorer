"""Durable independent MQTT outboxes and local history."""
import json
import sqlite3
import time
import uuid

def now_ms(): return time.time_ns()//1_000_000


def event_id(ms):
    return f"{ms:013d}_{uuid.uuid4().hex}"


class OutboxFull(Exception):
    pass

class Store:

    def __init__(self, path, scope, max_records=50000):
        self.aws_checkpoint = 0
        self.path = str(path)
        self.max_records = max_records
        with self._db() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS deliveries(id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,target TEXT NOT NULL,PRIMARY KEY(id,target));
            CREATE TABLE IF NOT EXISTS attempts(target TEXT, day TEXT, n INTEGER NOT NULL, PRIMARY KEY(target,day));
            """)
            current = c.execute("SELECT v FROM meta WHERE k='scope'").fetchone()
            if current and current[0] != scope:
                raise ValueError("Database belongs to a different target; choose a new data_dir")
            c.execute("INSERT OR IGNORE INTO meta VALUES('scope',?)", (scope,))

    def _db(self):
        return _Connection(self.path)

    def add(self, key, body, targets=()):
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            n = c.execute("SELECT count(*) FROM records").fetchone()[0]
            if n >= self.max_records:
                c.execute("DELETE FROM records WHERE rowid IN (SELECT rowid FROM records WHERE NOT EXISTS(SELECT 1 FROM deliveries WHERE deliveries.id=records.id) ORDER BY rowid LIMIT ?)", (n-self.max_records+1,))
                if c.execute("SELECT count(*) FROM records").fetchone()[0] >= self.max_records:
                    raise OutboxFull("Outbox pleine : donnees en attente preservees, nouvel evenement non enregistre")
            c.execute("INSERT INTO records VALUES(?,?)", (key, json.dumps(body, allow_nan=False, separators=(",", ":"))))
            c.executemany("INSERT INTO deliveries VALUES(?,?)", [(key, t) for t in set(targets)])

    def defer_existing_aws(self):
        """Laisser les envois antérieurs dans la file sans les republier."""
        with self._db() as db:
            self.aws_checkpoint = db.execute(
                "SELECT COALESCE(MAX(rowid), 0) FROM records"
            ).fetchone()[0]

    def next_pending(self, target):
        with self._db() as c:
            checkpoint = self.aws_checkpoint if target == "aws" else 0
            row = c.execute(
                "SELECT r.id, r.body FROM records r "
                "JOIN deliveries d ON r.id=d.id "
                "WHERE d.target=? AND r.rowid>? ORDER BY r.rowid LIMIT 1",
                (target, checkpoint),
            ).fetchone()
            return (row[0], json.loads(row[1])) if row else None

    def mark_sent(self, key, target):
        with self._db() as c:
            c.execute("DELETE FROM deliveries WHERE id=? AND target=?", (key, target))

    def reserve_attempt(self, target, day, limit):
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            n = c.execute("SELECT n FROM attempts WHERE target=? AND day=?", (target, day)).fetchone()
            if n and n[0] >= limit:
                return False
            c.execute("INSERT INTO attempts VALUES(?,?,1) ON CONFLICT(target,day) DO UPDATE SET n=n+1", (target, day))
            return True

    def counts(self):
        with self._db() as c:
            return c.execute("SELECT count(*) FROM records").fetchone()[0], dict(c.execute("SELECT target,count(*) FROM deliveries GROUP BY target"))

    def recent(self, n=100):
        with self._db() as c:
            rows = c.execute("SELECT body FROM records ORDER BY rowid DESC LIMIT ?", (n,)).fetchall()
            return [json.loads(row[0]) for row in reversed(rows)]

class _Connection:

    def __init__(self, path):
        self.conn = sqlite3.connect(path, timeout=5)
        self.conn.execute("PRAGMA foreign_keys=ON")

    def __enter__(self):
        return self.conn

    def __exit__(self, kind, value, tb):
        try:
            return self.conn.__exit__(kind, value, tb)
        finally:
            self.conn.close()
