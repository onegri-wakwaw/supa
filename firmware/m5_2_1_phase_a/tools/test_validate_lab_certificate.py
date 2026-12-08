import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from validate_lab_certificate import (
    validate_lab_certificate,
    validate_lab_certificate_chain,
)

DEVICE_ID = "11111111-1111-4111-8111-111111111111"


def _key_usage(*, ca=False, key_encipherment=False):
    return x509.KeyUsage(
        digital_signature=True,
        content_commitment=False,
        key_encipherment=key_encipherment,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=ca,
        crl_sign=ca,
        encipher_only=None,
        decipher_only=None,
    )


def make_chain(*, eku=None, san_uri=None, mismatch_key=False,
               expired=False, long_lived=False, wrong_root=False,
               key_encipherment=False):
    now = datetime.now(timezone.utc)
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SUPA Test Root")])
    root = (
        x509.CertificateBuilder()
        .subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
        .not_valid_after((now + timedelta(days=30)).replace(tzinfo=None))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(_key_usage(ca=True), critical=True)
        .sign(root_key, hashes.SHA256())
    )

    intermediate_key = ec.generate_private_key(ec.SECP256R1())
    intermediate_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "SUPA Test Intermediate")
    ])
    intermediate = (
        x509.CertificateBuilder()
        .subject_name(intermediate_name).issuer_name(root.subject)
        .public_key(intermediate_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
        .not_valid_after((now + timedelta(days=14)).replace(tzinfo=None))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_key_usage(ca=True), critical=True)
        .sign(root_key, hashes.SHA256())
    )

    device_key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, DEVICE_ID)]))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:supa:device:{DEVICE_ID}")
            ]),
            critical=False,
        )
        .sign(device_key, hashes.SHA256())
    )

    leaf_key = ec.generate_private_key(ec.SECP256R1()) if mismatch_key else device_key
    before = now - timedelta(minutes=1)
    after = now + timedelta(hours=48 if long_lived else 23, minutes=59)
    if expired:
        before = now - timedelta(days=2)
        after = now - timedelta(days=1)
    leaf_san = san_uri or f"urn:supa:device:{DEVICE_ID}"
    leaf = (
        x509.CertificateBuilder()
        .subject_name(csr.subject).issuer_name(intermediate.subject)
        .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(before.replace(tzinfo=None))
        .not_valid_after(after.replace(tzinfo=None))
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(leaf_san)]),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage(eku or [ExtendedKeyUsageOID.CLIENT_AUTH]),
            critical=False,
        )
        .add_extension(_key_usage(key_encipherment=key_encipherment), critical=True)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(intermediate_key, hashes.SHA256())
    )

    if wrong_root:
        other_key = ec.generate_private_key(ec.SECP256R1())
        other_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Wrong Root")])
        root = (
            x509.CertificateBuilder()
            .subject_name(other_name).issuer_name(other_name)
            .public_key(other_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
            .not_valid_after((now + timedelta(days=30)).replace(tzinfo=None))
            .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
            .add_extension(_key_usage(ca=True), critical=True)
            .sign(other_key, hashes.SHA256())
        )

    pem = lambda cert: cert.public_bytes(serialization.Encoding.PEM)
    return pem(csr), pem(leaf), pem(intermediate), pem(root), now


def make_multi_chain(intermediate_count, *, root_path_length=None,
                     intermediate_path_lengths=None):
    """Return (csr_pem, leaf_pem, ordered_ca_pems[root-last], now) for a deeper chain.

    Defaults use tight, valid RFC 5280 path-length bounds: the root allows
    ``intermediate_count`` subordinate CAs and intermediate ``index`` allows
    ``intermediate_count - 1 - index`` CAs below it. Overrides allow constructing
    deliberately invalid chains.
    """
    if intermediate_path_lengths is not None:
        assert len(intermediate_path_lengths) == intermediate_count
    if root_path_length is None:
        root_path_length = intermediate_count
    now = datetime.now(timezone.utc)
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SUPA Multi Root")])
    prev_cert = (
        x509.CertificateBuilder()
        .subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
        .not_valid_after((now + timedelta(days=30)).replace(tzinfo=None))
        .add_extension(x509.BasicConstraints(ca=True, path_length=root_path_length), critical=True)
        .add_extension(_key_usage(ca=True), critical=True)
        .sign(root_key, hashes.SHA256())
    )
    root_cert = prev_cert
    prev_key = root_key
    intermediate_pems = []
    for index in range(intermediate_count):
        path_length = (
            intermediate_path_lengths[index]
            if intermediate_path_lengths is not None
            else intermediate_count - 1 - index
        )
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"SUPA Multi Intermediate {index}")])
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name).issuer_name(prev_cert.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
            .not_valid_after((now + timedelta(days=14)).replace(tzinfo=None))
            .add_extension(x509.BasicConstraints(ca=True, path_length=path_length), critical=True)
            .add_extension(_key_usage(ca=True), critical=True)
            .sign(prev_key, hashes.SHA256())
        )
        intermediate_pems.append(certificate.public_bytes(serialization.Encoding.PEM))
        prev_key, prev_cert = key, certificate

    device_key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, DEVICE_ID)]))
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:supa:device:{DEVICE_ID}")]),
            critical=False,
        )
        .sign(device_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(csr.subject).issuer_name(prev_cert.subject)
        .public_key(device_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before((now - timedelta(minutes=1)).replace(tzinfo=None))
        .not_valid_after((now + timedelta(hours=23)).replace(tzinfo=None))
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:supa:device:{DEVICE_ID}")]),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(_key_usage(), critical=True)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(prev_key, hashes.SHA256())
    )
    ordered = list(reversed(intermediate_pems)) + [
        root_cert.public_bytes(serialization.Encoding.PEM)
    ]
    return (
        csr.public_bytes(serialization.Encoding.PEM),
        leaf.public_bytes(serialization.Encoding.PEM),
        ordered,
        now,
    )


class LabCertificateValidationTests(unittest.TestCase):
    def test_accepts_valid_client_certificate_and_chain(self):
        csr, cert, intermediate, root, now = make_chain()
        validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_accepts_root_plus_two_intermediates_at_the_a3_bound(self):
        csr, cert, chain, now = make_multi_chain(2)
        self.assertEqual(len(chain), 3)
        validate_lab_certificate_chain(csr, cert, chain, DEVICE_ID, now=now)

    def test_rejects_root_plus_three_intermediates_over_the_a3_bound(self):
        csr, cert, chain, now = make_multi_chain(3)
        self.assertEqual(len(chain), 4)
        with self.assertRaisesRegex(ValueError, "one and three"):
            validate_lab_certificate_chain(csr, cert, chain, DEVICE_ID, now=now)

    def test_rejects_root_path_length_violation(self):
        # Root allows 0 subordinate CAs but two intermediates sit below it.
        csr, cert, chain, now = make_multi_chain(2, root_path_length=0)
        with self.assertRaisesRegex(ValueError, "path-length"):
            validate_lab_certificate_chain(csr, cert, chain, DEVICE_ID, now=now)

    def test_rejects_intermediate_path_length_violation(self):
        # The upper intermediate allows 0 subordinate CAs but another sits below it.
        csr, cert, chain, now = make_multi_chain(2, intermediate_path_lengths=[0, 0])
        with self.assertRaisesRegex(ValueError, "path-length"):
            validate_lab_certificate_chain(csr, cert, chain, DEVICE_ID, now=now)

    def test_rejects_server_auth_only_eku(self):
        csr, cert, intermediate, root, now = make_chain(
            eku=[ExtendedKeyUsageOID.SERVER_AUTH]
        )
        with self.assertRaisesRegex(ValueError, "clientAuth only"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_extra_server_auth_eku(self):
        csr, cert, intermediate, root, now = make_chain(
            eku=[ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]
        )
        with self.assertRaisesRegex(ValueError, "clientAuth only"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_wrong_certificate_san(self):
        csr, cert, intermediate, root, now = make_chain(san_uri="urn:supa:device:other")
        with self.assertRaisesRegex(ValueError, "URI SAN"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_certificate_key_not_matching_csr(self):
        csr, cert, intermediate, root, now = make_chain(mismatch_key=True)
        with self.assertRaisesRegex(ValueError, "does not match"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_expired_certificate(self):
        csr, cert, intermediate, root, now = make_chain(expired=True)
        with self.assertRaisesRegex(ValueError, "not currently valid"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_certificate_lifetime_over_24_hours(self):
        csr, cert, intermediate, root, now = make_chain(long_lived=True)
        with self.assertRaisesRegex(ValueError, "lifetime exceeds"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_rejects_extra_key_encipherment_usage(self):
        csr, cert, intermediate, root, now = make_chain(key_encipherment=True)
        with self.assertRaisesRegex(ValueError, "digitalSignature only"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)

    def test_step_ca_template_is_client_only(self):
        template = Path(__file__).resolve().parent / "supa-device.tpl"
        content = template.read_text(encoding="utf-8")
        self.assertIn('"keyUsage": ["digitalSignature"]', content)
        self.assertIn('"extKeyUsage": ["clientAuth"]', content)
        self.assertIn('"isCA": false', content)

    def test_rejects_wrong_root(self):
        csr, cert, intermediate, root, now = make_chain(wrong_root=True)
        with self.assertRaisesRegex(ValueError, "chain signature/issuer"):
            validate_lab_certificate(csr, cert, intermediate, root, DEVICE_ID, now=now)


if __name__ == "__main__":
    unittest.main()
