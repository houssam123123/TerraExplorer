"""Outbound-only MQTT QoS 1, isolated from serial and UI threads."""
import threading
import time
import json
import ssl
from datetime import datetime, timezone

class MQTTError(Exception):pass

class MQTTWriter:

    def __init__(self, host, port, topic, client_id, *, aws=None, halt=None, client_factory=None, timeout=8):
        self.host = host
        self.port = port
        self.topic = topic
        self.client_id = client_id
        self.aws = aws
        self.halt = halt or threading.Event()
        self.factory = client_factory
        self.timeout = timeout
        self.client = None
        self.ack = None
        self.last_activity = 0

    def _new(self):
        if self.factory:
            c = self.factory()
        else:
            import paho.mqtt.client as mqtt
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id, clean_session=True, protocol=mqtt.MQTTv311)
        def connected(client, userdata, flags, reason, properties):
            self.ack = not (reason.is_failure if hasattr(reason, "is_failure") else reason != 0)
        def disconnected(*args):
            self.ack = False
        c.on_connect = connected
        c.on_disconnect = disconnected
        if self.aws:
            context = ssl.create_default_context(cafile=self.aws["ca_file"])
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(self.aws["cert_file"], self.aws["key_file"])
            c.tls_set_context(context)
        c.connect_timeout = self.timeout
        return c

    def _wait(self, condition):
        end = time.monotonic()+self.timeout
        while not condition():
            if self.halt.is_set() or time.monotonic() >= end:
                raise MQTTError("MQTT timeout")
            if self.client.loop(timeout=.1) != 0:
                raise MQTTError("MQTT disconnected")

    def send(self, key, body):
        if self.aws and body.get("event", {}).get("simulated") is not False:
            raise MQTTError("Simulation forbidden on AWS")
        payload = json.dumps(body, allow_nan=False, separators=(",", ":"), ensure_ascii=True).encode()
        if len(payload) > 4096:
            raise MQTTError("Payload > 4096 bytes")
        try:
            if self.client is None:
                self.ack = None
                self.client = self._new()
                if self.client.connect(self.host, self.port, keepalive=30) != 0:
                    raise MQTTError("Connect failed")
                self._wait(lambda: self.ack is not None)
                if not self.ack:
                    raise MQTTError("Connection refused")
            result = self.client.publish(self.topic, payload, qos=1, retain=False)
            if result.rc != 0:
                raise MQTTError("Publish failed")
            self._wait(result.is_published)
            self.last_activity = time.monotonic()
        except Exception:
            self.close()
            raise

    def idle(self):
        if self.client and time.monotonic()-self.last_activity > 15:
            self.close()
        elif self.client and self.client.loop(timeout=.01) != 0:
            self.close()

    def close(self):
        c = self.client
        self.client = None
        self.ack = None
        if c:
            try:
                c.disconnect()
                c.loop(timeout=.02)
            except Exception:
                pass

class Uploader(threading.Thread):

    def __init__(self, store, writer, target, ui, halt, *, daily_limit=None, max_backoff=60, pace=0, utc_day=None):
        super().__init__(daemon=True, name="mqtt-"+target)
        self.store = store
        self.writer = writer
        self.target = target
        self.ui = ui
        self.halt = halt
        self.daily_limit = daily_limit
        self.max_backoff = max_backoff
        self.pace = pace
        self.utc_day = utc_day or (lambda: datetime.now(timezone.utc).date().isoformat())

    def report(self, text):
        self.ui.put(("delivery", (self.target, text)))

    def run(self):
        delay = 1
        try:
            while not self.halt.is_set():
                try:
                    item = self.store.next_pending(self.target)
                    if not item:
                        self.writer.idle()
                        self.halt.wait(.5)
                        continue
                    if self.daily_limit and not self.store.reserve_attempt(self.target, self.utc_day(), self.daily_limit):
                        self.writer.close()
                        self.report("plafond UTC atteint; file conservee")
                        self.halt.wait(30)
                        continue
                    key, body = item
                    self.writer.send(key, body)
                    self.store.mark_sent(key, self.target)
                    self.report("PUBACK recu")
                    delay = 1
                    self.halt.wait(self.pace)
                except Exception as e:
                    self.writer.close()
                    self.report("hors ligne / file conservee ("+type(e).__name__+")")
                    self.halt.wait(delay)
                    delay = min(self.max_backoff, delay*2)
        finally:
            self.writer.close()
