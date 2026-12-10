import base64
import contextlib
import hashlib
import io
import json
import urllib.error
import urllib.request
import unittest
import tempfile
import uuid
import zlib
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes

import send_a3_live_session as a3_session
from send_a3_live_session import (
    IssuanceError,
    _open_api_request,
    build_a3_material_frames,
    build_argument_parser,
    encode_a3_frame,
    fetch_device_certificate_chain,
    poll_device_certificate_chain,
    read_hidden_enrollment_token,
    send_a3_session_frames,
    submit_device_csr,
    validate_api_base_url,
    write_public_csr,
    write_public_material,
)
from send_lab_wifi import encode_frame
from test_validate_lab_certificate import DEVICE_ID, make_chain
from validate_lab_certificate import validate_lab_certificate_chain

TENANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PEER = "22222222-2222-4222-8222-222222222222"
OTHER_TENANT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = json.dumps(payload).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.payload[:limit]


class FakePort:
    def __init__(self):
        self.writes = []
        self.flushes = 0

    def write(self, value):
        self.writes.append(bytes(value))

    def flush(self):
        self.flushes += 1


def chain_payload():
    csr, cert, intermediate, root, _now = make_chain()
    leaf = x509.load_pem_x509_certificate(cert)
    return csr, cert, intermediate, root, leaf.fingerprint(hashes.SHA256()).hex()


class FakeIdentityProbeSerial:
    def __init__(self, lines):
        self.lines = iter(lines)
        self.writes = []
        self.read_count = 0
        self.is_open = False
        self.closed = False
        self.port_args = None
        self.port_kwargs = None

    def __enter__(self):
        self.is_open = True
        return self

    def __exit__(self, *_args):
        self.is_open = False
        self.closed = True
        return False

    def readline(self):
        self.read_count += 1
        return next(self.lines, b"")

    def write(self, value):
        frame = bytes(value)
        self.writes.append(frame)
        return len(frame)

    def flush(self):
        pass


class A3IdentityProbeTests(unittest.TestCase):
    @staticmethod
    def _argv(extra=()):
        return [
            "send_a3_live_session.py",
            "--port", "/dev/fake-uart",
            "--device-id", DEVICE_ID,
            "--identity-probe-only",
            *extra,
        ]

    @staticmethod
    def _install_serial(lines):
        port = FakeIdentityProbeSerial(lines)

        def serial_factory(*args, **kwargs):
            port.port_args = args
            port.port_kwargs = kwargs
            return port

        serial_module = type("FakeSerialModule", (), {"Serial": staticmethod(serial_factory)})
        return port, patch.dict("sys.modules", {"serial": serial_module})

    def _run_probe(self, lines):
        port, serial_patch = self._install_serial(lines)
        output = io.StringIO()
        errors = io.StringIO()
        with serial_patch, patch("sys.argv", self._argv()), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            result = a3_session.main()
        return result, port, output.getvalue(), errors.getvalue()

    def test_probe_sends_exactly_one_identity_frame_and_stops_on_success(self):
        result, port, output, _errors = self._run_probe(
            [
                b"SUPA1|READY|LAB_SERIAL_ONLY\n",
                b"SUPA1|DEVICE_ID_ACCEPTED\n",
                b"SUPA1|WIFI_ACCEPTED\n",
            ]
        )
        expected_identity = bytearray(encode_frame(f"DEVICE|{DEVICE_ID}"))
        try:
            identity_frames = [frame for frame in port.writes if b"|DEVICE|" in frame]
            self.assertEqual(result, 0)
            self.assertEqual(identity_frames, [bytes(expected_identity)])
            self.assertEqual(port.writes.count(bytes(encode_frame("PING"))), 1)
            self.assertEqual(port.read_count, 2)
            self.assertIn("SUPA1|DEVICE_ID_ACCEPTED; identity probe complete.", output)
            self.assertTrue(port.closed)
            self.assertFalse(port.is_open)
            self.assertEqual(port.port_args, ("/dev/fake-uart", 115200))
            self.assertEqual(port.port_kwargs, {"timeout": 0.25, "write_timeout": 2})
        finally:
            for index in range(len(expected_identity)):
                expected_identity[index] = 0

    def test_probe_failure_prints_only_allowlisted_diagnostics_and_closes_serial(self):
        result, port, _output, errors = self._run_probe(
            [
                b"SUPA1|READY|LAB_SERIAL_ONLY\n",
                b"SUPA1|INPUT_REJECTED\n",
                b"E (123) supa_lab_serial: UART frame rejected (error 0x109)\n",
                b"SUPA1|SESSION_FAILED\n",
                b"WIFI|ssid-password-secret\n",
            ]
        )
        self.assertEqual(result, 1)
        self.assertEqual(port.read_count, 4)
        self.assertIn("INPUT_REJECTED", errors)
        self.assertIn("ESP-IDF error 0x00000109", errors)
        self.assertNotIn("ssid-password-secret", errors)
        self.assertEqual(len([frame for frame in port.writes if b"|DEVICE|" in frame]), 1)
        self.assertTrue(port.closed)
        self.assertFalse(port.is_open)

    def test_probe_does_not_call_wifi_sync_csr_token_issuance_or_mqtt_paths(self):
        forbidden_functions = (
            "read_wifi_credentials",
            "send_wifi_credentials",
            "encode_time_payload",
            "receive_csr",
            "read_hidden_enrollment_token",
            "submit_device_csr",
            "poll_device_certificate_chain",
            "fetch_device_certificate_chain",
            "send_a3_session_frames",
            "build_a3_material_frames",
        )
        patches = [
            patch.object(a3_session, name, side_effect=AssertionError(f"unexpected {name}"))
            for name in forbidden_functions
        ]
        port, serial_patch = self._install_serial(
            [b"SUPA1|READY|LAB_SERIAL_ONLY\n", b"SUPA1|DEVICE_ID_ACCEPTED\n"]
        )
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(serial_patch)
            stack.enter_context(patch("sys.argv", self._argv()))
            stack.enter_context(contextlib.redirect_stdout(output))
            for function_patch in patches:
                stack.enter_context(function_patch)
            result = a3_session.main()
        self.assertEqual(result, 0)
        self.assertTrue(port.closed)
        self.assertNotIn("WIFI_ACCEPTED", output.getvalue())
        self.assertNotIn("TIME_REQUIRED", output.getvalue())
        self.assertNotIn("CSR_READY", output.getvalue())
        self.assertEqual(port.read_count, 2)

    def test_device_identity_timeout_is_a_probe_failure(self):
        result, port, _output, errors = self._run_probe(
            [
                b"SUPA1|READY|LAB_SERIAL_ONLY\n",
                b"SUPA1|DEVICE_ID_TIMEOUT\n",
            ]
        )
        self.assertEqual(result, 1)
        self.assertIn("DEVICE_ID_TIMEOUT", errors)
        self.assertTrue(port.closed)
        self.assertFalse(port.is_open)

    def test_probe_closes_serial_when_ready_or_identity_wait_fails(self):
        for lines in (
            [b"SUPA1|SESSION_FAILED\n"],
            [
                b"SUPA1|READY|LAB_SERIAL_ONLY\n",
                b"SUPA1|INPUT_REJECTED\n",
                b"E (124) supa_lab_serial: UART frame rejected (error 0x109)\n",
                b"SUPA1|SESSION_FAILED\n",
            ],
        ):
            with self.subTest(lines=lines):
                port, serial_patch = self._install_serial(lines)
                with serial_patch, patch("sys.argv", self._argv()), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(a3_session.main(), 1)
                self.assertTrue(port.closed)
                self.assertFalse(port.is_open)

    def test_probe_rejects_enrollment_options_before_opening_serial(self):
        port, serial_patch = self._install_serial([])
        with serial_patch, patch("sys.argv", self._argv(("--api-base-url", "https://api.example.test"))), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                a3_session.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIsNone(port.port_args)
        self.assertFalse(port.closed)

    def test_probe_flag_defaults_off_for_normal_mode(self):
        args = build_argument_parser().parse_args([
            "--device-id", DEVICE_ID,
            "--csr-output", "/tmp/device.csr.pem",
            "--root", "/tmp/root.pem",
            "--broker-ca", "/tmp/broker-ca.pem",
            "--broker-host", "broker.example.test",
            "--broker-server-name", "broker.example.test",
            "--tenant-id", TENANT,
            "--peer-device-id", PEER,
            "--other-tenant-id", OTHER_TENANT,
        ])
        self.assertFalse(args.identity_probe_only)

    def test_normal_mode_still_requires_enrollment_options(self):
        with patch("sys.argv", [
            "send_a3_live_session.py",
            "--port", "/dev/fake-uart",
            "--device-id", DEVICE_ID,
        ]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                a3_session.main()
        self.assertEqual(raised.exception.code, 2)


class A3ApiTransportTests(unittest.TestCase):
    def test_default_api_transport_bypasses_ambient_proxy_configuration(self):
        _csr, _cert, _intermediate, root, _fingerprint = chain_payload()
        with tempfile.TemporaryDirectory() as directory:
            ca_file = Path(directory) / "api-root.pem"
            ca_file.write_bytes(root)
            request = urllib.request.Request("https://supa-api.home.arpa:8443/api/schema/")
            with patch("send_a3_live_session.urllib.request.build_opener") as build_opener:
                build_opener.return_value.open.return_value = FakeResponse({})
                _open_api_request(
                    request=request,
                    ca_file=ca_file,
                    timeout=5,
                    urlopen=urllib.request.urlopen,
                )
            handlers = build_opener.call_args.args
            proxy_handlers = [item for item in handlers if isinstance(item, urllib.request.ProxyHandler)]
            self.assertEqual(len(proxy_handlers), 1)
            self.assertEqual(proxy_handlers[0].proxies, {})


class A3MaterialFrameTests(unittest.TestCase):
    def test_frames_are_ordered_bounded_and_digest_covers_every_certificate(self):
        _csr, cert, intermediate, root, _fingerprint = chain_payload()
        frames, digest = build_a3_material_frames(
            certificate_pem=cert,
            chain_pem=[intermediate, root],
            broker_ca_pem=root,
            broker_host="127.0.0.1",
            broker_port=8883,
            broker_server_name="localhost",
            tenant_id=TENANT,
            peer_device_id=PEER,
            other_tenant_id=OTHER_TENANT,
        )
        self.assertEqual(
            [frame.split("|", 2)[0] + "|" + frame.split("|", 2)[1] for frame in frames[:4]],
            ["CERT|LEAF", "CERT|CHAIN", "CERT|ROOT", "CERT|BROKER"],
        )
        self.assertTrue(frames[4].startswith("BROKER|127.0.0.1|8883|localhost"))
        self.assertTrue(frames[5].startswith(f"TOPICS|{TENANT}|{PEER}|{OTHER_TENANT}"))
        self.assertEqual(frames[6], f"COMMIT|{digest}")

        certificate_ders = []
        for frame in frames[:4]:
            encoded = frame.split("|", 2)[2]
            self.assertLessEqual(len(encoded), 1536)
            certificate_ders.append(base64.b64decode(encoded, validate=True))
        self.assertEqual(digest, hashlib.sha256(b"".join(certificate_ders)).hexdigest())
        self.assertEqual(len(certificate_ders), 4)

    def test_root_signed_leaf_needs_no_intermediate_frame(self):
        _csr, cert, _intermediate, root, _fingerprint = chain_payload()
        frames, _digest = build_a3_material_frames(
            certificate_pem=cert,
            chain_pem=[root],
            broker_ca_pem=root,
            broker_host="broker.lab.test",
            broker_port=8883,
            broker_server_name="broker.lab.test",
            tenant_id=TENANT,
            peer_device_id=PEER,
            other_tenant_id=OTHER_TENANT,
        )
        self.assertFalse(any(frame.startswith("CERT|CHAIN|") for frame in frames))
        self.assertTrue(any(frame.startswith("CERT|ROOT|") for frame in frames))

    def test_accepts_two_intermediates_plus_root_at_the_a3_bound(self):
        # Root + two intermediates (three CA certificates) is the A3 maximum.
        # The frames must carry exactly two CHAIN entries, one ROOT, and no more.
        _csr, cert, intermediate, root, _fingerprint = chain_payload()
        frames, _digest = build_a3_material_frames(
            certificate_pem=cert,
            chain_pem=[intermediate, intermediate, root],
            broker_ca_pem=root,
            broker_host="broker.lab.test",
            broker_port=8883,
            broker_server_name="broker.lab.test",
            tenant_id=TENANT,
            peer_device_id=PEER,
            other_tenant_id=OTHER_TENANT,
        )
        self.assertEqual(
            [frame.split("|", 2)[0] + "|" + frame.split("|", 2)[1] for frame in frames[:4]],
            ["CERT|LEAF", "CERT|CHAIN", "CERT|CHAIN", "CERT|ROOT"],
        )
        self.assertEqual(sum(frame.startswith("CERT|CHAIN|") for frame in frames), 2)

    def test_rejects_unbounded_chain_and_identity_values(self):
        _csr, cert, intermediate, root, _fingerprint = chain_payload()
        with self.assertRaisesRegex(ValueError, "at most two intermediates"):
            build_a3_material_frames(
                certificate_pem=cert,
                chain_pem=[intermediate, intermediate, intermediate, root],
                broker_ca_pem=root,
                broker_host="127.0.0.1",
                broker_port=8883,
                broker_server_name="localhost",
                tenant_id=TENANT,
                peer_device_id=PEER,
                other_tenant_id=OTHER_TENANT,
            )
        with self.assertRaisesRegex(ValueError, "tenant id"):
            build_a3_material_frames(
                certificate_pem=cert,
                chain_pem=[intermediate, root],
                broker_ca_pem=root,
                broker_host="127.0.0.1",
                broker_port=8883,
                broker_server_name="localhost",
                tenant_id=TENANT.upper(),
                peer_device_id=PEER,
                other_tenant_id=OTHER_TENANT,
            )
        with self.assertRaisesRegex(ValueError, "port"):
            build_a3_material_frames(
                certificate_pem=cert,
                chain_pem=[intermediate, root],
                broker_ca_pem=root,
                broker_host="127.0.0.1",
                broker_port=70000,
                broker_server_name="localhost",
                tenant_id=TENANT,
                peer_device_id=PEER,
                other_tenant_id=OTHER_TENANT,
            )

    def test_a3_frame_supports_certificate_sized_bodies_and_rejects_oversize(self):
        body = "CERT|LEAF|" + "A" * 1500
        frame = encode_a3_frame(body)
        self.assertTrue(frame.startswith(b"SUPA1|"))
        encoded, crc = frame[:-1].rsplit(b"|", 1)
        self.assertEqual(int(crc, 16), zlib.crc32(encoded[6:]) & 0xFFFFFFFF)
        with self.assertRaisesRegex(ValueError, "line limit"):
            encode_a3_frame("X" * 4096)
        with self.assertRaisesRegex(ValueError, "ASCII"):
            encode_a3_frame("CERT|\u00e9")


class A3BrokerPortDefaultTests(unittest.TestCase):
    """The physical A3 broker is authoritative on port 18883 over TLS/mTLS."""

    @staticmethod
    def _minimal_argv(extra):
        return [
            "--device-id", DEVICE_ID,
            "--csr-output", "/tmp/supa-a3-device.csr.pem",
            "--root", "/tmp/supa-a3-root.pem",
            "--broker-ca", "/tmp/supa-a3-broker-ca.pem",
            "--broker-host", "mqtt-poc.home.arpa",
            "--broker-server-name", "mqtt-poc.home.arpa",
            "--tenant-id", TENANT,
            "--peer-device-id", PEER,
            "--other-tenant-id", OTHER_TENANT,
            *extra,
        ]

    def test_default_broker_port_is_authoritative_18883(self):
        args = build_argument_parser().parse_args(self._minimal_argv([]))
        self.assertEqual(args.broker_port, 18883)

    def test_explicit_broker_port_override_flows_into_the_broker_frame(self):
        # A non-default port must be stated explicitly and must reach the frame.
        args = build_argument_parser().parse_args(
            self._minimal_argv(["--broker-port", "18885"])
        )
        self.assertEqual(args.broker_port, 18885)
        _csr, cert, intermediate, root, _fingerprint = chain_payload()
        frames, _digest = build_a3_material_frames(
            certificate_pem=cert,
            chain_pem=[intermediate, root],
            broker_ca_pem=root,
            broker_host=args.broker_host,
            broker_port=args.broker_port,
            broker_server_name=args.broker_server_name,
            tenant_id=args.tenant_id,
            peer_device_id=args.peer_device_id,
            other_tenant_id=args.other_tenant_id,
        )
        self.assertIn(
            f"BROKER|{args.broker_host}|18885|{args.broker_server_name}", frames
        )


class A3ApiTests(unittest.TestCase):
    def setUp(self):
        # The HTTP fakes never open a socket; TLS configuration is covered by the
        # explicit CA-file assertions and the deployed HTTPS listener, not here.
        patcher = patch(
            "send_a3_live_session.ssl.create_default_context", return_value=object()
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_api_url_requires_https_without_embedded_credentials(self):
        self.assertEqual(validate_api_base_url("https://api.lab.test/"), "https://api.lab.test")
        for value in (
            "http://api.lab.test",
            "https://user:secret@api.lab.test",
            "https://api.lab.test/?token=secret",
        ):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "HTTPS"):
                    validate_api_base_url(value)

    def test_submit_and_fetch_never_put_the_token_in_the_url(self):
        csr, cert, intermediate, root, fingerprint = chain_payload()
        csr_pem = csr
        token = "supa1." + "A" * 80
        calls = []
        intent_id = str(uuid.uuid4())

        def urlopen(request, **_kwargs):
            calls.append(request)
            if request.full_url.endswith("/submissions/"):
                return FakeResponse(
                    {
                        "intent_id": intent_id,
                        "status": "pending_issuance",
                        "csr_sha256": hashlib.sha256(csr_pem).hexdigest(),
                    },
                    status=202,
                )
            return FakeResponse(
                {
                    "intent_id": intent_id,
                    "device_id": DEVICE_ID,
                    "certificate_pem": cert.decode("ascii"),
                    "chain_pem": [intermediate.decode("ascii"), root.decode("ascii")],
                    "certificate_fingerprint": fingerprint,
                }
            )

        submitted = submit_device_csr(
            api_base_url="https://api.lab.test",
            ca_file=Path(__file__),
            token=token,
            csr_pem=csr_pem,
            idempotency_key="a3-" + hashlib.sha256(csr_pem).hexdigest(),
            correlation_id=uuid.uuid4(),
            urlopen=urlopen,
        )
        self.assertEqual(submitted["intent_id"], intent_id)
        material = fetch_device_certificate_chain(
            api_base_url="https://api.lab.test",
            ca_file=__import__("pathlib").Path(__file__),
            token=token,
            intent_id=intent_id,
            urlopen=urlopen,
        )
        self.assertEqual(material["certificate_pem"], cert)
        self.assertEqual(material["chain_pem"], [intermediate, root])
        validate_lab_certificate_chain(csr_pem, cert, [intermediate, root], DEVICE_ID)
        for request in calls:
            self.assertNotIn(token, request.full_url)
            self.assertNotIn(token, "".join(f"{key}:{value}" for key, value in request.header_items()))
            self.assertEqual(request.method, "POST")
        self.assertIn(token, json.loads(calls[0].data)["enrollment_token"])

    def test_fetch_rejects_a_chain_for_a_different_intent_or_fingerprint(self):
        _csr, cert, intermediate, root, fingerprint = chain_payload()
        intent_id = str(uuid.uuid4())
        payload = {
            "intent_id": intent_id,
            "device_id": DEVICE_ID,
            "certificate_pem": cert.decode("ascii"),
            "chain_pem": [intermediate.decode("ascii"), root.decode("ascii")],
            "certificate_fingerprint": fingerprint,
        }
        for change, match in (
            ({"device_id": str(uuid.uuid4())}, "different Registry device"),
            ({"intent_id": str(uuid.uuid4())}, "different intent"),
            ({"certificate_fingerprint": "0" * 64}, "fingerprint"),
        ):
            candidate = {**payload, **change}
            with self.subTest(change=change):
                with self.assertRaises(IssuanceError) as raised:
                    fetch_device_certificate_chain(
                        api_base_url="https://api.lab.test",
                        ca_file=__import__("pathlib").Path(__file__),
                        token="supa1.token",
                        intent_id=intent_id,
                        expected_device_id=DEVICE_ID,
                        urlopen=lambda *_args, candidate=candidate, **_kwargs: FakeResponse(candidate),
                    )
                if match:
                    self.assertIn(match, str(raised.exception))
        with self.assertRaises(IssuanceError):
            fetch_device_certificate_chain(
                api_base_url="https://api.lab.test",
                ca_file=__import__("pathlib").Path(__file__),
                token="supa1.token",
                intent_id=str(uuid.uuid4()),
                urlopen=lambda *_args, **_kwargs: FakeResponse(payload),
            )

    def test_poll_waits_through_pending_then_returns_definitive_material(self):
        _csr, cert, intermediate, root, fingerprint = chain_payload()
        intent_id = str(uuid.uuid4())
        payload = {
            "intent_id": intent_id,
            "device_id": DEVICE_ID,
            "certificate_pem": cert.decode("ascii"),
            "chain_pem": [intermediate.decode("ascii"), root.decode("ascii")],
            "certificate_fingerprint": fingerprint,
        }
        responses = [
            urllib.error.HTTPError("https://api.lab.test", 403, "not bound", {}, None),
            FakeResponse(payload),
        ]
        sleeps = []

        def urlopen(*_args, **_kwargs):
            result = responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        material = poll_device_certificate_chain(
            api_base_url="https://api.lab.test",
            ca_file=__import__("pathlib").Path(__file__),
            token="supa1.token",
            intent_id=intent_id,
            urlopen=urlopen,
            sleep=sleeps.append,
            monotonic=lambda: 0.0,
            timeout=10.0,
        )
        self.assertEqual(material["certificate_pem"], cert)
        self.assertEqual(sleeps, [2.0])

    def test_failed_submission_is_not_retried(self):
        calls = []

        def urlopen(*_args, **_kwargs):
            calls.append("submitted")
            raise urllib.error.URLError("synthetic timeout")

        with self.assertRaisesRegex(IssuanceError, "reconcile before retrying"):
            submit_device_csr(
                api_base_url="https://api.lab.test",
                ca_file=__import__("pathlib").Path(__file__),
                token="supa1.token",
                csr_pem=make_chain()[0],
                idempotency_key="a3-idempotent",
                correlation_id=uuid.uuid4(),
                urlopen=urlopen,
            )
        self.assertEqual(calls, ["submitted"])

    def test_send_frames_crc_encodes_and_waits_for_each_success_status(self):
        port = FakePort()
        waited = []
        send_a3_session_frames(
            port,
            frames=["CERT|LEAF|AAAA", "COMMIT|" + "a" * 64],
            wait_status=lambda _port, status, timeout: waited.append(status),
            success_statuses=("SUPA1|CERT_VALIDATED", "SUPA1|MQTT_TEST_OK"),
        )
        self.assertEqual(port.flushes, 2)
        self.assertEqual(
            [frame.split(b"|", 2)[1] for frame in port.writes],
            [b"CERT", b"COMMIT"],
        )
        self.assertEqual(waited, ["SUPA1|CERT_VALIDATED", "SUPA1|MQTT_TEST_OK"])


class A3CsrEvidenceTests(unittest.TestCase):
    def test_writes_public_csr_once_outside_repo_with_mode_0600(self):
        import os
        import tempfile

        csr_pem = b"-----BEGIN CERTIFICATE REQUEST-----\npublic-csr\n-----END CERTIFICATE REQUEST-----\n"
        with tempfile.TemporaryDirectory(prefix="supa-a3-csr-") as directory:
            destination = Path(directory) / "nested" / "device.csr.pem"
            written = write_public_csr(destination, csr_pem)
            self.assertEqual(written.read_bytes(), csr_pem)
            self.assertEqual(os.stat(written).st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_public_csr(destination, csr_pem)

    def test_rejects_csr_evidence_inside_repository(self):
        repository_root = Path(__file__).resolve().parents[3]
        destination = repository_root / "device-csr-must-not-be-created.pem"
        csr_pem = b"-----BEGIN CERTIFICATE REQUEST-----\npublic-csr\n-----END CERTIFICATE REQUEST-----\n"
        with self.assertRaisesRegex(ValueError, "outside the Git working tree"):
            write_public_csr(destination, csr_pem)
        self.assertFalse(destination.exists())


class A3PublicMaterialEvidenceTests(unittest.TestCase):
    def test_writes_leaf_and_chain_outside_repo_with_restrictive_modes(self):
        import os
        import tempfile

        _csr, leaf, intermediate, root, _fingerprint = chain_payload()
        with tempfile.TemporaryDirectory(prefix="supa-a3-material-") as directory:
            leaf_path, chain_path = write_public_material(
                Path(directory) / "issued", leaf, [intermediate, root]
            )
            self.assertEqual(leaf_path.read_bytes(), leaf)
            self.assertEqual(chain_path.read_bytes(), intermediate.rstrip() + b"\n" + root.rstrip() + b"\n")
            self.assertEqual(os.stat(leaf_path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(chain_path).st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_public_material(Path(directory) / "issued", leaf, [intermediate, root])

    def test_rejects_public_material_inside_repository(self):
        _csr, leaf, intermediate, root, _fingerprint = chain_payload()
        repository_root = Path(__file__).resolve().parents[3]
        destination = repository_root / "a3-public-material-must-not-exist"
        with self.assertRaisesRegex(ValueError, "outside the Git working tree"):
            write_public_material(destination, leaf, [intermediate, root])
        self.assertFalse(destination.exists())


class A3TokenInputTests(unittest.TestCase):
    def test_hidden_token_reader_never_writes_or_returns_overlong_input(self):
        writes = []

        def write(_fd, value):
            writes.append(bytes(value))
            return len(value)

        reads = iter([b"s", b"u", b"p", b"a", b"1", b"\n"])
        token = read_hidden_enrollment_token(
            _open=lambda *_args: 10,
            _tcgetattr=lambda _fd: [0, 0, 0, 9],
            _tcsetattr=lambda *_args: None,
            _read=lambda _fd, _size: next(reads),
            _write=write,
            _close=lambda _fd: None,
        )
        self.assertEqual(bytes(token), b"supa1")
        self.assertNotIn(b"supa1", b"".join(writes))

        reads = iter([b"a"] * 257 + [b"\n"])
        with self.assertRaisesRegex(ValueError, "256 bytes"):
            read_hidden_enrollment_token(
                _open=lambda *_args: 10,
                _tcgetattr=lambda _fd: [0, 0, 0, 9],
                _tcsetattr=lambda *_args: None,
                _read=lambda _fd, _size: next(reads),
                _write=lambda _fd, value: len(value),
                _close=lambda _fd: None,
            )


if __name__ == "__main__":
    unittest.main()
