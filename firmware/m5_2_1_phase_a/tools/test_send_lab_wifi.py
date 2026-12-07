import tempfile
import unittest
import zlib
from pathlib import Path

from send_lab_wifi import (
    LAB_TIME_MAX_UNIX,
    LAB_TIME_MIN_UNIX,
    decode_status,
    encode_frame,
    encode_time_payload,
    encode_wifi_payload,
    receive_csr,
    write_public_csr_outside_repository,
)


class FakePort:
    def __init__(self, lines):
        self.lines = iter(lines)

    def readline(self):
        return next(self.lines, b"")


class LabSerialProtocolTests(unittest.TestCase):
    def test_wifi_frame_is_ascii_crc32_framed_and_contains_no_plaintext(self):
        body = encode_wifi_payload("supa-lab", "secret-pass")
        frame = encode_frame(body)
        prefix, checksum = frame.rstrip(b"\n").rsplit(b"|", 1)
        self.assertEqual(prefix, b"SUPA1|" + body.encode("ascii"))
        self.assertEqual(int(checksum, 16), zlib.crc32(body.encode("ascii")) & 0xffffffff)
        self.assertNotIn(b"supa-lab", frame)
        self.assertNotIn(b"secret-pass", frame)

    def test_supports_open_network(self):
        self.assertEqual(encode_wifi_payload("open-net", ""), "WIFI|6f70656e2d6e6574|")

    def test_rejects_invalid_wifi_credentials(self):
        for ssid, password in (("", "password8"), ("x" * 33, "password8"),
                                ("ssid", "short"), ("ssid", "z" * 64)):
            with self.subTest(ssid_length=len(ssid), password_length=len(password)):
                with self.assertRaises(ValueError):
                    encode_wifi_payload(ssid, password)

    def test_time_frame_has_fixed_width_and_enforces_bounds(self):
        self.assertEqual(encode_time_payload(1796640000), "TIME|1796640000")
        self.assertEqual(encode_time_payload(LAB_TIME_MIN_UNIX),
                         f"TIME|{LAB_TIME_MIN_UNIX:010d}")
        for value in (LAB_TIME_MAX_UNIX, LAB_TIME_MIN_UNIX - 1, True, 1796640000.0):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    encode_time_payload(value)

    def test_ping_frame_can_request_ready_banner_after_host_opens_port(self):
        self.assertTrue(encode_frame("PING").startswith(b"SUPA1|PING|"))

    def test_rejects_non_ascii_and_oversized_frames(self):
        with self.assertRaises(ValueError):
            encode_frame("WIFI|é")
        with self.assertRaises(ValueError):
            encode_frame("X" * 300)

    def test_status_requires_utf8(self):
        self.assertEqual(decode_status(b"SUPA1|READY\r\n"), "SUPA1|READY")
        with self.assertRaises(RuntimeError):
            decode_status(b"\xff")

    def test_csr_capture_requires_both_markers_and_valid_pem(self):
        port = FakePort([
            b"SUPA_CSR_BEGIN\n",
            b"-----BEGIN CERTIFICATE REQUEST-----\n",
            b"ZmFrZQ==\n",
            b"-----END CERTIFICATE REQUEST-----\n",
            b"SUPA_CSR_END\n",
        ])
        csr = receive_csr(port)
        self.assertIn("BEGIN CERTIFICATE REQUEST", csr)
        self.assertTrue(csr.endswith("\n"))

    def test_public_csr_writer_uses_exclusive_creation_and_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "device.csr"
            write_public_csr_outside_repository(str(target), "public csr\n")
            self.assertEqual(target.read_text(encoding="ascii"), "public csr\n")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_public_csr_outside_repository(str(target), "another csr\n")


if __name__ == "__main__":
    unittest.main()
