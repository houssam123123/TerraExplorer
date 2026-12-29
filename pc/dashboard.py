"""Read-only loopback dashboard, AWS queries only with explicit --source aws."""
import argparse
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import threading
import time
from terraexplorer.config import load_config
from terraexplorer.events import make_record
from terraexplorer.protocol import Scan, Reading
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT/"cloud/public"

def json_default(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    raise TypeError(type(v).__name__)


def aws_records(table, robot):
    # No scan, no write, no command, no automatic pagination.
    response = table.query(KeyConditionExpression="robot_id = :robot", ExpressionAttributeValues={":robot": robot}, ScanIndexForward=False, Limit=50, ConsistentRead=False)
    return list(reversed(response["Items"]))


def local_records(path):
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=2) as c:
        rows = c.execute("SELECT body FROM records ORDER BY rowid DESC LIMIT 50").fetchall()
    return [json.loads(row[0]) for row in reversed(rows)]


def demo_records(robot, now=None):
    """Two explicit fictitious sessions, stable for one server lifetime.
    No published telemetry, no inferred motion, no fake real-world observations.
    """
    base = int(time.time()*1000) if now is None else now
    records = []

    def add(session, minutes, kind, detail, connected=True, alerts=()):
        # Deterministic IDs in the demo, consistent capture and alert times.
        captured = base-int(minutes*60000)
        key = f"{captured:013d}_demo_{len(records):02d}"
        _, record = make_record(session, True, kind, connected, detail, alerts)
        record["event"]["captured_at_ms"] = captured
        record["alerts"] = {f"{key}_{i}": {**a, "captured_at_ms": captured, "event_id": key} for i, a in enumerate(record["alerts"].values())}
        record.update(event_id=key, robot_id=robot)
        records.append(record)

    def scan(seq, x, y, heading, t, h, offset=0, missing=()):
        return Scan(seq, x, y, heading, t, h, tuple(Reading(angle, None if angle in missing else round(85+abs(angle-90)*.65+offset, 1)) for angle in range(15, 166, 15)))
    a, b = "demo-session-A", "demo-session-B"
    add(a, 18, "status", "connected")
    add(a, 17, "scan", scan(0, 0, 0, 0, 24.8, 52))
    add(a, 16, "scan", scan(1, .26, .03, 4, 25.1, 53, 8, missing=(15, 165)))
    add(a, 15, "status", "heartbeat")
    add(a, 14, "status", "heartbeat")  # no scan here; cause NOT recorded
    add(a, 13, "scan", scan(2, .64, .08, 8, None, None, 17, missing=(90, 105)))
    add(a, 12, "scan", scan(3, .93, .13, 12, 25.7, 55, -70), alerts=[("obstacle", "active", "Exemple fictif : mesure frontale proche")])
    add(a, 11, "scan", scan(4, .93, .13, 12, 25.9, 56, 12), alerts=[("obstacle", "resolved", "Exemple fictif : seuil dépassé puis rétabli")])
    add(a, 10, "status", "disconnected", False, alerts=[("link_lost", "active", "Exemple fictif : liaison perdue")])
    add(b, 8, "status", "connected", True, alerts=[("link_lost", "resolved", "Exemple fictif : liaison rétablie")])
    add(b, 7, "scan", scan(0, 0, 0, 5, None, None, 7))
    add(b, 6, "scan", scan(1, .31, -.04, 13, None, None, -9, missing=(15, 30, 150, 165)))
    add(b, 5, "status", "heartbeat")
    add(b, 4, "scan", scan(2, .62, -.06, 21, None, None, missing=tuple(range(15, 166, 15))))
    add(b, 3.5, "scan", scan(3, .88, -.02, 29, None, None, 21))
    add(b, 2, "status", "heartbeat")
    add(b, 1, "status", "heartbeat")
    add(b, .15, "status", "heartbeat")
    return records


class Cache:

    def __init__(self, reader, source, robot, simulated=False, interval=60):
        self.reader = reader
        self.interval = interval
        self.lock = threading.Lock()
        self.next = 0
        self.payload = {"source": source, "robot_id": robot, "simulated": simulated, "records": [], "error": None, "read_at_ms": None, "limit": 50}

    def get(self):
        with self.lock:
            now = time.monotonic()
            if now >= self.next:
                self.next = now+self.interval
                try:
                    self.payload["records"] = self.reader()
                    self.payload["error"] = None
                    self.payload["read_at_ms"] = int(time.time()*1000)
                except Exception as e:
                    self.payload["error"] = "Lecture impossible ("+type(e).__name__+")"
            return json.dumps(self.payload, default=json_default, allow_nan=False).encode()


def make_handler(cache, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}") or self.headers.get("Sec-Fetch-Site") == "cross-site" or self.headers.get("Origin") not in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                self.send_error(403)
                return
            files = {"/": ("index.html", "text/html; charset=utf-8"), "/styles.css": ("styles.css", "text/css"), "/app.js": ("app.js", "application/javascript"), "/session-model.js": ("session-model.js", "application/javascript")}
            if self.path == "/api/history":
                data = cache.get()
                mime = "application/json"
            elif self.path in files:
                name, mime = files[self.path]
                data = (ASSETS/name).read_bytes()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'; object-src 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, *args):
            pass
    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=["demo", "local", "aws"], default="demo")
    p.add_argument("--config", type=Path)
    p.add_argument("--database", type=Path)
    p.add_argument("--simulation-db", action="store_true")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    if not 1024 <= args.port <= 65535:
        p.error("Invalid port")
    config = args.config or (ROOT/"config.json" if (ROOT/"config.json").exists() else None)
    cfg = load_config(config)
    robot = cfg["robot_id"]
    a = cfg["aws"]
    if args.source == "aws":
        if not a["enabled"] or not a["profile"]:
            p.error("AWS requires explicit aws.enabled and existing aws.profile")
        if args.database or args.simulation_db:
            p.error("AWS cannot read simulation DB")
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=a["profile"], region_name=a["region"])
        table = session.resource("dynamodb", config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2})).Table(a["table"])
        reader = lambda:aws_records(table, robot)
    elif args.source == "local":
        base = config.parent if config else ROOT
        path = args.database or base/cfg["data_dir"]/f"{'simulation' if args.simulation_db else 'real'}-{robot}.sqlite3"
        reader = lambda:local_records(path)
    else:
        demo = demo_records(robot)  # do not regenerate capture times on polling
        reader = lambda:demo
    cache = Cache(reader, args.source, robot, args.source == "demo" or args.simulation_db)
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(cache, args.port)) as server:
        print(f"Tableau de bord {args.source} : http://127.0.0.1:{args.port} (loopback seulement, lecture seule)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
if __name__ == "__main__":
    main()
