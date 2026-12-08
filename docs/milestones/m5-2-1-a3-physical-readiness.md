# M5.2.1 A3 — Physical Readiness Checklist

**Status (2026-12-09):** Software preflight complete. All items that can be
verified **without an ESP32** have been verified in the isolated lab. Physical
items remain **NOT RUN — HARDWARE REQUIRED**. **No real enrollment authorization
was created for this checklist** (per the A3 preflight constraint).

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`

Legend: ✅ verified · ⚙️ action at session time · ⛔ hardware required · 🔒 do not
inspect/print secrets.

## A. Verifiable without an ESP32

| # | Prerequisite | Check | Command / evidence |
|---|---|---|---|
| A1 | API HTTPS reachable from LAN | ✅ | `python infrastructure/a3-lab/smoke_test.py --api-base-url https://supa-api.home.arpa:8443 --ca-file /tmp/caddy-local-root.crt` → reachability/TLS PASS |
| A2 | Caddy root CA exported for the API client | ✅ | `start-https.sh` exports `$HOME/.local/state/supa/a3-lab/api-root.crt`; verify `openssl x509 -in <file> -noout -subject` |
| A3 | step-ca device root available **separately** | ✅ | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` (distinct from Caddy CA) |
| A4 | Device Registry assignment verified | ⚙️ | At session time: `GET /api/v1/platform/tenants/<tid>/devices/` shows the device `active`/`provisioning` with an active assignment |
| A5 | Platform Admin exists | ⚙️ | `bash infrastructure/a3-lab/create-platform-admin.sh` (interactive), or verify an existing admin |
| A6 | Enrollment authorization can be created | ⚙️ | `python infrastructure/a3-lab/authorize-device.py --api-base-url https://supa-api.home.arpa:8443 --api-ca-file <api-root.crt> --tenant-id <tid> --device-id <did>` — **at session time only** |
| A7 | Broker mTLS certificate + CA available | ✅/⚙️ | `infrastructure/mqtt/poc/physical.sh` prepares broker server cert/key + `step-ca-root.crt`; verify with `openssl verify -CAfile <root> <server.crt>` |
| A8 | Broker hostname + DNS reachable from device LAN | ⚙️ | From a LAN host: `getent ahostsv4 <broker-host>` and `openssl s_client -connect <broker-host>:8883 -CAfile <broker-root> -servername <broker-host> </dev/null` |
| A9 | MQTT ACL derived from live Device Registry | ✅ | `python -m unittest discover -s infrastructure/mqtt/poc -p "test_render_live_registry_acl.py" -v`; live renderer `render_live_registry_acl.py` |
| A10 | Firmware uses the correct **API** CA | ⚙️ | Helper flag `--api-ca-file <Caddy root>`; never the step-ca device root |
| A11 | Firmware uses the correct **step-ca** root | ⚙️ | Helper flag `--root <step-ca root>` for device-chain pinning; never the Caddy CA |
| A12 | Serial session + 180 s deadline documented | ✅ | `m5-2-1-a3-physical-test-runbook.md` §180s; helper poll timeout 120 s, firmware RAM-key session 180 s |
| A13 | Recovery + cleanup planned | ✅ | `m5-2-1-a3-physical-test-runbook.md`, `infrastructure/a3-lab/README.md` §Stop |
| A14 | Chain bound backend↔firmware consistent | ✅ | ADR-020; backend `MAX_DEVICE_CHAIN_CERTIFICATES=3`; firmware frames ≤3; `test_a3_chain_bounds.py` + firmware boundary tests |
| A15 | Real step-ca adapter path works (TLS, signing, verify, replay, revoke) | ✅ | `exercise_adapter.py` against disposable POC: issued chain=2 ≤3, verifier OK, replay same cert, revoke+reconcile confirmed |

### Two distinct trust anchors (do not mix)

| Anchor | Purpose | Path |
|---|---|---|
| Caddy Local Root CA | HTTPS API transport only | `$HOME/.local/state/supa/a3-lab/api-root.crt` (this session: `/tmp/caddy-local-root.crt`) |
| step-ca Root CA | Device identity / MQTT mTLS | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` |

Never install the Caddy CA as the device trust anchor, and never send the
step-ca device root as `--api-ca-file`.

## B. Requires physical ESP32 (NOT RUN — HARDWARE REQUIRED)

| # | Item | Status |
|---|---|---|
| B1 | USB-UART READY/PING and operator UTC SYNC | ⛔ NOT RUN |
| B2 | Live device-generated CSR captured (RAM-only key) | ⛔ NOT RUN |
| B3 | Certificate issued from the live CSR and installed on-device | ⛔ NOT RUN |
| B4 | ESP32 → Mosquitto mTLS with issued certificate | ⛔ NOT RUN |
| B5 | Registry-rendered ACL allows own pub/sub, denies cross-device/tenant | ⛔ NOT RUN |
| B6 | 180 s RAM-key deadline behavior and key loss on timeout | ⛔ NOT RUN |
| B7 | Revocation propagates to an active physical session | ⛔ NOT RUN |
| B8 | Chain install from a 2-intermediate (3-CA) hierarchy on-device | ⛔ NOT RUN (host tests only) |

## C. Session-time prerequisites (do not pre-create)

- Do **not** create a real enrollment authorization during software preflight.
  Create it immediately before the A3 session; it expires in 15 minutes.
- Do **not** activate a real credential outside the physical session.
- Use disposable lab Wi-Fi credentials and the isolated lab network only.

## D. Readiness result

| Area | Result |
|---|---|
| TLS/API transport + CA separation | ✅ PASS (software) |
| Chain bound consistency + cryptographic validation | ✅ PASS (software) |
| Real step-ca adapter over HTTPS | ✅ PASS (disposable POC) |
| Broker cert/CA preparation + live ACL rendering | ✅ PASS (software) |
| Physical enrollment, install, mTLS, revocation | ⛔ NOT RUN — HARDWARE REQUIRED |

## E. Remaining blockers before a physical A3 run

1. Physical USB-UART + board access and an authorized operator (no hardware use
   here).
2. A Registry device that is assigned and eligible, plus an existing Platform
   Admin for the disposable DB.
3. Broker reachable on the lab LAN with its hostname resolving to the laptop.
4. Operator confirms UTC clock sync (required before the live CSR session).