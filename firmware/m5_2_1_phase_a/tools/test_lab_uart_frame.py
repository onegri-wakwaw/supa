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
FRAME_OK = 0
FRAME_INVALID_ARGUMENT = 1
FRAME_INVALID_SIZE = 2
FRAME_INVALID_CRC = 3
FRAME_INCOMPLETE = 4
FRAME_INVALID_LINE = 5
FRAME_INVALID_PREFIX = 6
FRAME_INVALID_CRC_SYNTAX = 7
FRAME_INVALID_DEVICE_ID = 8
FRAME_DUPLICATE_IDENTITY = 9
DEVICE_ID = "314156cb-d762-4289-9f69-067a38118c19"
DEVICE_FRAME = b"SUPA1|DEVICE|314156cb-d762-4289-9f69-067a38118c19|43bc347e\n"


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
    def decode_concatenated_frames(
        cls, wire_stream: bytes
    ) -> list[tuple[int, bytes | None]]:
        line = ctypes.create_string_buffer(LINE_CAPACITY)
        length = ctypes.c_size_t(0)
        too_long = ctypes.c_bool(False)
        invalid_byte = ctypes.c_bool(False)
        complete = ctypes.c_bool(False)
        decoded_frames = []
        for byte in wire_stream:
            result = cls.decoder.lab_uart_consume_byte(
                line,
                LINE_CAPACITY,
                ctypes.byref(length),
                ctypes.byref(too_long),
                ctypes.byref(invalid_byte),
                byte,
                ctypes.byref(complete),
            )
            if result not in (FRAME_OK, FRAME_INCOMPLETE):
                decoded_frames.append((result, None))
                break
            if complete.value:
                body = ctypes.create_string_buffer(BODY_CAPACITY)
                result = cls.decoder.lab_uart_decode_frame(
                    line, LINE_CAPACITY, body, BODY_CAPACITY
                )
                decoded_frames.append(
                    (result, body.value if result == FRAME_OK else None)
                )
                ctypes.memset(line, 0, LINE_CAPACITY)
                length.value = 0
                too_long.value = False
                invalid_byte.value = False
                complete.value = False
        return decoded_frames

    @classmethod
    def decode_wire_frame(cls, wire_frame: bytes) -> tuple[int, bytes | None]:
        line = ctypes.create_string_buffer(LINE_CAPACITY)
        length = ctypes.c_size_t(0)
        too_long = ctypes.c_bool(False)
        invalid_byte = ctypes.c_bool(False)
        complete = ctypes.c_bool(False)
        result = FRAME_INCOMPLETE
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
            if result not in (FRAME_OK, FRAME_INCOMPLETE):
                return result, None
            if complete.value:
                body = ctypes.create_string_buffer(BODY_CAPACITY)
                result = cls.decoder.lab_uart_decode_frame(
                    line, LINE_CAPACITY, body, BODY_CAPACITY
                )
                return result, body.value if result == FRAME_OK else None
        return result, None

    def test_exact_host_device_frame_decodes_and_parses_in_firmware_c(self):
        body_text = f"DEVICE|{DEVICE_ID}"
        body_bytes = body_text.encode("ascii")
        wire_frame = bytes(encode_frame(body_text))

        self.assertEqual(len(body_bytes), 43)
        self.assertEqual(zlib.crc32(body_bytes) & 0xffffffff, 0x43BC347E)
        self.assertEqual(wire_frame, DEVICE_FRAME)
        self.assertEqual(len(wire_frame), 59)
        self.assertEqual(wire_frame[:6], b"SUPA1|")
        self.assertEqual(wire_frame[6:13], b"DEVICE|")
        self.assertEqual(wire_frame[13:49], DEVICE_ID.encode("ascii"))
        self.assertEqual(wire_frame[49:50], b"|")
        self.assertEqual(wire_frame[50:58], b"43bc347e")
        self.assertEqual(wire_frame[58:], b"\n")

        result, body = self.decode_wire_frame(wire_frame)
        self.assertEqual(result, FRAME_OK)
        self.assertEqual(body, body_bytes)

        device_id = ctypes.create_string_buffer(37)
        parse_result = self.decoder.lab_uart_parse_device_identity(
            body, device_id, len(device_id)
        )
        self.assertEqual(parse_result, FRAME_OK)
        self.assertEqual(device_id.value, DEVICE_ID.encode("ascii"))
        self.assertEqual(device_id.raw[-1:], b"\0")

    def test_c_api_invalid_arguments_and_identity_capacity_boundary(self):
        line = ctypes.create_string_buffer(LINE_CAPACITY)
        length = ctypes.c_size_t(0)
        too_long = ctypes.c_bool(False)
        invalid_byte = ctypes.c_bool(False)
        complete = ctypes.c_bool(False)
        consume_args = (
            LINE_CAPACITY,
            ctypes.byref(length),
            ctypes.byref(too_long),
            ctypes.byref(invalid_byte),
            ord("A"),
            ctypes.byref(complete),
        )
        self.assertEqual(
            self.decoder.lab_uart_consume_byte(None, *consume_args),
            FRAME_INVALID_ARGUMENT,
        )
        self.assertEqual(
            self.decoder.lab_uart_consume_byte(line, 1, *consume_args[1:]),
            FRAME_INVALID_ARGUMENT,
        )
        self.assertEqual(
            self.decoder.lab_uart_decode_frame(None, LINE_CAPACITY, line, len(line)),
            FRAME_INVALID_ARGUMENT,
        )

        body = f"DEVICE|{DEVICE_ID}".encode("ascii")
        destination = ctypes.create_string_buffer(37)
        result = self.decoder.lab_uart_parse_device_identity(
            body, destination, len(destination) - 1
        )
        self.assertEqual(result, FRAME_INVALID_ARGUMENT)
        self.assertEqual(destination.value, b"")

    def test_valid_device_body_is_rejected_when_identity_destination_is_populated(self):
        result, body = self.decode_wire_frame(DEVICE_FRAME)
        self.assertEqual(result, FRAME_OK)
        device_id = ctypes.create_string_buffer(37)
        device_id.value = DEVICE_ID.encode("ascii")
        before = device_id.raw

        parse_result = self.decoder.lab_uart_parse_device_identity(
            body, device_id, len(device_id)
        )
        self.assertEqual(parse_result, FRAME_DUPLICATE_IDENTITY)
        self.assertEqual(device_id.raw, before)

    def test_python_encoded_ping_frame_decodes_in_firmware_c(self):
        wire_frame = encode_frame("PING")
        self.assertEqual(wire_frame[-1:], b"\n")
        result, body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, FRAME_OK)
        self.assertEqual(body, b"PING")

    def test_ping_then_device_frames_are_independent_without_input_residue(self):
        ping_frame = bytes(encode_frame("PING"))
        device_frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))

        self.assertEqual(
            self.decode_concatenated_frames(ping_frame + device_frame),
            [
                (FRAME_OK, b"PING"),
                (FRAME_OK, f"DEVICE|{DEVICE_ID}".encode("ascii")),
            ],
        )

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
        self.assertEqual(result, FRAME_INVALID_PREFIX)
        self.assertIsNone(decoded_body)

    def test_firmware_c_rejects_non_hexadecimal_crc_field(self):
        wire_frame = bytearray(encode_frame("PING"))
        wire_frame[-9:-1] = b"12ab45g8"

        result, body = self.decode_wire_frame(bytes(wire_frame))
        self.assertEqual(result, FRAME_INVALID_CRC_SYNTAX)
        self.assertIsNone(body)

    def test_python_encoded_device_frame_accepts_lf_and_crlf(self):
        wire_frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        for terminator, framed in (("LF", wire_frame), ("CRLF", wire_frame[:-1] + b"\r\n")):
            with self.subTest(terminator=terminator):
                result, body = self.decode_wire_frame(framed)
                self.assertEqual(result, FRAME_OK)
                self.assertEqual(body, f"DEVICE|{DEVICE_ID}".encode("ascii"))

    def test_firmware_c_rejects_wrong_crc(self):
        frame = bytearray(encode_frame(f"DEVICE|{DEVICE_ID}"))
        frame[-2] = ord("0") if frame[-2] != ord("0") else ord("1")
        result, body = self.decode_wire_frame(bytes(frame))
        self.assertEqual(result, FRAME_INVALID_CRC)
        self.assertIsNone(body)

    def test_firmware_c_rejects_invalid_uuid_even_with_valid_python_crc(self):
        invalid_uuid = DEVICE_ID[:14] + "1" + DEVICE_ID[15:]
        frame = encode_frame(f"DEVICE|{invalid_uuid}")
        result, body = self.decode_wire_frame(bytes(frame))
        self.assertEqual(result, FRAME_OK)
        device_id = ctypes.create_string_buffer(37)
        parse_result = self.decoder.lab_uart_parse_device_identity(
            body, device_id, len(device_id)
        )
        self.assertEqual(parse_result, FRAME_INVALID_DEVICE_ID)
        self.assertEqual(device_id.value, b"")

    def test_c_rejects_device_body_and_uuid_boundaries_with_valid_frame_crc(self):
        invalid_uuids = (
            DEVICE_ID[:14] + "3" + DEVICE_ID[15:],
            DEVICE_ID[:19] + "7" + DEVICE_ID[20:],
            DEVICE_ID.upper(),
            DEVICE_ID.replace("-", "", 1),
            DEVICE_ID[:-1],
            DEVICE_ID + "0",
        )
        invalid_bodies = [f"DEVICE|{candidate}" for candidate in invalid_uuids]
        invalid_bodies.extend((f"OTHER|{DEVICE_ID}", f"DEVICE|{DEVICE_ID}|extra"))

        for body_text in invalid_bodies:
            with self.subTest(body=body_text):
                wire_frame = bytes(encode_frame(body_text))
                result, body = self.decode_wire_frame(wire_frame)
                self.assertEqual(result, FRAME_OK)
                self.assertEqual(body, body_text.encode("ascii"))
                device_id = ctypes.create_string_buffer(37)
                parse_result = self.decoder.lab_uart_parse_device_identity(
                    body, device_id, len(device_id)
                )
                self.assertEqual(parse_result, FRAME_INVALID_DEVICE_ID)
                self.assertEqual(device_id.value, b"")

    def test_line_collection_rejects_empty_and_cr_only(self):
        for malformed_line in (b"\n", b"\r\n"):
            with self.subTest(line=malformed_line):
                result, body = self.decode_wire_frame(malformed_line)
                self.assertEqual(result, FRAME_INVALID_LINE)
                self.assertIsNone(body)

    def test_firmware_c_rejects_truncated_crc_and_oversized_line(self):
        valid_frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        truncated_frame = valid_frame[:-4] + b"\n"
        result, body = self.decode_wire_frame(truncated_frame)
        self.assertEqual(result, FRAME_INVALID_SIZE)
        self.assertIsNone(body)

        result, body = self.decode_wire_frame(b"X" * LINE_CAPACITY + b"\n")
        self.assertEqual(result, FRAME_INVALID_SIZE)
        self.assertIsNone(body)

    def test_firmware_c_rejects_nul_inside_line(self):
        frame = bytes(encode_frame(f"DEVICE|{DEVICE_ID}"))
        result, body = self.decode_wire_frame(frame[:12] + b"\0" + frame[12:])
        self.assertEqual(result, FRAME_INVALID_LINE)
        self.assertIsNone(body)


if __name__ == "__main__":
    unittest.main()
