"""Offline contract tests for the exact code embedded in CloudFormation."""
from decimal import Decimal
from contextlib import redirect_stdout
import io
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
from textwrap import dedent
import unittest
from unittest.mock import MagicMock, patch

from terraexplorer.events import make_record
from terraexplorer.protocol import Scan, Reading

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "cloud" / "lambda" / "index.py"
CONTEXT = SimpleNamespace(invoked_function_arn="example-function")
NOW = 1770000000000


class ReadError(Exception):
    response = {"Error": {"Code": "ResourceNotFoundException"}}


def widget_module():
    spec = importlib.util.spec_from_file_location("dashboard_widget", SOURCE)
    widget = importlib.util.module_from_spec(spec)
    stubs = {"boto3": MagicMock(), "botocore.config": MagicMock(),
             "botocore.exceptions": SimpleNamespace(ClientError=ReadError)}
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(widget)
    return widget


def example(index, scan=True):
    """Synthetic database response. This fixture never publishes anything."""
    distance = 10.2 + 1.4 * index
    rays = tuple(Reading(a, round(distance + abs(a-90) * 0.78, 1)) for a in range(15, 166, 15))
    reading = Scan(index, 0.015*index, 0.02*index, 6, 21.6, 45.0, rays)
    alerts = [("obstacle", "active", "Obstacle frontal à 10,2 cm")] if index == 0 else []
    _, record = make_record("session-A" if index <= 10 else "session-B", False,
                            "scan" if scan else "status", True,
                            reading if scan else "heartbeat", alerts)
    stamp = NOW - index*30000
    record["event"]["captured_at_ms"] = stamp
    record.update(event_id=f"{stamp}_test", robot_id="rover-01")
    return json.loads(json.dumps(record), parse_int=Decimal, parse_float=Decimal)


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.widget = widget_module()
        self.db = self.widget.db
        self.db.query.return_value = {"Items": [example(i, i%2==0) for i in range(50)]}

    def render(self, **params):
        return self.widget.handler(params, CONTEXT)

    def test_deployed_source_is_synchronized(self):
        template = (ROOT / "cloud/TerraExplorer-CloudWatch.yaml").read_text(encoding="utf-8")
        embedded = template.split("ZipFile: |\n", 1)[1].split("\n  Tableau:", 1)[0]
        self.assertEqual(dedent(embedded).strip(), SOURCE.read_text(encoding="utf-8").strip())

    def test_read_only(self):
        self.render(describe=True)
        self.db.query.assert_not_called()
        html = self.render()
        self.assertIn("10,2 cm", html)
        self.assertIn("21,6 °C", html)
        self.assertIn("45,0 %", html)
        self.assertIn("session-B", html)
        self.db.query.assert_called_once_with(KeyConditionExpression="robot_id = :r",
            ExpressionAttributeValues={":r":"rover-01"}, ScanIndexForward=False,
            Limit=50, ConsistentRead=False)

    def test_history(self):
        self.assertIn("Relecture manuelle", self.render(focus=example(3)["event_id"]))
        self.render(before=example(20)["event_id"])
        self.assertIn(":k", self.db.query.call_args.kwargs["ExpressionAttributeValues"])
        self.render(before="<bad>")
        self.assertNotIn(":k", self.db.query.call_args.kwargs["ExpressionAttributeValues"])

    def test_unknown_or_simulated_data(self):
        for value in (True, None):
            item = example(0)
            item["event"]["simulated"] = value
            self.db.query.return_value = {"Items":[item]}
            self.assertIn("Aucune donnée", self.render())

    def test_isolation_and_escaping(self):
        status = example(0, False)
        status["event"]["session_id"] = "<script>bad"
        self.db.query.return_value = {"Items":[status, example(2)]}
        html = self.render()
        self.assertIn("Aucun balayage", html)
        self.assertNotIn("<script>", html)

    def test_missing_table(self):
        self.db.query.side_effect = ReadError()
        with redirect_stdout(io.StringIO()):
            self.assertIn("introuvable", self.render())
