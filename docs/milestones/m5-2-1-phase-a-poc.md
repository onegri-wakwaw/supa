# M5.2.1 Phase A — Isolated ESP32 and PKI Software POC

**Status:** software-only POC; not a production enrollment flow and not hardware-accepted. The Lab-safe BLE/Wi-Fi software slice is now implemented and CI-validated, but physical hardware acceptance is still outstanding.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc` (based on `origin/main`).

**Scope:** compile an ESP32 firmware skeleton for BLE Wi-Fi provisioning with ESP-IDF Security 2, local P-256 key/CSR creation, and test a disposable step-ca issuance path using a separate synthetic CSR.



## Current implementation status — 2026-12-06

CI run #573 passed all seven jobs, including both explicit ESP-IDF 5.5.2 profiles and 48 host tests per profile: [GitHub Actions run #573](https://github.com/onegri-wakwaw/supa/actions/runs/47767668121).

- `production-security` retains the original encrypted-NVS POC path. Its measured bootloader is `0x6ef0` bytes with only `0x110` bytes of headroom; app `0x103600` bytes in a `0x200000` factory partition.
- `lab-safe` is a distinct profile and entry point. Its measured bootloader is `0x66c0` bytes with `0x940` bytes of headroom; app `0xfd9b0` bytes in a `0x200000` factory partition.
- Lab-safe starts BLE Security 2 in `NETWORK_PROV_MODE_SESSION_ONLY`, accepts Wi-Fi settings only through the SUPA `custom-data` endpoint, and uses `WIFI_STORAGE_RAM`. It disables Wi-Fi NVS, sets `wifi_init.nvs_enable=0`, disables NimBLE NVS persistence, and never initializes application NVS.
- The UART bootstrap injects only the per-device salt/verifier into RAM. The PoP remains in the host-side mode-0600 JSON file. `tools/send_lab_wifi.py` prompts for the PoP and Wi-Fi password without placing them in command-line arguments and verifies the explicit device acceptance response.
- After Wi-Fi `GOT_IP`, Lab-safe generates an ephemeral UUID v4 and ECDSA P-256 private key in RAM, creates a CSR with CN and SAN URI `urn:supa:device:<uuid>`, validates the CSR signature/profile/key-pair, and prints only the public CSR on UART. The private key is never PEM-serialized or persisted. No CA issuance or certificate installation is implemented.
- This is software/CI evidence only. No physical BLE session, wrong-PoP test, Wi-Fi connection, flash canary scan, reboot cleanup, firmware-generated CSR capture/validation on hardware, certificate installation, or MQTT mTLS has been demonstrated on the board.
- No firmware has been flashed; no flash erase or eFuse operation has been performed. PR #13 remains Draft/unmerged and `main` remains unchanged.

**Important:** older sections below that describe Security 2 verifier, synthetic UUID, private key, and CSR being persisted in encrypted NVS describe the legacy `production-security` POC entry point. They do not describe the new `lab-safe` entry point. Likewise, the encrypted-NVS/Flash Encryption warning applies to the `production-security` profile. The Lab-safe image is not approved for flashing until the baseline flash/NVS inspection, persistent backup confirmation, runtime test plan, and separate explicit Product Owner flash approval are complete.

## Boundaries and findings

- Firmware build target is the classic ESP32, compiled with **ESP-IDF 5.5.2** and `espressif/network_provisioning` 1.4.0. ESP-IDF 6.1.1 was not a successful build target for this implementation: the provisioning API/event symbols used here did not match. Do not report it as validated.
- For the legacy `production-security` profile on a new, blank lab NVS, firmware asks for a Security 2 salt/verifier line on local UART and stores it in encrypted NVS. Generate a unique pair and random per-device PoP with `tools/generate_sec2_lab.py`; never reuse either output across boards. The UART provisioning path, local files, printed PoP, and generated identity are lab-only—not a production bootstrap, label, or manufacturing process.
- The Security 2 password is represented by the per-device SRP verifier and is not a native Security 1 PoP field. The PoP is stored in the generator's mode-0600 local JSON file for the operator to enter in a trusted provisioning client; it is not written to the firmware or sent over UART.
- On first network-connected start, firmware generates a random UUID v4, persists it in encrypted NVS, and uses it as a **synthetic lab identity**. This prevents a shared build-time UUID, but it is not a SUPA Registry assignment. Erasing NVS can create a different identity and does not constitute a production re-enrollment policy.
- After Wi-Fi provisioning, firmware generates/reloads a P-256 private key and a CSR with CN and SAN URI `urn:supa:device:{synthetic_lab_uuid}`. The CSR is persisted in encrypted NVS, parsed again on every boot, checked against the private key, and its SAN URI is checked against the persisted identity. Its SHA-256 digest is logged; a public PEM block is printed between `SUPA_CSR_BEGIN` and `SUPA_CSR_END` on UART so a lab operator can save it locally. This transfers public CSR data only, never the private key. No CSR retrieval endpoint, network submission, CA client, certificate installation, registry attachment, or MQTT client is implemented.
- Separately, a disposable step-ca 0.28.4 lab successfully issued a certificate for a host-generated synthetic P-256 CSR. The chain validated against the generated root and the certificate public-key digest matched the locally generated key. This was **not** an issuance from the ESP32 firmware CSR and does not demonstrate end-to-end enrollment.
- Android provisioning is not integrated. The reviewed Espressif Android `lib-2.4.4` source can log PoP values; do not integrate it until logging is safely disabled or fixed and reviewed.
- The M5.2.0 Mosquitto harness is independent and uses its own temporary OpenSSL CA. It does not consume this step-ca certificate or validate ESP32 TLS interoperability.
- A physical ESP32-D0WD-V3 rev 3.1 board is available, but non-destructive inspection found flash encryption disabled and Secure Boot disabled. It was not flashed and its eFuses were not changed. No BLE session, encrypted-NVS runtime, firmware CSR issuance, secure-boot behavior, or flash-protection acceptance has been tested. Treat the `0x110`-byte bootloader headroom as a release blocker for further firmware growth; rework/trim the bootloader before adding features or claiming a flashable field test.

## Firmware build

From the repository root, with ESP-IDF 5.5.2 activated in the shell (the profile builder invokes the local `idf.py`; no Docker or hardware access is needed):

```bash
cd firmware/m5_2_1_phase_a
# Explicit software builds only; neither command flashes hardware.
python3 tools/build_profile.py --profile production-security build
python3 tools/check_bootloader_margin.py \
  --build-dir build/production-security \
  --sdkconfig build/production-security/sdkconfig \
  --partition-csv partitions.csv

python3 tools/build_profile.py --profile lab-safe build
python3 tools/check_bootloader_margin.py \
  --build-dir build/lab-safe \
  --sdkconfig build/lab-safe/sdkconfig \
  --partition-csv profiles/lab-safe/partitions.csv
```

The manifest pins the ESP-IDF and Network Provisioning component; `dependencies.lock` pins the resolved component graph. The profile builder creates separate ignored `build/production-security/` and `build/lab-safe/` directories with independent generated sdkconfig files; downloaded `managed_components/` remains ignored. These commands compile only and do not flash hardware or enroll a device. The explicit guard requires at least `0x100` bytes of remaining ESP32 bootloader space. The production-security profile currently has only `0x110` bytes of headroom; the Lab-safe profile has `0x940` bytes.

### Lab-only bootstrap, CSR retrieval, and issuance

Build dependencies first, then create two new, private local output files (do not check them in):

```bash
cd firmware/m5_2_1_phase_a
# Run inside/after ESP-IDF 5.5.2 is activated; both paths must not already exist.
python3 tools/generate_sec2_lab.py \
  --output "$(pwd)/one-device.lab.json" \
  --bootstrap-output "$(pwd)/one-device.lab.txt"
```

The JSON contains the unique Security 2 PoP plus salt/verifier metadata; the text file contains the UART salt/verifier input. Both are created with mode `0600` and are ignored by Git. The helper uses Espressif's pinned SRP6a implementation and requires ESP-IDF Python dependencies to be active. It intentionally requires fresh output paths. Use one credential set with one device only; protect, then securely dispose of the files after the lab test.

**Do not flash the `production-security` profile on the available board. The separate `lab-safe` profile is also not yet approved for flashing.** The detected ESP32-D0WD-V3 has flash encryption disabled; `sdkconfig.defaults` requires already-enabled flash encryption and encrypted NVS keys depend on it. Flashing this image requires a separately reviewed, authorized procedure that covers irreversible eFuse state, backup/recovery and chip-specific implications. No flash/eFuse operation is part of this change. Consequently the UART bootstrap, BLE Security 2 handshake, runtime UUID, CSR persistence and CSR retrieval still require a properly prepared test device.

For a future approved lab run only: capture UART output with a local serial tool into a private file; answer the one-time UART prompt by pasting the contents of the `*.lab.txt` file, then provision Wi-Fi using a trusted compatible client with username `supa-m521` and the `pop` in the JSON. CSR output is public but identifies the lab device: extract only the lines between `SUPA_CSR_BEGIN` and `SUPA_CSR_END` into a new private `.csr` file. Use a **disposable loopback-only CA** and the CSR itself for the signing test; check CSR signature, SAN URI and issued-certificate public-key match before considering the issuance demonstrated. Do not copy an issuer token, CA key, PoP, private key, or certificate into this repository. Destroy the CA, temporary artifacts, and local credential files afterward. This issuer flow is not implemented by the firmware and is not authorization for production enrollment.

### Production-security profile configuration warning

The test defaults request development-mode flash encryption, require flash encryption to already be enabled, and protect NVS encryption keys using flash encryption. The bootloader refuses to boot if the required flash-encryption eFuse state is absent. Do not flash this configuration to a board as an exploratory step: understand the exact board/chip revision, eFuse implications, recovery path, and authorized test procedure first. This POC does not enable Secure Boot and does not claim a hardware-backed or non-exportable key. Encrypted NVS is a software/flash-protection configuration, not proof of secure-element key custody.

## Disposable step-ca lab

This procedure is optional and is **only** for reproducing CA software behavior with a synthetic host key/CSR. It does not enroll firmware or create production credentials. It requires Docker and OpenSSL.

```bash
set -Eeuo pipefail
WORK="$(mktemp -d /tmp/supa-step-ca.XXXXXX)"
chmod 700 "$WORK"
CA_PASSWORD="$(openssl rand -hex 32)"
# Bind only to loopback. --log-driver=none prevents the image's one-time
# administrative password banner from being retained in Docker logs.
docker run -d --name supa-step-ca-lab \
  --log-driver=none -p 127.0.0.1:19001:9000 \
  -v "$WORK:/home/step" \
  -e DOCKER_STEPCA_INIT_NAME='SUPA Disposable Lab CA' \
  -e DOCKER_STEPCA_INIT_DNS_NAMES='localhost,127.0.0.1' \
  -e DOCKER_STEPCA_INIT_PROVISIONER_NAME='supa-poc' \
  -e DOCKER_STEPCA_INIT_PASSWORD="$CA_PASSWORD" \
  smallstep/step-ca:0.28.4
unset CA_PASSWORD
trap 'docker rm -f supa-step-ca-lab >/dev/null 2>&1 || true; rm -rf "$WORK"' EXIT

# Wait until healthy; run from a separate shell if initialization is still starting.
for _ in $(seq 1 30); do
  if docker exec supa-step-ca-lab step ca health \
      --ca-url=https://localhost:9000 \
      --root=/home/step/certs/root_ca.crt >/dev/null 2>&1; then break; fi
  sleep 1
done

docker cp supa-step-ca-lab:/home/step/certs/root_ca.crt "$WORK/root_ca.crt"
docker cp supa-step-ca-lab:/home/step/certs/intermediate_ca.crt "$WORK/intermediate_ca.crt"
DEVICE_ID=11111111-1111-4111-8111-111111111111
openssl ecparam -name prime256v1 -genkey -noout -out "$WORK/device.key"
chmod 600 "$WORK/device.key"
openssl req -new -key "$WORK/device.key" -out "$WORK/device.csr" \
  -subj "/CN=$DEVICE_ID" \
  -addext "subjectAltName=URI:urn:supa:device:$DEVICE_ID"
docker cp "$WORK/device.csr" supa-step-ca-lab:/home/step/device.csr

docker exec supa-step-ca-lab sh -c \
  "step ca token '$DEVICE_ID' --ca-url=https://localhost:9000 \\
    --root=/home/step/certs/root_ca.crt --provisioner=supa-poc \\
    --provisioner-password-file=/home/step/secrets/password \\
    --san=urn:supa:device:$DEVICE_ID \\
    --cnf-file=/home/step/device.csr --not-after=15m \\
    --output-file=/home/step/one-time.jwt"
docker exec supa-step-ca-lab sh -c \
  'TOKEN=$(cat /home/step/one-time.jwt); step ca sign \
    /home/step/device.csr /home/step/device.crt \\
    --ca-url=https://localhost:9000 \\
    --root=/home/step/certs/root_ca.crt --token="$TOKEN" \\
    --not-after=24h \\
    --provisioner-password-file=/home/step/secrets/password'
docker cp supa-step-ca-lab:/home/step/device.crt "$WORK/device.crt"
openssl verify -CAfile "$WORK/root_ca.crt" \
  -untrusted "$WORK/intermediate_ca.crt" "$WORK/device.crt"
openssl pkey -in "$WORK/device.key" -pubout -outform der | openssl sha256
openssl x509 -in "$WORK/device.crt" -pubkey -noout \
  | openssl pkey -pubin -outform der | openssl sha256

# Always remove the disposable CA, its generated keys/database, and local CSR/key/certificate.
unset DEVICE_ID
```

Both printed public-key SHA-256 digests must match. The initialized CA uses its generated local password file; the password is not copied to the repository. The lab intentionally binds only to `127.0.0.1`, uses the version-pinned disposable image, and must not be exposed or reused. Always run cleanup even after an error; never preserve or reuse the generated CA, issuer keys, leaf key, certificate, or tokens. The lab's generated default policy permits a maximum 24-hour certificate lifetime in this test.

The one-time token is consumed by a signing attempt. If an issuance attempt has an uncertain outcome or fails, do not reuse that token; inspect the disposable lab state or destroy it and restart the lab with a new test identity/CSR. This POC does not implement or authorize automatic issuer retries.

## Validation status

- Firmware compile: ESP-IDF 5.5.2, target `esp32`; compile result is software evidence only. Latest verified CI #420 output: app `0x103600` bytes, factory partition `0x200000` bytes (`0xfca00` free); bootloader `0x6ef0` bytes and only `0x110` bytes free.
- Security 2 helper: generated a random per-run PoP, 16-byte salt, and Espressif SRP6a verifier (384 bytes); output permissions and UART input serialization were checked locally. This does not prove UART/NVS runtime or BLE interoperability.
- CSR code now persists the public request, validates it against its private key and the expected SAN URI, and prints it on UART; this source/build path has **not** run on hardware and no firmware-produced CSR has been issued. The earlier CA software test used a synthetic host CSR only; its chain and key match do not demonstrate firmware enrollment.
- M5.2.0 broker harness: separate proof and separate CA; run independently using `bash infrastructure/mqtt/poc/run.sh` where Docker, OpenSSL, `mosquitto_pub`, and `mosquitto_sub` are installed.
- Android, backend enrollment/Registry integration, live MQTT device interoperability, Ruff/Django, and physical hardware acceptance are not demonstrated by these two software POCs.
- GitHub Actions run #420 (commit `8af438d`) built the firmware image at `0x103600` bytes, fitting the `0x200000`-byte factory partition with `0xfca00` bytes free. The `0x6ef0`-byte bootloader leaves only `0x110` bytes (about 1%) margin; the checked-in build guard enforces a `0x100`-byte minimum. Any build that drops below that margin fails and must be reduced/reworked before acceptance.

## Next acceptance work

Before calling M5.2.1 complete, define and approve bootstrap/PoP handling and issuer authorization, make the device CSR and signed certificate available through a reviewed protected protocol, implement issuance intent/digest/idempotency and uncertain-outcome reconciliation (never blind retries), attach certificate metadata through M5.1 trusted services, and build Android provisioning only after PoP-safe logging is established. Then test on a recorded ESP32 board/chip revision, including BLE, eFuse/flash-encryption behavior, key persistence, certificate install, and MQTT TLS interoperability. Production CA custody, renewal, rotation, revocation, active-session policy, and authorization remain out of scope.


## Follow-up CSR profile validation

The firmware now validates the subject DN as exactly `CN={synthetic_lab_uuid}`, the exact SAN URI `urn:supa:device:{synthetic_lab_uuid}`, ECDSA P-256 public key, public/private key-pair match, and ECDSA-SHA256 CSR signature on both new and reloaded CSR paths.

Host-side CSR tests and a validator are in `tools/validate_csr_profile.py` and `tools/test_csr_profile.py`. Install `cryptography==44.0.2`, then run:

```bash
cd firmware/m5_2_1_phase_a/tools
python -m pip install "cryptography==44.0.2"
python -m unittest -v test_csr_profile.py
python validate_csr_profile.py --csr captured-device.csr --device-id <synthetic-device-uuid>
```

The validator may optionally compare against a separately exported PEM **public key** using `--public-key`; never export or provide the device private key.

GitHub Actions builds with the pinned `espressif/idf:v5.5.2` image, derives and checks bootloader/application limits from project configuration, and runs host-side CSR, Security 2 helper, generator integration, and size-guard tests. On run #420 (`8af438d`), the ESP-IDF job passed: app `0x103600` bytes, factory partition `0x200000` bytes (`0xfca00` free); bootloader `0x6ef0` bytes, derived limit `0x7000` (`0x110` free). CI asserts `CONFIG_NVS_ENCRYPTION=y` and `CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC=y` after build. CI does not flash a board or change eFuses. These host-generated CSR tests do not replace testing a CSR captured from the actual ESP32.

Security 2 BLE wrong-PoP rejection, BLE interoperability, and encrypted-NVS runtime persistence remain untested hardware acceptance gates.

## Security 2 helper validation and size reporting

The Security 2 helper and firmware both validate the expected 16-byte salt and exactly 384-byte SRP verifier before accepting credentials. UART serialization contains only salt and verifier; the PoP remains in the separate local JSON file. Both files are created exclusively with mode `0600`. Host tests cover the format/size checks and private-file behavior.

These helper tests are not an SRP6a protocol conformance test and do not demonstrate wrong-PoP rejection. Wrong-PoP rejection, BLE Security 2 interoperability, and encrypted-NVS persistence still require physical-device testing.

The size guard now reports both the bootloader and application image, enforces at least `0x100` bytes of bootloader headroom, and verifies the application fits the `0x200000`-byte factory partition. GitHub Actions publishes the measurements in its job summary. The currently reported `0x110` bootloader margin remains effectively at the guard floor.

## Follow-up validation hardening

The bootloader maximum is derived from generated ESP-IDF sdkconfig (CONFIG_PARTITION_TABLE_OFFSET minus CONFIG_BOOTLOADER_OFFSET_IN_FLASH); both values are required and no fallback size is silently assumed. The factory application limit is parsed from the configured partitions.csv. Host tests cover size suffix parsing, derived classic-ESP32 limits, and rejection of a different target.

The CI integration test invokes the real pinned Espressif SRP6a generator twice with isolated temporary output paths. It checks unique PoP/salt/verifier values, exact salt/verifier lengths, UART payload serialization, and mode 0600; it captures subprocess output so PoP values are not written to CI logs. This remains a software generator test, not BLE Security 2 interoperability or wrong-PoP rejection.


## Latest CI verification — run #420

**Commit:** `8af438d47cf99c677c4cd0495743e2998c13268c`  
**Result:** all 6 CI jobs passed, including the pinned ESP-IDF 5.5.2 firmware job. [GitHub Actions run #420](https://github.com/onegri-wakwaw/supa/actions/runs/47665343265).

The firmware build now includes the ESP-IDF `nvs_sec_provider` component explicitly. The generated sdkconfig contains and CI asserts both `CONFIG_NVS_ENCRYPTION=y` and `CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC=y`; this resolves the earlier ignored Kconfig-symbol issue at build-configuration level.

Latest measured sizes:
- Bootloader: `0x6ef0` bytes; derived limit `0x7000`; headroom `0x110`.
- Application: `0x103600` bytes; factory partition `0x200000`; headroom `0xfca00`.
- CSR, Security 2 helper/generator, and size-guard host tests: 18 passed.

This is still software-only validation. It does not prove Flash Encryption or encrypted-NVS behavior at runtime on physical hardware, BLE Security 2 interoperability/wrong-PoP rejection, firmware CSR issuance, certificate installation, or ESP32-to-Mosquitto mTLS. The available board remains unflashed and its eFuses unchanged. The bootloader margin remains critically narrow.


## Lab-safe CSR issuance preparation — disposable step-ca only

A separate certificate template and host validator now prepare the next Phase A step: issuing a short-lived certificate from a **CSR captured from the Lab-safe firmware**, without exporting the device private key.

- `tools/supa-device.tpl` constrains the leaf certificate to `keyUsage=digitalSignature`, `extendedKeyUsage=clientAuth` only, and `basicConstraints=CA:false`. This intentionally narrows Smallstep's default leaf template, which includes both `serverAuth` and `clientAuth`. See [Smallstep X.509 templates](https://smallstep.com/docs/step-ca/templates/) and [provisioner template configuration](https://smallstep.com/docs/step-cli/reference/ca/provisioner/update/).
- `tools/validate_lab_certificate.py` checks the leaf → intermediate → root signatures, CA constraints, validity, CN, exactly one SUPA URI SAN, P-256 public-key match against the CSR, digitalSignature-only key usage, and clientAuth-only EKU.
- The disposable lab certificate lifetime is capped at **24 hours**. The approved 90-day production certificate lifetime is not changed or implemented by this POC.

After a CSR has actually been captured from the board (not yet done), run the existing disposable step-ca lab from this document and, inside that disposable CA session, use:

```bash
# CSR and device UUID come from the UART capture. Keep files outside the repo.
DEVICE_ID='<uuid-read-from-the-captured-CSR>'
CSR='/secure-lab-path/device.csr'

python3 firmware/m5_2_1_phase_a/tools/validate_csr_profile.py \
  --csr "$CSR" --device-id "$DEVICE_ID"

docker cp "$CSR" supa-step-ca-lab:/home/step/device.csr
docker cp firmware/m5_2_1_phase_a/tools/supa-device.tpl \
  supa-step-ca-lab:/home/step/supa-device.tpl

docker exec supa-step-ca-lab step ca provisioner update supa-poc \
  --x509-template=/home/step/supa-device.tpl \
  --ca-url=https://localhost:9000 \
  --root=/home/step/certs/root_ca.crt \
  --ca-config=/home/step/config/ca.json \
  --password-file=/home/step/secrets/password

# Reload the disposable CA configuration after changing its provisioner template.
docker kill --signal=SIGHUP supa-step-ca-lab

docker exec supa-step-ca-lab sh -c \
  "umask 077; step ca token '$DEVICE_ID' \
    --ca-url=https://localhost:9000 \
    --root=/home/step/certs/root_ca.crt \
    --provisioner=supa-poc \
    --san='urn:supa:device:$DEVICE_ID' \
    --cnf-file=/home/step/device.csr \
    --provisioner-password-file=/home/step/secrets/password \
    --not-after=15m \
    --output-file=/home/step/one-time.jwt"

docker exec supa-step-ca-lab sh -c \
  'TOKEN=$(cat /home/step/one-time.jwt); step ca sign \
    /home/step/device.csr /home/step/device.crt \
    --ca-url=https://localhost:9000 \
    --root=/home/step/certs/root_ca.crt \
    --token="$TOKEN" --not-after=24h \
    --provisioner-password-file=/home/step/secrets/password'

docker cp supa-step-ca-lab:/home/step/device.crt /secure-lab-path/device.crt
docker cp supa-step-ca-lab:/home/step/certs/intermediate_ca.crt /secure-lab-path/intermediate_ca.crt
docker cp supa-step-ca-lab:/home/step/certs/root_ca.crt /secure-lab-path/root_ca.crt
docker exec supa-step-ca-lab rm -f /home/step/one-time.jwt /home/step/device.csr /home/step/device.crt

python3 firmware/m5_2_1_phase_a/tools/validate_lab_certificate.py \
  --csr "$CSR" \
  --certificate /secure-lab-path/device.crt \
  --intermediate /secure-lab-path/intermediate_ca.crt \
  --root /secure-lab-path/root_ca.crt \
  --device-id "$DEVICE_ID"
```

The template update and signing commands apply only to the temporary `supa-step-ca-lab` container. The CA's private keys remain in its disposable temporary volume; only public CSR/certificate/CA certificates are copied out. Do not use production CA credentials, and do not commit CSR/certificate material or any CA state to the repository.

**Evidence boundary:** this is host-side preparation and automated validation only. No firmware-generated CSR has been captured from the ESP32, no certificate has been issued from such a CSR, and the firmware does not yet load or validate a certificate, trust anchor, or perform MQTT mTLS. The separate synthetic host-CSR step-ca experiment remains the only CA issuance actually demonstrated so far.


## Operator UTC bootstrap — software implementation

The Product Owner approved a temporary lab clock source: the operator laptop supplies UTC over the already authenticated BLE Security 2 session. This is a Lab-safe-only procedure and does not select the production time architecture.

- The host helper displays UTC and requires the operator to type `SYNC` after confirming NTP or equivalent synchronization.
- After the operator sees the firmware's UART `Wi-Fi connected` message and confirms it in the helper, the helper sends a fresh `v1:<10-digit-unix-seconds>` payload to the dedicated `lab-time` custom endpoint over the same Security 2 session. Firmware requires the Wi-Fi-connected event and the same protocomm session ID that submitted the Wi-Fi configuration.
- Firmware accepts it only after Wi-Fi configuration, only once per boot, and only in the bounded interval 2025-01-01 inclusive to 2035-01-01 exclusive. It calls `settimeofday()`, reads the value back, and returns `TIME_ACCEPTED` only when the result is within three seconds.
- The time value is volatile and is not stored in NVS/flash. Reboot requires a new authenticated provisioning session and a fresh timestamp.
- Host tests cover fixed-width encoding, integer-only input, and lower/upper time bounds. Static source tests assert the dedicated endpoint, once-per-boot guard, and non-persistent clock update.

**Security limitation:** Security 2 authenticates the client/PoP and protects the timestamp in transit; it does not prove that the laptop clock is accurate. The operator's `SYNC` confirmation is procedural, not cryptographic attestation. This endpoint is not production-approved. The firmware does not yet consume this clock in certificate validation; the host-side certificate validator still uses the host clock.

**Hardware evidence:** No physical BLE time exchange, NTP state verification, ESP32 clock readback, certificate validity check on-device, or reboot test has been performed. No flash, erase, or eFuse operation was performed.


## Lab-safe USB-UART transport adaptation

The development laptop has no Bluetooth adapter, so the Lab-safe POC transport is being adapted to the existing CP210x USB-UART cable. This is a lab-only substitution; production provisioning remains BLE Security 2 with per-device PoP. The firmware protocol uses bounded `SUPA1` frames with CRC32 for accidental-corruption detection (not authentication), a repeatable `PING` readiness handshake, RAM-only Wi-Fi storage, operator-confirmed volatile UTC, and public CSR output only. No private key leaves device RAM. The helper requires an explicit CSR output path outside the Git worktree.

No physical flash, erase, or eFuse operation is included. CI must validate both firmware profiles and the serial host tests before this transport adaptation is considered software-complete.
