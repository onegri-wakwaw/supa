# SUPA M5.2.1 A3 — Enrollment Approval Gate

**Tanggal review:** 2026-12-10, 17:00–17:35 WIB (host local time)  
**Repository:** `onegri-wakwaw/supa`  
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`  
**HEAD:** `64309cb78e5725ac474ca699da950ebaad9458a2`  
**Status:** **`AWAITING_EXPLICIT_ENROLLMENT_APPROVAL`** (R1/R3 software blockers now implemented; see update below)  
**Sifat review:** read-only. Tidak ada authorization, issuance intent, CSR submission, certificate issuance, MQTT mTLS session, perubahan Registry/firmware/konfigurasi/firewall, commit, push, atau staging yang dilakukan.

> **Status ini bukan izin enrollment.** Ini adalah paket parameter yang siap diperiksa Product Owner. Eksekusi hanya boleh dimulai setelah persetujuan eksplisit tercatat.

> **Implementation update (2026-12-10):** R1 and R3 are now closed in the isolated
> software POC. Activation requires a `BOUND` issuance intent and re-validates the
> pinned chain/profile/CSR binding; the broker plugin disconnects revoked or
> expired sessions on a one-second tick and fails closed on a stale cache. See
> [R1/R3 POC blocker closure](m5-2-1-a3-r1-r3-poc-closure.md). The physical flow
> must now activate the issued credential and run `physical.sh watch`; the
> pre-activation `pending` bind path described later in this document is
> superseded. Physical enrollment still requires separate explicit approval.

---

## 1. Verdict

Tidak ada parameter teknis A3 yang belum dapat ditentukan. Seluruh nilai final untuk satu sesi enrollment fisik A3 sudah terkunci di §11.

R1 (aktivasi credential) dan R3 (revocation propagation + forced disconnect) kini **closed** di software POC; lihat [R1/R3 closure](m5-2-1-a3-r1-r3-poc-closure.md). Batas POC yang masih perlu diterima Product Owner:

1. **Renewal/rotation otomatis belum diimplementasikan.** Sertifikat 23 jam; untuk sesi A3 satu kali ini tidak diperlukan renewal.
2. **UUID perangkat di-assert host, bukan hardware-attested** (R5). Bukti identitas bersandar pada probe log + Registry.
3. **CRL/OCSP hot reload dan publisher Registry-to-broker produksi belum ada.** POC memakai renderer ACTIVE + `physical.sh watch` + plugin tick dengan cache 60 detik yang fail closed. Batas propagasi terukur ~7 detik pada konfigurasi default; ini bukti software POC, bukan hasil timing sesi fisik ESP32.

Bila Product Owner tidak dapat menerima batas R2/R5 atau menghendaki CRL/OCSP produksi sebagai prasyarat, status menjadi **`BLOCKED`** sampai gap ditutup.

---

## 2. Identitas target (diverifikasi ulang dari Registry)

Query read-only dengan `supa_runtime`, `row_security=on`, `BEGIN READ ONLY`, tenant context `e47c98ed-266c-42de-9297-9c2cd8bd40d0`.

| Item | Nilai terverifikasi | Catatan |
|---|---|---|
| Tenant UUID | `e47c98ed-266c-42de-9297-9c2cd8bd40d0` | slug `supa-a3-lab`, name `SUPA A3 Lab`, status `active` |
| Device UUID | `314156cb-d762-4289-9f69-067a38118c19` | cocok dengan target yang diminta |
| Device label | `SUPA-A3-ESP32-PHYSICAL-01` | `device_identifier`, unik |
| Device type/model | `ESP32` / `ESP32-WROOM-32U` | manufacturer `Espressif` |
| Lifecycle | `pending_registration` | termasuk `ENROLLMENT_ELIGIBLE_LIFECYCLE_STATUSES` |
| Assignment | `ee99af48-9352-460f-9425-761df80beb8e` | status `active`, assigned `2026-12-09 08:44:33Z`, `released_at = NULL` |
| Authorizations (device ini) | 3 | semuanya expired, `consumed_at = NULL` |
| Issuance intents | 0 | belum ada |
| Credentials | 0 | belum ada |
| `firmware_version` / `metadata` / `serial_number` | `NULL` / `{}` / `""` | belum diisi; bukan blocker sesi, tetapi gap bukti |
| Peer negative-test device | `e98834a1-88b5-4f2a-a2c6-499f4a1c33aa` | `SUPA-A3-ESP32-PEER-DENY-TEST-01`, tenant lab, `pending_registration` |
| Other-tenant negative test | `01417050-8af5-4036-805f-2880a4997e5b` | `supa-a3-isolation-test`, status `active` |

Authorization lama yang **tidak boleh dipakai ulang** (device ini):

- `01007a7b-c0a0-4d3a-bb27-8576ae771bf4` — expired `2026-12-09 09:05:51Z`
- `57fe112c-860e-4194-b4ba-14424d934338` — expired `2026-12-09 09:11:29Z`
- `8d816e4f-3f4f-44c1-a027-271915c90a30` — expired `2026-12-09 09:33:47Z`

Dua authorization expired lainnya di tenant yang sama milik `SUPA-A3-ESP32-PEER-DENY-TEST-01` (tidak relevan untuk enrollment ini).

**Catatan identitas hardware:** firmware tidak menyimpan UUID perangkat. Host mengirim frame `DEVICE|<uuid>` dan firmware memakai UUID itu untuk CN/URI SAN serta MQTT client identity. Bukti probe fisik (`SUPA1|DEVICE_ID_ACCEPTED`) mengikat UUID ke board melalui satu invokasi probe yang tercatat + registry, bukan melalui attestation hardware. Lihat risiko R5.

---

## 3. Certificate profile final

Sumber: `backend/platform_core/devices/enrollment.py` (`PROFILE_VERSION`, `validate_device_csr`, `validate_issued_certificate_profile`), `backend/platform_core/devices/step_ca.py`, `infrastructure/pki/step-ca/poc/leaf.tpl`, `ca.json`.

| Parameter | Nilai final |
|---|---|
| Profile version | `supa-device-v1` |
| Subject | tepat satu RDN: `CN=314156cb-d762-4289-9f69-067a38118c19` |
| SAN | tepat satu URI: `urn:supa:device:314156cb-d762-4289-9f69-067a38118c19` |
| SAN lain (DNS/IP/email) | **tidak ada** |
| Public key | ECDSA P-256 / `secp256r1` |
| CSR signature | ECDSA with SHA-256 |
| Leaf signature | ECDSA with SHA-256 |
| KeyUsage | `digitalSignature` saja |
| ExtendedKeyUsage | `clientAuth` saja |
| BasicConstraints | `CA:FALSE` (non-CA, tanpa path length) |
| Chain | leaf → intermediate → root; maksimum 3 CA certificate (batas backend + firmware) |
| Issuer | `O=SUPA M5.2.1 A3 Isolated POC, CN=SUPA M5.2.1 A3 Isolated POC Intermediate CA` |
| Trust root | step-ca POC root, SHA-256 `D7:89:CB:7C:AC:6D:26:19:F0:16:A3:74:55:57:B3:B1:CE:7F:F3:24:32:D6:A3:21:CE:4D:4B:E3:87:DB:7B:B9` |
| Intermediate fingerprint | `E2:9E:58:FD:03:25:EF:7C:18:EC:B9:F4:43:D1:EF:00:E7:2C:3A:0D:B0:1D:B3:DC:95:98:73:EE:61:DA:D7:5D` |
| CSR size limit | 16 KiB |
| CSR extensions | hanya satu SAN extension; tidak ada extension lain |
| Proof of possession | wajib valid |

Backend memvalidasi ulang **public key leaf == public key CSR**, sehingga sertifikat yang diterbitkan untuk CSR lain tidak dapat di-bind.

---

## 4. Masa berlaku dan renewal policy

| Parameter | Nilai |
|---|---|
| Lifetime yang diminta ke step-ca | **`23h`** (`notAfter: "23h"`) |
| Alasan | step-ca mem-backdate `notBefore` ±1 menit; 23 jam menjaga lifetime total ≤24 jam |
| Batas validasi firmware | `max_validity = 24 hours` (`firmware/m5_2_1_phase_a/tools/validate_lab_certificate.py`) |
| Batas validasi backend | `PROFILE_VALIDITY = 24 hours` (`enrollment.py`) |
| Renewal otomatis | **tidak ada** |
| Renewal window / overlap | **belum didefinisikan** |
| Worker/timer renewal | **tidak ada** |
| Mekanisme yang tersedia | enrollment manual baru + CSR baru + authorization baru |

**R4 ditutup pada branch security remediation:** backend kini menolak leaf certificate dengan lifetime >24 jam, dan `StepCaConfig` menolak konfigurasi issuer >23 jam. Default `SUPA_STEP_CA_CERTIFICATE_LIFETIME=23h` tetap dipakai untuk memberi margin atas backdating `notBefore` step-ca. Jangan menaikkannya.

**Kebijakan arsitektur** (`docs/architecture/device-provisioning.md`) mewajibkan renew sebelum expiry melalui flow terautentikasi, verifikasi sertifikat baru sebelum switch, revoke kredensial lama setelah rotasi, dan larangan memperpanjang kredensial expired secara diam-diam. Semua itu **belum diimplementasikan**; ini gap produksi, bukan blocker sesi A3 satu kali.

---

## 5. Device-to-tenant binding

- Sumber otoritas: `DeviceAssignment` aktif + `device_row_scope`/`tenant_database_scope` + RLS. Assignment aktif unik per device (`uq_device_active_assignment`).
- Authorization menyimpan `tenant`, `device`, `assignment` secara eksplisit; token memuat `tenant_id + authorization_id + 32-byte secret`.
- Saat submit CSR, server **menurunkan** tenant/device dari token dan authorization, bukan dari input klien, lalu memanggil `_current_enrollment_scope(...)` untuk mengunci device + assignment exact.
- Eligibility dicek di tiga boundary: pembuatan authorization, submit CSR, dan binding credential. Lifecycle yang diizinkan: `pending_registration`, `provisioning`, `active`.
- Device yang di-suspend/revoke/retire tidak dapat memperoleh authorization baru.
- RLS diverifikasi: tanpa tenant context, `deviceassignment = 0`; dengan tenant lab, `deviceassignment = 2`; role `supa_runtime`, `rolsuper=false`, `rolbypassrls=false`.

Tidak ada jalur yang mengizinkan device memilih tenant lain: tenant tidak pernah diambil dari payload MQTT/CSR.

---

## 6. MQTT client identity dan ACL/topic scope

### 6.1 Broker dan autentikasi

Konfigurasi aktif (`~/.local/state/supa/mqtt-a3-physical/broker/mosquitto.conf`):

```
allow_anonymous false
plugin /mosquitto/poc/registry_cert_binding.so
plugin_opt_map_file /mosquitto/poc/cert_bindings
global_plugin /usr/lib/mosquitto_acl_file.so
plugin_opt_acl_file /mosquitto/poc/aclfile
listener 18883
protocol mqtt
cafile /mosquitto/poc/step-ca-root.crt
certfile /mosquitto/poc/server.crt
keyfile /mosquitto/poc/server.key
require_certificate true
tls_version tlsv1.2
```

Alur identitas:

1. ESP32 menyelesaikan TLS mutual dengan sertifikat leaf-nya. Firmware mengirim CONNECT **tanpa username/password** (flags `0x02`, clean session).
2. Plugin `registry_cert_binding` menghitung SHA-256 fingerprint sertifikat klien.
3. Fingerprint dicocokkan ke map `fingerprint → device_uuid`. Bila tidak ada, koneksi ditolak (`MOSQ_ERR_AUTH`).
4. Plugin memanggil `mosquitto_set_username(client, device_id)`, sehingga username yang dipakai ACL selalu UUID dari Registry. Username yang dikirim klien (bila ada) tidak otoritatif.
5. ACL file dievaluasi berdasarkan username hasil binding.

### 6.2 Topic scope (least privilege)

| Arah | Topic |
|---|---|
| write | `platform/<tenant_id>/devices/<device_id>/telemetry` |
| write | `platform/<tenant_id>/devices/<device_id>/heartbeat` |
| write | `platform/<tenant_id>/devices/<device_id>/status` |
| read | `platform/<tenant_id>/devices/<device_id>/command` |
| read | `platform/<tenant_id>/devices/<device_id>/configuration` |
| write | `platform/<tenant_id>/devices/<device_id>/command_ack` |

Tidak ada wildcard, tidak ada akses lintas device/tenant. Firmware juga menguji topic lintas device dan lintas tenant sebagai negative test.

### 6.3 State broker saat ini

- `aclfile` = **0 byte**, `cert_bindings` = **0 byte**, mode `0600` → **deny-all** sampai bind.
- `endpoint.txt` → `status=prepared-awaiting-device-binding`.
- Listener `192.168.1.8:18883`, TLS verify OK, `CN=mqtt-poc.home.arpa`, SAN hanya `DNS:mqtt-poc.home.arpa`.
- Broker server cert SHA-256 `B9:35:DB:C8:D0:6B:66:B3:3C:1A:86:1D:49:6F:93:F0:B0:6D:27:C6:C8:6B:1F:56:C6:D2:29:75:34:A3:9B:20`; CA SHA-256 `A2:91:FD:BC:C2:70:0A:DB:C8:79:8A:2E:83:13:59:F2:42:FB:DD:16:09:D8:0F:43:A3:9A:AB:F1:27:7C:99:D7`. Berlaku `2026-12-09 01:40:35Z`–`2027-01-08 01:40:35Z`.

### 6.4 Jalur ACL

`render_live_registry_acl.py` dan
`render_mqtt_device_acl`/`render_mqtt_device_certificate_bindings` kini sama-sama
hanya memakai credential `active` yang valid, device aktif, dan assignment aktif.
`physical.sh bind` memakai jalur ACTIVE tersebut; credential harus diaktivasi lebih
dulu melalui `activate_device_credential` (R1). Jalur PENDING pre-activation sudah
dihapus dari alur produksi POC.

---

## 7. Revocation dan active-session termination

### 7.1 Yang sudah ada

- `revoke_device_credential(...)`: set `status=revoked`, `revoked_at`, audit `device.credential.revoked`; jika device `active` dan tidak ada credential `active` lain yang valid, device di-suspend + audit `device.suspended`.
- `transition_device_lifecycle(revoke|retire)`: mencabut semua credential `pending`/`active` dan mencatat audit.
- Jalur intent: `process_issuance_intent` memiliki mode revoke/reconcile; step-ca passive revoke hanya menghasilkan `CONFIRMED` bila respons otoritatif; outcome ambigu tetap `UNKNOWN`/quarantine, tidak di-retry buta.
- POC MQTT (synthetic) membuktikan: revoke credential di Registry → render ulang ACL/binding → `SIGHUP` → binding hilang dan subscription yang sudah terbentuk tidak lagi diizinkan.

### 7.2 Batas POC yang tersisa

- Broker fisik **tidak memuat CRL/OCSP** (`cafile` hanya trust anchor). Revocation
  efektif karena fingerprint dihapus dari binding map dan sesi diputus oleh plugin;
  bukan karena CRL.
- `physical.sh watch` adalah loop POC, bukan worker/outbox publisher produksi.
  Watch merender ulang tiap 5 detik dan mengirim `SIGHUP`; plugin tick 1 detik
  memutus sesi revoked/expired. Cache authorization kedaluwarsa setelah 60 detik
  dan fail closed bila watch/Registry gagal.
- Maximum revocation propagation time terukur di software POC (~7 detik default;
  ~1.2 detik dari reload ke disconnect), tetapi belum diukur pada sesi fisik ESP32.
- Aktivasi credential tersedia melalui API/command dan terikat pada issuance intent
  `BOUND` (R1).

### 7.3 Rencana rollback/revocation untuk sesi A3

1. Bila sertifikat sudah terbit tetapi belum dipakai: revoke credential melalui `POST /api/v1/devices/{device_id}/credentials/{credential_id}/revoke/` (setelah approval), lalu reconcile intent bila perlu.
2. Bila broker sudah di-bind: revoke credential; `physical.sh watch` (atau `sync`) merender ulang ACL/binding dan mengirim `SIGHUP`; plugin memutus sesi lama; verifikasi map kosong; lalu `physical.sh stop`.
3. Bila hasil issuance `UNKNOWN`: **jangan** submit ulang dengan key baru. Jalankan `process_device_issuance` pada intent yang sama untuk reconcile; revoke hanya dengan referensi sertifikat yang otoritatif.
4. Bila private key RAM hilang (timeout 180 detik): anggap sertifikat tidak dapat dipakai; revoke credential exact tersebut; mulai sesi baru dengan CSR baru. Jangan memakai ulang sertifikat lama.

---

## 8. Enrollment authorization: API/workflow

### 8.1 Endpoint

```
POST /api/v1/platform/tenants/{tenant_id}/devices/{device_id}/enrollment-authorizations/
```

- View: `EnrollmentAuthorizationView` (`backend/platform_core/devices/enrollment_api.py`)
- Permission: `IsAuthenticated` + `IsPlatformAdmin` (lab user adalah Django superuser aktif)
- Authentication: Django session + CSRF (bukan bearer token)
- Body: `{}` (tanpa field)
- Header wajib: `Idempotency-Key` (non-empty, ≤160 karakter, unik per grant)
- Header opsional: `X-Correlation-ID` (UUID)
- Response `201`:
  - `authorization_id` (UUID)
  - `enrollment_token` (ditampilkan **sekali**)
  - `expires_at`
- Response header: `Cache-Control: no-store`, `Pragma: no-cache`

### 8.2 Prasyarat

1. Tenant `active`.
2. Device punya **exact active assignment** ke tenant tersebut.
3. Lifecycle device ∈ {`pending_registration`, `provisioning`, `active`}.
4. Actor adalah Platform Admin.
5. `Idempotency-Key` belum pernah dipakai; reuse ditolak karena token tidak dapat dipulihkan.

### 8.3 Token

- Format: `supa1.` + base64url(`tenant_id[16] || authorization_id[16] || secret[32]`), total payload 64 byte.
- Disimpan hanya sebagai hash (`token_hash`); token plaintext tidak pernah Persist.
- TTL **15 menit**.
- Single-use: submit pertama mengisi `consumed_at`. Replay hanya diizinkan untuk kombinasi authorization + idempotency key + CSR yang identik.
- Retrieval chain juga menolak bila authorization sudah expired.

### 8.4 Helper yang tersedia

`infrastructure/a3-lab/authorize-device.py`:

- Login HTTPS dengan email + password hidden TTY.
- Mengambil `csrftoken`, login ke `/app/login/`, memastikan sesi `sessionid`.
- POST ke endpoint di atas dengan `Idempotency-Key: a3-auth-<uuid4>`.
- Mencetak token sekali; menolak redirect keluar origin dan response >16 KiB.
- Tidak menulis token ke disk/env/argv.

**Tidak dijalankan dalam review ini.**

---

## 9. Issuance worker

### 9.1 Perintah

```bash
bash infrastructure/a3-lab/process-intent.sh <tenant-uuid> <intent-uuid>
```

Script memanggil:

```bash
python manage.py process_device_issuance --tenant-id <tenant-uuid> --intent-id <intent-uuid>
```

### 9.2 Environment variable

| Variable | Default di `start-api.sh` / `process-intent.sh` | Wajib |
|---|---|---|
| `DJANGO_DB_ENGINE` | `django.db.backends.postgresql` (di-set script) | ya |
| `POSTGRES_DB` | `supa` | ya |
| `POSTGRES_HOST` | `127.0.0.1` | ya |
| `POSTGRES_PORT` | `5432` | ya |
| `POSTGRES_APP_USER` | `supa_runtime` | ya |
| `POSTGRES_APP_PASSWORD` | dari `.env` | ya |
| `SUPA_STEP_CA_URL` | `https://localhost:19443` | ya |
| `SUPA_STEP_CA_ROOT_CERTIFICATE` | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` | ya |
| `SUPA_STEP_CA_PROVISIONER` | `admin` | ya |
| `SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE` | `.../state/secrets/provisioner-password` | ya |
| `SUPA_STEP_CA_JOURNAL` | `$A3_LAB_STATE_DIR/step-ca-journal.sqlite3` | ya |
| `SUPA_STEP_CA_CLI_COMMAND` | `step` | tidak |
| `SUPA_STEP_CA_SHARED_DIR` | tidak di-set | tidak |
| `SUPA_STEP_CA_TIMEOUT_SECONDS` | `20` | tidak |
| `SUPA_STEP_CA_CERTIFICATE_LIFETIME` | `23h` | tidak (harus dikunci `23h`) |

### 9.3 Prasyarat yang diverifikasi

- `step` CLI `0.30.2` tersedia (`/home/carone/.local/bin/step`).
- step-ca sehat via host URL: `step ca health --ca-url https://localhost:19443 --root ...` → `ok`.
- Port mapping `127.0.0.1:19443 → 9000/tcp`.
- Root dan provisioner password file ada (`0600`).
- DB role non-owner, `NOSUPERUSER`, `NOBYPASSRLS`, `row_security=on`.
- Tidak ada worker/timer otomatis; worker dijalankan operator per intent.

### 9.4 Efek

1. Claim intent (`ready` → `submitting`) dengan referensi durable.
2. `StepCaIssuer.issue(...)` membuat one-use token dan POST ke `/1.0/sign` dengan `notAfter=23h`.
3. Chain diverifikasi terhadap root yang dipin; profile + key binding divalidasi.
4. `_bind_issued_intent(...)` memanggil `attach_device_credential(...)` dan menyimpan credential **`pending`**.
5. Intent menjadi `BOUND`; error/ambiguous tidak di-retry buta.

### 9.5 Journal

- Path default `~/.local/state/supa/a3-lab/step-ca-journal.sqlite3`; direktori ada (`0700`), file **belum ada**.
- File/tabel dibuat saat issuance pertama. Ketiadaan file berarti belum ada issuance, bukan kegagalan.
- Journal step-ca internal (Badger) terpisah di `infrastructure/pki/step-ca/poc/state/db/`.
- Recovery live belum terbukti; bukti saat ini source + test (`test_step_ca.py`).

---

## 10. Verifikasi setelah penerbitan

### 10.1 Validasi otomatis oleh helper

`send_a3_live_session.py` memanggil `validate_lab_certificate_chain(...)` yang memeriksa:

- chain 1–3 CA certificate dan berakhir di self-signed root;
- signature tiap level dan kecocokan issuer/subject;
- BasicConstraints + KeyUsage CA;
- path-length;
- leaf non-CA, CN = UUID, tepat satu URI SAN;
- public key leaf == public key CSR;
- EKU `clientAuth`, KU `digitalSignature`;
- validity ≤24 jam dan currently valid.

Helper juga membandingkan fingerprint root chain dengan root yang dipin, lalu mencetak `Issued chain, device identity, CSR key binding, and client profile validated.`

### 10.2 Perintah verifikasi manual (read-only, setelah issuance)

```bash
# Ganti path dengan output helper
LEAF=/secure/lab/a3-public-material/device-leaf.pem
CHAIN=/secure/lab/a3-public-material/device-chain.pem
ROOT=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt

openssl verify -CAfile "$ROOT" -untrusted "$CHAIN" "$LEAF"
openssl x509 -in "$LEAF" -noout -subject -issuer -dates \
  -fingerprint -sha256 -ext subjectAltName,keyUsage,extendedKeyUsage,basicConstraints
openssl x509 -in "$LEAF" -noout -checkend 0
```

Yang harus terlihat:

- `verify: OK`;
- `subject=CN=314156cb-d762-4289-9f69-067a38118c19`;
- SAN hanya `URI:urn:supa:device:314156cb-d762-4289-9f69-067a38118c19`;
- `TLS Web Client Authentication`, `Digital Signature`;
- `CA:FALSE`;
- `notAfter - notBefore` ≤ 24 jam;
- fingerprint SHA-256 sama dengan `DeviceCredential.certificate_fingerprint` dan baris binding broker.

### 10.3 Verifikasi Registry dan broker

```bash
# Registry (read-only)
SELECT id, status, certificate_fingerprint, valid_from, expires_at
FROM platform_core_devicecredential
WHERE device_id = '314156cb-d762-4289-9f69-067a38118c19';

# Broker binding setelah physical.sh bind (mode 0600, jangan cetak isi ke log publik)
wc -l "$HOME/.local/state/supa/mqtt-a3-physical/broker/cert_bindings"
grep -c "^$(openssl x509 -in "$LEAF" -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':' | tr 'A-F' 'a-f') " \
  "$HOME/.local/state/supa/mqtt-a3-physical/broker/cert_bindings"

# Broker TLS server (arah sebaliknya)
openssl s_client -connect 192.168.1.8:18883 -servername mqtt-poc.home.arpa \
  -CAfile "$HOME/.local/state/supa/mqtt-a3-physical/broker/server-ca.crt" \
  -verify_return_error </dev/null
```

### 10.4 Status yang diharapkan dari firmware

`SUPA1|CERT_VALIDATED`, `MQTT_CONNECTED`, `MQTT_OWN_SUB_OK`, `MQTT_CROSS_DEVICE_SUB_DENIED`, `MQTT_CROSS_TENANT_SUB_DENIED`, `MQTT_OWN_PUB_OK`, `MQTT_CROSS_DEVICE_PUB_DENIED`, `MQTT_CROSS_TENANT_PUB_DENIED`, `MQTT_TEST_OK`.

---

## 11. Parameter final yang diusulkan (approval table)

| # | Parameter | Nilai final |
|---|---|---|
| 1 | Tenant | `e47c98ed-266c-42de-9297-9c2cd8bd40d0` (`supa-a3-lab`) |
| 2 | Device | `314156cb-d762-4289-9f69-067a38118c19` (`SUPA-A3-ESP32-PHYSICAL-01`) |
| 3 | Assignment | `ee99af48-9352-460f-9425-761df80beb8e` |
| 4 | Certificate profile | `supa-device-v1` |
| 5 | Subject CN | device UUID |
| 6 | SAN | satu URI `urn:supa:device:<device-uuid>` |
| 7 | Key/signature | ECDSA P-256 / ECDSA-SHA256 |
| 8 | KU / EKU / CA | `digitalSignature` / `clientAuth` / `CA:FALSE` |
| 9 | Chain | leaf + intermediate + root (≤3 CA cert) |
| 10 | Lifetime | `23h` |
| 11 | Authorization TTL | 15 menit, single-use |
| 12 | Issuance model | operator-driven `process_device_issuance`; tanpa worker/timer |
| 13 | Credential status setelah bind | `active` (wajib aktivasi intent-bound) |
| 14 | Broker host/port | `192.168.1.8:18883` (IP literal di firmware) |
| 15 | Broker SNI/SAN | `mqtt-poc.home.arpa` |
| 16 | Broker client trust | step-ca root `D7:89:…:7B:B9` |
| 17 | Broker server trust | server CA `A2:91:…:99:D7` |
| 18 | MQTT identity | fingerprint sertifikat → device UUID (plugin), bukan username klien |
| 19 | ACL | 6 topic own-device; tanpa wildcard |
| 20 | Revocation | `physical.sh watch` render ACTIVE + `SIGHUP`; plugin tick 1s + forced disconnect; cache TTL 60s fail closed; tanpa CRL/OCSP |
| 21 | Renewal | tidak ada; sesi satu kali |
| 22 | Firewall | 3 rule `DOCKER-USER` sudah terverifikasi live; tidak diubah |

---

## 12. Risiko dan gap

Severity: **P1** = blocker produksi / perlu keputusan PO; **P2** = batas POC yang harus diterima; **P3** = operasional/observability.

| ID | Sev | Temuan | Bukti | Dampak | Keputusan yang diminta |
|---|---|---|---|---|---|
| R1 | P1 | ~~Tidak ada jalur API/command untuk aktivasi~~ | **Resolved in POC:** `activate_issued_device_credential`, API activate route, management command; intent-bound + chain/profile/CSR revalidation + tests | Credential ACTIVE dapat dicapai melalui jalur terkontrol; bukan bypass | Lihat closure R1/R3 |
| R2 | P1 | Renewal/rotation otomatis tidak ada | `device-provisioning.md` mewajibkan; tidak ada worker/timer; lifetime 23h | Operasi berkelanjutan akan expired setiap hari | Nyatakan A3 hanya sesi satu kali; renewal di luar scope |
| R3 | P1 | ~~Revocation propagation tidak otomatis; tanpa forced disconnect~~ | **Resolved in POC:** plugin tick 1s + `physical.sh watch` 5s + cache TTL 60s fail closed; harness 22 checks | Sesi aktif diputus ~1.2s setelah reload (~7s dari revocation dengan watch); cache stale fail closed | Lihat closure R1/R3; CRL/OCSP produksi tetap open |
| R4 | P2 | Backend `PROFILE_VALIDITY=90d` vs firmware 24h vs requested 23h | `enrollment.py:46`, `validate_lab_certificate.py:62`, `step_ca.py:65` | Konfigurasi lifetime >24h akan lolos backend tetapi ditolak firmware setelah issuance | Kunci `SUPA_STEP_CA_CERTIFICATE_LIFETIME=23h`; jangan ubah |
| R5 | P2 | UUID perangkat di-assert host, bukan hardware-attested | Frame `DEVICE|uuid`; firmware memakai `s_device_id`; probe log tidak meng-echo UUID | Bukti identitas bersandar pada satu invokasi + registry | Terima untuk POC, atau tambah UUID echo/attestation |
| R6 | P2 | Firewall unit `Requires=docker.service` tanpa `PartOf=docker.service` | `supa-a3-broker-firewall.service` | Restart Docker dapat menghentikan unit dan menghapus rule tanpa re-apply otomatis | Jangan restart Docker selama sesi; perbaiki unit di perubahan terpisah |
| R7 | P2 | step-ca/plugin/broker adalah POC, bukan produksi | README step-ca & MQTT POC | Tidak ada jaminan custody/HA/CRL | Terima sebagai lab-only |
| R8 | P2 | Journal live belum ada | File `step-ca-journal.sqlite3` tidak ada | Recovery live belum terbukti; hanya source/test | Jangan klaim recovery live sampai issuance pertama |
| R9 | P3 | Resolver LAN menjawab NXDOMAIN untuk AAAA | `dig @192.168.1.1 ... AAAA` → NXDOMAIN | Resolusi hostname laptop rapuh terhadap query AAAA | Tidak mengubah `broker_host` (tetap IP literal) |
| R10 | P3 | Firewall allow rule terikat `wlan0`, `192.168.1.0/24`, `192.168.1.8:18883` | Live rules (user-supplied) | Pindah subnet/VLAN/AP isolation/DHCP IP → sesi gagal | Pastikan topologi lab tidak berubah selama sesi |
| R11 | P3 | `physical.sh bind` one-shot; state dir menolak bind kedua | Script menolak `cert_bindings` non-empty | Tidak bisa mengulang bind tanpa state baru | Siapkan state dir baru untuk sesi ulang |
| R12 | P3 | Registry `firmware_version`/metadata kosong | Query device | Bukti versi firmware tidak terikat di Registry | Isi setelah sesi (mutasi terpisah) |
| R13 | P3 | Timing 15 menit sangat ketat | Authorization 15 menit; poll 120 s; firmware 180 s | Authorization dapat expired sebelum chain diambil | Siapkan 3 terminal; urutan eksekusi §13 |

---

## 13. Langkah eksekusi setelah approval (belum dijalankan)

1. **Catat approval** Product Owner: setujui §11, terima R2/R5, dan catat bahwa R1/R3 sudah closed di POC (atau ubah status menjadi `BLOCKED` bila CRL/OCSP produksi diwajibkan).
2. **Preflight read-only** ulang: API schema 200, step-ca `ok`, broker listener, DB role, DNS A/PTR, firewall unit. Jangan restart apa pun.
3. **Siapkan state broker**: pastikan `aclfile`/`cert_bindings` kosong dan `endpoint.txt` `prepared-awaiting-device-binding`.
4. **Buat authorization** (mutasi, hanya setelah approval):
   ```bash
   python infrastructure/a3-lab/authorize-device.py \
     --api-base-url https://supa-api.home.arpa:8443 \
     --api-ca-file "$HOME/.local/state/supa/a3-lab/api-root.crt" \
     --tenant-id e47c98ed-266c-42de-9297-9c2cd8bd40d0 \
     --device-id 314156cb-d762-4289-9f69-067a38118c19
   ```
5. **Jalankan helper** di terminal 1 (CSR dari ESP32; token dimasukkan hidden prompt):
   ```bash
   python firmware/m5_2_1_phase_a/tools/send_a3_live_session.py \
     --port <serial-port> \
     --device-id 314156cb-d762-4289-9f69-067a38118c19 \
     --root infrastructure/pki/step-ca/poc/state/certs/root_ca.crt \
     --broker-ca "$HOME/.local/state/supa/mqtt-a3-physical/broker/server-ca.crt" \
     --broker-host 192.168.1.8 \
     --broker-port 18883 \
     --broker-server-name mqtt-poc.home.arpa \
     --tenant-id e47c98ed-266c-42de-9297-9c2cd8bd40d0 \
     --peer-device-id e98834a1-88b5-4f2a-a2c6-499f4a1c33aa \
     --other-tenant-id 01417050-8af5-4036-805f-2880a4997e5b \
     --api-base-url https://supa-api.home.arpa:8443 \
     --api-ca-file "$HOME/.local/state/supa/a3-lab/api-root.crt" \
     --csr-output /secure/lab/a3-device.csr.pem \
     --public-material-dir /secure/lab/a3-public-material \
     --wait-for-broker
   ```
   `--peer-device-id` = `SUPA-A3-ESP32-PEER-DENY-TEST-01` (device lain di tenant lab).
   `--other-tenant-id` = tenant aktif `supa-a3-isolation-test`. Keduanya hanya dipakai sebagai topic negative test dan tidak menerima kredensial.
6. **Proses intent** di terminal 2 saat helper mencetak `Durable issuance intent: <uuid>`:
   ```bash
   bash infrastructure/a3-lab/process-intent.sh \
     e47c98ed-266c-42de-9297-9c2cd8bd40d0 <intent-uuid>
   ```
7. **Aktifkan credential** yang terikat pada intent tersebut (bukan bypass; chain/profile/CSR divalidasi ulang):
   ```bash
   export SUPA_STEP_CA_ROOT_CERTIFICATE=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt
   python backend/manage.py activate_device_credential \
     --tenant-id e47c98ed-266c-42de-9297-9c2cd8bd40d0 \
     --intent-id <intent-uuid> \
     --device-id 314156cb-d762-4289-9f69-067a38118c19
   ```
8. **Bind broker** di terminal 3:
   ```bash
   export MQTT_POC_DEVICE_CERT=/secure/lab/a3-public-material/device-leaf.pem
   export MQTT_POC_DEVICE_CHAIN=/secure/lab/a3-public-material/device-chain.pem
   export MQTT_POC_DEVICE_ID=314156cb-d762-4289-9f69-067a38118c19
   export MQTT_POC_TENANT_ID=e47c98ed-266c-42de-9297-9c2cd8bd40d0
   export MQTT_POC_BIND_ADDRESS=192.168.1.8
   export MQTT_POC_SERVER_NAME=mqtt-poc.home.arpa
   export MQTT_POC_STEP_CA_ROOT=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt
   bash infrastructure/mqtt/poc/physical.sh bind
   ```
9. **Jalankan authorization watch** di terminal 4:
   ```bash
   bash infrastructure/mqtt/poc/physical.sh watch
   ```
   Watch merender ulang authorization ACTIVE tiap 5 detik; plugin memutus sesi revoked/expired dalam ~1 detik setelah reload. Bila watch/Registry gagal, cache 60 detik fail closed.
10. **Kembali ke helper**, tekan Enter; firmware melakukan mTLS + positive/negative topic tests.
11. **Tangkap bukti**: status firmware, fingerprint, ACL/binding snapshot (tanpa isi sensitif), log broker tersanitasi, timestamp.
12. **Teardown/revocation** sesuai hasil (§7.3).

> Semua langkah 4–10 adalah mutasi dan **belum** dijalankan. Jangan mengeksekusi tanpa approval.

---

## 14. Acceptance criteria

| Kriteria | PASS |
|---|---|
| Authorization | dibuat untuk exact tenant/device, token dipakai <15 menit |
| CSR | fresh dari ESP32; CN/URI SAN tepat; signature valid |
| Issuance | satu intent durable; status `BOUND`; tidak ada retry buta |
| Certificate | profil §3 terpenuhi; chain valid ke root `D7:89:…`; lifetime ≤24 jam |
| Registry | credential `active` setelah aktivasi intent-bound; fingerprint = leaf; 0 duplicate |
| Broker bind | `cert_bindings` berisi tepat 1 baris fingerprint→UUID; ACL 6 topic |
| mTLS | ESP32 connect sukses; tanpa cert / cert salah ditolak |
| ACL | own pub/sub sukses; cross-device & cross-tenant ditolak |
| Evidence | status `SUPA1|MQTT_TEST_OK` + log tersanitasi |
| Cleanup | broker stop; state/evidence dipertahankan; tidak ada secret tersimpan |

---

## 15. Yang tidak dilakukan dalam review ini

- Tidak membuat enrollment authorization.
- Tidak membuat issuance intent.
- Tidak mengirim CSR.
- Tidak menerbitkan sertifikat.
- Tidak menjalankan MQTT mTLS dari ESP32.
- Tidak mengubah Registry, firmware, konfigurasi, atau firewall.
- Tidak me-restart service.
- Tidak commit, push, atau staging.
- Tidak menghapus/mengubah 5 authorization expired.

Working tree tetap baseline: 6 tracked modified + untracked A3 reports/scripts (lihat §17).

---

## 16. Blocker dan keputusan yang diminta

**Blocker teknis untuk sesi A3: tidak ada.** Semua parameter di §11 terisi dan terverifikasi.

**Keputusan eksplisit yang diminta sebelum eksekusi:**

1. **Setujui parameter §11** (tenant/device/profile/lifetime/broker/ACL).
2. **R1 closed in POC**: activation is intent-bound, re-validated, audited, and exposed through API/command; see closure doc.
3. **Terima R2**: tanpa renewal otomatis; A3 hanya sesi satu kali.
4. **R3 closed in POC**: ACTIVE authorization sync + one-second plugin revalidation + forced disconnect + bounded fail-closed cache; see closure doc.
5. **Terima R5**: UUID di-assert host; bukti identitas bersandar pada probe log + registry.

Bila R2/R5 tidak dapat diterima, atau bila CRL/OCSP produksi diwajibkan sebagai prasyarat, status harus diubah menjadi **`BLOCKED`** dan eksekusi ditunda sampai gap ditutup.

---

## 17. Evidence log review ini

| Pemeriksaan | Hasil |
|---|---|
| Git branch/HEAD | `feat/m5.2.1-phase-a-esp32-poc` / `64309cb78e5725ac474ca699da950ebaad9458a2` |
| Working tree | 6 modified + untracked baseline; tidak ada perubahan dari review ini |
| Tenant/device/assignment | cocok dengan target; assignment `active` |
| Authorizations (device) | 3, semuanya expired, `consumed_at = NULL` |
| Issuance intents / credentials | 0 / 0 |
| DB role / RLS | `supa_runtime`, non-superuser, NOBYPASSRLS; tanpa tenant context `deviceassignment=0` |
| API | `GET /api/schema/` → 200, `ssl_verify_result=0` |
| PostgreSQL | container `healthy` |
| step-ca | container `healthy`; host `step ca health` → `ok`; root fingerprint cocok broker |
| Broker | listener `192.168.1.8:18883`; TLS 1.3 verify OK; `running`, `restarts=0` |
| Broker ACL/bindings | 0 byte / 0 byte, mode 600 |
| Firewall unit | `active (exited)`, `enabled`, `ExecMainStatus=0`, `NRestarts=0`; hash script cocok |
| Firewall live (bukti pengguna) | tepat 3 rule `supa-a3-broker:*` di `DOCKER-USER`; urutan `est → allow → drop`; allow `-i wlan0 -s 192.168.1.0/24 --ctorigdst 192.168.1.8 --ctorigdstport 18883 --ctstate NEW`; drop menutup NEW lain; default `RETURN`; `iptables-nft` konsisten |
| DNS | `getent ahostsv4` exit 0 → `192.168.1.8`; A/PTR benar; AAAA `NXDOMAIN` |
| Device identity | `/tmp/a3-identity-probe.log` → `SUPA1|DEVICE_ID_ACCEPTED` (`2026-12-09 21:44:55`); app read-back `5eb566b6…70c26` = artifact `64309cb` |
| step-ca journal | file `~/.local/state/supa/a3-lab/step-ca-journal.sqlite3` belum ada; dibuat saat issuance pertama |
| Tests (sesi sebelumnya, hari yang sama) | backend enrollment + step-ca + chain bounds **53 passed**; firmware tools **138 passed, 1 skipped**; expired-auth **2 passed** |
| Profile source | `supa-device-v1`; CN=UUID; URI SAN tunggal; P-256; clientAuth; 23h |
| Activation path | hanya test/`check_postgres_rls.py`; tidak ada API/command |

---

**Status akhir: `AWAITING_EXPLICIT_ENROLLMENT_APPROVAL`.**

Ini adalah paket persetujuan, **bukan** izin enrollment. Tidak ada authorization, intent, CSR, sertifikat, sesi MQTT, perubahan firewall/service, atau commit/push yang dilakukan.
