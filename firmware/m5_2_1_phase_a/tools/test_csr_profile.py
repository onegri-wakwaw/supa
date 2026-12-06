import base64
import unittest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from validate_csr_profile import validate_csr_profile

DEVICE_ID = "11111111-1111-4111-8111-111111111111"

def make_csr(device_id=DEVICE_ID, san_uri=None, curve=None, algorithm=None):
    key = ec.generate_private_key(curve or ec.SECP256R1())
    builder = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, device_id)]))
    builder = builder.add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(san_uri or f"urn:supa:device:{device_id}")]), critical=False)
    csr = builder.sign(key, algorithm or hashes.SHA256())
    public_key = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return csr.public_bytes(serialization.Encoding.PEM), public_key

class CsrProfileTests(unittest.TestCase):
    def test_valid_p256_csr(self):
        pem, public_key = make_csr()
        validate_csr_profile(pem, DEVICE_ID, public_key)

    def test_wrong_cn_rejected(self):
        pem, _ = make_csr(device_id="22222222-2222-4222-8222-222222222222")
        with self.assertRaisesRegex(ValueError, "CN"): validate_csr_profile(pem, DEVICE_ID)

    def test_wrong_san_rejected(self):
        pem, _ = make_csr(san_uri="urn:supa:device:22222222-2222-4222-8222-222222222222")
        with self.assertRaisesRegex(ValueError, "SAN URI"): validate_csr_profile(pem, DEVICE_ID)

    def test_missing_san_rejected(self):
        key = ec.generate_private_key(ec.SECP256R1())
        csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, DEVICE_ID)])).sign(key, hashes.SHA256())
        with self.assertRaisesRegex(ValueError, "missing the SAN"): validate_csr_profile(csr.public_bytes(serialization.Encoding.PEM), DEVICE_ID)

    def test_non_p256_rejected(self):
        pem, _ = make_csr(curve=ec.SECP384R1())
        with self.assertRaisesRegex(ValueError, "P-256"): validate_csr_profile(pem, DEVICE_ID)

    def test_non_sha256_rejected(self):
        pem, _ = make_csr(algorithm=hashes.SHA384())
        with self.assertRaisesRegex(ValueError, "SHA-256"): validate_csr_profile(pem, DEVICE_ID)

    def test_tampered_signature_rejected(self):
        pem, _ = make_csr()
        csr = x509.load_pem_x509_csr(pem)
        der = bytearray(csr.public_bytes(serialization.Encoding.DER))
        der[-1] ^= 1
        tampered = b"-----BEGIN CERTIFICATE REQUEST-----\n" + base64.encodebytes(bytes(der)) + b"-----END CERTIFICATE REQUEST-----\n"
        with self.assertRaisesRegex(ValueError, "signature is invalid"): validate_csr_profile(tampered, DEVICE_ID)

    def test_mismatched_public_key_rejected(self):
        pem, _ = make_csr()
        other = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaisesRegex(ValueError, "does not match"): validate_csr_profile(pem, DEVICE_ID, other)

if __name__ == "__main__": unittest.main()
