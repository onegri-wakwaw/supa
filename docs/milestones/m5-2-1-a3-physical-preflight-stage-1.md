# M5.2.1-A3 — Physical Session Preflight (Tahap 1)

**Repository:** `onegri-wakwaw/supa`
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`
**PR:** #13 (dibiarkan Draft/open, tidak di-merge)
**Waktu pemeriksaan:** 2026-12-09 06:45 WIB (2026-12-08T23:45:34Z)
**Sifat tahap:** inspeksi read-only. Tidak ada perbaikan otomatis yang dijalankan.
**Operator:** agent Luna (non-interaktif), user `carone` (uid 1000) di laptop `wlan0`.

---

## 1. Executive Summary

**Hasil: PARTIAL — lanjutkan ke Tahap 2 hanya setelah blocker minimum ditangani.**

Alasan (berbasis bukti aktual, bukan asumsi):

- **Siap:** Git pada branch/commit yang benar; API HTTPS `supa-api.home.arpa:8443` merespons **HTTP 200** dengan **TLS_VERIFY=0** (chain terverifikasi terhadap Caddy root CA lokal) ke IP **192.168.1.8**; API CA (Caddy) dan step-ca root CA dua-duanya ada, valid, dan **terpisah**; Docker healthy; IPv4 LAN laptop tersedia.
- **Belum siap (blocker Tahap 2, bukan kegagalan Tahap 1):** MQTT physical broker **belum ada** — container `supa-mqtt-a3-physical` absen, direktori state broker tidak ada, sehingga `endpoint.txt` belum ada. Ini **konsisten dengan tahap ini** karena `physical.sh prepare` dilarang dijalankan sekarang. Namun DNS `mqtt-poc.home.arpa` **tidak resolves** di host, sedangkan `physical.sh prepare` mensyaratkannya. Jadi prasyarat jaringan broker belum terpenuhi.
- **Temuan tambahan (dokumentasi — sudah ditutup):** audit lanjutan (`docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md`) menetapkan **`18883` (TLS/mTLS)** sebagai port fisik A3 yang otoritatif; referensi `8883` pada `m5-2-1-a3-physical-readiness.md` (P5) telah dikoreksi. Port `1883` adalah broker dev Compose (plaintext) dan tidak terkait A3.

Tidak ada kegagalan pada pemeriksaan yang menjadi tanggung jawab Tahap 1. Yang gagal/tertunda adalah prasyarat Tahap 2 yang memang belum boleh dijalankan.

---

## 2. Hasil Pemeriksaan

### 2.1 Git

| Item | Hasil |
|---|---|
| Branch aktif | `feat/m5.2.1-phase-a-esp32-poc` |
| Commit HEAD | `dadc322087a8d653f2906e92197b5d8bc0e6cbcd` |
| Sinkron remote | up to date with `origin/feat/m5.2.1-phase-a-esp32-poc` |
| Working tree | Bersih dari perubahan termonitor; 2 untracked pra-ada: `android/gradle/`, `android/gradlew` |

Perintah: `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git status --porcelain=v1`.
Semua untracked yang terlihat berasal dari pekerjaan lain (Android), **bukan** dibuat oleh pemeriksaan ini. Working tree tidak berubah sebelum dan sesudah pemeriksaan (diverifikasi ulang setelah semua perintah).

### 2.2 Docker

`docker ps -a` (nama, image, status, port) — 5 container, hanya sebagian relevan A3:

| NAMA | IMAGE | STATUS | PORTS |
|---|---|---|---|
| `supa-a3-api-https` | `caddy:2.11.9-alpine` | Up 7 hours (healthy) | — (di belakang host network / LAN 8443) |
| `supa-step-ca-poc` | `smallstep/step-ca:0.30.2` | Up 7 hours (healthy) | `127.0.0.1:19443->9000/tcp` |
| `supa-local-postgres-1` | `postgres:18.7` | Up 7 hours (healthy) | `0.0.0.0:55432->5432/tcp` |
| `miselium-local-db-1` | `postgres:18-alpine` | Up 8 hours (healthy) | `127.0.0.1:5433->5432/tcp` |
| `shroomery-db-1` | `postgres:18-alpine` | Exited (0) 8 hours ago | — |
| `miselium-db-1` | `postgres:18-alpine` | Exited (0) 4 days ago | — |

Catatan: tidak ada container MQTT/Mosquitto apa pun yang berjalan. Dua container `Exited` tidak terkait A3.

### 2.3 DNS API

`getent ahostsv4 supa-api.home.arpa` → **exit 0**

```
192.168.1.8     STREAM supa-api.home.arpa
192.168.1.8     DGRAM
192.168.1.8     RAW
```

Resolusi IPv4 API **berhasil**, menunjuk ke IP LAN laptop `192.168.1.8`.

### 2.4 API CA (Caddy)

Path utama tersedia:
`$HOME/.local/state/supa/a3-lab/api-root.crt` → `/home/carone/.local/state/supa/a3-lab/api-root.crt` (631 byte, terakhir diubah 2026-12-08 23:49).

Metadata publik sertifikat (`openssl x509 -noout -subject -issuer -dates -fingerprint -sha256`):

```
subject = CN=Caddy Local Authority - 2026 ECC Root
issuer  = CN=Caddy Local Authority - 2026 ECC Root
notBefore = Dec  8 15:53:59 2026 GMT
notAfter  = Oct 16 15:53:59 2036 GMT
SHA-256   = D1:EA:87:00:35:18:EC:79:78:78:84:D7:12:11:02:A9:03:1F:8B:17:B9:1F:EA:4E:62:47:29:1E:42:05:21:99
```

Self-signed root, masa berlaku ~10 tahun. Alternatif `/tmp/caddy-local-root.crt` **juga ada** dan **byte-identik** (SHA-256 file: `0f6343a2ddc3e299d3d68fd51d3ae72a73357833fab408b6df187004b964a898`). Tidak ada private key yang ditampilkan atau dibaca.

### 2.5 API HTTPS / TLS

CA ditemukan sehingga pemeriksaan dijalankan:

```
curl --connect-timeout 5 --max-time 15 --cacert "$API_CA" -sS -o /dev/null \
  -w 'HTTP=%{http_code} TLS_VERIFY=%{ssl_verify_result} IP=%{remote_ip}\n' \
  https://supa-api.home.arpa:8443/api/schema/
```

Hasil:

```
HTTP=200 TLS_VERIFY=0 IP=192.168.1.8
CURL_EXIT=0
```

- **HTTP=200** — endpoint `/api/schema/` merespons normal.
- **TLS_VERIFY=0** — verifikasi chain TLS terhadap Caddy root CA **berhasil** (0 = OK).
- **IP=192.168.1.8** — koneksi sampai ke API pada IP LAN laptop.
- Exit code curl = 0 (tanpa error transport).

### 2.6 Step-ca root

Path: `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` (725 byte, mode `-rw-------`, terakhir diubah 2026-12-08 23:44). Tersedia.

Metadata publik (`openssl x509 -noout -subject -issuer -dates -fingerprint -sha256`):

```
subject = O=SUPA M5.2.1 A3 Isolated POC, CN=SUPA M5.2.1 A3 Isolated POC Root CA
issuer  = O=SUPA M5.2.1 A3 Isolated POC, CN=SUPA M5.2.1 A3 Isolated POC Root CA
notBefore = Dec  8 16:44:04 2026 GMT
notAfter  = Dec  5 16:44:04 2036 GMT
SHA-256   = D7:89:CB:7C:AC:6D:26:19:F0:16:A3:74:55:57:B3:B1:CE:7F:F3:24:32:D6:A3:21:CE:4D:4B:E3:87:DB:7B:B9
```

**Pemisahan trust anchor terkonfirmasi:** fingerprint step-ca root **berbeda** dari Caddy API CA. Keduanya tidak dicampur. Tidak ada private key yang ditampilkan.

### 2.7 MQTT physical broker

`bash infrastructure/mqtt/poc/physical.sh status` → exit 0, **output kosong** selain header tabel.

```
NAMES     STATUS    PORTS
```

Interpretasi (dari pembacaan skrip `status()`):
- Container target `supa-mqtt-a3-physical` **tidak ada** (`docker ps -a --filter name=^/supa-mqtt-a3-physical$` → kosong).
- Direktori state broker `${XDG_STATE_HOME:-$HOME/.local/state}/supa/mqtt-a3-physical` → **tidak ada**, sehingga `endpoint.txt` pun tidak ada.
- **Kesimpulan:** broker fisik **belum di-`prepare`**. Ini **diharapkan/diizinkan** pada Tahap 1 (tindakan `prepare`/`bind` dilarang dan memang belum dijalankan). Tidak ada log atau file rahasia yang dibaca.

### 2.8 Jaringan laptop (IPv4)

`ip -o -4 addr show scope global`:

| iface | IPv4 | Keterangan |
|---|---|---|
| `wlan0` | `192.168.1.8/24` (dynamic) | **IP LAN utama laptop** — juga IP tujuan DNS/API di atas |
| `br-cef4b86f5d53` | `172.18.0.1/16` | bridge Docker |
| `br-e263f452d455` | `172.21.0.1/16` | bridge Docker |
| `docker0` | `172.17.0.1/16` | bridge Docker |
| `br-98cff39e73d0` | `172.20.0.1/16` | bridge Docker |
| `br-c71099a90f4a` | `172.19.0.1/16` | bridge Docker |
| `br-bca190026656` | `172.22.0.1/16` | bridge Docker |

Tidak ada perubahan konfigurasi jaringan. Antarmuka LAN fisik adalah `wlan0` @ `192.168.1.8`.

### 2.9 Pemeriksaan tambahan (read-only, relevan untuk Tahap 2)

`getent ahostsv4 mqtt-poc.home.arpa` → **exit 2** (tidak ada hasil resolusi). Nama broker default `mqtt-poc.home.arpa` **belum di-resolve** ke laptop. Ini hanya pembacaan DNS; tidak ada perubahan DNS/`/etc/hosts`.

---

## 3. Blockers

### 3.1 Kondisi gagal (terverifikasi gagal)

| # | Blocker | Bukti | Dampak |
|---|---|---|---|
| B1 | DNS broker `mqtt-poc.home.arpa` tidak resolve | `getent ahostsv4 mqtt-poc.home.arpa` → exit 2 | `physical.sh prepare` melakukan `getent` dan **akan gagal** (baris 36–37 skrip) sebelum broker bisa dibuat |
| B2 | MQTT physical broker belum ada | container `supa-mqtt-a3-physical` absen; state dir absen | Tahap 2 tidak bisa mengandalkan broker yang sudah siap |

Catatan penting: **B1/B2 bukan pelanggaran Tahap 1.** Keduanya adalah prasyarat yang secara sengaja belum dikerjakan karena `prepare` dilarang pada tahap ini.

### 3.2 Belum diperiksa / belum dapat diverifikasi (bukan kegagalan)

| # | Item | Alasan belum diperiksa |
|---|---|---|
| U1 | Binary `prepare`/`bind`/`stop` pada broker fisik | Dilarang eksplisit oleh batasan Tahap 1 |
| U2 | Isi/`endpoint.txt`, ACL broker, cert bindings | State belum ada; dilarang membaca file rahasia |
| U3 | Pembuatan authorization/enrollment token/credential | Dilarang eksplisit (dilakukan di sesi, kedaluwarsa 15 menit) |
| U4 | Worker `process-intent.sh` | Dilarang eksplisit |
| U5 | Operasi ESP32 (seriali/flash/reset/mTLS) | Dilarang eksplisit; memerlukan board |
| U6 | eFuse/Flash Encryption/Secure Boot | Dilarang eksplisit |
| U7 | Akurasi fakta via `.env` | Dilarang; tidak ada `.env` yang dibaca |

### 3.3 Inconsistency dokumen (SELESAI — tidak lagi menjadi blocker)

- **Port broker (ditutup):** audit `docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md` menetapkan **`18883` (TLS/mTLS)** sebagai port fisik A3 yang otoritatif (`physical.sh` baris 8/127/139; `require_certificate true`). Referensi lama `8883` pada `m5-2-1-a3-physical-readiness.md` (P5) telah dikoreksi menjadi `18883`, dan README POC kini menegaskan port fisik. Port `1883` adalah broker dev Compose (plaintext, `allow_anonymous true`), bukan bagian dari A3. Hostname alur tetap `mqtt-poc.home.arpa`.

---

## 4. Rekomendasi Tahap Berikutnya

Tindakan minimum (semuanya **belum dijalankan sekarang**, menunggu persetujuan eksplisit):

1. **Selesaikan DNS broker dahulu (B1).** Arahkan `mqtt-poc.home.arpa` (atau nama yang disepakati) ke IP LAN laptop `192.168.1.8` melalui mekanisme DNS lokal lab yang disetujui operator. Verifikasi dengan `getent ahostsv4 mqtt-poc.home.arpa` harus mengembalikan `192.168.1.8`. Jangan ubah `/etc/hosts` tanpa persetujuan.
2. **Port broker (selesai):** gunakan **`18883` (TLS/mTLS)** — port fisik A3 yang otoritatif, sudah diselaraskan di dokumen (readiness P5, README POC, audit). Tidak ada aksi port tersisa sebelum `prepare`.
3. **Baru kemudian`physical.sh prepare`** dengan environment lengkap (`MQTT_POC_BIND_ADDRESS=192.168.1.8`, `MQTT_POC_SERVER_NAME=<nama broker>`, `MQTT_POC_STEP_CA_ROOT=infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`, `MQTT_POC_TENANT_ID=<UUID tenant aktif>`), dan verifikasi `physical.sh status` menampilkan container Up + endpoint.
4. **Pertahankan pemisahan CA:** helper firmware/host memakai `--api-ca-file` = Caddy root (`$HOME/.local/state/supa/a3-lab/api-root.crt`) dan `--root` = step-ca root (`infrastructure/pki/step-ca/poc/state/certs/root_ca.crt`). Jangan tertukar.
5. **Authorization/credential tetap ditunda** ke sesi fisik; jangan dibuat pada Tahap 2 kecuali memang menjadi bagian sesi yang disetujui.

Kondisi yang **sudah siap** dan tidak perlu ditindaklanjuti: Git, Docker (API/step-ca/postgres healthy), DNS API, API HTTPS/TLS, API CA, step-ca root, IPv4 LAN.

---

## 5. Safety Confirmation

Dikonfirmasi secara eksplisit untuk Tahap 1 ini:

- **Tidak ada perubahan source code, konfigurasi, dokumentasi, atau database.** Satu-satunya perubahan adalah **pembuatan file laporan ini** (`docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md`), sesuai pengecualian yang diberikan.
- **Tidak ada authorization, enrollment token, atau credential yang dibuat.**
- **Tidak ada worker `process-intent.sh` yang dijalankan.**
- **Tidak ada operasi ESP32** (tidak ada koneksi, reset, flash, atau pengiriman perintah).
- **Tidak ada perubahan firewall, DNS, `/etc/hosts`, eFuse, Flash Encryption, Secure Boot, maupun konfigurasi jaringan.** DNS hanya dibaca (`getent`).
- **Tidak ada `commit`, `push`, `merge`, atau perubahan pada `main`.** `physical.sh prepare`/`bind`/`stop` tidak dijalankan.
- `.env` dan seluruh secret (password, token, private key) **tidak dibaca maupun ditampilkan**; hanya metadata publik sertifikat (subject/issuer/validity/fingerprint) dan hash file publik yang ditampilkan.
- Working tree diverifikasi ulang tetap sama (hanya untracked pra-ada `android/gradle/`, `android/gradlew`) sebelum dan sesudah pemeriksaan.

### Perintah yang dijalankan ringkas

```
git rev-parse --abbrev-ref HEAD ; git rev-parse HEAD ; git status --porcelain=v1 ; git status
docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
getent ahostsv4 supa-api.home.arpa
ls -l "$HOME/.local/state/supa/a3-lab/api-root.crt" /tmp/caddy-local-root.crt
openssl x509 -in "$HOME/.local/state/supa/a3-lab/api-root.crt" -noout -subject -issuer -dates -fingerprint -sha256
curl --connect-timeout 5 --max-time 15 --cacert "$API_CA" -sS -o /dev/null -w 'HTTP=%{http_code} TLS_VERIFY=%{ssl_verify_result} IP=%{remote_ip}\n' https://supa-api.home.arpa:8443/api/schema/
openssl x509 -in infrastructure/pki/step-ca/poc/state/certs/root_ca.crt -noout -subject -issuer -dates -fingerprint -sha256
bash infrastructure/mqtt/poc/physical.sh status
ip -o -4 addr show scope global
getent ahostsv4 mqtt-poc.home.arpa   # tambahan read-only
sha256sum "$HOME/.local/state/supa/a3-lab/api-root.crt" /tmp/caddy-local-root.crt  # tambahan read-only
```

**Keputusan akhir Tahap 1: PARTIAL.** Pemeriksaan Tahap 1 selesai dan dapat dipertanggungjawabkan. Klarifikasi port (3.3) kini **selesai**: port fisik A3 yang otoritatif adalah **`18883` (TLS/mTLS)**. Lanjut ke Tahap 2 hanya setelah B1 (DNS broker `mqtt-poc.home.arpa`) diselesaikan, dengan persetujuan eksplisit berikutnya.
