# M5.2.1 A3 — Physical Readiness Checklist

**Status (2026-12-09):** Software preflight complete. This document separates
what has actually been verified in the isolated software/lab environment from
what can only be confirmed at a physical session or requires the ESP32 board.

**No real enrollment authorization has been created, and no real credential has
been activated.** Creating an authorization is a session-time action (it expires
in 15 minutes) and is explicitly out of scope for this preflight.

Legend: ✅ verified with observed evidence · ⚠️ must be verified at physical
session time (NOT yet verified) · ⛔ requires ESP32 hardware (NOT RUN) · 🔒 do not
inspect/print secrets.

## 1. Verified in software / lab (with evidence)

| # | Item | Evidence observed this session |
|---|---|---|
| S1 | API HTTPS reachable + TLS verifies | `smoke_test.py` → DNS/TCP/TLS/reachability PASS against `https://supa-api.home.arpa:8443` |
| S2 | Caddy root CA exported for the API client | `start-https.sh` writes `$HOME/.local/state/supa/a3-lab/api-root.crt`; smoke test used the Caddy root `/tmp/caddy-local-root.crt` |
| S3 | step-ca device root exists **separately** from the API CA | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`; distinct path from the Caddy CA |
| S4 | Real step-ca adapter path over HTTPS works | `exercise_adapter.py` against the disposable POC: issued chain=2 (≤3), **backend trust verifier OK**, profile valid, idempotent replay same cert, revoke + reconcile confirmed |
| S5 | Chain bound backend↔firmware consistent | ADR-020; `MAX_DEVICE_CHAIN_CERTIFICATES=3`; backend `test_a3_chain_bounds.py` + firmware boundary tests PASS |
| S6 | Certificate chain cryptographic validation incl. path_length | backend `StepCaTrustVerifier` and firmware `validate_lab_certificate_chain` reject root/intermediate path-length violations and invalid signatures (tests PASS) |
| S7 | MQTT ACL derived from the **live Registry renderer** (unit level) | `python -m unittest discover -s infrastructure/mqtt/poc -p "test_render_live_registry_acl.py"` → 7 passed |
| S8 | 180 s deadline documented | `m5-2-1-a3-physical-test-runbook.md` (helper poll 120 s, firmware RAM-key session 180 s) |
| S9 | Recovery + cleanup documented | `m5-2-1-a3-physical-test-runbook.md`, `infrastructure/a3-lab/README.md` §Stop |

> S7 verifies the **renderer** against a live-Registry test fixture; it does not
> prove a running broker loaded the ACL. That is a session-time step (§2).

## 2. Must be verified at physical-session time (NOT yet verified)

| # | Item | How to verify at session |
|---|---|---|
| P1 | Device Registry assignment is active/eligible | `GET /api/v1/platform/tenants/<tid>/devices/` shows the device `active`/`provisioning` with an active assignment |
| P2 | Platform Admin available for the disposable DB | Sign in as an existing admin, or run `bash infrastructure/a3-lab/create-platform-admin.sh` |
| P3 | Enrollment authorization can be created | `python infrastructure/a3-lab/authorize-device.py --api-base-url https://supa-api.home.arpa:8443 --api-ca-file <api-root.crt> --tenant-id <tid> --device-id <did>` — **only at session time** |
| P4 | Broker mTLS server cert + CA prepared on the live broker | Run/confirm `infrastructure/mqtt/poc/physical.sh` bind; `openssl verify -CAfile <broker-root> <server.crt>` |
| P5 | Broker hostname + DNS reachable from the device LAN | From a LAN host: `getent ahostsv4 <broker-host>`; `openssl s_client -connect <broker-host>:8883 -CAfile <broker-root> -servername <broker-host> </dev/null` |
| P6 | Running broker actually loaded the live-Registry ACL | Confirm the broker ACL file was rendered from the live Registry and reloaded |
| P7 | Firmware invoked with the correct API CA | Helper flag `--api-ca-file <Caddy root>` (never the step-ca device root) |
| P8 | Firmware invoked with the correct device root | Helper flag `--root <step-ca root>` (never the Caddy CA) |
| P9 | Operator UTC clock sync confirmed | Operator types `SYNC` at the live helper prompt |

## 3. Requires ESP32 hardware (NOT RUN — HARDWARE REQUIRED)

| # | Item | Status |
|---|---|---|
| H1 | USB-UART READY/PING and operator UTC SYNC on the board | ⛔ NOT RUN |
| H2 | Live device-generated CSR captured (RAM-only key) | ⛔ NOT RUN |
| H3 | Certificate issued from the live CSR and installed on-device | ⛔ NOT RUN |
| H4 | ESP32 → Mosquitto mTLS with the issued certificate | ⛔ NOT RUN |
| H5 | ACL allows own pub/sub and denies cross-device/cross-tenant | ⛔ NOT RUN |
| H6 | 180 s RAM-key deadline behavior and key loss on timeout | ⛔ NOT RUN |
| H7 | Revocation propagates to an active physical session | ⛔ NOT RUN |
| H8 | Install/use of a 2-intermediate (3-CA) hierarchy on-device | ⛔ NOT RUN (host tests only) |

## 4. Two distinct trust anchors (do not mix)

| Anchor | Purpose | Path |
|---|---|---|
| Caddy Local Root CA | HTTPS API transport only | `$HOME/.local/state/supa/a3-lab/api-root.crt` (this session: `/tmp/caddy-local-root.crt`) |
| step-ca Root CA | Device identity / MQTT mTLS | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` |

Never install the Caddy CA as the device trust anchor, and never pass the
step-ca device root as `--api-ca-file`.

## 5. Restrictions honored by this preflight

- No hardware interaction, serial writes, flashing, reset, erase, or eFuse change.
- No real enrollment authorization or credential.
- No access to `.env` or user secrets.
- PR #13 left open; `main` untouched.

## 6. Readiness result

| Area | Result |
|---|---|
| TLS/API transport + CA separation | ✅ PASS (software, S1–S3) |
| Chain bound + cryptographic validation (incl. path_length) | ✅ PASS (software, S5–S6) |
| Real step-ca adapter over HTTPS (disposable POC) | ✅ PASS (software, S4) |
| Live-Registry ACL renderer | ✅ PASS (unit, S7) |
| Registry assignment, authorization creation, live broker ACL, firmware CA wiring | ⚠️ SESSION-TIME, not yet verified (P1–P9) |
| Physical enrollment, install, mTLS, revocation | ⛔ NOT RUN — HARDWARE REQUIRED (H1–H8) |

## 7. Remaining physical-session prerequisites

1. Physical USB-UART + board access and an authorized operator.
2. An assigned, eligible Registry device and an existing Platform Admin for the
   disposable database.
3. A broker reachable on the lab LAN with its hostname resolving to the laptop,
   and the live-Registry ACL actually loaded.
4. Operator-confirmed UTC clock sync before the live CSR session.