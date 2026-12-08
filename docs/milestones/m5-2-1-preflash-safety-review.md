> **Superseding status addendum (2026-12-08):** The NO-GO recommendation below was correct for its 2026-12-07 checkpoint, but its prerequisites were subsequently addressed for the **Lab-safe profile only**. The Product Owner designated and verified a persistent backup at `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` (4 MiB, mode `0600`, SHA-256 `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d`) and explicitly authorized full flash erase/reprovisioning of the disposable prototype. Lab-safe boot and the later Wi-Fi/SYNC/CSR flow were physically exercised. Therefore the old statement that the backup was unverified and no hardware operation had occurred is historical, not current. This does **not** establish post-provisioning NVS/PHY cleanliness: the later no-reset inspection failed to synchronize and stopped without resetting the board. The production-security profile remains a separate NO-GO because Flash Encryption is inactive and its boot guard requires it already enabled. No eFuse change or production-security flash is authorized. See [physical reprovisioning](m5-2-1-lab-safe-physical-reprovisioning.md), [post-provisioning inspection](m5-2-1-post-provisioning-read-only-inspection.md), and [current hardware status](m5-2-1-hardware-validation.md).

---

# M5.2.1 — Pre-flash Safety Review

**Review date:** 2026-12-07
**Recommendation:** **NO-GO** untuk meminta persetujuan flashing pada board ini saat ini. Ini rekomendasi kelayakan, bukan izin operasi perangkat.

**Dokumentasi lanjutan (2026-12-07):** audit [Lab-safe consistency/source/software](m5-2-1-lab-safe-consistency-audit.md) memperbaiki konflik dokumen berikutnya yang menyebut Lab-safe BLE: entry point Lab-safe saat ini serial USB-UART-only. Catatan source pada review historis di bawah adalah snapshot saat itu; tidak ada inspeksi perangkat/NVS baru atau pelonggaran gate. NO-GO tetap berlaku.

## Ringkasan keputusan

Backup flash belum diverifikasi pada media persisten yang ditentukan operator. File backup historis di `/tmp` masih tampak ada dengan ukuran 4 MiB dan mode privat, tetapi lokasi `/tmp` tidak membuktikan bahwa operator sudah memindahkan salinan ke media persisten aman. Lokasi tujuan tidak diberikan; SHA-256 tidak dihitung ulang. Sesuai gate tugas, **inspeksi perangkat/NVS tidak dilakukan**.

Karena isi flash/NVS aktual tidak diketahui dan bisa memuat residu firmware sebelumnya, jangan rekomendasikan flashing pada board ini. NO-GO tetap berlaku sampai operator menentukan path backup persisten, salinan tersebut lolos ukuran/hash, inspeksi NVS read-only yang sesuai dilakukan terhadap layout yang benar-benar digunakan, dan risiko residu dinilai. Jika itu tidak bisa dilakukan secara aman, gunakan board terpisah yang baseline-nya dapat dibuktikan bersih.

## 1. Backup verification

| Item | Hasil |
|---|---|
| Lokasi persisten dari operator | **Belum diberikan**. Tidak ditebak atau dicari di lokasi lain. |
| Backup historis di `/tmp` | Keberadaan, metadata ukuran `4,194,304` byte, dan permission `0600` diperiksa. Ini bukan lokasi persisten terkonfirmasi. |
| Hash yang sebelumnya tercatat | `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d` pada laporan hardware lama. Nilai tersebut **tidak diverifikasi ulang dalam review ini**. |
| SHA-256 pada media persisten | **Tidak dihitung**; path operator belum ada. |
| Hasil backup gate | **BLOCKED / belum lulus**. Isi backup tidak dibuka, dibaca, atau disalin. |

Tidak ada pemindahan backup otomatis. Operator perlu memberikan path absolut media persisten di luar repository dan memastikan permission serta kebijakan penyimpanannya. Setelah itu verifikasi terpisah harus menghitung ukuran dan SHA-256 lalu mencocokkan dengan nilai yang diharapkan sebelum tindakan perangkat apa pun.

## 2. Inspeksi perangkat dan NVS

**Status: NOT PERFORMED — dihentikan sebelum koneksi USB-UART.** Tidak ada `esptool read-flash`, dump partisi, NVS parser, operasi serial, atau akses hardware dalam review ini. Tidak ada nilai SSID, password, credential, key, sertifikat, token, atau data aplikasi yang dicetak.

| Pertanyaan | Hasil review |
|---|---|
| NVS partisi aktual pada board | **Tidak diketahui**; partition table firmware yang benar-benar terpasang belum diidentifikasi. |
| Alamat/ukuran NVS aktual | **Tidak diketahui**. |
| Struktur/status entry NVS | Tidak diperiksa; jumlah entry aktif/tidak aktif tidak diketahui. |
| Wi-Fi SSID/password | Tidak dicari atau diperiksa; keberadaan/residu tidak dapat dikesampingkan. |
| MQTT credential/sertifikat/private key | Tidak diperiksa; keberadaan/residu tidak dapat dikesampingkan. |
| Token, PoP, verifier, konfigurasi aplikasi, data firmware lama | Tidak diperiksa; kategori-kategori tersebut tidak dapat dinyatakan bersih. |
| NVS parser dan cakupan | Tidak dijalankan. Pencarian string biasa juga tidak dilakukan dan tidak akan dianggap cukup untuk menyatakan NVS bersih. |

### Layout yang tersedia sebagai referensi repository saja

Layout berikut adalah **konfigurasi yang tercatat di source**, bukan bukti layout aktual board:

| Profile/table repository | NVS | Partisi lain yang relevan | Batas klaim |
|---|---|---|---|
| `production-security`: `firmware/m5_2_1_phase_a/partitions.csv` | `0x9000`, `0x6000` | `nvs_keys 0xf000/0x1000` (flag `encrypted`), `phy_init 0x10000/0x1000`, factory `0x20000/2M` | Table firmware lama yang dicek-in; belum dibuktikan cocok dengan image yang pernah dipasang pada board. |
| `lab-safe`: `firmware/m5_2_1_phase_a/profiles/lab-safe/partitions.csv` | `0x9000`, `0x6000` | `phy_init 0xf000/0x1000`, factory `0x20000/2M`; tidak ada `nvs_keys` | Table image Lab-safe yang baru diusulkan/diimplementasikan dalam branch, bukan partisi baseline board. |

Jangan memilih offset dari salah satu tabel di atas untuk membaca NVS board sebelum partition table aktual diverifikasi. Setelah backup gate lulus, prosedur berikutnya harus membaca sumber flash secara read-only, mengidentifikasi tabel yang benar-benar tertanam/terpasang beserta firmware yang sesuai, lalu memakai parser NVS yang kompatibel dengan versi ESP-IDF, format entry, dan status enkripsinya. Bila NVS dienkripsi dan key yang sah tidak tersedia, hasilnya **uninspectable**, bukan “bersih”; jangan mencoba recovery/brute force atau menebak key.

### Potensi residu

Source profile `production-security` di repository secara historis menyimpan Security 2 salt/verifier, private key PEM, CSR, dan synthetic UUID melalui NVS API; provisioning Wi-Fi default component juga menggunakan penyimpanan flash. Ini menunjukkan kategori residu yang mungkin jika firmware itu pernah dijalankan. **Tidak ada bukti bahwa image/profile tersebut pernah dipasang atau data tersebut ada pada board.** Tidak pula ada bukti bahwa NVS aktual kosong. Tanpa pemeriksaan parser terhadap baseline yang benar, residu tidak dapat dikesampingkan.

## 3. Review statis Lab-safe dan canary

Review di bawah hanya membaca source/config/test yang ada pada branch; build, tes, perangkat, dan flash readback tidak dilakukan. Karena backup gate belum lulus, semua butir ini **bukan bukti runtime**.

| Area | Hasil review source/config | Batas/verifikasi yang masih dibutuhkan |
|---|---|---|
| Pemisahan build | `main/CMakeLists.txt` memilih entry point Lab-safe bila `CONFIG_SUPA_PROFILE_LAB_SAFE`; profile memiliki defaults/partition table sendiri, sementara `sdkconfig.defaults` dan `partitions.csv` production tetap terpisah. | Build/profile validator CI tidak dijalankan di review ini. |
| Wi-Fi storage | `app_main_lab_safe.c` menetapkan `wifi_init.nvs_enable = 0`, memilih `WIFI_STORAGE_RAM` sebelum `esp_wifi_start()` dan sebelum `esp_wifi_set_config()`. Source tidak memanggil `WIFI_STORAGE_FLASH`. `profiles/lab-safe/sdkconfig.defaults` menetapkan `CONFIG_ESP_WIFI_NVS_ENABLED=n`. | Hanya review source/defaults; config hasil generator dan perilaku driver belum diamati. Host source test yang ada tidak membuktikan flash readback. |
| Persistensi app credentials | Entry point Lab-safe yang ditinjau tidak memanggil NVS API (`nvs_set_*`, `nvs_open`, dll.). Tidak ditemukan API hapus/reset NVS atau `esp_wifi_restore()` dalam entry point. | Komponen/system writers dan konfigurasi PHY hasil build belum diaudit runtime. PHY calibration dapat memiliki perilaku NVS tersendiri; NVS tidak boleh diasumsikan tidak pernah ditulis atau kosong. |
| UUID/private key | UUID v4 dan ECDSA P-256 private key dibuat di RAM; source tidak men-serialize private key PEM. CSR dibuat dan divalidasi di RAM. | Tidak diuji pada hardware. Key/context globals tidak dibersihkan pada jalur sukses yang berakhir dalam loop idle; reset/power-off mengakhiri masa hidup volatile, tetapi zeroisasi saat teardown belum ada. |
| Ekspor CSR | UART mengeluarkan PEM CSR publik di antara marker CSR; tidak ada ekspor private key pada source. | Hanya inspeksi source; belum menangkap/memvalidasi CSR firmware board. |
| Wi-Fi credential input | Host tool meminta password melalui `getpass` dan mengirim frame hex. Firmware mendekode ke `wifi_config_t`, lalu membersihkan buffer aplikasi sebelum `esp_wifi_set_config()`. | Hex bukan enkripsi. Frame CRC32 hanya deteksi korupsi, bukan autentikasi/kerahasiaan. Siapa pun yang dapat merekam jalur UART dapat memulihkan SSID/password. Trust boundary-nya akses fisik USB-UART terkontrol; gunakan hanya jaringan disposable. |
| BLE/Security 2/PoP | Entry point Lab-safe aktual **tidak memakai BLE, protocomm, Security 2, atau PoP**; profile mematikan Bluetooth/NimBLE. | Ini menyimpang dari narasi BLE Security 2 pada milestone docs; tidak ada uji PoP benar/salah dalam profile saat ini. |
| Token/credential produksi | Tidak tampak token issuer, CA key, atau credential produksi pada Lab-safe entry point/tool yang ditinjau. | Ini bukan pemeriksaan seluruh flash board atau jaminan bahwa residu lama tidak ada. |
| MQTT/certificate install | Firmware Lab-safe yang ditinjau berhenti pada CSR; tidak ada implementasi MQTT mTLS/credential certificate di entry point tersebut. | Tidak diuji; tidak ada klaim integrasi hardware. |
| Canary | Tes host `test_send_lab_wifi.py` memeriksa frame hex/CRC dan bahwa SSID/password tidak hadir sebagai teks biasa pada frame; source tests memeriksa beberapa symbol/pola larangan. | Tes tidak dijalankan. Frame masih dapat didekode; tidak ada canary firmware-to-flash scan atau pembuktian bahwa credential tak muncul pada dump perangkat. |
| Profile production | Pada tree bersih yang ditinjau, perubahan lokal tidak ada; commit `1296f73` menambah implementasi/profile Lab-safe terpisah. File production defaults dan partition table tidak berubah pada commit tersebut. | Tidak ada build/CI ulang dalam review ini. |

### Ketidaksesuaian source dan dokumentasi

Pada tree `1296f73569dafa223a530820dced5a51c4050828`, `app_main_lab_safe.c` memakai provisioning USB-UART serial-only, sedangkan bagian “Current implementation status” dalam `docs/milestones/m5-2-1-phase-a-poc.md` masih menyebut Lab-safe BLE Security 2, endpoint `custom-data`, serta PoP. Klaim tersebut tidak sesuai entry point aktual yang ditinjau dan tidak diperbaiki pada snapshot laporan ini. Inkonsistensi historis itu telah diperbaiki oleh [audit konsistensi Lab-safe](m5-2-1-lab-safe-consistency-audit.md); profile production-security BLE tetap terpisah.

## 4. Identifikasi hardware

Mengacu pada laporan hardware read-only sebelumnya (bukan pembacaan ulang dalam review ini):

| Properti | Catatan |
|---|---|
| Chip | ESP32-D0WD-V3, revision 3.1 — telah dilaporkan dari pembacaan esptool sebelumnya. |
| Flash | 4 MiB, 3.3 V — telah dilaporkan dari pembacaan esptool sebelumnya. |
| Crystal | 40 MHz — telah dilaporkan oleh alat; bukan pengukuran osiloskop. |
| Module target | ESP32-WROOM-32U adalah target yang dimaksud. **Marking modul belum dikonfirmasi secara visual.** Chip ID tidak cukup untuk menentukan tipe modul. |
| USB-UART | `/dev/ttyUSB0` sebelumnya dipakai; chip disebut CP2102, tetapi **marking fisik belum dikonfirmasi secara visual**. Port/serial tidak diuji ulang. |

Identitas di atas adalah catatan inspeksi lama; konfirmasi visual modul dan USB-UART masih terbuka.

## 5. Risiko dan keterbatasan

1. **Residu flash/NVS tidak diketahui:** partisi atau data lama bisa mengandung kredensial/material sensitif; tanpa inspection parser tidak aman menyatakan board layak di-flash.
2. **Backup persisten belum terverifikasi:** hash lama tidak menggantikan verifikasi baru atas salinan yang dipilih operator.
3. **Layout tidak terbukti:** tabel repository bukan bukti tabel firmware yang sedang/sempat terpasang.
4. **UART bukan kanal terenkripsi:** hex + CRC32 tidak menjaga kerahasiaan/integritas autentik terhadap operator lain. Akses kabel/host dan jaringan uji harus dibatasi.
5. **Runtime dan config belum dibuktikan:** `sdkconfig.defaults` bukan generated sdkconfig; tidak ada build/tes/perangkat dalam review ini.
6. **PHY/non-app persistence:** aplikasi Lab-safe tidak memanggil NVS, tetapi konfigurasi/komponen PHY dapat menulis calibration data non-secret. Jangan menyatakan “tidak ada flash writes sama sekali” tanpa audit target lebih lanjut.
7. **Pembersihan RAM terbatas:** secret Wi-Fi berada sementara di RAM/driver. Jalur sukses CSR tidak melakukan zeroization/teardown penuh sebelum loop idle; JTAG/UART dan akses fisik board terbuka.
8. **Dokumentasi tidak sinkron:** narasi BLE Security 2 tidak mewakili entry point Lab-safe aktual serial-only.
9. **Module marking belum diverifikasi:** WROOM-32U/CP2102 tidak disimpulkan dari chip/port saja.

## 6. Aktivitas yang dilakukan / tidak dilakukan

- Memeriksa status, branch, dan history repository POC.
- Fetch dan fast-forward **hanya** branch `feat/m5.2.1-phase-a-esp32-poc` dari commit lokal `63a11be6d769eef51dc7f9c4e8cfae1271079952` ke remote `1296f73569dafa223a530820dced5a51c4050828` yang ditentukan user; tidak menyentuh `main`.
- Membaca source/profile/tabel/tes Lab-safe secara statis.
- Memeriksa metadata file backup `/tmp` untuk keberadaan, ukuran, dan mode saja; tidak menghitung hash, tidak membuka isinya, dan tidak memindahkannya.
- Tidak melakukan build atau menjalankan unit/host tests.
- Tidak membuka serial, membaca chip/flash/eFuse, menggunakan NVS parser, atau menginspeksi isi backup.
- Tidak menulis/erase flash, mengubah eFuse, atau menggunakan credential/CA produksi.
- Tidak mengubah firmware/profile/production-security, `main`, atau status/merge PR #13. Perubahan deliverable hanya laporan ini.

## 7. Rekomendasi dan prasyarat berikutnya

**Keputusan: NO-GO untuk permintaan persetujuan flashing pada tahap ini.** Jangan flash image apa pun pada board ini sekarang. Rekomendasi ini bukan otorisasi untuk melakukan operasi hardware.

Untuk meninjau ulang kelayakan:

1. Operator memberikan path absolut backup pada media persisten aman di luar repository; verifikasi ukuran tepat 4,194,304 byte dan SHA-256 expected tanpa menampilkan/menyalin isi.
2. Baru setelah backup terverifikasi, rencanakan pembacaan flash **read-only** dan identifikasi partition table serta image sebelumnya. Jangan menebak offset dari salah satu profile repository.
3. Inspeksi partisi NVS dengan parser yang cocok terhadap versi/format firmware serta status enkripsi. Laporkan kategori/jumlah secara redacted. Jika NVS tidak dapat didekripsi/diinspeksi, status tetap unknown dan rekomendasi tetap NO-GO.
4. Tinjau ulang residual secret lama dan apakah jaringan UART/canary dapat dibatasi; jangan menggunakan `erase-flash` atau reset NVS sebagai solusi.
5. Rekonsiliasi ketidaksesuaian klaim BLE vs USB-UART dan tutup gap teardown/log/PHY pada implementasi melalui review terpisah.
6. Hanya setelah bukti backup/NVS dan audit implementasi lengkap, siapkan permintaan persetujuan Product Owner untuk **image Lab-safe tertentu**. Persetujuan tersebut terpisah dari laporan ini. Tidak ada persetujuan flashing yang diberikan.

## Git record

Laporan ini ditujukan ke branch `feat/m5.2.1-phase-a-esp32-poc`, yang berada pada commit `1296f73569dafa223a530820dced5a51c4050828` sebelum perubahan dokumentasi ini. Commit laporan dan sinkronisasi remote dicatat setelah review. PR #13 tetap tidak disentuh dan tidak di-merge.
