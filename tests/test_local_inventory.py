import sys
from importlib import import_module
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[1] / "scripts/experiments"))
inventory = import_module("inventory")


class LocalInventoryTests(TestCase):
    def test_only_non_loopback_tcp_listeners_are_reported(self):
        table = """sl local_address rem_address st
          0: 00000000:075B 00000000:0000 0A
          1: 0B00007F:9A20 00000000:0000 0A
          2: 00000000:1234 00000000:0000 01"""
        self.assertEqual(inventory.tcp_listeners(table), {1883})

    def test_network_must_be_internal_before_inspecting_any_container(self):
        with patch.object(inventory.subprocess, "check_output", return_value='[{"Internal":false}]'):
            with self.assertRaisesRegex(RuntimeError, "internal"):
                inventory.inspect_network("lab", "iot_edge_net", {})
