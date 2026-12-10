"""Fail-closed adapter for an isolated Smallstep step-ca test deployment.

The local journal is deliberately not advertised as a CA-side reconciliation API:
a crash after step-ca commits but before this process records the response remains
UNKNOWN and must be resolved by an operator. The adapter never resubmits that
request or claims revocation invalidates an already-issued TLS credential.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sqlite3
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID

from .enrollment import (
    DefinitiveIssuerRejection,
    validate_device_csr,
    IssuedCertificate,
    ReconciliationOutcome,
    ReconciliationResult,
    RevocationOutcome,
    RevocationResult,
    MAX_DEVICE_CHAIN_CERTIFICATES,
)

MAX_CA_RESPONSE_BYTES = 512 * 1024
MAX_CERTIFICATE_BYTES = 128 * 1024
# Parse ceiling for a CA response. The narrower A3 device-profile bound
# (MAX_DEVICE_CHAIN_CERTIFICATES = 3) is enforced by the issuance validator and
# the trust verifier; anything wider here is a CA misconfiguration, not a valid
# device chain, and is rejected before binding.
MAX_CHAIN_CERTIFICATES = 5


@dataclass(frozen=True)
class StepCaConfig:
    ca_url: str
    root_certificate_path: Path
    provisioner_name: str
    provisioner_password_file: Path
    journal_path: Path
    cli_command: tuple[str, ...] = ("step",)
    work_directory: Path | None = None
    timeout_seconds: float = 20.0
    # step-ca backdates notBefore by one minute by default. Requesting 23h keeps
    # the complete certificate lifetime inside the 24h device-profile ceiling.
    certificate_lifetime: str = "23h"

    def __post_init__(self):
        parsed = urllib.parse.urlsplit(self.ca_url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or not parsed.path.rstrip("/").endswith("/1.0")
        ):
            raise ValueError("step-ca URL must be a trusted HTTPS /1.0 API base URL")
        if not self.provisioner_name or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", self.provisioner_name):
            raise ValueError("step-ca provisioner name is invalid")
        if not self.cli_command or any(not part or "\x00" in part for part in self.cli_command):
            raise ValueError("step CLI command is invalid")
        lifetime_match = re.fullmatch(r"([1-9][0-9]*)(m|h)", self.certificate_lifetime)
        if lifetime_match is None:
            raise ValueError("certificate lifetime must be a positive number of minutes or hours")
        lifetime_amount = int(lifetime_match.group(1))
        lifetime_minutes = lifetime_amount * (60 if lifetime_match.group(2) == "h" else 1)
        if lifetime_minutes > 23 * 60:
            raise ValueError(
                "A3 certificate lifetime must not exceed 23h to remain within the 24h verifier limit"
            )
        if not 1 <= self.timeout_seconds <= 120:
            raise ValueError("step-ca request timeout must be between 1 and 120 seconds")

    @classmethod
    def from_environment(cls) -> StepCaConfig:
        command = shlex.split(os.environ.get("SUPA_STEP_CA_CLI_COMMAND", "step"))
        shared_directory = os.environ.get("SUPA_STEP_CA_SHARED_DIR")
        return cls(
            ca_url=os.environ["SUPA_STEP_CA_URL"].rstrip("/") + "/1.0",
            root_certificate_path=Path(os.environ["SUPA_STEP_CA_ROOT_CERTIFICATE"]),
            provisioner_name=os.environ["SUPA_STEP_CA_PROVISIONER"],
            provisioner_password_file=Path(os.environ["SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE"]),
            journal_path=Path(os.environ["SUPA_STEP_CA_JOURNAL"]),
            cli_command=tuple(command),
            work_directory=Path(shared_directory) if shared_directory else None,
            timeout_seconds=float(os.environ.get("SUPA_STEP_CA_TIMEOUT_SECONDS", "20")),
            certificate_lifetime=os.environ.get("SUPA_STEP_CA_CERTIFICATE_LIFETIME", "23h"),
        )


class StepCaJournal:
    """Small durable, local-only response journal keyed by SUPA's stable references."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        return connection

    def _initialize(self):
        with self._connect() as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS issuance (
                    request_reference TEXT PRIMARY KEY,
                    csr_sha256 TEXT NOT NULL,
                    profile_version TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN ('submitting','issued','not_issued')),
                    response_json TEXT,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS revocation (
                    revocation_reference TEXT PRIMARY KEY,
                    issuer_reference TEXT NOT NULL,
                    certificate_reference TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN ('submitting','confirmed','rejected')),
                    evidence_reference TEXT,
                    updated_at TEXT NOT NULL
                )"""
            )
        os.chmod(self.path, 0o600)

    def claim_issuance(self, reference, csr_sha256, profile_version):
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT csr_sha256, profile_version, state, response_json FROM issuance WHERE request_reference=?",
                (str(reference),),
            ).fetchone()
            if row is not None:
                connection.commit()
                if row[0] != csr_sha256 or row[1] != profile_version:
                    raise ValueError("step-ca request reference was reused for different request content")
                return row[2], json.loads(row[3]) if row[3] else None, False
            connection.execute(
                "INSERT INTO issuance VALUES (?, ?, ?, 'submitting', NULL, ?)",
                (str(reference), csr_sha256, profile_version, _now()),
            )
            connection.commit()
            return "submitting", None, True

    def finish_issuance(self, reference, state, response=None):
        encoded = json.dumps(response, sort_keys=True, separators=(",", ":")) if response else None
        with self._connect() as connection:
            connection.execute(
                "UPDATE issuance SET state=?, response_json=?, updated_at=? WHERE request_reference=?",
                (state, encoded, _now(), str(reference)),
            )

    def get_issuance(self, reference):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT state, response_json FROM issuance WHERE request_reference=?",
                (str(reference),),
            ).fetchone()
        if row is None:
            return None
        return row[0], json.loads(row[1]) if row[1] else None

    def claim_revocation(self, reference, issuer_reference, certificate_reference):
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT issuer_reference, certificate_reference, state, evidence_reference "
                "FROM revocation WHERE revocation_reference=?",
                (str(reference),),
            ).fetchone()
            if row is not None:
                connection.commit()
                if row[:2] != (issuer_reference, certificate_reference):
                    raise ValueError("step-ca revocation reference was reused for a different target")
                return row[2], row[3], False
            connection.execute(
                "INSERT INTO revocation VALUES (?, ?, ?, 'submitting', NULL, ?)",
                (str(reference), issuer_reference, certificate_reference, _now()),
            )
            connection.commit()
            return "submitting", None, True

    def finish_revocation(self, reference, state, evidence=None):
        with self._connect() as connection:
            connection.execute(
                "UPDATE revocation SET state=?, evidence_reference=?, updated_at=? "
                "WHERE revocation_reference=?",
                (state, evidence, _now(), str(reference)),
            )

    def get_revocation(self, reference):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT issuer_reference, certificate_reference, state, evidence_reference "
                "FROM revocation WHERE revocation_reference=?",
                (str(reference),),
            ).fetchone()
        return row


def _now():
    return datetime.now(UTC).isoformat()


def _b64_certificate(value, label):
    if not isinstance(value, str) or not value or len(value) > MAX_CERTIFICATE_BYTES * 2:
        raise ValueError(f"step-ca returned an invalid {label} certificate")
    try:
        raw = value.encode("ascii")
        cert = x509.load_pem_x509_certificate(raw)
    except (UnicodeEncodeError, ValueError) as error:
        raise ValueError(f"step-ca returned an invalid {label} certificate") from error

    canonical = cert.public_bytes(serialization.Encoding.PEM)
    if canonical != raw or len(raw) > MAX_CERTIFICATE_BYTES:
        raise ValueError(f"step-ca returned a non-canonical or oversized {label} certificate")
    return raw, cert


class StepCaIssuer:
    """Concrete step-ca API adapter with durable fail-closed local reconciliation."""

    ISSUER_STATUS_NOT_ISSUED = frozenset({400, 401, 403, 422})
    REVOCATION_STATUS_REJECTED = frozenset({400, 401, 403, 404, 422})

    def __init__(
        self,
        config: StepCaConfig,
        *,
        journal: StepCaJournal | None = None,
        urlopen: Callable = urllib.request.urlopen,
        command_runner: Callable = subprocess.run,
    ):
        self.config = config
        self.journal = journal or StepCaJournal(config.journal_path)
        self._urlopen = urlopen
        self._command_runner = command_runner
        self.root_pem = config.root_certificate_path.read_bytes()
        _root_bytes, self.root_certificate = _b64_certificate(self.root_pem.decode("ascii"), "root")
        self.issuer_reference = (
            f"step-ca:{urllib.parse.urlsplit(config.ca_url).netloc}:"
            f"{self.root_certificate.fingerprint(hashes.SHA256()).hex()}"
        )

    def _step_token(self, *, subject: str, csr_pem: bytes | None = None, revoke=False):
        args = [*self.config.cli_command, "ca", "token"]
        if revoke:
            if not subject.isdecimal():
                raise DefinitiveIssuerRejection("step-ca revocation requires a decimal serial")
            args.extend([subject, "--revoke"])
        else:
            if csr_pem is None:
                raise ValueError("CSR is required to generate a CSR-bound step-ca token")
            if len(csr_pem) > 16 * 1024:
                raise DefinitiveIssuerRejection("CSR exceeds step-ca adapter limit")
            try:
                x509.load_pem_x509_csr(csr_pem)
            except (TypeError, ValueError) as error:
                raise DefinitiveIssuerRejection("CSR is not a valid PEM certificate request") from error
            # The one-time token authorizes the exact CN and the single SUPA URI SAN.
            # The CSR itself is submitted to /sign; step-ca checks that its SAN set
            # matches this token before signing.
            args.extend([subject, "--san", f"urn:supa:device:{subject}"])
        args.extend([
            "--provisioner", self.config.provisioner_name,
            "--provisioner-password-file", str(self.config.provisioner_password_file),
            "--ca-url", self.config.ca_url.removesuffix("/1.0"),
            "--root", str(self.config.root_certificate_path),
            "--not-after", "2m",
        ])
        try:
            result = self._command_runner(
                args,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.config.timeout_seconds,
            )
            if result.returncode != 0:
                raise DefinitiveIssuerRejection("step-ca refused to create a one-use token")
            token = result.stdout.strip()
            if not 64 <= len(token) <= 16_384 or any(char.isspace() for char in token):
                raise DefinitiveIssuerRejection("step CLI returned a malformed one-use token")
            return token
        except subprocess.TimeoutExpired as error:
            raise DefinitiveIssuerRejection("step CLI token generation timed out before CA submission") from error
        except OSError as error:
            raise DefinitiveIssuerRejection("step CLI is unavailable before CA submission") from error

    def _post(self, endpoint: str, payload: dict):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            f"{self.config.ca_url}/{endpoint}",
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        context = ssl.create_default_context(cafile=str(self.config.root_certificate_path))
        try:
            with self._urlopen(request, timeout=self.config.timeout_seconds, context=context) as response:
                raw = response.read(MAX_CA_RESPONSE_BYTES + 1)
                if len(raw) > MAX_CA_RESPONSE_BYTES:
                    raise ValueError("step-ca response exceeds the configured bound")
                expected_status = 201 if endpoint == "sign" else 200
                if response.status != expected_status:
                    raise urllib.error.HTTPError(request.full_url, response.status, "CA response rejected", {}, None)
        except urllib.error.HTTPError:
            raise
        except Exception:
            # Any exception after entering urlopen can occur after the CA committed.
            raise
        try:
            result = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("step-ca returned malformed JSON after submission") from error
        if not isinstance(result, dict):
            raise ValueError("step-ca returned a malformed response")
        return result

    def _issued_from_response(self, request_reference, response):
        chain_values = response.get("certChain")
        if not isinstance(chain_values, list) or not 1 <= len(chain_values) <= MAX_CHAIN_CERTIFICATES:
            raise ValueError("step-ca response has no bounded certificate chain")
        parsed = [_b64_certificate(value, "chain") for value in chain_values]
        leaf_pem, leaf = parsed[0]
        if response.get("crt") != leaf_pem.decode("ascii"):
            raise ValueError("step-ca leaf response does not match its certificate chain")
        ca_value = response.get("ca")
        ca_pem, _ca = _b64_certificate(ca_value, "CA")
        chain_pems = tuple(item[0] for item in parsed[1:])
        if not chain_pems and ca_pem != leaf_pem:
            chain_pems = (ca_pem,)
        if not chain_pems or x509.load_pem_x509_certificate(chain_pems[-1]).fingerprint(
            hashes.SHA256()
        ) != self.root_certificate.fingerprint(hashes.SHA256()):
            chain_pems = (*chain_pems, self.root_pem)
        if len(chain_pems) > MAX_CHAIN_CERTIFICATES:
            raise ValueError("step-ca certificate chain exceeds the configured bound")
        common_names = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        serial = str(leaf.serial_number)
        fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
        certificate_reference = serial
        if len(common_names) != 1:
            raise ValueError("step-ca issued certificate identity is ambiguous")
        return IssuedCertificate(
            certificate_pem=leaf_pem,
            chain_pem=chain_pems,
            issuer_reference=self.issuer_reference,
            external_credential_reference=f"step-ca:{serial}",
            issuer_request_reference=request_reference,
            certificate_reference=certificate_reference,
            certificate_serial_number=serial,
            certificate_fingerprint=fingerprint,
        )

    @staticmethod
    def _serialize_issued(issued):
        return {
            "certificate_pem": issued.certificate_pem.decode("ascii"),
            "chain_pem": [item.decode("ascii") for item in issued.chain_pem],
            "issuer_reference": issued.issuer_reference,
            "external_credential_reference": issued.external_credential_reference,
            "issuer_request_reference": str(issued.issuer_request_reference),
            "certificate_reference": issued.certificate_reference,
            "certificate_serial_number": issued.certificate_serial_number,
            "certificate_fingerprint": issued.certificate_fingerprint,
        }

    @staticmethod
    def _deserialize_issued(data):
        return IssuedCertificate(
            certificate_pem=data["certificate_pem"].encode("ascii"),
            chain_pem=tuple(item.encode("ascii") for item in data["chain_pem"]),
            issuer_reference=data["issuer_reference"],
            external_credential_reference=data["external_credential_reference"],
            issuer_request_reference=uuid.UUID(data["issuer_request_reference"]),
            certificate_reference=data["certificate_reference"],
            certificate_serial_number=data["certificate_serial_number"],
            certificate_fingerprint=data["certificate_fingerprint"],
        )

    def issue(self, *, request_reference, csr_pem: bytes, profile_version: str):
        request_reference = uuid.UUID(str(request_reference))
        csr_hash = hashlib.sha256(csr_pem).hexdigest()
        try:
            csr = x509.load_pem_x509_csr(csr_pem)
        except (TypeError, ValueError) as error:
            raise DefinitiveIssuerRejection("CSR is not a valid PEM certificate request") from error
        if not csr.is_signature_valid:
            raise DefinitiveIssuerRejection("CSR proof of possession is invalid")
        common_names = csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if len(common_names) != 1 or not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            common_names[0].value,
        ):
            raise DefinitiveIssuerRejection("CSR common name must be a canonical Registry UUID v4")
        try:
            validate_device_csr(csr_pem, expected_device_id=uuid.UUID(common_names[0].value))
        except Exception as error:
            raise DefinitiveIssuerRejection(
                "CSR does not match the SUPA device certificate profile"
            ) from error
        state, prior, created = self.journal.claim_issuance(request_reference, csr_hash, profile_version)
        if not created:
            if state == "issued" and prior is not None:
                return self._deserialize_issued(prior)
            if state == "not_issued":
                raise DefinitiveIssuerRejection("step-ca recorded a definitive rejection for this request")
            raise TimeoutError("step-ca request is already in an ambiguous state; reconcile before retry")
        try:
            token = self._step_token(subject=common_names[0].value, csr_pem=csr_pem)
            response = self._post(
                "sign",
                {"csr": csr_pem.decode("ascii"), "ott": token,
                 "notAfter": self.config.certificate_lifetime},
            )
            issued = self._issued_from_response(request_reference, response)
            self.journal.finish_issuance(request_reference, "issued", self._serialize_issued(issued))
            return issued
        except DefinitiveIssuerRejection:
            self.journal.finish_issuance(request_reference, "not_issued")
            raise
        except urllib.error.HTTPError as error:
            if error.code in self.ISSUER_STATUS_NOT_ISSUED:
                self.journal.finish_issuance(request_reference, "not_issued")
                raise DefinitiveIssuerRejection(
                    "step-ca definitively rejected the one-use signing request"
                ) from None
            # step-ca does not expose an authoritative request-reference lookup.
            # An HTTP error after POST is therefore not proof that signing did not commit.
            raise TimeoutError("step-ca signing outcome is ambiguous; reconcile before retry") from None
        except Exception:
            raise TimeoutError("step-ca signing outcome is ambiguous; reconcile before retry") from None

    def reconcile(self, *, request_reference):
        row = self.journal.get_issuance(uuid.UUID(str(request_reference)))
        if row is None or row[0] == "submitting":
            return ReconciliationResult(ReconciliationOutcome.UNKNOWN)
        if row[0] == "not_issued":
            return ReconciliationResult(ReconciliationOutcome.DEFINITIVELY_NOT_ISSUED)
        if row[0] == "issued" and row[1] is not None:
            return ReconciliationResult(
                ReconciliationOutcome.ISSUED,
                self._deserialize_issued(row[1]),
            )
        return ReconciliationResult(ReconciliationOutcome.UNKNOWN)

    def revoke(self, *, issuer_reference, certificate_reference, revocation_reference):
        if issuer_reference != self.issuer_reference or not str(certificate_reference).isdecimal():
            return RevocationResult(
                RevocationOutcome.REJECTED, issuer_reference, str(certificate_reference),
                revocation_reference,
            )
        try:
            state, evidence, created = self.journal.claim_revocation(
                revocation_reference, issuer_reference, str(certificate_reference)
            )
        except ValueError:
            return RevocationResult(
                RevocationOutcome.REJECTED, issuer_reference, str(certificate_reference),
                revocation_reference,
            )
        if state == "confirmed":
            return RevocationResult(
                RevocationOutcome.CONFIRMED, issuer_reference, str(certificate_reference),
                revocation_reference, evidence,
            )
        if state == "rejected":
            return RevocationResult(
                RevocationOutcome.REJECTED, issuer_reference, str(certificate_reference),
                revocation_reference,
            )
        if not created:
            return RevocationResult(
                RevocationOutcome.UNKNOWN, issuer_reference, str(certificate_reference),
                revocation_reference,
            )
        return self._submit_revocation(
            issuer_reference=issuer_reference,
            certificate_reference=str(certificate_reference),
            revocation_reference=uuid.UUID(str(revocation_reference)),
        )

    def _submit_revocation(self, *, issuer_reference, certificate_reference, revocation_reference):
        try:
            token = self._step_token(subject=certificate_reference, revoke=True)
            response = self._post(
                "revoke",
                {"serial": certificate_reference, "ott": token, "reasonCode": 0,
                 "reason": "SUPA isolated POC recovery", "passive": True},
            )
            if response.get("status") != "ok":
                raise TimeoutError("step-ca revocation response was not authoritative")
            evidence = f"step-ca-passive-revoke:{certificate_reference}:{revocation_reference}"
            self.journal.finish_revocation(revocation_reference, "confirmed", evidence)
            return RevocationResult(
                RevocationOutcome.CONFIRMED, issuer_reference, certificate_reference,
                revocation_reference, evidence,
            )
        except DefinitiveIssuerRejection:
            self.journal.finish_revocation(revocation_reference, "rejected")
            return RevocationResult(
                RevocationOutcome.REJECTED, issuer_reference, certificate_reference,
                revocation_reference,
            )
        except urllib.error.HTTPError as error:
            if error.code in self.REVOCATION_STATUS_REJECTED:
                self.journal.finish_revocation(revocation_reference, "rejected")
                return RevocationResult(
                    RevocationOutcome.REJECTED, issuer_reference, certificate_reference,
                    revocation_reference,
                )
            # Without a read API that can establish the prior outcome, every
            # other post-submit error remains UNKNOWN.
            return RevocationResult(
                RevocationOutcome.UNKNOWN, issuer_reference, certificate_reference,
                revocation_reference,
            )
        except Exception:
            return RevocationResult(
                RevocationOutcome.UNKNOWN, issuer_reference, certificate_reference,
                revocation_reference,
            )

    def reconcile_revocation(self, *, issuer_reference, certificate_reference, revocation_reference):
        row = self.journal.get_revocation(uuid.UUID(str(revocation_reference)))
        target_matches = row is not None and row[:2] == (issuer_reference, str(certificate_reference))
        if not target_matches:
            outcome = RevocationOutcome.UNKNOWN
            evidence = ""
        elif row[2] == "confirmed":
            outcome = RevocationOutcome.CONFIRMED
            evidence = row[3] or ""
        elif row[2] == "rejected":
            outcome = RevocationOutcome.REJECTED
            evidence = ""
        else:
            outcome = RevocationOutcome.UNKNOWN
            evidence = ""
        return RevocationResult(
            outcome, issuer_reference, str(certificate_reference),
            uuid.UUID(str(revocation_reference)), evidence,
        )


class StepCaTrustVerifier:
    """Verify an ordered step-ca chain terminates at the configured pinned root."""

    def __init__(self, root_certificate_path: Path):
        root_pem = root_certificate_path.read_bytes()
        _root_pem, self.root = _b64_certificate(root_pem.decode("ascii"), "root")
        self.root_fingerprint = self.root.fingerprint(hashes.SHA256())

    @staticmethod
    def _verify_signature(child, issuer):
        public_key = issuer.public_key()
        if isinstance(public_key, ec.EllipticCurvePublicKey):
            public_key.verify(child.signature, child.tbs_certificate_bytes, ec.ECDSA(child.signature_hash_algorithm))
        elif isinstance(public_key, rsa.RSAPublicKey):
            public_key.verify(child.signature, child.tbs_certificate_bytes, padding.PKCS1v15(), child.signature_hash_algorithm)
        else:
            raise ValueError("unsupported CA public-key algorithm")

    @staticmethod
    def _path_length_violated(certificates) -> bool:
        """Return True if any CA BasicConstraints.path_length is exceeded.

        ``certificates`` is ordered leaf-first, root-last. For the CA at index
        ``i`` the subordinate CAs in the path are the non-self-issued CA
        certificates in ``certificates[1:i]``; RFC 5280 path_length caps that
        count. ``path_length is None`` means unbounded.
        """
        for index in range(1, len(certificates)):
            constraints = certificates[index].extensions.get_extension_for_class(
                x509.BasicConstraints
            ).value
            if constraints.path_length is None:
                continue
            subordinate = 0
            for lower in certificates[1:index]:
                lower_constraints = lower.extensions.get_extension_for_class(
                    x509.BasicConstraints
                ).value
                if lower.subject != lower.issuer and lower_constraints.ca is True:
                    subordinate += 1
            if subordinate > constraints.path_length:
                return True
        return False

    def verify_chain(self, *, certificate_pem: bytes, chain_pem: tuple[bytes, ...]) -> bool:
        if not isinstance(chain_pem, tuple) or not 1 <= len(chain_pem) <= MAX_DEVICE_CHAIN_CERTIFICATES:
            return False
        try:
            leaf = x509.load_pem_x509_certificate(certificate_pem)
            chain = [x509.load_pem_x509_certificate(pem) for pem in chain_pem]
            now = datetime.now(UTC)
            certificates = [leaf, *chain]
            if certificates[-1].fingerprint(hashes.SHA256()) != self.root_fingerprint:
                return False
            for certificate in certificates:
                if certificate.not_valid_before_utc > now or certificate.not_valid_after_utc <= now:
                    return False
            for child, issuer in zip(certificates, certificates[1:], strict=False):
                if child.issuer != issuer.subject:
                    return False
                constraints = issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
                usage = issuer.extensions.get_extension_for_class(x509.KeyUsage).value
                if not constraints.ca or not usage.key_cert_sign:
                    return False
                self._verify_signature(child, issuer)
            if self._path_length_violated(certificates):
                return False
            self._verify_signature(self.root, self.root)
            root_constraints = self.root.extensions.get_extension_for_class(x509.BasicConstraints).value
            return root_constraints.ca is True
        except (InvalidSignature, ValueError, TypeError, x509.ExtensionNotFound):
            return False
