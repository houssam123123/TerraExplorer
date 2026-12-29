import json
import re
from pathlib import Path
DEFAULT = {'port': 'COM5',
 'robot_id': 'rover-01',
 'data_dir': 'data',
 'max_records': 50000,
 'mqtt_local': {'enabled': False,
                'host': '127.0.0.1',
                'port': 1883,
                'topic_prefix': 'terraexplorer'},
 'aws': {'enabled': False,
         'endpoint': '',
         'region': 'eu-north-1',
         'ca_file': '',
         'cert_file': '',
         'key_file': '',
         'topic_prefix': 'terraexplorer',
         'scan_interval_s': 60,
         'heartbeat_interval_s': 60,
         'daily_attempt_limit': 300,
         'table': 'TerraExplorerEvents',
         'profile': ''},
 'alerts': {'temperature_c': 40, 'humidity_pct': 85, 'obstacle_cm': 20}}


def load_config(path: Path|None):
    cfg = json.loads(json.dumps(DEFAULT))
    if path is not None:
        custom = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(custom, dict) or set(custom)-set(cfg):
            raise ValueError("Unknown configuration key")
        for k, v in custom.items():
            if isinstance(cfg[k], dict):
                if not isinstance(v, dict) or set(v)-set(cfg[k]):
                    raise ValueError("Unknown section key: "+k)
                cfg[k].update(v)
            else:
                cfg[k] = v
    if not isinstance(cfg["robot_id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", cfg["robot_id"]):
        raise ValueError("Invalid robot_id")
    for k in ("port", "data_dir"):
        if not isinstance(cfg[k], str) or not cfg[k]:
            raise ValueError("Invalid "+k)

    def integer(v, lo, hi):
        return type(v) is int and lo <= v <= hi
    if not integer(cfg["max_records"], 100, 1000000):
        raise ValueError("max_records must be 100..1000000")
    for sec in ("mqtt_local", "aws"):
        if type(cfg[sec]["enabled"]) is not bool:
            raise ValueError("enabled must be boolean")
        if not isinstance(cfg[sec]["topic_prefix"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", cfg[sec]["topic_prefix"]):
            raise ValueError("Invalid topic_prefix")
    local = cfg["mqtt_local"]
    if local["host"] not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Local broker must use loopback")
    if not integer(local["port"], 1, 65535):
        raise ValueError("Invalid MQTT port")
    a = cfg["aws"]
    for k in ("scan_interval_s", "heartbeat_interval_s"):
        if not integer(a[k], 30, 86400):
            raise ValueError(k+" must be 30..86400")
    if not integer(a["daily_attempt_limit"], 1, 10000):
        raise ValueError("Invalid daily attempt limit")
    for k in ("endpoint", "region", "ca_file", "cert_file", "key_file", "profile", "table"):
        if not isinstance(a[k], str):
            raise ValueError("Invalid AWS "+k)
    if not re.fullmatch(r"[a-z]{2}-[a-z]+-\d", a["region"]):
        raise ValueError("Invalid AWS region")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,255}", a["table"]):
        raise ValueError("Invalid table")
    for k, (lo, hi) in {"temperature_c": (0, 50), "humidity_pct": (0, 100), "obstacle_cm": (2, 400)}.items():
        if type(cfg["alerts"][k]) not in (int, float) or not lo <= cfg["alerts"][k] <= hi:
            raise ValueError("Invalid threshold: "+k)
    return cfg


def validate_aws(a, base):
    if not re.fullmatch(r"[a-z0-9]+-ats\.iot\."+re.escape(a["region"])+r"\.amazonaws\.com", a["endpoint"]):
        raise ValueError("Provide the AWS IoT ATS endpoint (hostname only) in configured region")
    a = dict(a)
    for k in ("ca_file", "cert_file", "key_file"):
        if not a[k]:
            raise ValueError("Missing "+k)
        p = Path(a[k]).expanduser()
        if not p.is_absolute():
            p = base/p
        if not p.is_file():
            raise ValueError("File not found: "+k)
        a[k] = str(p.resolve())
    return a


def topic(prefix, robot, sim=False):
    return f"{prefix}/"+("sim/" if sim else "")+f"{robot}/events"
