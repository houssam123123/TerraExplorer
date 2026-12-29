"""Only this worker owns the serial device. The UI and cloud never use it."""
import threading
import time
from .protocol import Decoder

DIRECTIONS = frozenset("FBLRGHJIS")


class Deadman:

    def __init__(self, clock=time.monotonic, lease=.30):
        self.clock = clock
        self.lease = lease
        self.lock = threading.Lock()
        self.connected = False
        self.value = "S"
        self.deadline = 0
        self.horn = False

    def set_connected(self, connected):
        with self.lock:
            self.connected = connected
            self.value = "S"
            self.deadline = 0
            self.horn = False

    def set(self, value):
        if value not in DIRECTIONS:
            raise ValueError("unknown command")
        with self.lock:
            if not self.connected and value != "S":
                return False
            self.value = value
            self.deadline = self.clock()+self.lease
            return True

    def request_horn(self):
        with self.lock:
            if self.connected:
                self.horn = True

    def take(self):
        with self.lock:
            if not self.connected or self.clock() >= self.deadline:
                self.value = "S"
            horn = self.horn
            self.horn = False
            return self.value, horn

def serial_factory(port):

    def create():
        import serial
        return serial.Serial(port, 9600, timeout=0, write_timeout=3,
                             xonxoff=False, rtscts=False, dsrdtr=False)
    return create

class LinkWorker(threading.Thread):

    def __init__(self, factory, events, deadman, halt, settle=2, retry=2):
        super().__init__(daemon=True, name="bluetooth")
        self.factory = factory
        self.events = events
        self.deadman = deadman
        self.halt = halt
        self.settle = settle
        self.retry = retry

    def emit(self, kind, value):
        self.events.put((kind, value))

    def run(self):
        while not self.halt.is_set():
            dev = None
            online = False
            try:
                self.emit("link", {"connected": False, "state": "connecting"})
                dev = self.factory()
                if self.halt.wait(self.settle):
                    break
                # STOP is the first command after every opening/reconnection.
                dev.write(b"S")
                if hasattr(dev, "write_timeout"):
                    dev.write_timeout = .25
                self.deadman.set_connected(True)
                online = True
                self.emit("link", {"connected": True, "state": "connected"})
                decoder = Decoder()
                next_send = 0
                previous = "S"
                while not self.halt.is_set():
                    cmd, horn = self.deadman.take()
                    now = time.monotonic()
                    if now >= next_send or cmd != previous:
                        dev.write(cmd.encode("ascii"))
                        previous = cmd
                        next_send = now+.10
                    if horn:
                        dev.write(b"Y")
                    n = min(dev.in_waiting, 4096)
                    if n:
                        for scan in decoder.feed(dev.read(n)):
                            self.emit("scan", scan)
                    self.halt.wait(.015)
            except Exception as exc:
                # No device detail may contain a secret; serial errors are local only.
                self.emit("link", {"connected": False, "state": "disconnected", "error": type(exc).__name__})
            finally:
                self.deadman.set_connected(False)
                if dev is not None:
                    try:
                        dev.write(b"S")
                    except Exception:
                        pass
                    try:
                        dev.close()
                    except Exception:
                        pass
                if online and self.halt.is_set():
                    self.emit("link", {"connected": False, "state": "stopped"})
            if not self.halt.is_set():
                self.halt.wait(self.retry)
