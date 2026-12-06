import os
import tempfile
import unittest
from pathlib import Path

from generate_sec2_lab import format_uart_line, validate_srp_material, write_private_file

class Security2LabHelperTests(unittest.TestCase):
    def test_expected_salt_and_verifier_sizes(self):
        validate_srp_material(b"s" * 16, b"v" * 384)

    def test_rejects_short_salt(self):
        with self.assertRaisesRegex(ValueError, "salt"):
            validate_srp_material(b"s" * 15, b"v" * 384)

    def test_rejects_wrong_verifier_size(self):
        with self.assertRaisesRegex(ValueError, "verifier"):
            validate_srp_material(b"s" * 16, b"v" * 383)

    def test_uart_serialization_does_not_include_pop(self):
        line = format_uart_line(b"s" * 16, b"v" * 384)
        self.assertTrue(line.startswith("salt="))
        self.assertEqual(line.count(" "), 1)
        self.assertTrue(line.endswith("\n"))
        self.assertNotIn("pop", line.lower())
        self.assertNotIn("password", line.lower())

    def test_private_file_mode_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "one-device.secret"
            write_private_file(target, "synthetic fixture")
            self.assertEqual(target.read_text(encoding="utf-8"), "synthetic fixture")
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_private_file(target, "must not overwrite")

if __name__ == "__main__":
    unittest.main()
