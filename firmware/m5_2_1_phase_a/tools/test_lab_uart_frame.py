"""Cross-language regression tests for Python and Lab-safe C UART framing."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from send_lab_wifi import encode_frame

UART_SOURCE = Path(__file__).resolve().parents[1] / "main" / "lab_uart_frame.c"
UART_HEADER = UART_SOURCE.with_suffix(".h")
LINE_CAPACITY = 4096
BODY_CAPACITY = 256
DEVICE_ID = "123e4567-e89b-42d3-a456-426614174000"


class LabUartFrameCrossLanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if compiler is None:
            raise unittest.SkipTest("a host C compiler is required for the C decoder test")
        if not UART_SOURCE.is_file() or not UART_HEADER.is_file():
            raise FileNotFoundError("shared Lab-safe UART decoder source/header is missing")
        cls._temporary_directory = tempfile.TemporaryDirectory(prefix="supa-uart-frame-")
        library_path = Path(cls._temporary_directory.name) / "liblab_uart_frame.so"
        subprocess.run(
            [
                compiler,
                "-std=gnu11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-shared",
                "-fPIC",
                "-I",
                str(UART_SOURCE.parent),
                str(UART_SOURCE),
                "-o",
                str(library_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        cls.decoder = ctypes.CDLL(str(library_path))
        cls.decoder.lab_uart_consume_byte.argtypes = [
            ctypes.POINTER(ctypes.c_char),
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.POINTER(ctypes.c_bool),
            ctypes.POINTER(ctypes.c_bool),
            ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_bool),
        ]
        cls.decoder.lab_uart_consume_byte.restype = ctypes.c_int
        cls.decoder.lab_uart_decode_frame.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        cls.decoder.lab_uart_decode_frame.restype = ctypes.c_int
        cls.decoder.lab_uart_parse_device_identity.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        cls.decoder.lab_uart_parse_device_identity.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls):
        temporary_directory = getattr(cls, "_temporary_directory", None)
        if temporary_directory is not None:
            temporary_directory.cleanup()

    @classmethod
    def decode_wire_frame(cls, wire_frame: bytes) -> tuple[int, bytes | None]:
        line = ctypes.create_string_buffer(LINE_CAPACITY)
        length = ctypes.c_size_t(0)
        too_long = ctypes.c_bool(False)
        invalid_byte = ctypes.c_bool(False)
        complete = ctypes.c_bool(False)
        result = 4  # LAB_UART_FRAME_INCOMPLETE
        for byte in wire_frame:
            result = cls.decoder.lab_uart_consume_byte(
                line,
                LINE_CAPACITY,
                ctypes.byref(length),
                ctypes.byref(too_long),
                ctypes.byref(invalid_byte),
                byte,
                ctypes.byref(complete),
            )
            if result not in (0, 4):
                return result, None
            if complete.value:
                body = ctypes.create_string_buffer(BODY_CAPACITY)
                result = cls.decoder.lab_uart_decode_frame(
                    line, LINE_CAPACITY, body, BODY_CAPACITY
                )
                return result, body.value if result == 0 else None
        return result, None

    def test_python_encoded_device_frame_decodes_and_parses_in_firmware_c(self):
        wire_frame = encode_frame(f"DEVICE|{DEVICE_ID}")
        self.assertEqual(wire_frame[-1:], b"\n")
        result, body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, 0)
        self.assertEqual(body, f"DEVICE|{DEVICE_ID}".encode("ascii"))

        device_id = ctypes.create_string_buffer(37)
        parse_result = self.decoder.lab_uart_parse_device_identity(
            body, device_id, len(device_id)
        )
        self.assertEqual(parse_result, 0)
        self.assertEqual(device_id.value.decode("ascii"), DEVICE_ID)

    def test_python_encoded_ping_frame_decodes_in_firmware_c(self):
        wire_frame = encode_frame("PING")
        self.assertEqual(wire_frame[-1:], b"\n")
        result, body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, 0)
        self.assertEqual(body, b"PING")

    def test_firmware_c_rejects_invalid_prefix_with_valid_body_crc(self):
        wire_frame = bytearray(encode_frame("PING"))
        wire_frame[:6] = b"WRONG|"
        body_start = len(b"SUPA1|")
        crc_separator = wire_frame.rfind(b"|")
        body = bytes(wire_frame[body_start:crc_separator])
        supplied_crc = bytes(wire_frame[crc_separator + 1:-1])
        self.assertEqual(
            supplied_crc.decode("ascii"),
            f"{zlib.crc32(body) & 0xffffffff:08x}",
        )

        result, decoded_body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, 1)  # LAB_UART_FRAME_INVALID_ARGUMENT (prefix)
        self.assertIsNone(decoded_body)

    def test_firmware_c_rejects_non_hexadecimal_crc_field(self):
        wire_frame = bytearray(encode_frame("PING"))
        wire_frame[-9:-1] = b"12ab45g8"

        result, body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, 1)  # LAB_UART_FRAME_INVALID_ARGUMENT (CRC digit)
        self.assertIsNone(body)

    def test_python_encoded_device_frame_accepts_lf_and_crlf(self):
        wire_frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        for terminator, framed in (("LF", wire_frame), ("CRLF", wire_frame[:-1] + b"\r\n")):
            with self.subTest(terminator=terminator):
                result, body = self.decode_wire_frame(framed)
                self.assertEqual(result, 0)
                self.assertEqual(body, f"DEVICE|{DEVICE_ID}".encode("ascii"))

    def test_firmware_c_rejects_wrong_crc(self):
        frame = bytearray(encode_frame(f"DEVICE|{DEVICE_ID}"))
        frame[-2] = ord("0") if frame[-2] != ord("0") else ord("1")
        result, body = self.decode_wire_frame(bytes(frame))
        self.assertEqual(result, 3)  # LAB_UART_FRAME_INVALID_CRC
        self.assertIsNone(body)

    def test_firmware_c_rejects_invalid_uuid_even_with_valid_python_crc(self):
        frame = encode_frame("DEVICE|123e4567-e89b-12d3-a456-426614174000")
        result, body = self.decode_wire_frame(bytes(frame))
        self.assertEqual(result, 0)
        device_id = ctypes.create_string_buffer(37)
        parse_result = self.decoder.lab_uart_parse_device_identity(
            body, device_id, len(device_id)
        )
        self.assertEqual(parse_result, 1)  # LAB_UART_FRAME_INVALID_ARGUMENT
        self.assertEqual(device_id.value, b"")

    def test_firmware_c_rejects_truncated_crc_and_oversized_line(self):
        valid_frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        truncated_frame = valid_frame[:-4] + b"\n"
        result, body = self.decode_wire_frame(truncated_frame)
        self.assertEqual(result, 2)  # LAB_UART_FRAME_INVALID_SIZE
        self.assertIsNone(body)

        result, body = self.decode_wire_frame(b"X" * LINE_CAPACITY + b"\n")
        self.assertEqual(result, 2)
        self.assertIsNone(body)

    def test_firmware_c_rejects_nul_inside_line(self):
        frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        result, body = self.decode_wire_frame(frame[:12] + b"\0" + frame[12:])
        self.assertEqual(result, 1)  # LAB_UART_FRAME_INVALID_ARGUMENT
        self.assertIsNone(body)


if __name__ == "__main__":
    unittest.main()
