# M5.2.1 Phase A — Isolated ESP32 and PKI Software POC

**Status:** software-only POC; not a production enrollment flow and not hardware-accepted.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc` (based on `origin/main`).

**Scope:** compile an ESP32 firmware skeleton for BLE Wi-Fi provisioning with ESP-IDF Security 2, local P-256 key/CSR creation, and test a disposable step-ca issuance path using a separate synthetic CSR.

## Boundaries and findings

- Firmware build target is the classic ESP32, compiled with **ESP-IDF 5.5.2** and `espressif/network_provisioning` 1.4.0. ESP-IDF 6.1.1 was not a successful build target for this implementation: the provisioning API/event symbols used here did not match. Do not report it as validated.
- The firmware fails closed when per-device Security 2 salt/verifier are absent from the `bootstrap` NVS namespace. No QR-label/PoP manufacturing or secure injection workflow is implemented.
- The Security 2 password is represented by the per-device SRP verifier and is not a native Security 1 PoP field. Any PoP shown to an operator must be unique and supplied through a controlled enrollment workflow; that workflow is not implemented here.
- After Wi-Fi provisioning, the firmware generates/reloads a P-256 private key and makes a CSR with a synthetic UUID subject. The key is stored as PEM in encrypted NVS; the CSR is only held in RAM, and only its SHA-256 digest is logged. No CSR retrieval endpoint, network submission, CA client, certificate installation, registry attachment, or MQTT client is implemented.
- Separately, a disposable step-ca 0.28.4 lab successfully issued a certificate for a host-generated synthetic P-256 CSR. The chain validated against the generated root and the certificate public-key digest matched the locally generated key. This was **not** an issuance from the ESP32 firmware CSR and does not demonstrate end-to-end enrollment.
- Android provisioning is not integrated. The reviewed Espressif Android `lib-2.4.4` source can log PoP values; do not integrate it until logging is safely disabled or fixed and reviewed.
- The M5.2.0 Mosquitto harness is independent and uses its own temporary OpenSSL CA. It does not consume this step-ca certificate or validate ESP32 TLS interoperability.
- No physical board, chip revision, BLE session, eFuse state, secure-boot behavior, encrypted-NVS runtime behavior, or flash-protection claim has been tested.

## Firmware build

From the repository root, with Docker available:

```bash
cd firmware/m5_2_1_phase_a
docker run --rm -u "$(id -u):$(id -g)" \
  -v "$PWD:/project" -w /project \
  espressif/idf:v5.5.2 idf.py build
```

The manifest pins the ESP-IDF and Network Provisioning component; `dependencies.lock` pins the resolved component graph. The build creates ignored local `build/`, `sdkconfig`, and `managed_components/` files. The build does not flash hardware or enroll a device.

### Security configuration warning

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

- Firmware compile: ESP-IDF 5.5.2, target `esp32`; compile result is software evidence only.
- CA software path: synthetic host CSR issued; root/intermediate chain and key match verified with OpenSSL.
- M5.2.0 broker harness: separate proof and separate CA; run independently using `bash infrastructure/mqtt/poc/run.sh` where Docker, OpenSSL, `mosquitto_pub`, and `mosquitto_sub` are installed.
- Android, backend enrollment/Registry integration, live MQTT device interoperability, Ruff/Django, and physical hardware acceptance are not demonstrated by these two software POCs.
- The firmware image is 0x100910 bytes, fitting the 0x200000-byte factory partition with 0xff6f0 bytes (50%) free. The 0x6ef0-byte bootloader leaves only 0x110 bytes (1%) margin to the ESP32 bootloader limit; treat this as a POC build warning and review before adding features.

## Next acceptance work

Before calling M5.2.1 complete, define and approve bootstrap/PoP handling and issuer authorization, make the device CSR and signed certificate available through a reviewed protected protocol, implement issuance intent/digest/idempotency and uncertain-outcome reconciliation (never blind retries), attach certificate metadata through M5.1 trusted services, and build Android provisioning only after PoP-safe logging is established. Then test on a recorded ESP32 board/chip revision, including BLE, eFuse/flash-encryption behavior, key persistence, certificate install, and MQTT TLS interoperability. Production CA custody, renewal, rotation, revocation, active-session policy, and authorization remain out of scope.
