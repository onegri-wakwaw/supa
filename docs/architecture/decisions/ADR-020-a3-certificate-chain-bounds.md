# ADR-020 — A3 Device Certificate Chain Bounds

- **Status:** Accepted (for the M5.2.1 Phase A lab scope)
- **Date:** 2026-12-09
- **Related:** ADR-018 (self-hosted Mosquitto), ADR-019 (device PKI trust boundary, Proposed), M5.2.1 A3 preflight

## Context

The A3 live session carries a device leaf certificate plus its CA chain over a
bounded USB-UART `SUPA1` frame protocol to an ESP32, then uses the installed
chain for MQTT mTLS. Four components independently bound how many CA
certificates a chain may contain. Before physical A3 testing, they must agree so
that the backend can never issue a chain the firmware rejects, and the firmware
fails closed on anything wider.

### What "chain" means in each layer

The **leaf is never counted inside the chain**. The leaf travels as
`certificate_pem` (API) / `CERT|LEAF` (serial). `chain_pem` contains **CA
certificates only**, ordered leaf-issuer first and **root last**.

### Actual bounds (audited from code)

| Layer | Leaf counted? | Max CA certs | Intermediates | Root position | Hard limits | Overflow behavior |
|---|---|---|---|---|---|---|
| `validate_public_certificate_chain` (model, generic storage) | No | 5 | 4 | last | ≤256 KiB total, ≤128 KiB/cert | `ValidationError` |
| `_store_verified_issuance` (A3 issuance) — **changed** | No | **3** | **2** | last | ≤256 KiB total, leaf ≤256 KiB | `ValidationError` → schedule revocation; never binds |
| `StepCaIssuer._issued_from_response` (parse ceiling) | No | 5 | 4 | appended last | `MAX_CERTIFICATE_BYTES` 128 KiB | parse `ValueError` |
| `StepCaTrustVerifier.verify_chain` — **changed** | No | **3** | 2 | last, pinned root compared | chain tuple only | returns `False` |
| `send_a3_live_session.py` (`MAX_CHAIN_CERTIFICATES=2`) | No | 3 | 2 | last | `MAX_CERTIFICATE_B64` 1536; frame ≤4096 B | `ValueError` before sending |
| `validate_lab_certificate_chain` — **changed** | No | **3** | 2 | last, must be self-signed | — | `ValueError` |
| `lab_a3_protocol.c` (`LAB_A3_MAX_CHAIN_CERTIFICATES=2`) | No | 3 (2 CHAIN + 1 ROOT) | 2 | after all CHAIN frames | b64 ≤1536/cert; body <4096 B | `LAB_A3_ERR_BOUNDS` (-4), sticky |
| ESP32 material buffers (`app_main_lab_safe.c`) | No | — | — | — | `A3_MAX_DER_BYTES` 1024/cert; `A3_MAX_MATERIAL_BYTES` 6144 total | parse error, session fails |
| Mosquitto broker (`require_certificate true`) | No | OpenSSL verify depth (default 9) | — | pinned `cafile` root | TLS 1.2 | handshake reject |

Before this ADR, the backend accepted up to **5** CA certificates at issuance
while the A3 firmware accepts at most **3**. The isolated step-ca POC emits a
2-cert chain (intermediate + root), so the live path happened to work, but the
contracts were not guaranteed for a deeper hierarchy.

## Decision

**Option A — the backend restricts the A3 device chain to at most 3 CA
certificates (root + up to 2 intermediates), matching the firmware.**

Implemented as `MAX_DEVICE_CHAIN_CERTIFICATES = 3` in
`enrollment.py`, enforced by:

- `_store_verified_issuance` (issuance path → fail-closed revocation),
- `StepCaTrustVerifier.verify_chain` (returns `False`),
- `validate_lab_certificate_chain` (host validator),
- `exercise_adapter.py` (real-CA CI assertion).

The generic model validator `validate_public_certificate_chain` keeps its ≤5
ceiling so the platform can still store wider chains for future non-A3 uses;
the A3 issuance path is the stricter gate.

### Why not Option B (widen the firmware)

Widening the firmware was rejected for this milestone:

- **No evidence a wider chain is needed.** The selected step-ca hierarchy in the
  POC is root → intermediate → leaf (2 CA certs). Real-world tenant PKI can be
  organized within root + 2 intermediates.
- **Bounded resources.** The C parser allows exactly 2 `CERT|CHAIN` frames; the
  ESP32 keeps decoded material in a fixed `s_a3_material[6144]` with
  `A3_MAX_DER_BYTES=1024` per certificate. Raising the count to 4–5 shrinks the
  remaining headroom and risks frame/buffer overflow on the constrained device.
- **Speculative growth is disallowed.** Enlarging buffers or parser limits
  without a demonstrated requirement violates the "do not enlarge speculatively"
  rule.
- **Verification cost.** Each extra intermediate adds mbedTLS chain-verification
  work and RAM in a session that already holds the device key in RAM under a
  180-second deadline.

Option B remains available later via its own ADR if a real CA hierarchy requires
deeper chains; it would require frame, buffer, timeout, and host-test changes.

## Consequences

### Positive

- Every chain the backend binds/returns (≤3 CA certs) is accepted by the
  firmware frame parser and host helper.
- A CA misconfiguration that returns a wider chain fails closed: the issued
  certificate is scheduled for revocation and no credential is bound.
- Cryptography is still fully validated: each intermediate is verified (never
  skipped), and the root is compared to the pinned trust anchor.

### Negative / trade-offs

- A PKI with 3 or more intermediates cannot be used for the A3 device profile
  until Option B is adopted.
- The model field can still store up to 5 CA certs (generic), so the A3-specific
  gate lives in code, not the database. This is intentional to preserve the
  platform-wide policy.

### Migration / rollback

- No schema migration. Constants and validation only.
- Rollback: revert the constants to the previous values; no data change needed.

## Verification

- Backend: `test_a3_chain_bounds.py` (3 accepted, 4 rejected by verifier and by
  issuance, invalid signature rejected, **root and intermediate `path_length`
  violations rejected**).
- Firmware host: `test_validate_lab_certificate.py` (root + 2 intermediates
  accepted, root + 3 rejected, **root and intermediate `path_length` violations
  rejected**), `test_send_a3_live_session.py` (2 CHAIN frames + ROOT accepted),
  `test_a3_protocol.py` (3rd CHAIN frame → `-4`).
- Real CA: CI `step-ca-poc` via `exercise_adapter.py` asserts the backend trust
  verifier accepts the real chain and that it is within 3 CA certificates.

### path_length enforcement

Both `StepCaTrustVerifier.verify_chain` and the firmware host
`validate_lab_certificate_chain` enforce X.509 `BasicConstraints.path_length`
with identical counting: for the CA at each level, the number of non-self-issued
subordinate CA certificates below it must not exceed its `path_length`
(`None` = unbounded). This is in addition to the existing signature, validity,
CA/KeyUsage, ordering, and pinned-root checks; intermediates are never skipped.