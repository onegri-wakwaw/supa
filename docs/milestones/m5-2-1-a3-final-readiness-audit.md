# M5.2.1-A3 — Final Readiness Audit

**Repository:** `onegri-wakwaw/supa`
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`
**PR:** #13 (open; tidak di-merge)
**Sifat:** READ-ONLY. Satu-satunya file yang dibuat adalah laporan ini.
**Waktu:** 2026-12-09 (local WIB)
**Target session:** physical MQTT broker A3 di `192.168.1.8:18883` (TLS/mTLS), server name `mqtt-poc.home.arpa`.

> **Update 2026-12-10:** dokumen ini adalah snapshot audit read-only 2026-12-09. R1 (aktivasi credential intent-bound) dan R3 (revocation propagation + forced disconnect + cache fail-closed) kini sudah diimplementasikan dan diuji. Jalur `bind` memakai credential **ACTIVE**, bukan PENDING. Lihat [R1/R3 closure](m5-2-1-a3-r1-r3-poc-closure.md). Status enrollment fisik tetap memerlukan approval eksplisit terpisah.

---

## 1. Executive Summary

**Hasil: PARTIAL — siap untuk langkah persiapan DNS/jaringan, BELUM siap menjalankan `physical.sh prepare`.**

Alasan berbasis bukti aktual:

- **Perubahan & laporan:** Semua perubahan `uncommitted` konsisten. Port physical A3 seragam **18883 (TLS/mTLS)**; default helper = **18883**; override CLI teruji; frame `BROKER|host|port|name` memakai `args.broker_port` (hasil parsing). Tidak ada perubahan firmware/protokol tak disetujui. Tiga laporan untracked ada dan selaras dengan kondisi akhir repo.
- **Prasyarat broker:** Docker/image siap; bind address `192.168.1.8` memang ada di `wlan0`; tidak ada konflik container/port; state dir belum ada; implementasi `physical.sh` benar (mTLS wajib, deny-all, bind hanya ke IP LAN).
- **Blocker keras:** **DNS `mqtt-poc.home.arpa` belum resolve** (`getent` exit 2). `physical.sh prepare` akan **gagal lebih awal** pada `common_preflight` (require DNS == bind address). Karena itu `prepare` belum boleh dijalankan sampai DNS lab disiapkan.
- **Lint debt:** 1× Ruff **B023** pada `test_send_a3_live_session.py` (pre-existing, bukan dari perubahan ini). Tidak memblokir broker; dilaporkan jujur.
- **Tidak ada risiko jaringan otomatis:** `physical.sh` tidak membuka firewall, tidak mengubah DNS/route/interface. Eksposur bergantung pada konfigurasi operator.

Keputusan: **lanjutkan ke Bagian C langkah 1–4 (DNS, verifikasi, env non-secret) setelah persetujuan; jangan `prepare` sebelum DNS diverifikasi.**

---

## 2. Git and Change Review

### 2.1 Git state

| Item | Nilai |
|---|---|
| Branch aktif | `feat/m5.2.1-phase-a-esp32-poc` |
| HEAD | `dadc322087a8d653f2906e92197b5d8bc0e6cbcd` (`dadc322 M5.2.1 A3: enforce BasicConstraints path_length in chain trust`) |
| Sinkronisasi remote | `## feat/m5.2.1-phase-a-esp32-poc...origin/feat/m5.2.1-phase-a-esp32-poc`; ahead/behind = **0/0** (in sync, belum ada commit baru) |
| Commits terakhir | `dadc322`, `0a0d18c`, `0e0df79` |

**Tracked modifications (4):**
```
 M docs/milestones/m5-2-1-a3-physical-readiness.md
 M firmware/m5_2_1_phase_a/tools/send_a3_live_session.py
 M firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py
 M infrastructure/mqtt/poc/README.md
```

**Untracked:**
```
?? android/gradle/            (pra-ada, milik pekerjaan Android; NOT gitignored)
?? android/gradlew            (pra-ada, executable; NOT gitignored)
?? docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md
?? docs/milestones/m5-2-1-a3-helper-port-default-fix.md
?? docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md
```

### 2.2 Review perubahan tracked

**a) `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py`**
```diff
-    parser.add_argument("--broker-port", type=int, default=8883)
+    parser.add_argument("--broker-port", type=int, default=18883,
+                        help="MQTT broker port (physical A3 broker is 18883 over TLS/mTLS)")
```
- Default helper = **18883** ✅
- Override CLI tetap (`--broker-port <n>`) ✅
- Frame builder tak berubah: `frames.append(f"BROKER|{broker_host}|{broker_port}|{broker_server_name}")` dan pemanggil `broker_port=args.broker_port` → frame memakai **hasil parsing** ✅
- Protokol frame tidak berubah; helper lain tak berubah ✅

**b) `firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py`**
- +1 import `build_argument_parser`; +46 baris kelas `A3BrokerPortDefaultTests` (2 test: default 18883; override `18885` mengalir ke frame).
- Tidak ada perubahan lain; fixture `8883` lama dipertahankan sebagai nilai eksplisit (membuktikan frame memakai nilai yang dipass, bukan default).
- Tidak ada perubahan tidak terkait ✅

**c) `docs/milestones/m5-2-1-a3-physical-readiness.md`**
- P5: `:8883` → `:18883`; label P5 menyatakan broker **TLS/mTLS on port 18883**; blockquote menegaskan 18883 otoritatif dan `1883` dev Compose plaintext terpisah.

**d) `infrastructure/mqtt/poc/README.md`**
- Paragraf penegasan: physical A3 = **18883 TLS/mTLS** (`require_certificate true`); `1883` dev Compose plaintext terpisah; harness `run.sh` 18883 hanya loopback.

**Konsistensi port lintas diff:** 18883 seragam; `8883` hanya tersisa di helper test fixtures (host-only) dan laporan historis. `1883` hanya di dev Compose (dokumentasi menyebut sebagai plaintext terpisah). ✅

> Catatan: `git diff` hanya menyentuh 4 file di atas; tidak ada file firmware C, `physical.sh`, `run.sh`, `mosquitto.conf`, `compose.yaml`, atau protokol yang berubah.

---

## 3. Untracked Reports Review

| File | Ada | Isi & keselarasan dengan kondisi akhir repo |
|---|---|---|
| `docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md` (13,479 B) | ✅ | Laporan preflight Tahap 1. §3.3 sudah menyatakan port ditutup dan menetapkan **18883** otoritatif; merujuk audit. Konsisten. |
| `docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md` (10,666 B) | ✅ | **Laporan historis** (kondisi sebelum perbaikan). Mencatat default helper `8883` dan kekeliruan readiness P5 `:8883` sebagai temuan saat itu, plus rekomendasi perbaikan. **Tidak diubah** sesuai instruksi; konsisten sebagai rekaman historis. |
| `docs/milestones/m5-2-1-a3-helper-port-default-fix.md` (9,858 B) | ✅ | Mencatat default helper kini **18883**, override teruji, 27 test lulus, dan B023 sebagai pre-existing lint debt. Konsisten dengan kondisi akhir. |

- Ketiga laporan **konsisten** dengan repository akhir. Laporan historis tidak diubah.
- `android/gradle/` (48K, wrapper jar + properties) dan `android/gradlew` (executable, 8,678 B): **pra-ada**, **tidak gitignored**, milik pekerjaan Android. **Tidak diubah, tidak dihapus, tidak dimasukkan ke commit.** ✅

---

## 4. Physical Broker Preparation Audit (`infrastructure/mqtt/poc/physical.sh`)

### 4.1 Bind address
- **Mekanisme:** `MQTT_POC_BIND_ADDRESS` wajib (fail jika kosong, `common_preflight`).
- **Validasi IPv4:** wajib privat, non-loopback, non-link-local, non-unspecified (python `ipaddress`).
- **Milik laptop:** `ip -o -4 addr show | ... | grep -Fxq "$BIND"` → harus benar-benar ada di salah satu interface lokal.
- **DNS harus cocok:** `getent ahostsv4 "$SERVER_NAME" | ... | grep -Fxq "$BIND"` (lihat 4.2).
- **Risiko interface salah:** script memvalidasi alamat ada di **interface mana pun**, tidak mengikat ke `wlan0` secara khusus. Jika operator memilih IP Docker-bridge/VPN yang kebetulan juga ditunjuk DNS, broker akan terikat ke jaringan yang salah.
- **Target `192.168.1.8`:** **terkonfirmasi ada** di `wlan0 192.168.1.8/24` ✅. Cocok untuk sesi.
- **Risiko IP dinamis:** `wlan0` bersifat `dynamic` (DHCP). Roam/suspend dapat mengubah IP → DNS tak lagi cocok.

### 4.2 DNS
- **Validasi:** setelah bind address lolos, `getent ahostsv4 "$SERVER_NAME"` harus mengembalikan minimal satu alamat yang **sama persis** dengan bind address (`grep -Fxq`).
- **Harus sama persis:** ya, untuk `prepare`. (Runtime broker sendiri tidak memverifikasi; ESP32 yang harus resolve.)
- **Perilaku jika DNS belum tersedia:** `prepare` **gagal lebih awal** dengan pesan `broker DNS name must resolve on this host to MQTT_POC_BIND_ADDRESS; configure local DNS before prepare` — **tanpa** mengubah DNS.
- **Kondisi saat ini:** `getent ahostsv4 mqtt-poc.home.arpa` → **exit 2 (tidak resolve)**. `getent ahostsv4 supa-api.home.arpa` → `192.168.1.8` (API OK). **Ini blocker utama `prepare`.**
- Tidak ada perubahan DNS/`/etc/hosts` dilakukan.

### 4.3 TLS server certificate
- **Pembuatan:** `write_server_material` membuat lab CA EC P-256 (`CN=SUPA A3 Physical Broker Lab CA`, `CA:TRUE, pathlen:0`, 30 hari) lalu server cert (`CN=$SERVER_NAME`, `basicConstraints CA:FALSE`, `keyUsage digitalSignature`, `extendedKeyUsage serverAuth`, `subjectAltName=DNS:$SERVER_NAME`, 30 hari), ditandatangani lab CA.
- **SAN:** divalidasi `openssl x509 -checkhost "$SERVER_NAME"` (saat pembuatan dan saat reuse).
- **Masa berlaku:** reuse diverifikasi via `openssl verify -CAfile ca_cert server_cert` (verify memeriksa periode). ⚠️ Pesan error reuse bersifat generik ("not signed by its stored lab CA") sehingga cert kedaluwarsa bisa tersamarkan sebagai error signature.
- **Pemisahan:** lab CA broker berada **di state dir** (`broker/server-ca.crt`, `server.key`, `server.crt`) — **terpisah** dari Caddy API CA (`~/.local/state/supa/a3-lab/api-root.crt`) dan step-ca device root (`infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`). Tidak dicampur ✅.

### 4.4 Client CA dan mTLS
- **Trust anchor klien:** `cafile /mosquitto/poc/step-ca-root.crt` (disalin dari `MQTT_POC_STEP_CA_ROOT`, fingerprint dibandingkan saat reuse) → step-ca root sebagai anchor sertifikat klien ✅.
- **`require_certificate true`** ✅ (mTLS wajib).
- **Tanpa fallback anonymous/plaintext:** `allow_anonymous false`; hanya satu listener `18883` ber-TLS; `tls_version tlsv1.2`; tidak ada listener plaintext di broker fisik ✅.
- **CA API tidak tertukar:** Caddy root tidak pernah dipakai sebagai `cafile` broker ✅.

### 4.5 ACL deny-all
- **ACL awal:** `prepare` menulis `aclfile` **kosong** dan `cert_bindings` **kosong**, mode `0600`.
- **Plugin & default-deny:** `registry_cert_binding.so` pada event `MOSQ_EVT_BASIC_AUTH` mencari fingerprint klien di map; jika **tidak ditemukan → `MOSQ_ERR_AUTH`**. Karena map kosong saat `prepare`, **semua klien ditolak** pada auth. ACL-file plugin (`mosquitto_acl_file.so`) dengan file kosong → **tidak ada aturan = tolak semua topik**. => deny-all berlapis (auth + ACL) ✅.
- **`prepare` tidak mengaktifkan credential:** hanya membuat material server + memulai broker; tidak membuat/mengaktifkan credential perangkat.
- **`bind` (nanti):** menderivasi ACL least-privilege dari satu credential **ACTIVE** (setelah `activate_device_credential` yang intent-bound) di live Registry (renderer menolak role superuser/BYPASSRLS, wajib `row_security on`), menulis topic-only milik device (`platform/<tenant>/devices/<device>/{telemetry,heartbeat,status,command,configuration,command_ack}`) dan **tidak mengaktifkan** credential.

### 4.6 Persistensi dan keamanan state
- **Lokasi:** `${XDG_STATE_HOME:-$HOME/.local/state}/supa/mqtt-a3-physical` (di luar Git tree). Saat audit: **belum ada** ✅ (kondisi bersih).
- **Permissions:** `umask 077`; state dir `0700`, `broker/` `0755`; `server.key`/lab `ca.key` `0600`; `aclfile`/`cert_bindings`/`endpoint.txt`/`mosquitto.log` `0600`; `server-ca.crt`/`server.crt` `0644`.
- **Symlink checks:** `validate_state_dir` menolak state == repo root / berada di dalam repo / sama dengan home; `broker/` ditolak jika symlink.
- **Persistensi:** lab CA+key, server cert+key, `step-ca-root.crt`, `mosquitto.conf`, `aclfile`, `cert_bindings`, `endpoint.txt` disimpan di host; container `--restart unless-stopped`, `persistence false`.
- **Risiko kehilangan state:** menghapus state dir menghilangkan **broker lab CA** → sertifikat server baru tidak lagi dipercaya ESP32 (yang menyimpan broker CA) → perlu re-provisioning broker CA ke device. Volume host tetap ada meski container dibuat ulang.
- **Secret tidak dicetak:** `prepare`/`bind` hanya mencetak path dan `endpoint.txt` (berisi host/port/server_name/tenant_id/device_id/status — bukan key). Private key tidak pernah di-echo ✅.

### 4.7 Docker dan port
- **Image:** `eclipse-mosquitto:2.1.4-alpine` (ada lokal, `fa12172a0513`); plugin `supa-mqtt-poc-plugin:2.1.4` (ada lokal, `dbc78e952605`), dibangun dari header Mosquitto 2.1.4 yang di-pin (SHA-256 diverifikasi).
- **Port:** publik `"$MQTT_POC_BIND_ADDRESS:$MQTT_POC_PORT:18883/tcp"`, `MQTT_POC_PORT` default **18883**; container internal `listener 18883`. Hanya bind ke `BIND_ADDRESS`, **bukan 0.0.0.0** ✅.
- **Dev Compose berbeda:** `1883`/plaintext (`allow_anonymous true`), tidak terlibat A3 ✅.
- **Container naming:** `supa-mqtt-a3-physical`; `prepare` fail jika container sudah ada → cegah bentrok. Saat audit: **tidak ada** container ini; **tidak ada** listener di `18883` maupun `1883` ✅.

### 4.8 Firewall dan jaringan
- **Script tidak membuka firewall** (tidak ada `ufw`/`iptables`/`nft`).
- **Tidak ada perubahan** route, DNS, interface, atau port-forwarding.
- **Persyaratan:** operator harus mengizinkan `TCP/$MQTT_POC_PORT` **hanya dari LAN lab terisolasi**, dan DNS server yang dipakai ESP32 harus me-resolve `SERVER_NAME` → `BIND_ADDRESS`.
- **Risiko ekspos:** tanpa batasan firewall, broker terpapar ke seluruh LAN yang dapat menjangkau `192.168.1.8`. Segmentasi/Wi-Fi client-isolation dapat memblokir ESP32; `--restart unless-stopped` akan **membuka kembali** broker setelah reboot tanpa tindakan tambahan.

### 4.9 Rollback (`stop`)
- **Yang dihapus:** hanya container bernama `supa-mqtt-a3-physical` (`docker rm -f`).
- **Yang dipertahankan:** seluruh state dir (CA, sertifikat, key, ACL, bindings, config, logs) — **tidak dihapus**.
- **Bukti:** sebelum menghapus, logs dicapture ke `broker/mosquitto.log` (`0600`).
- **Risiko kehilangan bukti/credential:** jika container dihapus manual (bukan via `stop`), logs live hilang; jika state dir dihapus manual, broker CA + binding hilang. `stop` aman untuk bukti; **jangan hapus state dir** selama hasil issuance belum jelas.

---

## 5. Security and Network Risks

| # | Risiko | Tingkat | Mitigasi (sudah ada / diperlukan) |
|---|---|---|---|
| R1 | DNS `mqtt-poc.home.arpa` belum resolve | Tinggi (blocker) | Siapkan DNS lab; verifikasi `getent` = `192.168.1.8` sebelum `prepare` |
| R2 | Bind ke interface salah (bridge/VPN) | Sedang | Validasi manual bahwa `192.168.1.8` = `wlan0`; jangan pakai IP Docker-bridge |
| R3 | IP `wlan0` dinamis berubah (roam/suspend) | Sedang | Konfirmasi IP tepat sebelum sesi; fail-safe DNS akan gagal jika berubah |
| R4 | Broker terpapar ke LAN luas | Sedang–Tinggi | Batasi firewall ke LAN lab saja; broker hanya bind ke IP LAN |
| R5 | `--restart unless-stopped` membuka ulang setelah reboot | Sedang | Aktifkan/`stop` setelah sesi; sadari persistensi restart |
| R6 | Sertifikat server 30 hari kedaluwarsa | Rendah | Validasi expiry manual sebelum sesi; error reuse bisa menyesatkan |
| R7 | Kehilangan state dir → broker CA hilang | Sedang | Jangan hapus state dir; backup host bila perlu |
| R8 | B023 lint debt di test | Rendah | Perbaikan terpisah (bind loop var); tidak memengaruhi broker |
| R9 | Wi-Fi client isolation memblokir ESP32 | Rendah–Sedang | Verifikasi konektivitas LAN ESP32 sebelum sesi |
| R10 | CA tertukar (Caddy vs step-ca vs broker lab CA) | Sedang jika salah pakai | `--api-ca-file`=Caddy; `--root`=step-ca; `--broker-ca`=broker lab CA |

---

## 6. Recommended Execution Sequence

> **Semua langkah di bawah BELUM dijalankan. Butuh persetujuan eksplisit.**

**Langkah 1 — Sediakan DNS `mqtt-poc.home.arpa → 192.168.1.8`**
- Perubahan: menambah record DNS **lab** (server DNS/router lab), *bukan* `/etc/hosts`.
- Risiko: salah zona/scope; bentrok dengan record lain.
- Bukti sukses: `getent ahostsv4 mqtt-poc.home.arpa` mengembalikan `192.168.1.8`.
- Rollback: hapus record DNS lab.
- Catatan: lakukan di DNS server yang juga menjawab ESP32.

**Langkah 2 — Verifikasi DNS**
- Perubahan: tidak ada (read-only).
- Risiko: resolusi dari laptop ≠ dari ESP32.
- Bukti sukses: `getent ahostsv4 mqtt-poc.home.arpa` (laptop) = `192.168.1.8`; konfirmasi jalur DNS ESP32.
- Rollback: n/a.

**Langkah 3 — Verifikasi bind address & firewall**
- Perubahan: read-only untuk IP; (opsional) aturan firewall **hanya** LAN bila disetujui.
- Risiko: membuka port ke jaringan luas.
- Bukti sukses: `ip -o -4 addr show` menunjukkan `192.168.1.8/24` di `wlan0`; `ss -ltnp` tidak ada konflik di 18883; aturan firewall membatasi sumber ke LAN lab.
- Rollback: hapus aturan firewall yang ditambahkan.

**Langkah 4 — Siapkan environment variable non-secret**
- Perubahan: set variabel di shell (bukan file rahasia).
- Nilai: `MQTT_POC_BIND_ADDRESS=192.168.1.8`, `MQTT_POC_SERVER_NAME=mqtt-poc.home.arpa`, `MQTT_POC_PORT=18883`, `MQTT_POC_STEP_CA_ROOT=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`, `MQTT_POC_TENANT_ID=<UUID tenant aktif>`, `MQTT_POC_STATE_DIR=$HOME/.local/state/supa/mqtt-a3-physical`.
- Risiko: salah path root (harus step-ca root, bukan Caddy CA); Tenant ID harus UUID aktif di Registry.
- Bukti sukses: `env | grep '^MQTT_POC_'` menampilkan nilai benar; `openssl x509 -in "$MQTT_POC_STEP_CA_ROOT" -noout -subject` = step-ca root.
- Rollback: `unset` variabel.

**Langkah 5 — Jalankan `physical.sh prepare`** *(hanya setelah 1–4 lolos)*
- Perubahan: membuat state dir + material TLS server + lab CA; membuat plugin; **menjalankan container** `supa-mqtt-a3-physical` (deny-all) dengan publish `192.168.1.8:18883`.
- Risiko: broker aktif di LAN (R4/R5); state dir baru (R7).
- Bukti sukses: output "A3 physical broker is prepared with an empty deny-all ACL." + `endpoint.txt` (`status=prepared-awaiting-device-binding`); `physical.sh status` menampilkan container **Up** + endpoint.
- Rollback: `physical.sh stop` (menghapus container, mempertahankan state) + hapus state dir bila ingin bersih total.

**Langkah 6 — Verifikasi broker via pemeriksaan read-only**
- Perubahan: tidak ada.
- Periksa: `bash infrastructure/mqtt/poc/physical.sh status`; `docker ps`; `openssl s_client -connect 192.168.1.8:18883 -CAfile <broker lab CA> -servername mqtt-poc.home.arpa </dev/null` (harus menunjukkan TLS handshake dengan cert valid); `ss -ltnp`.
- Risiko: salah CA verifikasi → false negative/positive.
- Bukti sukses: koneksi TLS ke server cert yang ditandatangani broker lab CA; tidak ada koneksi tanpa client cert yang diterima penuh (auth ditolak).
- Rollback: n/a (read-only).

**Langkah 7 — Pastikan ACL masih deny-all**
- Perubahan: tidak ada.
- Periksa: `aclfile` dan `cert_bindings` **kosong** (`-s` test false); tidak ada credential ACTIVE yang ter-bind.
- Risiko: bind tak sengaja mengaktifkan akses luas.
- Bukti sukses: file kosong, `endpoint.txt` = `prepared-awaiting-device-binding`.
- Rollback: n/a.

**Gerbang lanjutan:** hanya setelah 1–7, lakukan sesi helper + `physical.sh bind` (di luar cakupan audit ini, butuh persetujuan terpisah).

---

## 7. Rollback Plan

| Skenario | Tindakan | Efek | Catatan |
|---|---|---|---|
| Batalkan sebelum `prepare` | `unset MQTT_POC_*`; (opsional) hapus DNS lab | Tidak ada container/state | Aman |
| Batalkan setelah `prepare`, sebelum `bind` | `physical.sh stop` | Menghapus container; **state & CA dipertahankan**; logs dicapture | Broker berhenti |
| Batalkan setelah `bind` | `physical.sh stop` | Sama; binding tetap di state (untuk audit) | Jangan hapus state selama hasil issuance belum jelas |
| Ingin bersih total | Setelah `stop`, hapus **manual** state dir `~/.local/state/supa/mqtt-a3-physical` | Kehilangan broker CA + binding | Hanya bila evidence sudah tak diperlukan |
| Container hilang/rusak | State dir masih ada; `prepare` ulang gagal jika container ada → `stop` dulu, atau perbaiki manual | Material TLS server dapat di-reuse (divalidasi) | Jangan hapus state |
| Rollback perubahan kode/docs | `git restore <file>` (belum di-commit) | Mengembalikan working tree | **Jangan** jalankan tanpa persetujuan |

**Prinsip:** `stop` bersifat non-destruktif terhadap state; pemulihan utamanya adalah **mempertahankan state dir**. Bukti (logs) dicapture saat `stop`.

---

## 8. Explicit Safety Confirmation

- **READ-ONLY:** tidak ada source code, konfigurasi, atau dokumentasi yang diubah; hanya laporan ini yang dibuat.
- Tidak menjalankan `physical.sh prepare`, `bind`, atau `stop`.
- Tidak mengubah DNS, `/etc/hosts`, firewall, route, interface, port-forwarding, atau konfigurasi jaringan apa pun.
- Tidak membuat authorization, enrollment token, atau credential.
- Tidak menjalankan worker intent.
- Tidak berkomunikasi dengan ESP32 (tanpa operasi hardware).
- Tidak membaca atau menampilkan `.env` maupun secret; hanya metadata publik sertifikat/source/dokumentasi non-rahasia dan variabel `MQTT_POC_*` non-secret.
- Tidak ada `commit`, `push`, `merge`, atau perubahan pada `main`.
- `android/gradle/` dan `android/gradlew` dibiarkan sebagai untracked (tidak dihapus/ditimpa/dimasukkan commit).
- Laporan historis untracked tidak diubah.

**Catatan lint (jujur):** Ruff pada `test_send_a3_live_session.py` masih **FAIL** karena 1× B023 pre-existing (di `dadc322`); helper produksi `send_a3_live_session.py` **PASS**. 27 test terkait lulus.

**Berhenti di sini. Tidak melanjutkan ke persiapan broker tanpa persetujuan eksplisit berikutnya.**
