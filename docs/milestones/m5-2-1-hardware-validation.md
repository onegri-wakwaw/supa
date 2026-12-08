> **Current-status addendum (2026-12-08):** The original report below is a historical pre-flash assessment and must not be read as the current Lab-safe status. After this report, the Product Owner explicitly authorized persistent-backup verification, full 4 MiB erase, and Lab-safe installation on the existing prototype. The backup was verified at `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` (4,194,304 bytes, mode `0600`, SHA-256 `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d`). Lab-safe boot/READY/PING, disposable Wi-Fi association, UTC SYNC, on-device P-256 key generation, and CSR capture/profile validation were subsequently completed. Post-provisioning NVS/PHY readback remains unavailable; see [physical reprovisioning](m5-2-1-lab-safe-physical-reprovisioning.md) and [post-provisioning read-only inspection](m5-2-1-post-provisioning-read-only-inspection.md). No eFuse, Flash Encryption, or Secure Boot state was changed. The `production-security` profile remains blocked because Flash Encryption is not enabled; this addendum does not authorize changing eFuses or flashing that profile.

---

# M5.2.1 Phase A — Validasi Hardware ESP32

**Status keseluruhan: BLOCKED untuk validasi firmware fisik.** Audit repo, identifikasi board, pembacaan eFuse read-only, dan backup flash selesai. Firmware **tidak di-flash** karena Flash Encryption belum aktif pada board, sedangkan konfigurasi `production-security` yang dicatat dalam snapshot ini mensyaratkannya sudah aktif dan akan menolak boot. Tidak ada eFuse yang ditulis.

**Koreksi lingkup profile (2026-12-07):** laporan ini merekam penghalang profile `production-security` dan bukti hardware historis. Profile `lab-safe` yang terpisah kini menggunakan USB-UART serial-only dan belum diuji di hardware. Lihat [audit konsistensi Lab-safe](m5-2-1-lab-safe-consistency-audit.md); pembaruan dokumentasi/software ini tidak melakukan akses hardware atau meluluskan gate pre-flash.

## Lingkup dan batas keselamatan

- Repository: `onegri-wakwaw/supa`.
- Branch: `feat/m5.2.1-phase-a-esp32-poc`, bukan `main`.
- Branch difetch dan fast-forward ke `17bb75d3f7ed6cdb9955d93f7fa10b4d0ce6a44f`. Laporan ini satu-satunya perubahan lokal baru.
- Tidak ada flash, erase, perubahan eFuse, atau operasi tulis hardware. Tidak ada CA/credential/sertifikat tenant produksi.
- PR #13 tidak diubah dan tidak dilakukan merge. Status Draft/unmerged tidak diperiksa secara live pada validasi ini.

## Identitas board dan versi tool

| Properti | Hasil | Bukti |
|---|---|---|
| Chip | ESP32-D0WD-V3, revision 3.1 | Dibaca aktual dengan `esptool --chip esp32 chip-id`. |
| Crystal | 40 MHz | Dilaporkan aktual oleh esptool; `CONFIG_XTAL_FREQ=40` pada build. Bukan pengukuran osiloskop. |
| Flash | 4 MB, 3.3 V | Dibaca aktual dengan `esptool --chip esp32 flash-id`. |
| Modul/marking | Target disebut ESP32-WROOM-32U | Marking fisik modul belum dikonfirmasi secara visual. |
| USB-UART | Disebut Silicon Labs CP2102; `/dev/ttyUSB0` | Port digunakan untuk operasi serial; marking chip USB-UART belum dikonfirmasi secara visual. |
| ESP-IDF | 5.5.2 | `sdkconfig` dan `idf.py --version` dalam container menghasilkan v5.5.2. |
| esptool | 5.7.0 | `esptool version`. |
| espefuse | 5.7.0 | Banner `espefuse` lokal. |

## Backup flash dan SHA-256

Backup penuh dilakukan dengan pembacaan saja, setelah menjalankan shell pada grup `uucp` agar proses mewarisi izin device. Lokasi backup di luar repository:

`/tmp/supa-m521-hw.VW80j5/esp32-baseline.bin`

Perintah yang berhasil:

```bash
esptool --port /dev/ttyUSB0 --chip esp32 read-flash 0 0x400000 /tmp/supa-m521-hw.VW80j5/esp32-baseline.bin
chmod 600 /tmp/supa-m521-hw.VW80j5/esp32-baseline.bin
sha256sum /tmp/supa-m521-hw.VW80j5/esp32-baseline.bin
ls -lh /tmp/supa-m521-hw.VW80j5/esp32-baseline.bin
```

Hasil aktual:

- Esptool membaca `4,194,304` byte dari `0x00000000` sampai `0x00400000`.
- Ukuran: `4,194,304` byte (4.0 MiB).
- Permission file: `0600`; direktori privat dibuat dengan mode `0700`.
- SHA-256: `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d`.
- Isi file BIN tidak dibuka, dicetak, dikirim, atau diunggah. File berada di `/tmp`, tidak masuk Git.

## Kondisi eFuse aktual

`espefuse --chip esp32 --port /dev/ttyUSB0 summary` dijalankan secara read-only dan pembacaannya berhasil. Hasil sesuai baseline yang diberikan:

- `FLASH_CRYPT_CNT=0`, `FLASH_CRYPT_CONFIG=0` — Flash Encryption belum aktif.
- `ABS_DONE_0=false`, `ABS_DONE_1=false` — Secure Boot tidak aktif.
- `JTAG_DISABLE=false`; `UART_DOWNLOAD_DIS=false`.
- `DISABLE_DL_ENCRYPT=false`; `DISABLE_DL_DECRYPT=false`.
- `CODING_SCHEME=NONE`; `KEY_STATUS=false`.
- BLOCK1, BLOCK2, dan BLOCK3 terbaca seluruhnya nol.

Tidak ada `burn`, `write-protect`, perubahan key, atau operasi eFuse lainnya.

## Audit repository, target, dan konfigurasi

### Branch dan audit kode/config

- `git fetch origin feat/m5.2.1-phase-a-esp32-poc` dan `git merge --ff-only origin/feat/m5.2.1-phase-a-esp32-poc` berhasil; branch benar adalah branch POC.
- Audit mencakup `sdkconfig.defaults`, `sdkconfig`, `partitions.csv`, CMake component dependencies, `app_main.c`, CI workflow, size guard, dokumentasi POC, serta perilaku bootloader ESP-IDF 5.5.2.
- Workflow CI membangun firmware dan tes host; tidak ada langkah flash, erase, atau eFuse.
- Source aplikasi memanggil `nvs_flash_init()`, tetapi audit tidak menemukan pemanggilan API eFuse, erase NVS/flash, atau API Flash Encryption.

### Kompatibilitas target dan layout flash

- Target `CONFIG_IDF_TARGET="esp32"`; konfigurasi mendukung rentang revision minimum 0 sampai maksimum `399` (rev 3.99), jadi revision 3.1 tercakup.
- Crystal konfigurasi 40 MHz dan ukuran flash konfigurasi 4 MB sesuai dengan pembacaan aktual esptool.
- Partition-table offset `0x8000`, bootloader offset `0x1000`.
- `partitions.csv`: NVS `0x9000` ukuran `0x6000`; NVS keys `0xf000` ukuran `0x1000` dengan flag `encrypted`; PHY `0x10000` ukuran `0x1000`; factory app mulai `0x20000`, ukuran `2M`. Layout berada dalam flash 4 MB yang dibaca.

### Flash Encryption, NVS Encryption, Secure Boot, dan boot behavior

- `sdkconfig.defaults` mengaktifkan `CONFIG_SECURE_FLASH_ENC_ENABLED=y`, development mode, `CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED=y`, `CONFIG_NVS_ENCRYPTION=y`, dan `CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC=y`.
- CI memeriksa bahwa konfigurasi NVS encryption dan perlindungan key dengan Flash Encryption benar-benar ada pada sdkconfig hasil build.
- Source bootloader ESP-IDF 5.5.2 (`bootloader_utility.c` dan `flash_encryption/flash_encrypt.c`) secara eksplisit menolak boot ketika Flash Encryption tidak aktif dan `SECURE_FLASH_REQUIRE_ALREADY_ENABLED` disetel. Dengan kondisi eFuse aktual `FLASH_CRYPT_CNT=0`, firmware ini akan gagal boot/reboot dan NVS encryption runtime tidak dapat diuji.
- Source ESP-IDF juga menjelaskan bahwa opsi require-already-enabled mencegah jalur bootloader yang bila opsi itu tidak disetel dapat membuat encryption key eFuse, mengenkripsi isi flash, dan mengaktifkan Flash Encryption. Ini audit source, bukan observasi runtime pada board.
- `CONFIG_SECURE_BOOT` tidak aktif dan Secure Boot eFuse tidak aktif.
- Kesimpulan: firmware saat ini **tidak aman untuk diuji pada board ini**. Jangan flash. Jangan menghapus guard, menurunkan persyaratan, atau membakar eFuse sebagai jalan pintas. Persetujuan flashing saja tidak menghilangkan konflik ini; konfigurasi/target pengujian yang aman perlu ditetapkan dan diaudit dahulu.

### Bootloader size

Bukti CI run #420 yang dicatat pada laporan POC menunjukkan bootloader `0x6ef0` byte, limit turunan `0x7000`, headroom `0x110`. Guard minimum `0x100`, sehingga hanya `0x10` byte di atas batas. Angka ini berasal dari CI software, bukan build ulang atau pengukuran hardware di sini. Guard tidak diturunkan; margin tetap risiko serius sebelum firmware growth atau field test.

## Perintah dan hasil

- `esptool version` — `esptool v5.7.0`.
- `espefuse --chip esp32 --port /dev/ttyUSB0` — banner `espefuse v5.7.0`.
- `idf.py --version` dalam container `espressif/idf:v5.5.2` — `ESP-IDF v5.5.2`.
- `esptool --port /dev/ttyUSB0 --chip esp32 chip-id` — PASS; chip, revision, crystal, dan MAC terbaca.
- `esptool --port /dev/ttyUSB0 --chip esp32 flash-id` — PASS saat dijalankan berurutan; flash 4 MB, 3.3 V.
- `espefuse --chip esp32 --port /dev/ttyUSB0 summary` — PASS saat dijalankan berurutan; nilai eFuse di atas.
- `esptool --port /dev/ttyUSB0 --chip esp32 read-flash 0 0x400000 /tmp/supa-m521-hw.VW80j5/esp32-baseline.bin` — PASS; 4,194,304 byte dibaca.
- `chmod 600`, `sha256sum`, `ls -lh`, dan `stat` pada file backup — PASS; mode dan ukuran sesuai.

Akses awal gagal karena sesi shell belum membawa grup baru. `getent group uucp` menunjukkan akun `carone` tergabung; `newgrp uucp` subshell berhasil mendapat akses. Identifikasi chip awal berhasil, sementara dua perintah serial yang diluncurkan bersamaan gagal exclusive-lock. Semua pembacaan berikutnya dilakukan berurutan dan berhasil. Tidak ada perubahan permission perangkat atau grup oleh validasi ini.

## Hasil tes per tahap

| Tahap/tes | Status | Hasil |
|---|---|---|
| A — branch POC, fetch dan sinkronisasi | **PASS** | Fast-forward ke `17bb75d`; tidak bekerja pada `main`. |
| A — identifikasi aktual chip/revision/crystal/flash | **PASS** | Dibaca dari hardware; sesuai target konfigurasi. |
| A — layout partition dan target | **PASS (konfigurasi)** | Sesuai ESP32 rev 3.1 dan flash 4 MB aktual. |
| A — audit security config/bootloader | **FAIL untuk kelayakan flashing** | Flash Encryption belum aktif sedangkan firmware menolak boot bila belum aktif; margin bootloader juga hanya `0x110`. |
| B — backup flash 4 MB read-only | **PASS** | 4,194,304 byte, mode `0600`, lokasi privat luar repo; SHA-256 dicatat. |
| B — pembacaan ulang eFuse read-only | **PASS** | Berhasil; sesuai baseline, tidak ada eFuse yang ditulis. |
| C — tidak ada operasi eFuse/erase otomatis pada konfigurasi saat ini | **PASS (audit statis)** | Guard require-already-enabled akan menolak boot alih-alih menjalankan aktivasi otomatis; bukan bukti runtime. |
| C — prosedur aman untuk flashing board ini | **BLOCKED** | Board belum memiliki Flash Encryption; firmware akan gagal boot. Firmware tidak di-flash. |
| D.1 — boot/UART logging | **NOT TESTED** | Tidak flash; tidak ada log UART firmware. |
| D.2 — NVS read/write/persistence | **NOT TESTED** | Runtime hardware belum dilakukan. |
| D.3–D.7 — BLE, Security 2, PoP salah/unik, Wi-Fi | **NOT TESTED** | Tidak ada sesi provisioning hardware. |
| D.8–D.10 — private key, CSR CN/SAN, ekspor | **NOT TESTED** | Hasil CSR host/CI bukan bukti hardware. |
| D.11–D.12 — sertifikat, chain, key, SAN, EKU, validity | **NOT TESTED** | Tidak ada issuer/sertifikat pada perangkat. |
| D.13–D.14 — MQTT mTLS, reconnect, reboot persistence | **NOT TESTED** | Tidak ada koneksi MQTT dari board. |

Tidak ada bukti log UART yang relevan untuk dilampirkan: firmware tidak dijalankan pada board. Hasil build/CI tidak dinyatakan sebagai tes hardware.

## Risiko, blocker, dan tindak lanjut

1. Firmware saat ini tidak boleh di-flash pada board ini karena `FLASH_CRYPT_CNT=0` dan `SECURE_FLASH_REQUIRE_ALREADY_ENABLED=y`; bootloader menolak boot.
2. Backup 4 MB telah tersedia pada path privat yang tercantum. Pertahankan di luar repo dan jangan unggah.
3. Marking fisik ESP32-WROOM-32U dan Silicon Labs CP2102 belum dikonfirmasi visual.
4. Bootloader hanya punya headroom `0x110`, nyaris batas guard `0x100`; jangan kurangi guard.
5. Semua tes runtime Tahap D tetap belum dilakukan. Tidak ada enrollment produksi, CA produksi, credential tenant, atau sertifikat produksi yang digunakan.
6. Tindak lanjut sebelum validasi hardware: konfirmasi marking fisik, lalu tetapkan dan audit konfigurasi/prosedur uji yang aman untuk kondisi eFuse aktual. Jangan flash sampai konfigurasi terbukti aman dan Product Owner memberikan persetujuan flashing eksplisit secara terpisah.
