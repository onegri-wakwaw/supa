# M5.2.1-A3 — Helper Broker Port Default Correction

**Repository:** `onegri-wakwaw/supa`
**Branch:** `feat/m5.2.1-phase-a-esp32-poc` (tidak berubah)
**PR:** #13 (open; tidak di-merge)
**Sifat:** perubahan kode + test. Tidak ada operasi hardware/credential.
**Waktu:** 2026-12-09 (local WIB)

Tujuan: menghilangkan risiko helper `send_a3_live_session.py` mengarahkan koneksi
physical A3 ke port yang salah ketika `--broker-port` tidak diberikan. Port fisik
A3 otoritatif = **18883 (TLS/mTLS)**.

---

## 1. Audit Sebelum Perubahan

### 1.1 Helper — `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py`

| Baris (sebelum) | Isi | Peran |
|---|---|---|
| 568 | `parser.add_argument("--broker-port", type=int, default=8883)` | **Default CLI salah** (8883) |
| 307–308 | `if not 1 <= broker_port <= 65535: raise ValueError(...)` | Validasi rentang port di frame builder |
| 323 | `frames.append(f"BROKER\|{broker_host}\|{broker_port}\|{broker_server_name}")` | Frame membawa nilai yang dipass |
| 735 | `broker_port=args.broker_port` | Nilai dari parsing CLI diteruskan ke builder |

Kesimpulan: frame **sudah** memakai nilai hasil parsing CLI (`args.broker_port`); masalahnya hanya default `8883`.

### 1.2 Pemanggil helper

- `infrastructure/mqtt/poc/README.md:143` → `--broker-port "$MQTT_POC_PORT"` (eksplisit).
- `docs/milestones/m5-2-1-a3-physical-test-runbook.md:346` → `--broker-port "$MQTT_POC_PORT"` (eksplisit).
- `infrastructure/a3-lab/README.md` dan `docs/.../m5-2-1-a3-https-api-validation.md` menyebut flag, **tanpa** menyatakan default.
- **Tidak ada pemanggil runtime lain** yang mengandalkan default `8883`.

### 1.3 Test yang menguji `--broker-port`

- `firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py` — memanggil `build_a3_material_frames` dengan `broker_port=8883` **eksplisit** (baris 100, 129, 147, 167, 179) dan `70000` (baris 191, uji penolakan). **Tidak ada** test yang memverifikasi default parser.
- `firmware/m5_2_1_phase_a/tools/test_a3_protocol.py` — fixture protokol host-only `BROKER|127.0.0.1|8883|localhost` (baris 86, 138, 140, 156, 166, 196) dan penolakan `0`/`65536`/nama buruk. Menguji **parser protokol firmware**, bukan default CLI helper.

### 1.4 Klasifikasi port

| Konteks | Port | Catatan |
|---|---|---|
| Physical A3 | **18883 (TLS/mTLS)** | Otoritatif (`physical.sh:8,127,139`, `require_certificate true`) |
| Disposable harness | 18883 (TLS) | Hanya loopback `127.0.0.1` (`run.sh:6,225,238`) |
| Dev Compose | 1883 (plaintext) | `compose.yaml:40`, `allow_anonymous true` |
| Fixture host-only | 8883 | Nilai contoh eksplisit pada test; bukan konfigurasi broker |

### 1.5 Dokumentasi yang menyebut default helper = 8883

- **Tidak ada dokumentasi operasional** yang secara eksplisit menyatakan default helper `8883`. Satu-satunya penyebutan adalah
  `docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md` — **laporan audit historis** yang mencatat kondisi sebelum perbaikan; **tidak diubah** sesuai instruksi.

---

## 2. Perubahan yang Diterapkan

### 2.1 Kode — `send_a3_live_session.py`

```diff
-    parser.add_argument("--broker-port", type=int, default=8883)
+    parser.add_argument("--broker-port", type=int, default=18883,
+                        help="MQTT broker port (physical A3 broker is 18883 over TLS/mTLS)")
```

- Default diubah **8883 → 18883**.
- Override CLI tetap didukung (`--broker-port <n>`).
- Nilai frame `BROKER\|host\|port\|name` tetap memakai `args.broker_port` (hasil parsing CLI) — **tidak diubah**.
- Protokol frame dan firmware **tidak diubah**.

### 2.2 Test — `test_send_a3_live_session.py`

Ditambahkan kelas `A3BrokerPortDefaultTests` (2 test baru):

1. `test_default_broker_port_is_authoritative_18883` — `build_argument_parser().parse_args(...)` tanpa `--broker-port` menghasilkan `broker_port == 18883`.
2. `test_explicit_broker_port_override_flows_into_the_broker_frame` — dengan `--broker-port 18885` (port non-default dinyatakan eksplisit), hasil parsing = `18885` dan frame berisi `BROKER\|mqtt-poc.home.arpa\|18885\|mqtt-poc.home.arpa`.

Fixture `8883` yang sudah ada pada test frame/protokol **dipertahankan** (bukan diubah untuk membuat test lulus). Nilai `8883` di sana justru membuktikan frame memakai **nilai eksplisit yang dipass**, bukan default.

### 2.3 Dokumentasi

Tidak ada perubahan dokumentasi pada pekerjaan ini: tidak ada dokumentasi operasional yang menyebut default helper `8883`, dan laporan audit historis tidak disentuh.

---

## 3. Validasi

Dijalankan dari `firmware/m5_2_1_phase_a/tools` dengan venv repository (Python 3.14.10, cryptography 51.0.1):

| Perintah | Hasil |
|---|---|
| `.venv/bin/python -m unittest -v test_send_a3_live_session.py test_a3_protocol.py` | **PASS — 27 tests OK** (19 `test_send_a3_live_session` + 8 `test_a3_protocol`) |
| `.venv/bin/ruff check firmware/.../send_a3_live_session.py` | **PASS — All checks passed** |
| `.venv/bin/ruff check firmware/.../test_send_a3_live_session.py` | **1 error B023 (PRE-EXISTING)** — lihat catatan |

Dua test baru terkonfirmasi lulus:
```
test_default_broker_port_is_authoritative_18883 (test_send_a3_live_session.A3BrokerPortDefaultTests) ... ok
test_explicit_broker_port_override_flows_into_the_broker_frame (test_send_a3_live_session.A3BrokerPortDefaultTests) ... ok
```

**Catatan ruff B023 (tidak diperbaiki):** `B023 Function definition does not bind loop variable 'candidate'` pada `test_send_a3_live_session.py` (baris 309 sebelum, 355 sesudah penyisipan). Dibuktikan **sudah ada di HEAD**:
```
git show HEAD:firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py | \
  .venv/bin/ruff check --stdin-filename firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py -
→ B023 ... test_send_a3_live_session.py:309:72
```
Error ini **bukan berasal dari perubahan ini** dan tidak berada dalam diff; memperbaikinya adalah refactor tak terkait (AGENTS.md: hindari refactor tak terkait). CI hanya menjalankan `ruff check backend`, sehingga firmware tidak diblokir.

**Klaim yang TIDAK dibuat:** tidak ada pengujian fisik ESP32, tidak ada klaim validasi hardware.

---

## 4. Git

### 4.1 Status SEBELUM perubahan ini

```
 M docs/milestones/m5-2-1-a3-physical-readiness.md      (dari tugas dokumentasi sebelumnya)
 M infrastructure/mqtt/poc/README.md                    (dari tugas dokumentasi sebelumnya)
?? android/gradle/                                       (untracked pra-ada)
?? android/gradlew                                       (untracked pra-ada)
?? docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md   (untracked, hasil audit)
?? docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md     (untracked, laporan preflight)
```

### 4.2 Status SESUDAH perubahan ini

```
 M docs/milestones/m5-2-1-a3-physical-readiness.md
 M firmware/m5_2_1_phase_a/tools/send_a3_live_session.py        ← TUGAS INI
 M firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py   ← TUGAS INI
 M infrastructure/mqtt/poc/README.md
?? android/gradle/
?? android/gradlew
?? docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md
?? docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md
?? docs/milestones/m5-2-1-a3-helper-port-default-fix.md        ← LAPORAN INI
```

### 4.3 File yang berubah pada tugas ini

- `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py` (kode, 3 baris).
- `firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py` (test, +46 baris).
- `docs/milestones/m5-2-1-a3-helper-port-default-fix.md` (laporan ini, baru).

Dua file dokumentasi yang tampak `M` (`m5-2-1-a3-physical-readiness.md`, `infrastructure/mqtt/poc/README.md`) berasal dari tugas **Documentation Consistency Fix** sebelumnya dan **tidak disentuh** pada tugas ini.

### 4.4 Diff (perubahan tugas ini)

```diff
diff --git a/firmware/m5_2_1_phase_a/tools/send_a3_live_session.py
@@ -565,7 +565,8 @@ def build_argument_parser() -> argparse.ArgumentParser:
     parser.add_argument("--broker-host", required=True)
-    parser.add_argument("--broker-port", type=int, default=8883)
+    parser.add_argument("--broker-port", type=int, default=18883,
+                        help="MQTT broker port (physical A3 broker is 18883 over TLS/mTLS)")
     parser.add_argument("--broker-server-name", required=True)

diff --git a/firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py
@@ import block @@
     build_a3_material_frames,
+    build_argument_parser,
@@ +208,51 @@ (new class A3BrokerPortDefaultTests with 2 tests)
```

`git diff --stat` (termasuk dua file dokumen tugas sebelumnya):
```
 docs/milestones/m5-2-1-a3-physical-readiness.md    |  8 +++-
 .../m5_2_1_phase_a/tools/send_a3_live_session.py   |  3 +-
 .../tools/test_send_a3_live_session.py             | 46 ++++++++++++++++++++++
 infrastructure/mqtt/poc/README.md                  |  8 ++++
 4 files changed, 63 insertions(+), 2 deletions(-)
```

---

## 5. Konfirmasi Keselamatan

- Tidak menjalankan helper terhadap ESP32; **tidak ada operasi hardware**.
- Tidak menjalankan `physical.sh prepare`/`bind`/`stop`.
- Tidak membuat authorization, token, atau credential.
- Tidak mengubah DNS, firewall, `/etc/hosts`, atau konfigurasi jaringan.
- Tidak membaca `.env` atau secret.
- Tidak mengubah firmware (C), broker listener, atau Docker Compose.
- Protokol frame `BROKER\|host\|port\|name` **tidak diubah**.
- `main` tidak diubah; **tidak ada commit, push, atau merge**.
- File untracked yang sudah ada **tidak dihapus, ditimpa, atau dimasukkan ke commit**.

---

## 6. Ringkasan

**PASS.** Default `--broker-port` helper kini **18883 (TLS/mTLS)** dengan override CLI tetap berfungsi dan nilai hasil parsing CLI tetap diteruskan ke frame. Test baru membuktikan default dan override; total **27 test lulus**. Tidak ada perubahan dokumentasi operasional yang diperlukan (audit historis dibiarkan utuh). Berhenti menunggu review sebelum commit/push.
