"""Run with python pc/main.py --simulate, or --config config.json."""
import argparse
from pathlib import Path
import queue
import threading
import time
import json
from terraexplorer.config import load_config, validate_aws, topic
from terraexplorer.storage import Store
from terraexplorer.transport import Deadman, LinkWorker, serial_factory
from terraexplorer.simulation import SimDevice
from terraexplorer.events import Processor
from terraexplorer.cloud import MQTTWriter, Uploader

ROOT = Path(__file__).resolve().parents[1]


def build_parser():
    p = argparse.ArgumentParser(description="TerraExplorer V2 - pilotage local")
    p.add_argument("--config", type=Path)
    p.add_argument("--port")
    p.add_argument("--simulate", action="store_true")
    p.add_argument("--sim-mqtt", action="store_true", help="autoriser uniquement MQTT local sur topic sim")
    p.add_argument("--sim-dht", action="store_true")
    p.add_argument("--headless", action="store_true", help="simulation seulement")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--export", type=Path, help="export local des 100 derniers événements à la fermeture")
    p.add_argument("--new-only", action="store_true", help="Ne publier vers AWS que les nouveaux événements de cette exécution.")
    return p


def main(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    if (args.headless or args.sim_dht or args.sim_mqtt) and not args.simulate:
        p.error("--headless, --sim-dht et --sim-mqtt exigent --simulate")
    if args.seconds <= 0:
        p.error("--seconds doit être positif")
    config_path = args.config or (ROOT/"config.json" if (ROOT/"config.json").exists() else None)
    cfg = load_config(config_path)
    port = args.port or cfg["port"]
    use_cloud = cfg["aws"]["enabled"] and not args.simulate
    use_local = cfg["mqtt_local"]["enabled"] and (not args.simulate or args.sim_mqtt)
    robot_id = cfg["robot_id"]
    base = config_path.parent if config_path else ROOT
    aws = validate_aws(cfg["aws"], base) if use_cloud else cfg["aws"]
    local = cfg["mqtt_local"]
    if args.new_only and not use_cloud:
        p.error("--new-only nécessite une configuration AWS active et un rover réel")
    if use_local or use_cloud:
        try:
            import paho.mqtt.client
        except ImportError:
            p.error("Installer paho-mqtt avec python -m pip install -r requirements.txt")
    if args.simulate:
        def factory():
            return SimDevice(args.sim_dht)
    else:
        try:
            import serial
        except ImportError:
            p.error("Installer pyserial avec python -m pip install -r requirements.txt")
        factory = serial_factory(port)

    data = Path(cfg["data_dir"])
    if not data.is_absolute():
        data = base / data
    data.mkdir(parents=True, exist_ok=True)
    mode = "simulation" if args.simulate else "real"
    path = data / f"{mode}-{robot_id}.sqlite3"
    scope = json.dumps([
        mode, robot_id, local["host"], local["port"], local["topic_prefix"],
        aws["endpoint"], aws["topic_prefix"],
    ])
    store = Store(path, scope, cfg["max_records"])
    if args.new_only:
        store.defer_existing_aws()

    ui = queue.Queue()
    events = queue.Queue()
    link_halt = threading.Event()
    processor_halt = threading.Event()
    cloud_halt = threading.Event()
    deadman = Deadman()
    link = LinkWorker(factory, events, deadman, link_halt, settle=0 if args.simulate else 2)
    processor = Processor(
        events, ui, store, processor_halt, simulate=args.simulate,
        local=use_local, aws=use_cloud, thresholds=cfg["alerts"], robot_id=robot_id,
        scan_interval=aws["scan_interval_s"], heartbeat_interval=aws["heartbeat_interval_s"],
    )
    uploaders = []
    if use_local:
        writer = MQTTWriter(
            local["host"], local["port"], topic(local["topic_prefix"], robot_id, args.simulate),
            f"terra-{robot_id}" + ("-sim" if args.simulate else "-local"), halt=cloud_halt,
        )
        uploaders.append(Uploader(store, writer, "local", ui, cloud_halt))
    if use_cloud:
        writer = MQTTWriter(
            aws["endpoint"], 8883, topic(aws["topic_prefix"], robot_id),
            f"terra-{robot_id}", aws=aws, halt=cloud_halt,
        )
        uploaders.append(Uploader(
            store, writer, "aws", ui, cloud_halt,
            daily_limit=aws["daily_attempt_limit"], pace=2,
        ))

    if args.simulate:
        print("SIMULATION : aucune connexion Bluetooth ni AWS. MQTT local "+("actif" if use_local else "désactivé"))
    else:
        print(f"Port local : {port} | MQTT local : {use_local} | AWS : {use_cloud}")
    processor.start()
    link.start()
    for uploader in uploaders:
        uploader.start()
    try:
        if args.headless:
            end = time.monotonic()+args.seconds
            while time.monotonic() < end:
                try:
                    kind, value = ui.get(timeout=.2)
                except queue.Empty:
                    continue
                if kind == "scan":
                    print(f"SIM scan {value.seq}: {len(value.readings)} angles, temperature={value.temperature}, humidite={value.humidity}")
                elif kind in ("link", "storage_error", "alert", "delivery"):
                    print(kind, value)
        else:
            from terraexplorer.app import App
            App(ui, deadman, link_halt, port, args.simulate, use_cloud or use_local).run()
    except KeyboardInterrupt:
        pass
    finally:
        deadman.set("S")
        link_halt.set()
        link.join(timeout=5)
        processor_halt.set()
        processor.join(timeout=6)
        cloud_halt.set()
        for uploader in uploaders:
            uploader.join(timeout=10)
        if args.export:
            args.export.parent.mkdir(parents=True, exist_ok=True)
            args.export.write_text(json.dumps(store.recent(100), ensure_ascii=False, indent=2), encoding="utf8")
        print("Stockage local :", path, "| total / a synchroniser :", store.counts())


if __name__ == "__main__":
    main()
