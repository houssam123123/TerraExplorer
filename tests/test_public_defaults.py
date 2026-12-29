import subprocess
import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terraexplorer.config import load_config
from terraexplorer.storage import Store


class PublicDefaults(unittest.TestCase):
    def test_example(self):
        config = load_config(Path(__file__).resolve().parents[1] / "config.example.json")
        self.assertEqual(load_config(None), config)
        self.assertFalse(config["aws"]["enabled"])
        self.assertFalse(config["mqtt_local"]["enabled"])
        for key in ("endpoint", "ca_file", "cert_file", "key_file", "profile"):
            self.assertEqual(config["aws"][key], "")

    def test_new_only_keeps_backlog_and_limit(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "example.sqlite3"
            store = Store(path, "test")
            store.add("old", {}, ["aws", "local"])
            store.defer_existing_aws()
            store.add("new", {}, ["aws", "local"])
            self.assertEqual(store.next_pending("aws")[0], "new")
            self.assertEqual(store.next_pending("local")[0], "old")
            store.mark_sent("new", "aws")
            self.assertIsNone(store.next_pending("aws"))
            self.assertTrue(store.reserve_attempt("aws", "day", 1))
            self.assertFalse(store.reserve_attempt("aws", "day", 1))
            reopened = Store(path, "test")
            self.assertEqual(reopened.next_pending("aws")[0], "old")

    def test_offline_launcher(self):
        launcher = Path(__file__).resolve().parents[1] / "LancerTerraExplorer.py"
        with TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            config.write_text('{"data_dir":"data"}', encoding="utf8")
            process = subprocess.run(
                [sys.executable, str(launcher), "--simulate", "--sim-dht",
                 "--headless", "--seconds", "1", "--config", str(config)],
                cwd=folder, timeout=20, capture_output=True, text=True,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertIn("SIMULATION", process.stdout)
            self.assertTrue((Path(folder) / "data/simulation-rover-01.sqlite3").is_file())
