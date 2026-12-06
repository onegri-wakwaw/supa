import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).with_name("generate_sec2_lab.py")

class Security2GeneratorIntegrationTests(unittest.TestCase):
    def test_generates_distinct_private_per_device_material_and_uart_payload(self):
        if not os.environ.get("IDF_PATH"):
            self.skipTest("ESP-IDF environment is not active")
        project = TOOL.parents[1]
        component = project / "managed_components" / "espressif__network_provisioning" / "tool" / "esp_prov" / "security" / "srp6a.py"
        if not component.is_file():
            self.skipTest("pinned Espressif network_provisioning component is not built")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outputs = []
            for index in (1, 2):
                json_path = root / f"device-{index}.json"
                uart_path = root / f"device-{index}.txt"
                result = subprocess.run(
                    [sys.executable, str(TOOL), "--output", str(json_path), "--bootstrap-output", str(uart_path)],
                    check=True, capture_output=True, text=True, env=os.environ.copy(),
                )
                self.assertNotIn("pop=", result.stdout.lower())
                payload = json.loads(json_path.read_text(encoding="utf-8"))
                uart = uart_path.read_text(encoding="utf-8")
                self.assertEqual(json_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(uart_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(len(bytes.fromhex(payload["salt_hex"])), 16)
                self.assertEqual(len(bytes.fromhex(payload["verifier_hex"])), 384)
                self.assertEqual(len(payload["pop"]), 43)
                expected_line = "salt=" + payload["salt_hex"] + " verifier=" + payload["verifier_hex"] + "\n"
                self.assertEqual(uart, expected_line)
                self.assertNotIn(payload["pop"], uart)
                outputs.append(payload)
            self.assertNotEqual(outputs[0]["pop"], outputs[1]["pop"])
            self.assertNotEqual(outputs[0]["salt_hex"], outputs[1]["salt_hex"])
            self.assertNotEqual(outputs[0]["verifier_hex"], outputs[1]["verifier_hex"])

if __name__ == "__main__":
    unittest.main()
