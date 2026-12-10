# M5.2.1-A3 Stage 1.1 — Broker Port Consistency Audit

**Repository:** `onegri-wakwaw/supa`
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`
**Sifat:** read-only. Tidak ada file yang diubah selain laporan ini.
**Waktu audit:** 2026-12-09 (local WIB)

Tujuan: menentukan satu port MQTT broker yang **otoritatif berdasarkan implementasi aktual**, dan mengidentifikasi seluruh referensi dokumentasi yang bertentangan.

---

## 1. Executive Summary

- **Port otoritatif untuk sesi fisik A3 adalah `18883`.**
- Bukti implementasi: `infrastructure/mqtt/poc/physical.sh` men-generate `mosquitto.conf` dengan `listener 18883` (baris 127) dan mempublikasikan `$MQTT_POC_BIND_ADDRESS:$PORT:18883/tcp` dengan `PORT="${MQTT_POC_PORT:-18883}"` (baris 8 dan 139). Alur sesi terdokumentasi mengekspor `MQTT_POC_PORT=18883` dan meneruskannya ke helper sebagai `--broker-port`.
- `8883` **bukan** port broker fisik. `8883` hanya muncul sebagai **default argumen CLI helper** (`send_a3_live_session.py:568`) dan sebagai **nilai fixture pada test protokol host-only** (`test_a3_protocol.py`, `test_send_a3_live_session.py`). Dalam alur terdokumentasi, `--broker-port` selalu di-override eksplisit ke `$MQTT_POC_PORT` (18883), sehingga default `8883` tidak pernah terpakai.
- **Satu referensi dokumentasi bertentangan** secara operasional: `docs/milestones/m5-2-1-a3-physical-readiness.md` baris 40 (P5) menyuruh memverifikasi dengan `openssl s_client -connect <broker-host>:8883`. Ini **salah** dan harus `18883`.
- **Port `1883`** adalah broker development Compose (plaintext, `allow_anonymous true`) dan **tidak terkait** sesi fisik A3; jangan tertukar.
- Perubahan dokumentasi **diperlukan** (kecil dan terarah): lihat §6.

**Kesimpulan: port fisik otoritatif = `18883` (mTLS). `8883` adalah default sisa test/CLI dan satu kekeliruan di readiness P5.**

---

## 2. Implementasi Aktual (sumber kebenaran)

### 2.1 Broker fisik — `infrastructure/mqtt/poc/physical.sh`

| Baris | Isi | Arti |
|---|---|---|
| 8 | `PORT="${MQTT_POC_PORT:-18883}"` | Port publik host, default **18883** |
| 127 | `listener 18883` | Listener internal Mosquitto, **fixed 18883** |
| 128 | `protocol mqtt` | Protokol MQTT (di atas TLS) |
| 129–133 | `cafile`, `certfile`, `keyfile`, `require_certificate true`, `tls_version tlsv1.2` | Listener ini **TLS/mTLS** (bukan plaintext) |
| 139 | `--publish "$MQTT_POC_BIND_ADDRESS:$PORT:18883/tcp"` | Map host `BIND_ADDRESS:$PORT` → container `18883` |
| 156 | `status=prepared-awaiting-device-binding` | `endpoint.txt` melaporkan `broker_port=$PORT` |

Catatan: angka `1883:1883` pada baris 137 dan 189 adalah **UID/GID**, bukan port.

### 2.2 Harness disposable (host-only) — `infrastructure/mqtt/poc/run.sh`

| Baris | Isi |
|---|---|
| 6 | `PORT="${MQTT_POC_PORT:-18883}"` |
| 225 | `listener 18883` |
| 238 | `-p "127.0.0.1:$PORT:18883"` (hanya loopback) |
| 256/264/302… | klien `mosquitto_pub`/`mosquitto_sub` memakai `-p "$PORT"` |

Harness disposable memakai **port default yang sama (18883)** tetapi **hanya terikat ke `127.0.0.1`**; ini bukan broker fisik dan tidak bisa diakses ESP32.

### 2.3 Peran firmware ESP32

Firmware **tidak menghardcode** port apa pun. Port diterima lewat frame protokol UART:

- `firmware/m5_2_1_phase_a/main/lab_a3_protocol.c:216–241` — mem-parse perintah `BROKER|<host>|<port>|<server_name>`; `parse_port(...)` memvalidasi rentang (test menolak `0` dan `65536`).
- `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c:1682` — `s_a3_port = event.port;` ESP32 memakai nilai yang dikirim helper apa adanya.

Konsekuensinya: **port yang dipakai ESP32 = nilai `--broker-port` pada helper** (tervalidasi 1–65535). Dalam alur terdokumentasi, itu `$MQTT_POC_PORT` = **18883**.

### 2.4 Titik default `8883` (hanya CLI/test)

| File:baris | Isi | Sifat |
|---|---|---|
| `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py:568` | `--broker-port` default `8883` | Default CLI; di alur nyata selalu di-override |
| `.../tools/test_send_a3_live_session.py:100,110,129,147,167,179` | fixture `broker_port=8883`, `BROKER|127.0.0.1|8883|localhost` | Test host-only |
| `.../tools/test_a3_protocol.py:86,138,140,156,166,196` | fixture `BROKER|127.0.0.1|8883|localhost` | Test host-only |

`8883` di sini adalah **konvensi umum MQTT-over-TLS** yang dipakai sebagai nilai contoh pada test, **bukan** konfigurasi broker fisik. Tidak ada broker fisik yang mendengarkan `8883`.

### 2.5 Broker development Compose (tidak terkait A3)

| File:baris | Isi |
|---|---|
| `compose.yaml:40` | `"${MQTT_PORT:-1883}:1883"` |
| `infrastructure/mqtt/mosquitto.conf:7–8` | `listener 1883 0.0.0.0` + `allow_anonymous true` (**plaintext**) |
| `.env.example:12` | `MQTT_PORT=1883` |
| `docs/development.md:48` | `MQTT: localhost:1883` |

`1883` = broker dev tanpa TLS. Bukan bagian dari A3 dan tidak boleh dipakai sebagai target ESP32.

---

## 3. Jawaban Pertanyaan Audit

1. **Port listener broker aktual:**
   - Broker fisik A3: **`18883`** (internal), dipublish ke host pada `MQTT_POC_PORT` (default **18883**).
   - Harness disposable: `18883` (loopback).
   - Broker dev Compose: `1883` (plaintext).

2. **Apakah port TLS dan non-TLS dibedakan?**
   - **Ya, dipisahkan per broker, bukan oleh dua listener di broker yang sama.**
   - Broker fisik A3 hanya punya **satu listener, `18883`, di belakang mTLS** (`require_certificate true`). Tidak ada listener plaintext di broker fisik.
   - Broker dev Compose `1883` adalah plaintext (`allow_anonymous true`) dan terpisah penuh dari A3.
   - Harness disposable `18883` juga TLS (mTLS) tetapi hanya loopback.

3. **Port yang harus digunakan ESP32:**
   - **`18883`** — port broker fisik, diteruskan helper lewat `--broker-port "$MQTT_POC_PORT"` → frame `BROKER|...|<port>|...` → `s_a3_port`.

4. **Port yang hanya berlaku untuk disposable harness/test:**
   - **`8883`** hanya muncul sebagai default CLI helper dan fixture test host-only; **tidak** dipakai broker fisik mana pun.
   - **`1883`** hanya untuk broker dev Compose (plaintext, non-A3).
   - `18883` dipakai bersama oleh harness disposable **dan** broker fisik; yang membedakan adalah binding (loopback vs LAN).

5. **Seluruh referensi dokumentasi yang bertentangan:** lihat §4.

---

## 4. Referensi Dokumentasi yang Bertentangan

| # | File:baris | Isi | Masalah | Nilai benar |
|---|---|---|---|---|
| C1 | `docs/milestones/m5-2-1-a3-physical-readiness.md:40` (P5) | `openssl s_client -connect <broker-host>:8883 ...` | **Salah**: memeriksa port yang tidak didengarkan broker fisik | `18883` |
| C2 | `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py:568` | `--broker-port` default `8883` | Berisiko: bila operator lupa meneruskan `--broker-port`, helper akan menargetkan `8883` | Pertimbangkan default `18883` (atau wajibkan flag) — **perubahan kode, di luar scope audit read-only** |

Referensi yang **sudah konsisten** (tidak perlu diubah):

| File:baris | Nilai | Catatan |
|---|---|---|
| `infrastructure/mqtt/poc/physical.sh:8,127,139` | `18883` | sumber kebenaran |
| `infrastructure/mqtt/poc/run.sh:6,225,238` | `18883` | konsisten |
| `infrastructure/mqtt/poc/README.md:18,93,135` | `18883`, `--broker-port "$MQTT_POC_PORT"` | konsisten |
| `docs/milestones/m5-2-1-a3-physical-test-runbook.md:328,346` | `18883`, `--broker-port "$MQTT_POC_PORT"` | konsisten |
| `docs/milestones/m5-2-1-a3-https-api-validation.md:199` | kontrak frame `BROKER\|<host>\|<port>\|<server_name>` (tanpa port tetap) | konsisten |
| `docs/milestones/m5-2-1-a3.1-live-certificate-session.md:88` | kontrak frame `BROKER\|<host>\|<port>\|<server_name>` | konsisten |
| `docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md:182,191` | menandai ketidaksesuaian 8883 vs 18883 | konsisten (menandai, belum memperbaiki) |

---

## 5. Rekomendasi Port Otoritatif

**Tetapkan `18883` sebagai port mTLS fisik A3 yang otoritatif.**

Dasar (referensi implementasi):
- `infrastructure/mqtt/poc/physical.sh:8` — `PORT="${MQTT_POC_PORT:-18883}"`
- `infrastructure/mqtt/poc/physical.sh:127` — `listener 18883`
- `infrastructure/mqtt/poc/physical.sh:139` — `--publish "$MQTT_POC_BIND_ADDRESS:$PORT:18883/tcp"`
- `infrastructure/mqtt/poc/physical.sh:129–133` — listener TLS/mTLS (`require_certificate true`)
- `docs/milestones/m5-2-1-a3-physical-test-runbook.md:328,346` — alur resmi memakai `MQTT_POC_PORT=18883`

Selaraskan semua verifikasi manual (termasuk P5) ke `18883`, dan hindari mengandalkan default `--broker-port=8883`.

---

## 6. Apakah Perubahan Dokumentasi Diperlukan?

**Ya — perlu, tetapi minimal dan terarah.**

### 6.1 Dokumentasi (boleh diperbaiki setelah persetujuan)

| File | Perubahan minimum |
|---|---|
| `docs/milestones/m5-2-1-a3-physical-readiness.md` | Baris 40 (P5): ganti `:8883` → `:18883` pada perintah `openssl s_client`. |
| `docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md` | Perbarui §3.3 dan §4 item 2 agar menyatakan port otoritatif **18883** dan menutup item "perlu diklarifikasi". |
| `infrastructure/mqtt/poc/README.md` | Opsional: tambahkan satu kalimat penegasan bahwa port fisik otoritatif = `MQTT_POC_PORT` (default `18883`), dan `8883` bukan port fisik. |

### 6.2 Kode (di luar scope read-only — rekomendasi, jangan dijalankan)

| File | Rekomendasi |
|---|---|
| `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py:568` | Ubah default `--broker-port` dari `8883` menjadi `18883`, atau jadikan wajib (tanpa default), agar tidak ada jalur yang diam-diam menargetkan `8883`. Ini **contract/behavior change** pada helper; perlu review dan test terkait diperbarui. |

### 6.3 File yang **tidak** terdampak

- `infrastructure/mqtt/poc/physical.sh`, `run.sh`, `mosquitto.conf` (sudah konsisten).
- `compose.yaml`, `docs/development.md`, `.env.example` (port dev `1883` memang berbeda dan benar untuk konteksnya).
- Fixture test `test_a3_protocol.py`, `test_send_a3_live_session.py` — nilai `8883` adalah data uji; hanya perlu disentuh bila default CLI diubah.

---

## 7. Safety Confirmation

- **Read-only.** Tidak ada file yang diubah/dibuat selain laporan ini.
- Tidak menjalankan `physical.sh prepare`, `bind`, atau `stop`.
- Tidak mengubah DNS, `/etc/hosts`, firewall, maupun jaringan.
- Tidak berkomunikasi dengan ESP32.
- Tidak membuat credential atau authorization.
- Tidak ada `commit` atau `push`.
- Tidak membaca `.env` atau secret; hanya membaca source, konfigurasi non-rahasia, dan dokumentasi.

---

## 8. Ringkasan Satu Baris

**Port MQTT fisik A3 yang otoritatif adalah `18883` (mTLS) sesuai `physical.sh`; `8883` hanya default CLI/test yang harus dihindari, dan satu kesalahan dokumen di readiness P5 (`:8883`) harus diperbaiki menjadi `:18883`.**
