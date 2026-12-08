# M5.2.1-A3 — Physical Test Runbook: ESP32 Live Certificate Session to Mosquitto mTLS

**Status (2026-12-08):** DRAFT — based on implementation head `a7ab9f409bba7dfe9558c3a44020f394803175e3`.  
This runbook describes the **physical** A3 test procedure. It does **not** claim physical execution has occurred; no board flash/erase/reset/serial-provisioning/eFuse operation has been authorized. PR #13 remains OPEN, Draft, unmerged.

---

## 0. Safety & Scope Boundaries

| Rule | Enforcement |
|---|---|
| No board flash, erase, reset, serial provisioning write | This runbook does not contain `idf.py flash` or `esptool.py erase_flash`. Operator must obtain separate scope-specific authorization before any write to the board. |
| No eFuse modification, Flash Encryption, Secure Boot | `profiles/lab-safe/sdkconfig.defaults` has all three explicitly disabled (`=n`). Do not change. |
| No production CA / credentials / tenant | Only the disposable step-ca POC (section 2) and the isolated Mosquitto POC (section 3) are used. All material in `infrastructure/pki/step-ca/poc/state/` and `infrastructure/mqtt/poc/` is disposable. |
| CSR from A1 is **not reusable** | The A1 CSR was captured during an earlier session; its private key was cleared by the A1 session-end path (`END|<digest>` teardown). A fresh CSR must be generated in this A3 session. |
| Evidence handling | Never log private keys, enrollment tokens, Wi-Fi passwords, PoP, or CA secrets. Redact or zeroize in captured logs. |
| Branch discipline | Work on `feat/m5.2.1-phase-a-esp32-poc` only. Do not push to `main`. Do not merge PR #13. |

---

## 1. Prerequisites & Dependencies

### 1.1 Host machine
- Linux (tested on Ubuntu 24.04) with Docker Engine + Compose v2
- USB-UART adapter (CP210x / FTDI / ESP32 built-in) appearing as `/dev/ttyUSB0` (or adjust in commands)
- User in `dialout` group for serial access
- Python 3.11+ with `cryptography`, `pyserial` (installed in virtualenv or CI container)

### 1.2 ESP32 board
- ESP32 DevKitC / ESP32-WROVER / ESP32-WROOM with 4 MB flash
- Currently running the **lab-safe** firmware from the A3 implementation (see build in §2)
- Physical USB cable connected; no other firmware running

### 1.3 Network isolation
- Host `127.0.0.1` only for step-ca (`19443`) and Mosquitto (`18883`)
- No outbound internet required after Docker images are pulled
- No production broker, no production CA reachable

### 1.4 Software versions (pinned)
| Component | Version | Source |
|---|---|---|
| ESP-IDF | v5.5.2 | `espressif/idf:v5.5.2` Docker image |
| step-ca | 0.30.2 | `smallstep/step-ca:0.30.2` |
| step CLI | 0.30.2 | GitHub release tarball SHA-256 `abf5ffe9a39c01c7b4e777d50a96f30f33f5bd8eeafa2dfeef22b8a4abeee14a` |
| Mosquitto | 2.1.4 | `eclipse-mosquitto:2.1.4-alpine` |
| Plugin build base | alpine:3.24 | Builds against exact Mosquitto 2.1.4 headers (SHA-256 `11de1aac1a700a85031e744ad6a93661835d8e716bc21d1e40c94eb507b670ef`) |

---

## 2. Firmware Build (Lab-safe A3 Profile)

### 2.1 Build inside ESP-IDF container
```bash
cd /tmp/supa-m521-phase-a/firmware/m5_2_1_phase_a

# Clean previous builds (different container paths can leave stale CMake cache)
docker run --rm -v /tmp/supa-m521-phase-a:/workspace \
  -w /workspace/firmware/m5_2_1_phase_a \
  -e IDF_PATH=/opt/esp/idf \
  espressif/idf:v5.5.2 \
  bash -lc '
    set -e
    . "$IDF_PATH/export.sh" >/dev/null 2>&1
    rm -rf build/lab-safe build/production-security
    python tools/build_profile.py --profile lab-safe build
    python tools/check_bootloader_margin.py \
      --build-dir build/lab-safe \
      --sdkconfig build/lab-safe/sdkconfig \
      --partition-csv profiles/lab-safe/partitions.csv
  '
```

### 2.2 Expected artifacts
| Artifact | Path | Expected size / margin |
|---|---|---|
| Application binary | `build/lab-safe/supa_m521_phase_a.bin` | ~0xCA380 bytes (≈828 KB) |
| Bootloader | `build/lab-safe/bootloader/bootloader.bin` | 0x66C0 bytes; headroom ≥ 0x940 |
| Partition table | `build/lab-safe/partition_table/partition-table.bin` | profiles/lab-safe/partitions.csv |

### 2.3 Partition table (lab-safe)
```
# profiles/lab-safe/partitions.csv
nvs,      data, nvs,     , 0x6000,
phy_init, data, phy,     , 0x1000,
factory,  app,  factory, , 0x200000,
```
Factory partition = 2 MB; application must leave ≥ 0x100000 headroom for OTA (not used in lab-safe).

### 2.4 Key sdkconfig flags (lab-safe)
```
CONFIG_SUPA_PROFILE_LAB_SAFE=y
CONFIG_SECURE_FLASH_ENC_ENABLED=n
CONFIG_SECURE_BOOT_V2_ENABLED=n
CONFIG_ESP_PROTOCOMM_SUPPORT_SECURITY_VERSION_2=n
CONFIG_NVS_ENCRYPTION=n
CONFIG_LOG_DEFAULT_LEVEL_INFO=y
CONFIG_IDF_TARGET="esp32"
```

---

## 3. Backend & Infrastructure Startup

### 3.1 Start isolated step-ca
```bash
cd /tmp/supa-m521-phase-a
bash infrastructure/pki/step-ca/poc/setup.sh --reset
# Wait for: "Isolated step-ca is healthy on https://localhost:19443"
```
This creates `infrastructure/pki/step-ca/poc/state/` with:
- `certs/root_ca.crt` (pinned trust anchor)
- `secrets/ca-password`, `secrets/provisioner-password` (disposable)
- `templates/supa-device-leaf.tpl` (enforces device profile: CN=UUID, single URI SAN, P-256, digitalSignature-only KU, clientAuth-only EKU)

### 3.2 Start isolated Mosquitto with Registry-binding plugin
```bash
cd /tmp/supa-m521-phase-a/infrastructure/mqtt/poc

# Build plugin image (first time only; cached after)
docker build -t supa-mqtt-poc-plugin:2.1.4 plugin/

# Run full POC harness (generates fixtures, renders ACL+bindings, starts broker)
# The harness expects Mosquitto clients on PATH; use docker wrappers if not installed:
mkdir -p /tmp/opencode/mqtt-bin
cat > /tmp/opencode/mqtt-bin/mosquitto_pub <<'EOF'
#!/bin/sh
exec docker run --rm --network host --user 0:0 -v /tmp:/tmp:ro eclipse-mosquitto:2.1.4-alpine mosquitto_pub "$@"
EOF
cat > /tmp/opencode/mqtt-bin/mosquitto_sub <<'EOF'
#!/bin/sh
exec docker run --rm --network host --user 0:0 -v /tmp:/tmp:ro eclipse-mosquitto:2.1.4-alpine mosquitto_sub "$@"
EOF
chmod +x /tmp/opencode/mqtt-bin/mosquitto_pub /tmp/opencode/mqtt-bin/mosquitto_sub

PATH=/tmp/opencode/mqtt-bin:$PATH bash run.sh
# Wait for: "M5.2.0 MQTT POC passed: 15 checks"
```
**Harness does:**
1. Generates disposable CA + two device certificates (Device A, Device B) + expired/revoked/unregistered fixtures
2. Seeds disposable SQLite Registry (`registry.db`) with two tenants, active assignments, validated credentials
3. Renders ACL file + fingerprint-to-device binding map (`cert_bindings.initial`)
4. Starts Mosquitto with plugin + ACL file plugin
5. Runs 15 assertions (see §8)

**Broker endpoints (for ESP32):**
- Host: `127.0.0.1` (from container network `host` mode)
- Port: `18883`
- TLS: required, CA = `infrastructure/mqtt/poc/state/ca.crt` (generated by harness)
- SNI: `mqtt-poc.local` (set in `run.sh` as `server_name`)

### 3.3 Prepare enrollment authorization (Platform Admin)
```bash
# In a separate terminal, with Django environment:
export DJANGO_DB_NAME=/tmp/opencode/a3-test.sqlite3
export DJANGO_SETTINGS_MODULE=config.settings
cd /tmp/supa-m521-phase-a/backend
python manage.py shell -c "
import uuid
from platform_core.devices.enrollment import create_enrollment_authorization
from platform_core.models import User, Tenant, Device, DeviceAssignment, DeviceAssignmentStatus, DeviceLifecycleStatus, DeviceStatus
from platform_core.devices.services import register_device, transition_device_lifecycle, reassign_device
from django.utils import timezone

# Create/reuse tenant, device, assignment (adapt UUIDs to your test fixtures)
tenant = Tenant.objects.get(slug='test-tenant')  # or create
device = Device.objects.get(id='<DEVICE_UUID>')  # must match firmware DEVICE|<uuid>
assignment = DeviceAssignment.objects.get(device=device, tenant=tenant, status=DeviceAssignmentStatus.ACTIVE)
platform_admin = User.objects.get(email='platform-admin@example.test')

auth, token = create_enrollment_authorization(
    actor=platform_admin,
    tenant_id=tenant.id,
    device_id=device.id,
    idempotency_key='a3-physical-' + uuid.uuid4().hex[:16],
)
print('AUTH_ID=', auth.id)
print('TOKEN=', token)
print('EXPIRES=', auth.expires_at.isoformat())
"
```
**Save the token** — it is shown once, hidden input in the real helper. Token format: `supa1.<base64>`.

---

## 4. Physical Session Sequence Diagram

```
┌─────────────┐     ┌──────────────────┐     ┌──────────────────┐     ┌────────────┐     ┌──────────────┐
│   ESP32     │     │   Host Helper    │     │  Backend API     │     │  step-ca   │     │  Mosquitto   │
│ (lab-safe)  │     │ send_a3_live_    │     │ (Django)         │     │ (POC)      │     │ (POC + plugin)│
│             │     │ session.py       │     │                  │     │            │     │              │
└──────┬──────┘     └────────┬─────────┘     └────────┬─────────┘     └─────┬──────┘     └──────┬─────────┘
       │                     │                      │                  │               │
       │ 1. DEVICE|<uuid>    │                      │                  │               │
       │◀────────────────────│                      │                  │               │
       │                     │                      │                  │               │
       │ 2. Generate P-256  │                      │                  │               │
       │    key in RAM      │                      │                  │               │
       │    Create CSR      │                      │                  │               │
       │                     │                      │                  │               │
       │ 3. CSR|<pem>        │                      │                  │               │
       │    CSR_DIGEST|<sha> │                      │                  │               │
       │────────────────────▶│                      │                  │               │
       │                     │                      │                  │               │
       │                     │ 4. Validate CSR    │                  │               │
       │                     │    locally         │                  │               │
       │                     │                      │                  │               │
       │                     │ 5. Read token      │                  │               │
       │                     │    (hidden TTY)    │                  │               │
       │                     │                      │                  │               │
       │                     │ 6. POST CSR+token  │                  │               │
       │                     │───────────────────▶│                  │               │
       │                     │                      │ 7. issue()     │               │
       │                     │                      │  token + /sign │               │
       │                     │                      │───────────────▶│               │
       │                     │                      │                  │ 8. cert+chain │
       │                     │                      │◀────────────────│               │
       │                     │                      │ 9. verify chain  │               │
       │                     │                      │    bind credential           │
       │                     │                      │                  │               │
       │                     │ 10. poll intent    │                  │               │
       │                     │◀───────────────────│                  │               │
       │                     │                      │                  │               │
       │ 11. CERT|LEAF|b64  │                      │                  │               │
       │     CERT|CHAIN|b64 │                      │                  │               │
       │     CERT|ROOT|b64  │                      │                  │               │
       │     CERT|BROKER|b64│                      │                  │               │
       │     BROKER|host|p|s│                      │                  │               │
       │     TOPICS|t|p|o   │                      │                  │               │
       │     COMMIT|digest  │                      │                  │               │
       │◀────────────────────│                      │                  │               │
       │                     │                      │                  │               │
       │ 12. Validate chain │                      │                  │               │
       │     key match      │                      │                  │               │
       │     Install in RAM │                      │                  │               │
       │                     │                      │                  │               │
       │ 13. CERT_VALIDATED │                      │                  │               │
       │────────────────────▶│                      │                  │               │
       │                     │                      │                  │               │
       │ 14. mTLS connect   │                      │                  │               │
       │     (s_device_key  │                      │                  │               │
       │      + leaf+chain) │                      │                  │               │
       │───────────────────▶│                      │                  │               │
       │                     │                      │                  │ 15. Plugin:   │
       │                     │                      │                  │    fingerprint│
       │                     │                      │                  │    → device   │
       │                     │                      │                  │    → username │
       │                     │                      │                  │    ACL check  │
       │                     │                      │                  │               │
       │ 16. MQTT pub/sub   │                      │                  │               │
       │     own/cross      │                      │                  │               │
       │───────────────────▶│                      │                  │               │
       │                     │                      │                  │               │
       │ 17. MQTT_TEST_OK   │                      │                  │               │
       │────────────────────▶│                      │                  │               │
       │                     │                      │                  │               │
       │ 18. Teardown &     │                      │                  │               │
       │     zeroize        │                      │                  │               │
       │     ESP restart    │                      │                  │               │
```

---

## 5. Operator Action Sequence

### Step 0 — Verify prerequisites
- [ ] ESP32 powered, USB-UART enumerated as `/dev/ttyUSB0` (or note actual device)
- [ ] Firmware `build/lab-safe/supa_m521_phase_a.bin` exists (fresh build from §2)
- [ ] step-ca healthy on `https://localhost:19443`
- [ ] Mosquitto POC running, 15 checks passed
- [ ] Enrollment token captured from §3.3

### Step 1 — Start host helper (A3 live session)
```bash
cd /tmp/supa-m521-phase-a/firmware/m5_2_1_phase_a/tools

# The helper runs the full A1 + A3 sequence:
# - sends DEVICE|<uuid>
# - sends WIFI|<ssid_hex>|<pass_hex>
# - sends TIME|<unix_ms>
# - receives CSR|<pem> + CSR_DIGEST|<sha256>
# - submits CSR via token-scoped API
# - polls until BOUND
# - sends certificate frames (base64-DER)
# - waits for MQTT_TEST_OK

# Required args:
#   --port /dev/ttyUSB0
#   --baud 115200
#   --device-id <DEVICE_UUID>        (must match Registry Device)
#   --ssid <WIFI_SSID>
#   --password <WIFI_PASSWORD>
#   --api-base-url http://localhost:8000  (or backend host:port)
#   --ca-file infrastructure/pki/step-ca/poc/state/certs/root_ca.crt
#   --broker-host 127.0.0.1
#   --broker-port 18883
#   --broker-server-name mqtt-poc.local
#   --tenant-id <TENANT_UUID>
#   --peer-device-id <PEER_DEVICE_UUID>    (Device B for cross-device test)
#   --other-tenant-id <OTHER_TENANT_UUID>  (Tenant B for cross-tenant test)
#   --enrollment-token <TOKEN_FROM_3.3>

python send_a3_live_session.py \
  --port /dev/ttyUSB0 \
  --baud 115200 \
  --device-id <DEVICE_UUID> \
  --ssid <WIFI_SSID> \
  --password <WIFI_PASSWORD> \
  --api-base-url http://localhost:8000 \
  --ca-file ../../../infrastructure/pki/step-ca/poc/state/certs/root_ca.crt \
  --broker-host 127.0.0.1 \
  --broker-port 18883 \
  --broker-server-name mqtt-poc.local \
  --tenant-id <TENANT_UUID> \
  --peer-device-id <DEVICE_B_UUID> \
  --other-tenant-id <TENANT_B_UUID> \
  --enrollment-token <TOKEN>
```

**Token input note:** The helper reads the token from `/dev/tty` with echo disabled. If running in a scripted context, pipe via a TTY (e.g., `expect`) or run interactively.

### Step 2 — Monitor serial output (second terminal)
```bash
# Capture sanitized log (no private keys, tokens, passwords)
screen -L -Logfile /tmp/a3-session-$(date +%s).log /dev/ttyUSB0 115200
# or
cu -l /dev/ttyUSB0 -s 115200 2>&1 | tee /tmp/a3-session-$(date +%s).log
```

**Expected status lines from ESP32 (SUPA1|...|<CRC32>):**
| Line | Meaning | PASS criteria |
|---|---|---|
| `SUPA1|READY` | A1 device identity accepted | Appears after `DEVICE|` |
| `SUPA1|WIFI_CONNECTED` | Wi-Fi associated | After `WIFI|` frame |
| `SUPA1|TIME_SYNCED` | UTC time set | After `TIME|` frame |
| `SUPA1|CSR_READY` | CSR generated, key in RAM | CSR + digest emitted |
| `SUPA1|CSR_DIGEST|<sha256>` | Digest bound to CSR DER | Host must match |
| `SUPA1|CERT_VALIDATED` | Chain validated, key matched, installed | After COMMIT frame |
| `SUPA1|MQTT_CONNECTED` | TLS handshake + plugin auth OK | mTLS + fingerprint binding |
| `SUPA1|MQTT_OWN_SUB_OK` | Subscribed to own command topic | Device A → `platform/<T>/devices/<A>/command` |
| `SUPA1|MQTT_CROSS_DEVICE_SUB_DENIED` | Cross-device subscription rejected | Device A → Device B topic |
| `SUPA1|MQTT_CROSS_TENANT_SUB_DENIED` | Cross-tenant subscription rejected | Device A → Tenant B topic |
| `SUPA1|MQTT_OWN_PUB_OK` | Published to own telemetry | Device A → own telemetry topic |
| `SUPA1|MQTT_CROSS_DEVICE_PUB_DENIED` | Cross-device publish rejected | Device A → Device B telemetry |
| `SUPA1|MQTT_CROSS_TENANT_PUB_DENIED` | Cross-tenant publish rejected | Device A → Tenant B telemetry |
| `SUPA1|MQTT_TEST_OK` | All MQTT checks passed | Final success marker |

### Step 3 — Verify backend state
```bash
# After MQTT_TEST_OK, check intent status:
python manage.py shell -c "
from platform_core.devices.models import DeviceIssuanceIntent, EnrollmentIntentStatus
intent = DeviceIssuanceIntent.objects.get(id='<INTENT_ID>')
print('status=', intent.status)
print('bound_credential=', intent.bound_credential_id)
print('cert_fingerprint=', intent.certificate_fingerprint)
"
# Expected: status=BOUND, bound_credential=<uuid>, cert_fingerprint=<sha256>
```

### Step 4 — Verify Mosquitto binding
```bash
# Check that the fingerprint appears in the binding map:
cat /tmp/mqtt-poc-*/cert_bindings.initial | grep <EXPECTED_FINGERPRINT>
# Should show: <fingerprint> <DEVICE_UUID>
```

### Step 5 — Teardown & cleanup
- Host helper exits after `MQTT_TEST_OK` (or timeout/failure)
- ESP32 runs `cleanup_session_resources()` → zeroizes keys, certificates, Wi-Fi config, restarts via `esp_restart()`
- **Do not** power-cycle the board; let the firmware restart cleanly
- Capture the post-restart log to confirm no secrets remain in output

---

## 6. PASS/FAIL Criteria per Stage

| Stage | PASS | FAIL |
|---|---|---|
| **Build** | `lab-safe` binary built; bootloader headroom ≥ 0x940; app size ≤ 0x135C80 | Build error, margin violation |
| **step-ca health** | `step ca health` returns OK; root cert served | Health check fails |
| **Mosquitto POC** | All 15 checks pass (see §8) | Any check fails |
| **Authorization** | Token issued; `expires_at` = now + 15 min | Token not issued / auth error |
| **DEVICE frame** | ESP32 emits `READY` | Timeout, CRC error, invalid UUID |
| **WIFI frame** | ESP32 emits `WIFI_CONNECTED` | Association/auth failure |
| **TIME frame** | ESP32 emits `TIME_SYNCED` | Time out of bounds |
| **CSR emission** | `CSR_READY` + valid PEM + matching `CSR_DIGEST` | CSR profile invalid, digest mismatch |
| **API submission** | HTTP 202/201; intent status READY | HTTP error, validation error |
| **Issuance polling** | Intent reaches BOUND within ≤ 60 s | Stays READY/IN_PROGRESS, UNKNOWN |
| **Certificate frames** | All 7 frames sent in order; COMMIT digest matches | Frame order/size/duplicate error |
| **On-device validation** | `CERT_VALIDATED` emitted | Any validation check fails |
| **mTLS connect** | `MQTT_CONNECTED` emitted | TLS handshake fail, plugin reject |
| **Own sub/pub** | `MQTT_OWN_SUB_OK`, `MQTT_OWN_PUB_OK` | Any own-topic denied |
| **Cross-device deny** | `MQTT_CROSS_DEVICE_SUB_DENIED`, `MQTT_CROSS_DEVICE_PUB_DENIED` | Cross-device allowed |
| **Cross-tenant deny** | `MQTT_CROSS_TENANT_SUB_DENIED`, `MQTT_CROSS_TENANT_PUB_DENIED` | Cross-tenant allowed |
| **Final marker** | `MQTT_TEST_OK` emitted | Missing or earlier FAIL |
| **Teardown** | ESP32 restarts; no secrets in log | Crash, watchdog, secret leak |

---

## 7. Recovery & Failure Procedures

| Failure mode | Action |
|---|---|
| **step-ca unhealthy** | `docker compose -f infrastructure/pki/step-ca/poc/compose.yaml restart`; re-run `setup.sh --reset` if state corrupted |
| **Mosquitto POC fails** | `docker compose -f infrastructure/mqtt/poc/compose.yaml down --remove-orphans`; re-run `run.sh` (fresh fixtures) |
| **Authorization expired** (15 min) | Issue new authorization (§3.3); restart host helper |
| **Intent UNKNOWN** (ambiguous issuance) | **Do not resubmit**. Run worker: `python manage.py process_device_issuance --tenant-id <T> --intent-id <I>` to reconcile. If still UNKNOWN, operator must investigate step-ca logs. |
| **Intent REJECTED** (definitive) | New CSR + new authorization required. |
| **Certificate validation fails on ESP32** | Check: root CA pin matches, chain order (leaf→intermediate→root), CN/URI SAN, EKU/KU, validity, key-pair match. Host helper logs the frames sent. |
| **mTLS connect fails** | Verify: broker CA pin, SNI `mqtt-poc.local`, client cert = leaf, client key = `s_device_key` (same as CSR), binding map contains fingerprint. |
| **MQTT ACL deny on own topic** | Check: Registry binding map has fingerprint→device, ACL file has `topic read/write platform/<T>/devices/<D>/...`, device assignment ACTIVE, credential ACTIVE, not expired. |
| **Serial timeout / frame CRC error** | Check baud (115200), cable, UART_LINE_SIZE (4096). Restart host helper; ESP32 will be in `READY` state after restart. |
| **ESP32 crash / watchdog** | Power cycle board; firmware restarts cleanly (keys zeroized). Re-run from Step 1. |

---

## 8. Mosquitto POC 15 Checks (must all pass before physical test)

Run `bash infrastructure/mqtt/poc/run.sh` — all must pass:

| # | Check | Description |
|---|---|---|
| 1 | No client certificate rejected | TLS handshake fails without cert |
| 2 | Untrusted CA rejected | Cert signed by unknown CA rejected |
| 3 | Expired certificate rejected | Cert past `notAfter` rejected on new connection |
| 4 | Same-CN unregistered fingerprint rejected | Valid cert, correct CN+SAN, but fingerprint not in Registry → plugin rejects |
| 5 | Registered fingerprint binds device | Plugin maps fingerprint → device UUID; own-topic publish allowed |
| 6 | Device B publishes to own topic | Second device works independently |
| 7 | Backend publisher cannot publish telemetry | Service principal limited to command/config |
| 8 | Cross-device/cross-tenant publish not delivered | Topic isolation enforced |
| 9 | Device A subscribes to own command | Subscription allowed |
| 10 | Device B subscribes to own command | Subscription allowed |
| 11 | Cross-device subscription denied | Device A cannot sub to Device B topic |
| 12 | CA-revoked cert rejected on new connection | CRL loaded, handshake fails |
| 13 | SIGHUP revokes established subscription | Registry revoke → re-render ACL+bindings → SIGHUP → active sub drops |
| 14 | Registry-revoked fingerprint cannot connect | Binding map updated, new connection rejected |
| 15 | Registry revocation removes binding on SIGHUP | Plugin reloads empty map on failure (fail-closed) |

---

## 9. Evidence Collection (Sanitized)

| Evidence | Source | Redaction rules |
|---|---|---|
| Serial log | `screen -L` / `cu` capture | Remove: token, Wi-Fi password, private key hex, CA secrets. Keep: status lines, timing, frame sequence. |
| Host helper stdout/stderr | Terminal capture | Token never printed (hidden input). API URLs, intent IDs OK. |
| Backend intent record | `DeviceIssuanceIntent` query | `csr_pem` (public), `issued_certificate_pem` (public), fingerprint OK. Never log token hash. |
| step-ca logs | `docker logs supa-step-ca-poc` | No secrets; only request IDs, status. |
| Mosquitto logs | `docker logs <mqtt-container>` | Client certificate fingerprints OK; no private keys. |
| Binding map | `cert_bindings.initial/revoked` | Fingerprint → device UUID (public). |
| Firmware binary hash | `sha256sum build/lab-safe/supa_m521_phase_a.bin` | For reproducibility. |

**Storage:** Save all evidence under `/tmp/a3-evidence-<timestamp>/` with a `README.txt` describing the run.

---

## 10. Cleanup After Test

```bash
# Stop step-ca
docker compose -f infrastructure/pki/step-ca/poc/compose.yaml down --remove-orphans

# Stop Mosquitto POC
docker compose -f infrastructure/mqtt/poc/compose.yaml down --remove-orphans

# Remove disposable state (optional; kept for forensics)
rm -rf /tmp/supa-m521-phase-a/infrastructure/pki/step-ca/poc/state
rm -rf /tmp/mqtt-poc-*

# Remove test SQLite databases
rm -f /tmp/opencode/*.sqlite3 /tmp/a3-test.sqlite3

# ESP32: let firmware restart complete; no flash/erase
```

---

## 11. Security Boundaries — What This Test Does NOT Prove

| Not Proven | Reason |
|---|---|
| ESP32 private key never leaves RAM in production | Lab-safe has no Flash Encryption / Secure Boot; RAM-only claim is implementation, not hardware-enforced |
| Production CA interoperability | step-ca POC uses disposable JWK provisioner, 23h lifetime, test template |
| Registry→Mosquitto sync in production | POC uses static `run.sh` render + SIGHUP; no atomic publisher, no HA |
| Revocation ≤ 60 s propagation | M5.2.3 scope; POC only tests SIGHUP on single broker |
| Physical tamper resistance | DevKitC has no anti-tamper; production profile requires Flash Encryption + Secure Boot (eFuses not burned) |
| BLE Security 2 provisioning | A4 scope; separate hardware authorization needed |

---

## 12. Version & Traceability

| Item | Value |
|---|---|
| Implementation commit | `a7ab9f409bba7dfe9558c3a44020f394803175e3` |
| Branch | `feat/m5.2.1-phase-a-esp32-poc` |
| PR | #13 (Draft) |
| Firmware profile | `lab-safe` (CONFIG_SUPA_PROFILE_LAB_SAFE=y) |
| step-ca image | `smallstep/step-ca:0.30.2` |
| Mosquitto image | `eclipse-mosquitto:2.1.4-alpine` |
| Plugin image | `supa-mqtt-poc-plugin:2.1.4` (built from pinned 2.1.4 headers) |

---

## Appendix A: Host Helper Command Reference

```bash
python send_a3_live_session.py --help
```

Key options:
- `--port` Serial port (default: `/dev/ttyUSB0`)
- `--baud` Baud rate (default: 115200)
- `--device-id` Registry Device UUID (must match `DEVICE|` frame)
- `--ssid` / `--password` Wi-Fi credentials (hex-encoded in WIFI frame)
- `--api-base-url` Backend API root (e.g., `http://localhost:8000`)
- `--ca-file` Pinned step-ca root CA (`infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`)
- `--broker-host` / `--broker-port` / `--broker-server-name` Mosquitto endpoint + SNI
- `--tenant-id` / `--peer-device-id` / `--other-tenant-id` UUIDs for TOPICS frame
- `--enrollment-token` Token from authorization (hidden TTY input if omitted)
- `--timeout` Overall session timeout (default: 300 s)

---

## Appendix B: Manual Issuance Reconciliation (if needed)

```bash
# If intent status is UNKNOWN after polling:
python manage.py process_device_issuance \
  --tenant-id <TENANT_UUID> \
  --intent-id <INTENT_UUID>

# Output: intent_id=... status=... attempts=... last_error_code=...
# Possible status: BOUND, REJECTED, REVOCATION_PENDING, QUARANTINED
```

---

## Appendix C: Firmware Frame Contract (Reference)

| Frame | Format | Notes |
|---|---|---|
| `DEVICE` | `SUPA1|DEVICE|<uuid>|<CRC32>` | A1: identity gate |
| `WIFI` | `SUPA1|WIFI|<ssid_hex>|<pass_hex>|<CRC32>` | A1: credentials |
| `TIME` | `SUPA1|TIME|<unix_ms>|<CRC32>` | A1: trusted UTC |
| `CSR` | `SUPA1|CSR|<pem>|<CRC32>` | A1: public CSR |
| `CSR_DIGEST` | `SUPA1|CSR_DIGEST|<sha256>|<CRC32>` | A1: binds CSR DER |
| `CERT` | `SUPA1|CERT|LEAF|CHAIN|ROOT|BROKER|<b64_der>|<CRC32>` | A3: ordered, bounded |
| `BROKER` | `SUPA1|BROKER|<host>|<port>|<sni>|<CRC32>` | A3: endpoint |
| `TOPICS` | `SUPA1|TOPICS|<tenant>|<peer>|<other>|<CRC32>` | A3: ACL test IDs |
| `COMMIT` | `SUPA1|COMMIT|<sha256>|<CRC32>` | A3: terminal, digest over DER concat |
| `END` | `SUPA1|END|<csr_sha256>|<CRC32>` | A1: session close (pre-A3) |

All frames: printable ASCII, ≤ 4096 bytes, CRC32 (zlib) of body.

---

*End of runbook. Physical execution requires separate hardware authorization. This document is a procedure specification only.*