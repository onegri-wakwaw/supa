import base64
import contextlib
import hashlib
import io
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import send_lab_wifi as client
from send_lab_wifi import (
    LAB_TIME_MAX_UNIX,
    LAB_TIME_MIN_UNIX,
    _zeroize,
    build_argument_parser,
    complete_csr_session,
    decode_status,
    encode_frame,
    encode_session_end_payload,
    encode_time_payload,
    encode_wifi_payload,
    read_hidden_password,
    read_wifi_credentials,
    receive_csr,
    send_registry_device_identity,
    send_wifi_credentials,
    wait_for_ready,
    wait_for_status,
    write_public_csr_outside_repository,
)


class FakePort:
    def __init__(self, lines=()):
        self.lines = iter(lines)
        self.writes = []

    def readline(self):
        return next(self.lines, b"")

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)

    def flush(self):
        pass


class LabSerialProtocolTests(unittest.TestCase):
    def test_wifi_frame_is_ascii_crc32_framed_and_contains_no_plaintext(self):
        body = encode_wifi_payload("supa-lab", bytearray(b"secret-pass"))
        try:
            frame = encode_frame(body)
            prefix, checksum = frame.rstrip(b"\n").rsplit(b"|", 1)
            self.assertEqual(prefix, b"SUPA1|" + body)
            self.assertEqual(int(checksum, 16), zlib.crc32(body) & 0xFFFFFFFF)
            self.assertNotIn(b"supa-lab", frame)
            self.assertNotIn(b"secret-pass", frame)
        finally:
            _zeroize(body)

    def test_supports_open_network(self):
        self.assertEqual(encode_wifi_payload("open-net", b""), b"WIFI|6f70656e2d6e6574|")

    def test_ssid_utf8_bytes_are_hex_encoded_and_bounded(self):
        body = encode_wifi_payload("é", bytearray(b"password8"))
        try:
            self.assertTrue(body.startswith(b"WIFI|c3a9|"))
        finally:
            _zeroize(body)
        for ssid in ("", "x" * 33, "é" * 17):
            with self.subTest(ssid_bytes=len(ssid.encode("utf-8"))):
                with self.assertRaisesRegex(ValueError, "SSID"):
                    encode_wifi_payload(ssid, bytearray(b"password8"))

    def test_wifi_password_bounds_and_64_byte_hex_rule(self):
        for password in (b"", b"12345678", b"x" * 63, b"a" * 64):
            with self.subTest(password_length=len(password)):
                body = encode_wifi_payload("lab", bytearray(password))
                _zeroize(body)
        for password in (b"short", b"x" * 65, b"g" * 64):
            with self.subTest(password_length=len(password)):
                with self.assertRaises(ValueError):
                    encode_wifi_payload("lab", bytearray(password))

    def test_invalid_utf8_password_rejected(self):
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            encode_wifi_payload("lab", bytearray(b"password\xff"))

    def test_hidden_password_reader_disables_echo_and_never_writes_value(self):
        state = [0, 0, 0, 0xFFFF, 0, 0, [0] * 32]
        writes = []
        reads = iter([b"s", b"e", b"c", b"r", b"e", b"t", b"1", b"2", b"\n"])
        tcset_calls = []

        def tcsetattr(fd, when, settings):
            tcset_calls.append((when, settings[3]))

        with mock.patch.object(client.os, "open", return_value=17), \
             mock.patch.object(client.os, "read", side_effect=lambda _fd, _size: next(reads)), \
             mock.patch.object(client.os, "write", side_effect=lambda _fd, data: writes.append(bytes(data)) or len(data)), \
             mock.patch.object(client.os, "close") as close, \
             mock.patch.object(client.termios, "tcgetattr", return_value=state), \
             mock.patch.object(client.termios, "tcsetattr", side_effect=tcsetattr):
            password = read_hidden_password()

        self.assertEqual(password, bytearray(b"secret12"))
        self.assertEqual(len(tcset_calls), 2)
        self.assertFalse(tcset_calls[0][1] & client.termios.ECHO)
        self.assertFalse(tcset_calls[0][1] & client.termios.ECHONL)
        self.assertEqual(tcset_calls[1], (client.termios.TCSADRAIN, state[3]))
        self.assertEqual(writes, [b"Test Wi-Fi password (hidden; empty for open network): ", b"\n"])
        self.assertNotIn(b"secret12", b"".join(writes))
        close.assert_called_once_with(17)
        _zeroize(password)

    def test_hidden_password_requires_controlling_tty(self):
        with mock.patch.object(client.os, "open", side_effect=OSError):
            with self.assertRaisesRegex(RuntimeError, "controlling terminal"):
                read_hidden_password()

    def test_hidden_password_accepts_empty_password_and_zeroizes_overlong_input(self):
        empty_password = read_hidden_password_with_bytes(b"")
        self.assertEqual(empty_password, bytearray())
        self.assertEqual(encode_wifi_payload("open-lab", empty_password),
                         b"WIFI|6f70656e2d6c6162|")

        with self.assertRaisesRegex(ValueError, "at most 64"):
            read_hidden_password_with_bytes(b"x" * 65)

    def test_interactive_prompts_validate_and_do_not_echo_password(self):
        prompts = []
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            ssid, password = read_wifi_credentials(
                input_func=lambda prompt: prompts.append(prompt) or "isolated-lab",
                password_reader=lambda: bytearray(b"local-secret"),
            )
        self.assertEqual(prompts, ["Test Wi-Fi SSID: "])
        self.assertEqual(ssid, "isolated-lab")
        self.assertEqual(password, bytearray(b"local-secret"))
        self.assertNotIn("local-secret", captured.getvalue())
        _zeroize(password)

    def test_invalid_interactive_input_zeroizes_password(self):
        password = bytearray(b"short")
        with self.assertRaises(ValueError):
            read_wifi_credentials(lambda _prompt: "lab", lambda: password)
        self.assertEqual(password, bytearray(len(password)))

    def test_terminal_restore_failure_zeroizes_password_and_closes_tty(self):
        state = [0, 0, 0, 0xFFFF, 0, 0, [0] * 32]
        writes = []
        secrets_seen = []
        original_zeroize = _zeroize
        tcset_calls = 0

        def zeroize_and_capture(buffer):
            secrets_seen.append((bytes(buffer), buffer))
            original_zeroize(buffer)

        def tcsetattr(_fd, _when, _settings):
            nonlocal tcset_calls
            tcset_calls += 1
            if tcset_calls == 2:
                raise OSError("restore failed")

        with (
            mock.patch.object(client.os, "open", return_value=17),
            mock.patch.object(client.os, "read", side_effect=[b"s", b"e", b"c", b"r", b"e", b"t", b"1", b"2", b"\n"]),
            mock.patch.object(client.os, "write", side_effect=lambda _fd, data: writes.append(bytes(data)) or len(data)),
            mock.patch.object(client.os, "close") as close,
            mock.patch.object(client.termios, "tcgetattr", return_value=state),
            mock.patch.object(client.termios, "tcsetattr", side_effect=tcsetattr),
            mock.patch.object(client, "_zeroize", side_effect=zeroize_and_capture),
        ):
            with self.assertRaisesRegex(OSError, "restore failed"):
                read_hidden_password()

        self.assertNotIn(b"secret12", b"".join(writes))
        self.assertTrue(any(
            prior == b"secret12" and current == bytearray(len(current))
            for prior, current in secrets_seen
        ))
        close.assert_called_once_with(17)

    def test_registry_device_identity_frame_is_validated_and_zeroized(self):
        device_id = "35a9291d-b405-40f7-b23d-0204fb0b0940"
        port = FakePort()
        zeroized_buffers = []
        original_zeroize = _zeroize

        def capture_zeroized_buffer(buffer):
            zeroized_buffers.append((bytes(buffer), buffer))
            original_zeroize(buffer)

        with mock.patch.object(client, "_zeroize", side_effect=capture_zeroized_buffer):
            send_registry_device_identity(port, device_id)
        self.assertEqual(len(port.writes), 1)
        frame = port.writes[0]
        self.assertTrue(any(
            prior == frame and current == bytearray(len(current))
            for prior, current in zeroized_buffers
        ))
        self.assertTrue(frame.startswith(f"SUPA1|DEVICE|{device_id}|".encode("ascii")))
        prefix, checksum = frame.rstrip(b"\n").rsplit(b"|", 1)
        body = prefix[len(b"SUPA1|"):]
        self.assertEqual(body, f"DEVICE|{device_id}".encode("ascii"))
        self.assertEqual(int(checksum, 16), zlib.crc32(body) & 0xFFFFFFFF)

    def test_registry_device_identity_rejects_noncanonical_or_non_v4_uuid(self):
        invalid_ids = (
            "35A9291D-B405-40F7-B23D-0204FB0B0940",
            "35a9291d-b405-50f7-b23d-0204fb0b0940",
            "35a9291d-b405-40f7-723d-0204fb0b0940",
            "not-a-uuid",
        )
        for device_id in invalid_ids:
            with self.subTest(device_id=device_id):
                port = FakePort()
                with self.assertRaisesRegex(ValueError, "canonical lowercase"):
                    send_registry_device_identity(port, device_id)
                self.assertEqual(port.writes, [])

    def test_send_zeroizes_password_payload_and_frame_after_write(self):
        password = bytearray(b"secret-pass")
        port = FakePort()
        send_wifi_credentials(port, "lab", password)
        self.assertEqual(password, bytearray(len(password)))
        self.assertEqual(len(port.writes), 1)
        frame = port.writes[0]
        self.assertTrue(frame.startswith(b"SUPA1|WIFI|6c6162|"))
        self.assertNotIn(b"secret-pass", frame)
        prefix, checksum = frame.rstrip(b"\n").rsplit(b"|", 1)
        body = prefix[len(b"SUPA1|"):]
        self.assertEqual(int(checksum, 16), zlib.crc32(body) & 0xFFFFFFFF)

    def test_cli_requires_registry_device_identity(self):
        parser = build_argument_parser()
        with self.assertRaises(SystemExit) as raised:
            parser.parse_args(["--port", "/dev/ttyUSB-test", "--csr-output", "/tmp/device.csr"])
        self.assertEqual(raised.exception.code, 2)
        args = parser.parse_args([
            "--port", "/dev/ttyUSB-test",
            "--csr-output", "/tmp/device.csr",
            "--device-id", "35a9291d-b405-40f7-b23d-0204fb0b0940",
        ])
        self.assertEqual(args.device_id, "35a9291d-b405-40f7-b23d-0204fb0b0940")

    def test_no_password_cli_option_or_environment_input_and_no_file_creation(self):
        parser = build_argument_parser()
        option_strings = {
            option
            for action in parser._actions
            for option in action.option_strings
        }
        self.assertFalse(any("password" in option.lower() for option in option_strings))
        self.assertNotIn("password", client.os.environ)
        with tempfile.TemporaryDirectory() as directory:
            before = set(Path(directory).iterdir())
            with contextlib.chdir(directory):
                password = bytearray(b"local-secret")
                ssid, returned = read_wifi_credentials(
                    lambda _prompt: "lab", lambda: password
                )
                send_wifi_credentials(FakePort(), ssid, returned)
            self.assertEqual(set(Path(directory).iterdir()), before)
            self.assertEqual(password, bytearray(len(password)))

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

    def test_ready_exchange_tolerates_queued_ready_before_device_ack(self):
        port = FakePort([
            b"SUPA1|READY|LAB_SERIAL_ONLY\n",
            b"SUPA1|READY|LAB_SERIAL_ONLY\n",
            b"SUPA1|DEVICE_ID_ACCEPTED\n",
        ])

        wait_for_ready(port, timeout=1.0)
        wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=1.0)

        self.assertEqual(port.writes, [bytes(encode_frame("PING"))])

    def test_rejects_non_ascii_and_oversized_frames(self):
        with self.assertRaises(ValueError):
            encode_frame("WIFI|é")
        with self.assertRaises(ValueError):
            encode_frame("X" * 300)

    def test_status_requires_utf8(self):
        self.assertEqual(decode_status(b"SUPA1|READY\r\n"), "SUPA1|READY")
        with self.assertRaises(RuntimeError):
            decode_status(b"\xff")

    def test_session_failure_includes_only_allowlisted_error_code(self):
        port = FakePort([
            b"SUPA1|INPUT_REJECTED\n",
            b"SUPA1|REJECTION_STAGE|DEVICE_BODY_OR_UUID\n",
            b"SUPA1|REJECTION_STAGE|UUID|do-not-print\n",
            b"\x1b[0;31mE (8123) supa_lab_serial: UART frame rejected (error 0x102)\x1b[0m\r\n",
            b"E (8123) supa_lab_serial: Lab-safe session failed (error 0x102)\n",
            b"SUPA1|SESSION_FAILED\n",
        ])
        with self.assertRaisesRegex(
            RuntimeError,
            r"SESSION_FAILED while waiting for 'SUPA1\|DEVICE_ID_ACCEPTED'; "
            r"diagnostics: firmware reported INPUT_REJECTED; "
            r"rejection stage: DEVICE body/UUID; "
            r"UART frame rejected \(ESP-IDF error 0x00000102\)",
        ) as raised:
            wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=0.01)
        self.assertNotIn("8123", str(raised.exception))
        self.assertNotIn("\x1b", str(raised.exception))
        self.assertNotIn("do-not-print", str(raised.exception))

    def test_allowlisted_rejection_stages_are_safe_and_unknown_stages_omitted(self):
        stages = {
            "UART_LINE_COLLECTION": "UART byte/line collection",
            "FRAME_PREFIX_OR_CRC_SYNTAX": "frame prefix/CRC syntax",
            "FRAME_CRC_MISMATCH": "frame CRC mismatch",
            "DEVICE_BODY_OR_UUID": "DEVICE body/UUID",
            "DUPLICATE_IDENTITY_STATE": "duplicate/already-populated identity state",
            "DEVICE_ID_REQUIRED": "DEVICE identity required before Wi-Fi",
        }
        for code, label in stages.items():
            with self.subTest(stage=code):
                port = FakePort([
                    f"SUPA1|REJECTION_STAGE|{code}\n".encode(),
                    b"SUPA1|SESSION_FAILED\n",
                ])
                with self.assertRaises(RuntimeError) as raised:
                    wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=0.01)
                self.assertIn(f"rejection stage: {label}", str(raised.exception))

        port = FakePort([
            b"SUPA1|REJECTION_STAGE|UUID|sensitive-value\n",
            b"SUPA1|SESSION_FAILED\n",
        ])
        with self.assertRaises(RuntimeError) as raised:
            wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=0.01)
        self.assertNotIn("sensitive-value", str(raised.exception))

    def test_session_failure_omits_unrecognized_serial_payloads(self):
        port = FakePort([
            b"E (44) supa_lab_serial: Wi-Fi password: do-not-print\n",
            b"SUPA1|SESSION_FAILED\n",
        ])
        with self.assertRaisesRegex(RuntimeError, "SESSION_FAILED") as raised:
            wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=0.01)
        self.assertNotIn("do-not-print", str(raised.exception))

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

    def test_session_end_digest_matches_csr_der_and_rejects_bad_pem(self):
        csr_der = b"synthetic CSR DER"
        csr = (
            "-----BEGIN CERTIFICATE REQUEST-----\n"
            + base64.b64encode(csr_der).decode("ascii")
            + "\n-----END CERTIFICATE REQUEST-----\n"
        )
        payload = encode_session_end_payload(csr)
        try:
            self.assertEqual(payload, b"END|" + hashlib.sha256(csr_der).hexdigest().encode("ascii"))
        finally:
            _zeroize(payload)
        with self.assertRaisesRegex(ValueError, "valid ASCII PEM"):
            encode_session_end_payload("not a CSR")

    def test_explicit_csr_session_end_sends_digest_and_waits_for_cleanup(self):
        csr_der = b"synthetic CSR DER"
        csr = (
            "-----BEGIN CERTIFICATE REQUEST-----\n"
            + base64.b64encode(csr_der).decode("ascii")
            + "\n-----END CERTIFICATE REQUEST-----\n"
        )
        end_payload = encode_session_end_payload(csr)
        expected_frame = bytes(encode_frame(end_payload))
        _zeroize(end_payload)
        port = FakePort([b"SUPA1|CSR_READY\n", b"SUPA1|WIFI_DISCONNECTED\n", b"SUPA1|SESSION_ENDED\n"])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "device.csr"
            written = complete_csr_session(port, csr, str(output))
            self.assertEqual(written, output.resolve())
            self.assertEqual(output.read_text(encoding="ascii"), csr)
        self.assertEqual(port.writes, [expected_frame])

    def test_explicit_csr_session_end_timeout_after_ready_reports_missing_cleanup(self):
        csr = (
            "-----BEGIN CERTIFICATE REQUEST-----\n"
            + base64.b64encode(b"synthetic CSR DER").decode("ascii")
            + "\n-----END CERTIFICATE REQUEST-----\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(TimeoutError, "SESSION_ENDED"):
                complete_csr_session(
                    FakePort([b"SUPA1|CSR_READY\n"]),
                    csr,
                    str(Path(directory) / "cleanup-timeout.csr"),
                )

    def test_explicit_csr_session_end_reports_device_timeout_or_disconnect(self):
        csr = (
            "-----BEGIN CERTIFICATE REQUEST-----\n"
            + base64.b64encode(b"synthetic CSR DER").decode("ascii")
            + "\n-----END CERTIFICATE REQUEST-----\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(TimeoutError, "CSR_READY"):
                complete_csr_session(FakePort(), csr, str(Path(directory) / "timeout.csr"))
            disconnected = FakePort([b"SUPA1|SESSION_WIFI_DISCONNECTED\n"])
            with self.assertRaisesRegex(RuntimeError, "session failure"):
                complete_csr_session(
                    disconnected, csr, str(Path(directory) / "disconnect.csr")
                )

    def test_csr_session_readiness_timeout_does_not_send_end_frame(self):
        csr = (
            "-----BEGIN CERTIFICATE REQUEST-----\n"
            + base64.b64encode(b"synthetic CSR DER").decode("ascii")
            + "\n-----END CERTIFICATE REQUEST-----\n"
        )
        port = FakePort()
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(client, "wait_for_status", side_effect=TimeoutError("CSR_READY")):
                with self.assertRaisesRegex(TimeoutError, "CSR_READY"):
                    complete_csr_session(
                        port, csr, str(Path(directory) / "not-ready.csr")
                    )
        self.assertEqual(port.writes, [])

    def test_public_csr_writer_uses_exclusive_creation_and_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "device.csr"
            write_public_csr_outside_repository(str(target), "public csr\n")
            self.assertEqual(target.read_text(encoding="ascii"), "public csr\n")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_public_csr_outside_repository(str(target), "another csr\n")


def read_hidden_password_with_bytes(value: bytes) -> bytearray:
    state = [0, 0, 0, 0xFFFF, 0, 0, [0] * 32]
    stream = iter([bytes((byte,)) for byte in value] + [b"\n"])
    with mock.patch.object(client.os, "open", return_value=17), \
         mock.patch.object(client.os, "read", side_effect=lambda _fd, _size: next(stream)), \
         mock.patch.object(client.os, "write", return_value=1), \
         mock.patch.object(client.os, "close"), \
         mock.patch.object(client.termios, "tcgetattr", return_value=state), \
         mock.patch.object(client.termios, "tcsetattr"):
        return read_hidden_password()


if __name__ == "__main__":
    unittest.main()
