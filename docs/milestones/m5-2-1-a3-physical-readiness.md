# M5.2.1 A3 — Physical Readiness Checklist

**Status (2026-12-09, updated):** Software preflight complete and re-verified.
This document separates what has actually been verified in the isolated
software/lab and host environment from what can only be confirmed at a physical
session or requires the ESP32 board. Host network, PostgreSQL loopback, the API,
step-ca, and the persistent `DOCKER-USER` broker firewall are verified. The
physical broker is **not yet prepared**: the single remaining blocker is that no
authorized Registry tenant exists, and creating one requires an interactive
Platform Admin (see §8).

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
| S10 | PostgreSQL Compose port restricted to loopback | `compose.yaml` binds `127.0.0.1:55432` + `[::1]:55432`; runtime `docker inspect` and host `ss` show no `0.0.0.0`/`::` wildcard |
| S11 | Broker DNS resolves on the host | `getent ahostsv4 mqtt-poc.home.arpa` → `192.168.1.8` |
| S12 | API + step-ca + PostgreSQL re-verified healthy | `/api/schema/` HTTP 200 (`TLS_VERIFY=0`); step-ca container `healthy`; `pg_isready` accepting; CA files distinct |

> S7 verifies the **renderer** against a live-Registry test fixture; it does not
> prove a running broker loaded the ACL. That is a session-time step (§2).

## 2. Must be verified at physical-session time (NOT yet verified)

| # | Item | How to verify at session |
|---|---|---|
| P1 | Device Registry assignment is active/eligible | `GET /api/v1/platform/tenants/<tid>/devices/` shows the device `active`/`provisioning` with an active assignment |
| P2 | Platform Admin available for the disposable DB | Sign in as an existing admin, or run `bash infrastructure/a3-lab/create-platform-admin.sh` |
| P3 | Enrollment authorization can be created | `python infrastructure/a3-lab/authorize-device.py --api-base-url https://supa-api.home.arpa:8443 --api-ca-file <api-root.crt> --tenant-id <tid> --device-id <did>` — **only at session time** |
| P4 | Broker mTLS server cert + CA prepared on the live broker | Run/confirm `infrastructure/mqtt/poc/physical.sh` bind; `openssl verify -CAfile <broker-root> <server.crt>` |
| P5 | Broker hostname + DNS reachable from the device LAN (broker is **TLS/mTLS on port 18883**) | From a LAN host: `getent ahostsv4 <broker-host>`; `openssl s_client -connect <broker-host>:18883 -CAfile <broker-root> -servername <broker-host> </dev/null` |
| P6 | Running broker actually loaded the live-Registry ACL | Confirm the broker ACL file was rendered from the live Registry and reloaded |
| P7 | Firmware invoked with the correct API CA | Helper flag `--api-ca-file <Caddy root>` (never the step-ca device root) |
| P8 | Firmware invoked with the correct device root | Helper flag `--root <step-ca root>` (never the Caddy CA) |
| P9 | Operator UTC clock sync confirmed | Operator types `SYNC` at the live helper prompt |

> **Broker port:** the physical A3 broker is authoritative on **port 18883 over
> TLS/mTLS** (`physical.sh` publishes `$MQTT_POC_BIND_ADDRESS:$MQTT_POC_PORT:18883`
> and generates `listener 18883` with `require_certificate true`). Use `18883` for
> every manual broker check. The Compose development broker on `1883` is a separate
> **plaintext** listener and must never be used for the A3 device session.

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
| PostgreSQL loopback-only binding | ✅ PASS (compose + runtime, S10) |
| Broker DNS resolution (`mqtt-poc.home.arpa`) | ✅ PASS (S11) |
| DOCKER-USER broker firewall restriction | ✅ PASS — applied + persistent (unit enabled/active) |
| Physical broker prepared/running | ⛔ BLOCKED — needs an authorized Registry tenant UUID (see §8) |
| Registry assignment, authorization creation, live broker ACL, firmware CA wiring | ⚠️ SESSION-TIME, not yet verified (P1–P9) |
| Physical enrollment, install, mTLS, revocation | ⛔ NOT RUN — HARDWARE REQUIRED (H1–H8) |

## 7. Remaining physical-session prerequisites

1. Physical USB-UART + board access and an authorized operator.
2. An assigned, eligible Registry device and an existing Platform Admin for the
   disposable database.
3. A broker reachable on the lab LAN with its hostname resolving to the laptop,
   and the live-Registry ACL actually loaded.
4. Operator-confirmed UTC clock sync before the live CSR session.
5. Create the authorized Platform Admin + one active lab tenant through the
   supported flow (see §8); the database currently has zero users and zero
   tenants. The `DOCKER-USER` broker firewall restriction is already applied and
   persistent (no action left).

## 8. Infrastructure readiness attempt (2026-12-09)

| Area | Status | Evidence |
|---|---|---|
| Host network | ✅ VERIFIED | `wlan0` `192.168.1.8/24`, gateway `192.168.1.1`, subnet `192.168.1.0/24` |
| Broker DNS | ✅ VERIFIED | `getent ahostsv4 mqtt-poc.home.arpa` → `192.168.1.8` |
| PostgreSQL loopback-only | ✅ VERIFIED | `127.0.0.1:55432` + `[::1]:55432`; runtime + `ss` show no wildcard |
| API / step-ca / PostgreSQL health | ✅ VERIFIED | schema HTTP 200; step-ca `healthy`; `pg_isready` accepting |
| `DOCKER-USER` broker firewall | ✅ VERIFIED | unit `enabled`+`active`; exactly 3 rules (`est`/`allow`/`drop`); allow scoped to `wlan0`+`192.168.1.0/24`; drop for other NEW to `192.168.1.8:18883`; installed script/unit hashes match the repo |
| Registry tenant (for `MQTT_POC_TENANT_ID`) | ⛔ BLOCKED | 0 users, 0 Platform Admins, 0 tenants; no non-interactive tenant-creation API/command exists |
| Physical broker prepared on `192.168.1.8:18883` | ⛔ BLOCKED | `prepare` requires a real tenant UUID; see tenant blocker below |

### Broker firewall (applied + persistent)
- Script `infrastructure/mqtt/poc/broker-firewall.sh`; unit `.../supa-a3-broker-firewall.service` (`After=docker.service`, `Requires=docker.service`).
- `DOCKER-USER` contains exactly: `est` (RETURN) · `allow` (`-i wlan0 -s 192.168.1.0/24 --ctorigdst 192.168.1.8 --ctorigdstport 18883 --ctstate NEW` → RETURN) · `drop` (other NEW TCP to that original destination → DROP) · terminal RETURN. Counters are live (`iptables -L DOCKER-USER -v`).
- Rollback: `sudo systemctl disable --now supa-a3-broker-firewall.service` (ExecStop removes only these rules).

### Tenant blocker (requires a human)
- The supported tenant path is Django admin (create `Tenant`, default `pending`) then `approve_tenant` (Platform Admin only) via the platform API/admin. There is **no** tenant-creation API endpoint, management command, or fixture.
- The required Platform Admin is created by `bash infrastructure/a3-lab/create-platform-admin.sh` → `manage.py createsuperuser`, which is **interactive** (a human chooses email/password). No authorized admin exists.
- Minimum human action: run `create-platform-admin.sh` interactively; create one lab tenant in `/admin/`; activate it with `POST /api/v1/platform/tenants/<id>/approve/`; read back the authoritative active tenant UUID.

### Broker preparation (NOT executed — blocked on the tenant)
Once an active tenant UUID exists:
`MQTT_POC_BIND_ADDRESS=192.168.1.8 MQTT_POC_SERVER_NAME=mqtt-poc.home.arpa MQTT_POC_PORT=18883 MQTT_POC_STEP_CA_ROOT=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt MQTT_POC_TENANT_ID=<tenant-uuid> bash infrastructure/mqtt/poc/physical.sh prepare`
Expected: broker on `192.168.1.8:18883`, mTLS (`require_certificate true`), empty deny-all ACL/bindings; the broker server CA (state dir) stays distinct from the Caddy API CA and the step-ca device root.

## 9. Update — 2026-12-10

- The lab tenant now exists and is active: `e47c98ed-266c-42de-9297-9c2cd8bd40d0` (`supa-a3-lab`), device `314156cb-d762-4289-9f69-067a38118c19` (`SUPA-A3-ESP32-PHYSICAL-01`), active assignment `ee99af48-9352-460f-9425-761df80beb8e`, lifecycle `pending_registration`. The earlier "0 tenants" blocker is resolved.
- **R1 closed:** `activate_issued_device_credential` (service + API + management command) activates only a credential bound to a `BOUND` issuance intent after re-validating the pinned chain, certificate profile, and CSR key binding. Pending credentials are no longer bound directly.
- **R3 closed in POC:** `physical.sh sync|watch` renders the live ACTIVE authorization, the broker plugin revalidates connected fingerprints every second and force-disconnects revoked/expired sessions, and a 60-second stale-cache TTL fails closed. Harness evidence: 22/22 checks.
- Physical enrollment, certificate issuance, and the ESP32 mTLS session remain **not executed** and still require explicit approval. See [R1/R3 closure](m5-2-1-a3-r1-r3-poc-closure.md).
