import os, tempfile, unittest, uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from render_live_registry_acl import select_registry_material, validate_live_device_certificate, write_private_file

DEVICE = uuid.UUID("11111111-1111-4111-8111-111111111111")
FINGERPRINT = "a" * 64

def make_certificate(*, common_name=None, uri=None, expired=False):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name or str(DEVICE))]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test issuer")]))
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=2) if expired else now - timedelta(minutes=1))
        .not_valid_after(now - timedelta(days=1) if expired else now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(
            uri or f"urn:supa:device:{DEVICE}")]), critical=False))
    return cert.sign(key, hashes.SHA256())

class LiveRegistryMaterialTests(unittest.TestCase):
    def write_cert(self, certificate, directory):
        path = Path(directory) / "device.pem"
        path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        return path
    def test_certificate_profile_returns_sha256(self):
        cert = make_certificate()
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(validate_live_device_certificate(self.write_cert(cert, directory), DEVICE),
                             cert.fingerprint(hashes.SHA256()).hex())
    def test_rejects_wrong_cn(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "CN"):
                validate_live_device_certificate(self.write_cert(make_certificate(common_name=str(uuid.uuid4())), directory), DEVICE)
    def test_rejects_wrong_uri_san(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "URI SAN"):
                validate_live_device_certificate(self.write_cert(make_certificate(uri="urn:supa:device:other"), directory), DEVICE)
    def test_rejects_expired_certificate(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "currently valid"):
                validate_live_device_certificate(self.write_cert(make_certificate(expired=True), directory), DEVICE)
    def test_selects_only_matching_registry_device_and_binding(self):
        acl = f"user {DEVICE}\ntopic write platform/t/devices/{DEVICE}/telemetry\n\nuser other\ntopic read other\n"
        selected, binding = select_registry_material(acl, f"{FINGERPRINT} {DEVICE}\n",
            device_id=DEVICE, expected_fingerprint=FINGERPRINT)
        self.assertTrue(selected.startswith(f"user {DEVICE}\n"))
        self.assertNotIn("other", selected)
        self.assertEqual(binding, f"{FINGERPRINT} {DEVICE}\n")
    def test_rejects_registry_fingerprint_mismatch(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            select_registry_material(f"user {DEVICE}\ntopic write own\n", f"{'b' * 64} {DEVICE}\n",
                device_id=DEVICE, expected_fingerprint=FINGERPRINT)
    def test_private_output_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "aclfile"
            write_private_file(path, "user device\ntopic read own\n")
            self.assertEqual(path.read_text(), "user device\ntopic read own\n")
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

if __name__ == "__main__":
    unittest.main()
