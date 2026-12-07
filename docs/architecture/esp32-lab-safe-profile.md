# ESP32 Lab-Safe Firmware Profile — M5.2.1 Phase A

**Status:** Lab-safe USB-UART software slice implemented; awaiting CI and hardware acceptance. No Bluetooth capability is required for the Lab-safe transport. The separate `production-security` profile remains unchanged.

## 1. Kondisi hardware dan batas keamanan

Target desain adalah ESP32-D0WD-V3 revision 3.1, crystal 40 MHz, flash aktual 4 MiB pada 3.3 V; modul dimaksudkan ESP32-WROOM-32U tetapi marking fisiknya belum dikonfirmasi. ESP-IDF yang dipin adalah 5.5.2; `esptool`/`espefuse` 5.7.0. Pembacaan aktual menunjukkan `FLASH_CRYPT_CNT=0`, `FLASH_CRYPT_CONFIG=0`, `ABS_DONE_0/1=false`, `JTAG_DISABLE=false`, `UART_DOWNLOAD_DIS=false`, `CODING_SCHEME=NONE`, `KEY_STATUS=false`, dan BLOCK1–BLOCK3 nol.

Backup penuh flash yang sudah tersedia di luar repository:

- `/tmp/supa-m521-hw.VW80j5/esp32-baseline.bin`
- ukuran 4,194,304 byte (4 MiB), permission `0600`
- SHA-256 `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d`

File backup tidak menjadi input build dan tidak boleh masuk Git atau diunggah.

**Implikasi:** Lab-safe tidak dapat mengklaim proteksi Flash Encryption, Secure Boot, perlindungan RAM dari JTAG/debug, anti-rollback, key non-exportable, atau keamanan setara production. UART download, JTAG, dan akses fisik tetap terbuka. Lab-safe hanya menghindari penyimpanan credential/device private key yang dibuat selama test ke flash plaintext; tidak melindungi data yang ditinggalkan oleh firmware sebelumnya, akses live ke RAM, instrumentasi serial, power loss, atau operator yang menguasai board. Isi NVS baseline belum dibaca/diinspeksi; jangan menganggap NVS kosong atau bebas secret. Karena erase dilarang, board tidak boleh dipakai untuk Lab-safe sampai ada pemeriksaan read-only yang disetujui dan memastikan tidak ada secret lama yang tertinggal. Jika pemeriksaan aman tidak tersedia, gunakan board lab terpisah yang keadaan awalnya bisa dibuktikan—jangan hapus flash sebagai jalan pintas. Gunakan jaringan dan CA disposable terisolasi, bukan tenant/credential produksi.

## 2. Analisis konfigurasi saat ini

`firmware/m5_2_1_phase_a/sdkconfig.defaults` sekarang mengaktifkan Flash Encryption development mode dan `CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED=y`, NVS Encryption, serta perlindungan NVS key dengan Flash Encryption. Ini tidak kompatibel untuk boot pada kondisi eFuse board saat ini. Source bootloader ESP-IDF 5.5.2 menolak boot jika Flash Encryption belum aktif ketika require-already-enabled disetel. Guard itu juga mencegah bootloader menginisialisasi/membakar Flash Encryption pada konfigurasi tersebut; jangan hapus atau melemahkannya.

Kode firmware saat ini menulis data berikut melalui NVS API:

| Data | Perilaku saat ini |
|---|---|
| Security 2 salt/verifier | `nvs_set_blob()` dalam namespace `bootstrap`. |
| Private key | Dibuat sebagai PEM dan disimpan dengan `nvs_set_blob()`. |
| CSR PEM | Disimpan dengan `nvs_set_blob()`. CSR bersifat publik, tetapi tidak perlu persisted untuk lab. |
| Synthetic UUID | Disimpan dengan `nvs_set_str()`. Lab dapat membuat UUID sementara per boot. |
| Wi-Fi SSID/password | Network Provisioning manager full/default mode menyimpan konfigurasi dengan `WIFI_STORAGE_FLASH`, lalu `esp_wifi_set_config()`. Jalur ini tidak memenuhi RAM-only. |
| PHY calibration | ESP-IDF PHY menggunakan NVS namespace untuk calibration data (`esp_phy_store_cal_data_to_nvs`). Ini non-secret dan terpisah secara fungsi dari application credentials, tetapi NVS profile lab tidak terenkripsi. |

Firmware saat ini juga menggunakan `network_prov_mgr_is_wifi_provisioned()`. API tersebut memanggil `esp_wifi_get_config()` dan menganggap SSID nonempty sebagai provisioned; dokumentasinya menyebut credential berada pada NVS. Status itu bukan bukti bahwa credential hanya ada di RAM.

Tidak ada issuer, sertifikat client, MQTT client, atau koneksi ESP32-to-Mosquitto pada firmware saat ini.

## 3. Perbandingan profile

| Area | `production-security` (existing baseline) | `lab-safe` (proposal) |
|---|---|---|
| Tujuan | Profile keamanan yang sudah ada; pertahankan konfigurasi dan kontraknya. Penamaannya tidak menjadikan firmware POC ini production-approved. | Physical test terisolasi pada board dengan Flash Encryption belum aktif. Bukan profile produksi. |
| Pemilihan build | Harus dipilih eksplisit melalui wrapper/build selector; defaults dan partition table yang ada tidak diubah dalam pekerjaan ini. | Harus dipilih eksplisit `--profile lab-safe`; wrapper menolak implicit/default profile. |
| Flash/Secure Boot | Defaults yang ada meminta Flash Encryption dan require-already-enabled. Secure Boot saat ini tidak aktif; jangan diam-diam mengubahnya pada profile ini. | Flash Encryption dan Secure Boot nonaktif; tidak ada instruksi, provisioning tool, atau boot hook untuk eFuse. Tidak ada klaim proteksi flash. |
| NVS | NVS Encryption dengan key protection berbasis Flash Encryption sesuai konfigurasi yang ada. | NVS plaintext boleh digunakan hanya untuk data non-secret yang diperlukan ESP-IDF (mis. PHY calibration). Tidak menyimpan app credential, Wi-Fi config, verifier, key, CSR, atau sertifikat. |
| Secret lifetime | Ikuti desain keamanan profile yang ada; tidak diubah di proposal ini. | RAM-only sepanjang sesi; zeroize best-effort setelah stop, reset/reboot menghapus state sementara. |
| Partition table | `firmware/m5_2_1_phase_a/partitions.csv` yang ada. | File table terpisah, mis. `profiles/lab-safe/partitions.csv`; tidak ada encrypted `nvs_keys` yang diklaim/diperlukan. |
| Klaim | Bukan berarti telah diterima sebagai konfigurasi produksi. | Selalu ditandai `LAB ONLY / NO FLASH OR KEY PROTECTION`; dilarang untuk deployment atau credential produksi. |

Profile adalah label konfigurasi/build, bukan ADR atau persetujuan produksi. Jangan mengubah defaults profile yang ada sebagai bagian implementasi lab.

### Pemilihan config yang tidak ambigu

Usulan struktur:

```text
firmware/m5_2_1_phase_a/
  sdkconfig.defaults                         # existing; profile production-security
  partitions.csv                             # existing; jangan ubah
  profiles/lab-safe/sdkconfig.defaults
  profiles/lab-safe/partitions.csv
  tools/build_profile.py                     # selector eksplisit; belum dibuat
  tools/validate_profile.py                  # cek hasil config/artifact; belum dibuat
```

Wrapper menerima hanya `production-security` atau `lab-safe`, menampilkan pilihan profile, dan men-set `SDKCONFIG`, `SDKCONFIG_DEFAULTS`, `CONFIG_PARTITION_TABLE_CUSTOM_FILENAME`, build directory serta profile marker secara eksplisit. Gunakan sdkconfig/build dir terpisah (mis. `build/production-security/` dan `build/lab-safe/`) dan cache fresh per CI job; jangan memakai satu sdkconfig hasil profile lain. CI harus memvalidasi file sdkconfig hasil generator, bukan hanya mengandalkan `sdkconfig.defaults`.

Command interface yang diusulkan untuk implementasi (tools di bawah **belum ada**, jadi perintah ini belum dapat dijalankan):

```sh
cd firmware/m5_2_1_phase_a
python tools/build_profile.py --profile lab-safe build
python tools/validate_profile.py --profile lab-safe --build-dir build/lab-safe
python tools/build_profile.py --profile production-security build
python tools/validate_profile.py --profile production-security --build-dir build/production-security
```

Wrapper wajib menggunakan ESP-IDF 5.5.2 yang dipin, menolak profile tak dikenal/kosong, membuat build directory dan `sdkconfig` terpisah, dan mencetak resolved config/partition paths beserta hash. Jangan ganti perintah ini dengan `idf.py flash`, `erase-flash`, `espefuse`, atau aksi hardware pada CI.

Build-time validator harus fail-closed jika marker dan security symbols berlawanan:

- `production-security`: wajib mempertahankan required security symbols dari defaults yang ada; gagal bila profile marker berbeda. CI hanya compile/test, tidak pernah flash/eFuse.
- `lab-safe`: gagal bila `CONFIG_SECURE_FLASH_ENC_ENABLED`, `CONFIG_SECURE_BOOT`, `CONFIG_NVS_ENCRYPTION`, atau key-protection symbols aktif; gagal bila Wi-Fi NVS storage aktif atau profile marker tak menyebut lab-only; cek partition table profile lab.
- Artifact label/name dan firmware banner harus secara eksplisit menyebut profile; validator melarang artifact `lab-safe` dinamai sebagai production.
- Jangan men-set `SDKCONFIG_DEFAULTS` melalui perubahan environment tersembunyi. Wrapper/CI harus mencetak profile, paths, dan config hash.

Kombinasi CMake `-DSDKCONFIG=...`, `-DSDKCONFIG_DEFAULTS=...`, dan build dir terpisah harus diprototipekan serta diuji dalam implementasi; perubahan itu tidak dilakukan di sini. ESP-IDF 5.5.2 build system mendukung pemilihan `SDKCONFIG_DEFAULTS` eksplisit dan banyak defaults, tetapi profile selector harus memastikan sdkconfig output lama tidak override nilai baru.

## 4. Desain penyimpanan RAM-only

| Material | Sumber/lokasi Lab-safe | Aturan lifetime dan pembersihan |
|---|---|---|
| Security 2 PoP | Host helper menghasilkan random per-run; diserahkan ke provisioning client terpercaya, tidak dikirim ke firmware dan tidak dicetak ke device log. | Jangan gunakan PoP statis/shared. File host sementara mode `0600`, di luar repo, lalu hapus setelah sesi. |
| Security 2 salt/verifier | Dibuat dari PoP unik dengan implementasi SRP6a Espressif yang dipin; masukkan verifier/salt ke perangkat melalui input lokal terkontrol sebelum advertising. | Firmware menerima ke buffer RAM, validasi 16-byte salt dan verifier 384-byte, tidak memakai `nvs_set_*`; zeroize setelah manager deinit. Verifier tetap sensitif dan jangan log. |
| Wi-Fi config | Custom protocomm endpoint setelah Security 2 handshake; simpan ke config struct RAM dan Wi-Fi driver storage RAM. | Tidak memakai manager full mode yang menyimpan ke flash. Stop/disconnect, set config kosong dalam mode RAM, zeroize salinan aplikasi, stop/deinit driver ketika selesai. |
| Synthetic device UUID | Generate UUID v4 di RAM per boot/sesi. | Tidak disimpan NVS. Ganti setelah reboot; bukan stable registry identity atau re-enrollment. |
| Private key P-256 | Buat langsung dengan `mbedtls_ecp_gen_key()` dalam `mbedtls_pk_context` RAM. | Jangan `mbedtls_pk_write_key_pem()` ke file/UART/NVS. CSR writer memakai key context langsung. `mbedtls_pk_free()` ditambah zeroize semua buffer aplikasi. Tidak menjamin RAM anti-forensik/anti-JTAG. |
| CSR PEM | Ditulis ke bounded buffer RAM, signature/SAN/key/profile diverifikasi, lalu hanya CSR publik dapat dikirim melalui UART. | CSR tidak disimpan NVS; buffer dibersihkan setelah ekspor/penggunaan. UART export hanya BEGIN/END CSR publik, tidak pernah key. |
| Sertifikat dan trust anchor lab | Diterima sebagai data publik via custom secure session atau UART lokal setelah CA lab mengeluarkan sertifikat dari CSR. | Verifikasi chain/validity/EKU/SAN/key match dahulu. Tidak disimpan. Hapus buffer setelah koneksi/tes berakhir. |
| MQTT key/cert/CA buffers | Semua tetap di RAM. MQTT TLS API menerima pointer certificate/key/CA dari aplikasi. | Pointer harus hidup selama MQTT client; stop lalu destroy client, kemudian zeroize buffers. Tidak ada file/NVS. |

RAM-only bermakna tidak ada persistensi firmware ke non-volatile storage, bukan jaminan bahwa credential hilang dari setiap salinan stack/driver internal segera. Reboot/power loss adalah batas sesi. Implementasi harus menelusuri salinan di stack Wi-Fi, manager, protocomm, TLS dan heap; zeroize buffer yang dimiliki aplikasi, hentikan manager/client sebelum zeroize backing store, dan tidak mengklaim secure memory.

## 5. BLE Security 2 dan PoP

Dalam protokol Security 2, parameter secret adalah SRP6a username/password: firmware menerima salt dan verifier turunan password, sedangkan client memakai password untuk membuktikan pengetahuan. Istilah “PoP” pada UI/prosedur lab hanyalah label operasional untuk password sesi; Security 2 tidak memiliki field PoP terpisah seperti Security 1. Password tidak dikirim firmware dan tidak boleh dicetak/disimpan.

Network Provisioning component dipin di manifest ke `espressif/network_provisioning==1.4.0`; ESP-IDF 5.5.2 menyediakan `protocomm_security2_params_t` dengan pointer salt/verifier dan panjang. Source Protocomm menyalin struct params tetapi **tidak menyalin pointed-to salt/verifier buffers**. Network Provisioning docs juga mensyaratkan params tetap valid sampai manager stop/deinit. Simpan buffer di pemilik app static/session RAM sampai setelah `network_prov_mgr_deinit()`, lalu zeroize.

Flow Lab-safe yang direkomendasikan:

1. Host helper membuat PoP acak unik dan salt/verifier SRP6a untuk satu perangkat/sesi; helper menghindari nilai tetap/fixture produksi. PoP diberikan hanya kepada test client terpercaya; salt/verifier dikirim lokal ke perangkat dan tidak disimpan.
2. Firmware memvalidasi tepat salt 16 byte dan verifier 384 byte, menginisialisasi network manager BLE dalam `NETWORK_PROV_MODE_SESSION_ONLY`, memanggil `network_prov_mgr_endpoint_create()` untuk setiap endpoint app-owned **sebelum** transport pertama kali dimulai, lalu memanggil `network_prov_mgr_start_provisioning(NETWORK_PROV_SECURITY_2, ...)`. Session-only tidak menjalankan Wi-Fi provisioning state machine; app harus menangani konfigurasi/start Wi-Fi sendiri.
3. Setelah transport berhasil start, panggil `network_prov_mgr_endpoint_register()` untuk memasang handler endpoint yang sudah dibuat; tunggu endpoint siap sebelum client mengirim payload. Ikuti header versi 1.4.0 untuk urutan init/create/start/register/deinit dan lifetime callback.
4. Jangan panggil `network_prov_mgr_enable_provisioning()` pada session-only. API tersebut mengaktifkan endpoint default provisioning/state machine dan membuka jalur konfigurasi Wi-Fi manager yang menulis ke flash.
5. Gunakan app-owned endpoint yang diregister pada protocomm session terenkripsi untuk mengirim Wi-Fi config dan respons test, bukan default `prov-config`. Client test harus memahami endpoint/version/profile lab; jangan mengasumsikan Android/stock provisioning client kompatibel.
6. Uji PoP benar berhasil membentuk sesi; PoP salah harus gagal pada SRP proof sebelum endpoint aplikasi menerima credential. Catat hanya event code/failure class, bukan proof, parameter, atau payload.
7. Setelah tes atau batas retry, disconnect, `network_prov_mgr_deinit()`, stop Wi-Fi, zeroize salt/verifier dan semua credential aplikasi. Reboot harus memulai dengan verifier baru; PoP lama ditolak.

**Penting: debug logging dependency.** Source ESP-IDF `components/protocomm/src/security/security2.c` memiliki log DEBUG username dan hexdump client proof/device proof/session key/IV; material itu dapat membantu membuka sesi provisioning bila tertangkap. Network Provisioning manager juga memiliki debug logging Wi-Fi credential yang menutupi sebagian password namun masih dapat membocorkan karakter tertentu. Lab profile wajib menetapkan maximum log level paling tinggi `INFO`, tidak menyediakan runtime switch ke DEBUG/VERBOSE, dan menguji UART capture tidak memuat PoP, verifier, password, session key, atau proof. Perubahan source dependency/vendor patch hanya boleh dilakukan jika log debug dapat dibuktikan aman; pilihan utama adalah compile-time log maximum INFO.

## 6. Wi-Fi provisioning RAM-only

### Hasil audit source ESP-IDF 5.5.2 / network_provisioning 1.4.0

- `WIFI_STORAGE_FLASH` adalah default dan menyimpan config dalam flash; `WIFI_STORAGE_RAM` hanya memori, menurut `esp_wifi_types_generic.h` dan API `esp_wifi_set_storage()`.
- `esp_wifi_set_config()` menyimpan configuration NVS pada mode flash. ESP-IDF API `esp_wifi_init_config_t.nvs_enable` dan `CONFIG_ESP_WIFI_NVS_ENABLED` mengendalikan dukungan NVS internal Wi-Fi.
- `network_prov_mgr_is_wifi_provisioned()` memanggil `esp_wifi_get_config()` dan mengecek SSID, bukan state app yang independen. Jangan menggunakannya sebagai bukti bahwa credential tidak persisted.
- Network Provisioning manager full mode, setelah menerima data, dengan sengaja mengatur `esp_wifi_set_storage(WIFI_STORAGE_FLASH)` lalu `esp_wifi_set_config()` untuk mempertahankan credential. Memanggil `esp_wifi_set_storage(WIFI_STORAGE_RAM)` sebelum memulai manager tidak cukup: manager akan mengganti balik ke FLASH. Full mode juga mengubah storage sementara saat memulai dan memulihkan FLASH ketika keluar.
- `network_prov_mgr_reset_wifi_provisioning()` memanggil `esp_wifi_restore()`, yang menghapus/reset konfigurasi. Itu bukan solusi untuk menjaga data baseline dan tidak boleh dipakai sebagai cleanup lab.
- `network_prov_mgr_reset_wifi_sm_state_on_reprovision()` menggunakan RAM sementara namun kemudian mengembalikan FLASH; bukan API RAM-only yang permanen.

### Rekomendasi implementasi

1. Gunakan manager `NETWORK_PROV_MODE_SESSION_ONLY` hanya untuk BLE transport/security session. Jangan enable default provisioning endpoints/state machine.
2. Sebelum `esp_wifi_start()`/set config, pilih `WIFI_STORAGE_RAM`; buat konfigurasi Wi-Fi melalui custom app endpoint yang menerima payload hanya setelah Security 2. Set mode RAM lagi sebelum **setiap** `esp_wifi_set_config()` dan verifikasi nilai mode/flow tidak dapat diganti ke FLASH.
3. Tambahkan validator Kconfig untuk `CONFIG_ESP_WIFI_NVS_ENABLED=n` dan set `.nvs_enable=false` pada `wifi_init_config_t`; verifikasi behavior dan kompatibilitas di ESP-IDF 5.5.2 build/test. Jangan menyimpulkan `WIFI_STORAGE_RAM` saja cukup tanpa tes source/runtime ini.
4. Jangan panggil `network_prov_mgr_is_wifi_provisioned()` untuk memilih reboot flow; gunakan app-owned volatile flag untuk sesi aktif. Pada reboot, jalankan provisioning ulang.
5. Pertahankan default NVS hanya untuk non-secret PHY calibration jika dibutuhkan. ESP-IDF `esp_phy` menyimpan calibration data/version/MAC ke NVS. Lab NVS plaintext harus diperlakukan sebagai non-secret-only store, tidak pernah sebagai secure store; audit semua writer dan test bahwa tak ada Wi-Fi/app secrets masuk ke sana.
6. Pada akhir sesi: hentikan provisioning/transport, disconnect station, set empty `wifi_config_t` dalam storage RAM, stop/deinit Wi-Fi dan zeroize buffer aplikasi. Jangan menghapus partition NVS atau memanggil `esp_wifi_restore()` sebagai jalan pintas karena itu merusak state flash yang tidak terkait.

Kriteria implementasi adalah memeriksa source versi komponen pin dan hasil flash readback setelah authorized test dengan SSID/password canary acak: canary tidak boleh ditemukan di dump flash setelah sesi, sementara reboot harus meminta provisioning lagi. Karena board tidak terlindungi oleh Flash Encryption, perlakukan NVS dan seluruh flash lain sebagai dapat dibaca.

## 7. Private key, CSR, dan sertifikat

- Buat UUID v4 sementara, EC key P-256 langsung di mbedTLS RAM, dan CSR memakai `mbedtls_x509write_csr_set_md_alg(..., MBEDTLS_MD_SHA256)`, CN `=<UUID>`, SAN URI `urn:supa:device:<UUID>`, dan public key dari key context yang sama.
- Parse ulang CSR sebelum ekspor; validasi CSR signature, ECDSA + SHA-256, curve secp256r1, CN tepat sama dengan UUID, satu SAN URI tepat sama, dan key pair. Jangan menyimpan private key/CSR di NVS.
- Ekspor CSR publik melalui UART saja dengan framing yang jelas. Jangan pernah memanggil writer key PEM ke UART/file/flash. Host mengirim CSR ke disposable CA; tidak ada issuer API di firmware.
- Untuk sesi sertifikat: host CA mengembalikan leaf certificate dan root trust anchor lab melalui endpoint Security 2 custom atau kanal serial lokal yang dikendalikan operator. Data itu publik tetapi harus dibatasi ukuran dan divalidasi.
- Validasi chain terhadap root lab, time validity (jam harus dipercaya/sudah disinkronkan), EKU `clientAuth`, SAN URI, CN profile yang dipakai, key usage, curve, dan kesesuaian public key dengan `mbedtls_pk_context` di RAM. Tolak sertifikat tidak cocok; jangan simpan.
- Sesi selesai, hancurkan parser/credential contexts dan buffer; reboot menghilangkan key/cert/trust anchor/UUID. Ini tidak menguji sertifikat produksi, registry enrollment, renew/revoke, atau durable recovery.

## 8. Desain MQTT mTLS berikutnya

Belum ada MQTT component pada dependency firmware. Task berikutnya (setelah desain ini disetujui) dapat menambahkan `mqtt` ESP-IDF component dan `esp_mqtt_client_config_t` dengan:

- broker URI Mosquitto POC yang terisolasi; server cert hostname verification tetap aktif.
- disposable test CA sebagai trust anchor (`broker.verification.certificate`), leaf client certificate untuk CSR firmware, dan client key yang berasal dari key RAM yang sama.
- Tidak menonaktifkan CN/hostname check; jangan menggunakan `skip_cert_common_name_check`.
- Certificate, root PEM, dan private-key PEM buffer berada di RAM. MQTT API menyatakan buffer certificate/key tidak disalin atau dibebaskan oleh client; keep alive sampai `esp_mqtt_client_stop()` lalu `esp_mqtt_client_destroy()`, baru zeroize. Untuk memberi key kepada API MQTT yang menerima PEM/DER, implementasi kemungkinan perlu serialisasi temporary ke buffer RAM; itu tetap tidak boleh ke disk/NVS/UART. Dokumentasikan bahwa ini membuat salinan private material di RAM dan bukan non-exportable-key design.
- Verifikasi hasil TLS dan broker authorization menggunakan unique client identity/topic ACL. POC host Mosquitto saat ini membuktikan harness/CA host saja dan secara eksplisit tidak membuktikan ESP32 interoperability.

Acceptance untuk integration lanjut: ESP32 fisik harus menyelesaikan TLS handshake dengan hostname validation, mutual client certificate auth, root validation, expected broker ACL, rejection certificate invalid/untrusted, reconnect dalam satu sesi, dan hilangnya key/cert saat reboot. Ini tidak termasuk implementasi/tes pada task desain ini.

## 9. Partition table, bootloader, logging, dan size guard

### Partition

Existing production-security partition table dipertahankan: NVS di `0x9000`, encrypted NVS keys di `0xf000`, PHY partition di `0x10000`, factory app `0x20000` ukuran 2 MiB. Lab-safe memerlukan table terpisah; jangan menghapus/mengubah production table. Lab table dapat mempertahankan offset non-secret NVS/PHY/factory yang kompatibel, tetapi menghilangkan partition `nvs_keys` yang tidak digunakan dan tidak memberi flag/encryption palsu. Sisakan ruang/offset yang eksplisit dan validasi dengan `parttool.py`/`gen_esp32part.py`. Lab NVS boleh plaintext hanya karena allowlist writer di atas, bukan karena plaintext aman.

Perlu disepakati apakah `phy_init` partition memang dipakai konfigurasi target atau aman ditiadakan; current config juga menyimpan calibration data di NVS. Jangan memindah offset partition existing secara diam-diam.

### Bootloader size

CI run #420 terakhir tercatat menghasilkan bootloader `0x6ef0` byte dari limit `0x7000`, headroom `0x110`. Guard minimum `0x100`; hanya `0x10` byte di atas minimum. Pertahankan `MINIMUM_MARGIN=0x100` untuk setiap profile dan laporkan ukuran bootloader/app profile terpisah. Guard saat ini menerima sdkconfig dan partition CSV; wrapper perubahan perlu meneruskan file profile spesifik, bukan memakai konfigurasi root untuk kedua profile.

Jangan menurunkan guard atau menonaktifkan keamanan produksi demi size. Optimasi yang boleh diukur di CI sebelum dipertimbangkan:

1. Bandingkan `idf.py size-components` / `idf.py size-files` dan dependency graph; hapus hanya komponen yang terbukti tidak dipakai profile tertentu.
2. Uji bootloader log level WARN/ERROR alih-alih INFO pada matrix build, setelah memastikan diagnosis/acceptance serial tetap memadai; jangan mengubah opsi security.
3. Compiler optimization size sudah aktif (`CONFIG_BOOTLOADER_COMPILER_OPTIMIZATION_SIZE=y`); verifikasi tidak ada duplikasi bootloader config atau source yang tak digunakan sebelum ubah.
4. Bandingkan ukuran artefak, jalankan seluruh tes profile dan build matrix; perubahan tak boleh mengubah flash/eFuse settings atau mengurangi feature keamanan profile production.

Tidak ada saving yang diasumsikan atau diklaim sebelum hasil CI yang diukur.

## 10. Risiko, keterbatasan, dan acceptance criteria

### Risiko/keterbatasan

- Flash plaintext dan JTAG/UART download terbuka: RAM private key dapat diambil dengan akses fisik/debug; jangan pernah menyebut key hardware-backed.
- Firmware POC saat ini mencetak CSR publik pada serial, memakai NVS untuk banyak hal, dan provisioning manager full-mode menyimpan Wi-Fi credential; tidak aman untuk Lab-safe hingga perubahan kode yang dirinci di bawah lolos review.
- Security2 component memiliki debug hexdumps session material; lab profile harus membatasi compile-time log maximum dan memeriksa build output/log.
- Manager-provided custom flow berarti test client perlu dukungan endpoint lab-specific; Android provisioning `lib-2.4.4` masih ditahan karena logging PoP.
- NVS plaintext diperlukan mungkin untuk PHY calibration; seluruh NVS harus dianggap publik. Audit writer dan canary flash scan menjadi gate. Isi NVS yang telah ada pada board juga belum diketahui; tanpa metode read-only yang disetujui untuk memeriksa residu secret, jangan flash board ini karena prosedur ini melarang erase.
- `esp_wifi_init()` / PHY / BT component dapat memiliki persistensi internal lain; build/source inspection dan flash-scan diperlukan, bukan hanya app source review.
- MQTT component membutuhkan private key PEM/DER buffer dan menyimpannya lewat pointer selama sesi. Ini RAM-only tetapi bukan zero-copy dari `mbedtls_pk_context`.
- Clock yang belum tepercaya membuat certificate validity check tidak bermakna; tentukan sumber waktu lab dan uji sebelum menerima cert.
- Bootloader headroom amat sempit; profile lab mungkin berbeda ukuran namun guard sama.

### Acceptance criteria design-to-implementation

- Dua profile eksplisit, dua sdkconfig/output/build dirs/partition configs, profile marker/artifact identity, fail-closed validator.
- CI membangun kedua profile pada ESP-IDF 5.5.2 dan menjalankan unit/integration config, CSR, size guard, Security 2 generator, dan static assertion bahwa lab tak meminta eFuse/flash encryption/Secure Boot/NVS encryption.
- Lab image tidak menjalankan NVS `set` untuk salt/verifier/private key/CSR/UUID/Wi-Fi/certificate; tidak mengekspos private key di log/UART/file.
- PoP random unik tiap sesi; credential benar diterima dan salah ditolak; credential/logs tidak bocor; reboot meminta credential baru dan tidak ada Wi-Fi credential canary pada flash readback.
- Key ECDSA P-256 + CSR signature SHA-256 memiliki CN/SAN tepat dan CSR publik diekspor tanpa private key.
- Cert test terverifikasi dari CA disposable dan hanya RAM; MQTT mTLS diuji di ESP32 fisik, bukan dianggap terbukti oleh host CI.
- Bootloader headroom guard `>=0x100` lulus pada setiap profile; tidak ada eFuse/secure feature production yang dilemahkan.
- Physical test hanya setelah backup valid, audit build/flash arguments, dan persetujuan flashing eksplisit terpisah dari Product Owner. Jangan flash pada task ini.

## 11. Perubahan kode yang dibutuhkan pada tahap implementasi

Belum ada file firmware yang diubah dalam proposal ini. Perubahan yang diperkirakan:

1. `firmware/m5_2_1_phase_a/CMakeLists.txt`: profile selector explicit, output sdkconfig/default/profile marker yang konsisten, fail saat profile hilang/invalid; jangan mengganti nilai existing profile secara diam-diam.
2. `firmware/m5_2_1_phase_a/main/CMakeLists.txt`: dependencies conditional; lab tidak perlu `nvs_sec_provider`, MQTT ditambahkan hanya pada integration task terpisah.
3. `firmware/m5_2_1_phase_a/sdkconfig.defaults` dan `partitions.csv`: tidak diubah untuk existing `production-security` tanpa scope/approval tersendiri.
4. Tambah `firmware/m5_2_1_phase_a/profiles/lab-safe/sdkconfig.defaults` dan `partitions.csv`; set keamanan Flash Encryption/Secure Boot/NVS encryption nonaktif, Wi-Fi NVS disabled, RAM-mode test, log max INFO, no BLE bond persistence, profile marker lab-only.
5. `firmware/m5_2_1_phase_a/main/app_main.c` atau modul baru `lab_session.c`: hapus semua NVS secret persistence untuk Lab-safe; buffer SRP dan network credential RAM; transient UUID/key/CSR/cert; mbedTLS/heap zeroization; manager session-only + custom endpoint; tidak memanggil provisioning APIs yang flash-persist; tidak mencetak credential/key.
6. Tambah bounded custom protocomm Wi-Fi/certificate test endpoint/client protocol; tulis schema test dan test script lokal tanpa secret logging.
7. Tambah `tools/build_profile.py`, `tools/validate_profile.py`, update size guard agar sdkconfig/partition input explicit, dan host tests untuk wrong profile/symbols/path/artifact label.
8. `.github/workflows/ci.yml`: build setiap profile terisolasi dan jalankan host/security test keduanya; never flash/eFuse. Pertahankan job lain.
9. Tambah tests source/config/flash persistence yang sesuai. Tidak ada acceptance dari tes statis/host yang boleh dilabel sebagai hardware evidence.

Daftar ini adalah rencana, bukan persetujuan implementasi. Scope implementasi perlu dibuka setelah Product Owner menyetujui desain.

## 12. Prosedur pengujian fisik aman (untuk task berikutnya setelah persetujuan)

**Tidak ada satu pun langkah di bawah dijalankan dalam task desain ini.** Flashing memodifikasi isi flash walaupun tidak menyentuh eFuse.

1. Review/approve desain dan implementasi; pastikan branch POC, clean tree, profile argumen `lab-safe`, semua CI lulus, size guard lulus, dan generated flash args hanya menunjuk bootloader/table/app/komponen partition yang dimaksud.
2. Konfirmasi board/chip/flash/serial secara fisik dan simpan backup baseline privat; verifikasi ukuran serta SHA-256 sebelum mengubah flash. Backup sudah ada sesuai Section 1; jangan commit/unggah. Gunakan metode read-only yang disetujui untuk memastikan tidak ada secret legacy di NVS/flash. Karena erase dilarang, bila residu secret tak dapat dikesampingkan, hentikan prosedur dan pilih board lain yang dapat dibuktikan bersih.
3. Audit image, `sdkconfig`, `idf.py flash`/esptool args, partition table, bootloader path dan app source. Pastikan tidak ada command/API untuk erase seluruh flash, Flash Encryption, Secure Boot, atau eFuse. Tolak image bila profile marker/security validator salah.
4. Minta persetujuan PO yang eksplisit untuk flashing **firmware Lab-safe tertentu**. Tanpa persetujuan itu, berhenti; tugas ini tidak memberi persetujuan flash.
5. Setelah approval, flash hanya alamat yang dibutuhkan oleh image/profile, bukan `erase-flash`; simpan log UART terkontrol tanpa PoP/Wi-Fi secret; operator tidak menyalin backup ke repo.
6. Boot test; verifikasi banner `LAB ONLY`, tidak ada eFuse change, Tidak boot-loop, Wi-Fi storage RAM. Ambil NVS/flash evidence sebelum/selepas memakai canary SSID/password unik dan periksa bahwa canary tidak ada pada NVS/flash; jangan tampilkan credential.
7. Uji Security 2 dengan PoP unik benar dan PoP salah (gagal). Uji Wi-Fi connect, disconnect/reconnect dalam sesi, lalu restart dan pastikan reboot memulai provisioning baru.
8. Buat key P-256 + CSR; verifikasi signature, CN UUID, SAN URI, dan key match dari CSR yang diekspor. Kirim ke disposable loopback/lab CA, pasang sertifikat/trust anchor publik ke RAM, verifikasi chain/EKU/validity/time/SAN/key match.
9. Jalankan mTLS ke Mosquitto lab dengan hostname verification, authentication/ACL, cert invalid/untrusted rejection, reconnect; hasil host-only tidak cukup.
10. Stop manager/MQTT/Wi-Fi, zeroize buffer aplikasi, reboot dan verifikasi state volatile hilang. Catat exact tool versions, serial log terredaksi, SHA artefact, hasil test per perangkat. Jangan klaim acceptance yang belum dijalankan.

Larangan tetap berlaku: jangan erase flash, tulis eFuse, aktifkan Flash Encryption/Secure Boot, ubah key, disable UART/JTAG, gunakan credential/CA produksi, ubah `main`, atau merge PR #13.

## 13. Referensi ESP-IDF 5.5.2 dan komponen ter-pin

Dokumentasi versi spesifik:

- [ESP-IDF v5.5.2 — Wi-Fi Provisioning](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-reference/provisioning/wifi_provisioning.html)
- [ESP-IDF v5.5.2 — Protocomm](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-reference/provisioning/protocomm.html)
- [ESP-IDF v5.5.2 — Wi-Fi API](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-reference/network/esp_wifi.html)
- [ESP-IDF v5.5.2 — MQTT](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-reference/protocols/mqtt.html)
- [ESP-IDF v5.5.2 — NVS Encryption](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-reference/storage/nvs_encryption.html)
- [ESP-IDF v5.5.2 — Flash Encryption](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/security/flash-encryption.html)
- [ESP-IDF v5.5.2 — Build System / `SDKCONFIG_DEFAULTS`](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-guides/build-system.html)
- [ESP-IDF v5.5.2 — Partition Tables](https://docs.espressif.com/projects/esp-idf/en/v5.5.2/esp32/api-guides/partition-tables.html)

Source yang diaudit dari checkout ESP-IDF `v5.5.2`:

- `components/bootloader_support/src/bootloader_utility.c` dan `components/bootloader_support/src/flash_encryption/flash_encrypt.c` — require-already-enabled boot refusal.
- `components/bootloader/Kconfig.projbuild` — development/release mode dan require-already-enabled behavior.
- `components/esp_wifi/include/esp_wifi.h`, `components/esp_wifi/include/esp_wifi_types_generic.h` — `esp_wifi_set_storage`, `esp_wifi_set_config`, `esp_wifi_init_config_t.nvs_enable`, `esp_wifi_restore`.
- `components/wifi_provisioning/include/wifi_provisioning/manager.h`, `components/wifi_provisioning/src/manager.c` — default provisioning behavior reference.
- `components/protocomm/include/security/protocomm_security.h`, `components/protocomm/src/common/protocomm.c`, `components/protocomm/src/security/security2.c` — Security 2 params ownership/logging/proof flow.
- `components/esp_phy/Kconfig`, `components/esp_phy/src/phy_init.c` — NVS calibration persistence.
- `components/mqtt/esp-mqtt/include/mqtt_client.h` and `components/mqtt/esp-mqtt/mqtt_client.c` — cert/key pointer ownership and MQTT TLS configuration.

Network Provisioning component source yang diaudit:

- Manifest: `firmware/m5_2_1_phase_a/main/idf_component.yml` pins `espressif/network_provisioning==1.4.0`; resolved package hash is in `dependencies.lock`.
- `firmware/m5_2_1_phase_a/managed_components/espressif__network_provisioning/include/network_provisioning/manager.h` — manager modes, security params lifetime, session-only endpoints.
- `firmware/m5_2_1_phase_a/managed_components/espressif__network_provisioning/src/manager.c` — `network_prov_mgr_configure_wifi_sta()` explicitly switches storage to FLASH and calls `esp_wifi_set_config()`; `network_prov_mgr_is_wifi_provisioned()` checks current config SSID; `network_prov_mgr_reset_wifi_provisioning()` calls `esp_wifi_restore()`.

## Audit record

This document was prepared on branch `feat/m5.2.1-phase-a-esp32-poc` after syncing to `a22469c43be15d23c056a05a48db5edc6875175e`. Audit actions read repository files and source from the pinned ESP-IDF 5.5.2 container only. No firmware build was run as part of this design, no source/config/CI implementation file was changed, and no hardware access/write, flash, erase, or eFuse operation occurred. CI status and PR #13 were not changed or represented as reviewed.


## Implementation status (2026-12-06)

**Software CI:** passed

The Lab-safe software slice is implemented on the isolated POC branch. CI run #573 passed all seven jobs, including both ESP-IDF 5.5.2 profile builds and 48 host tests per profile: [GitHub Actions run #573](https://github.com/onegri-wakwaw/supa/actions/runs/47767668121).

- The `production-security` profile retains the original encrypted-NVS firmware entry point and existing production-security defaults.
- The `lab-safe` profile has separate sdkconfig, partition table, build directory, and firmware entry point. It does not initialize NVS or persist application credentials.
- Lab-safe uses `NETWORK_PROV_MODE_SESSION_ONLY`, Security 2 over BLE, a SUPA `custom-data` endpoint, Wi-Fi storage `WIFI_STORAGE_RAM`, `wifi_init.nvs_enable = 0`, and disabled Wi-Fi/NimBLE NVS persistence.
- The host client `tools/send_lab_wifi.py` prompts for the PoP and Wi-Fi password without putting them in process arguments; it checks the device's explicit `CONFIG_ACCEPTED` response. The firmware then generates and verifies an ephemeral UUIDv4 / P-256 key / CSR in RAM and prints only the public CSR to UART. A disposable step-ca template and host-side certificate validator are also prepared; they have not yet been used with a CSR captured from hardware.
- Lab-safe build measurement: bootloader `0x66c0`, limit `0x7000`, headroom `0x940`; app `0xfd9b0`, factory partition `0x200000`, headroom `0x102650`.
- Production-security build measurement remains: bootloader `0x6ef0`, headroom `0x110`; app `0x103600`, factory partition `0x200000`.

**Evidence boundary:** this proves compilation, profile validation, host tests, and static source-policy checks only. BLE Security 2 interoperability, wrong-PoP rejection on the board, UART bootstrap behavior, Wi-Fi RAM-only persistence, flash canary scan, and reboot cleanup remain untested on physical hardware. Do not flash either profile yet. The available board remains unflashed; no flash erase, eFuse write, or production deployment was performed.


## 14. Lab-safe RAM-only BLE/Wi-Fi implementation (software stage)

The Lab-safe entry point now contains a first functional software slice using the pinned `espressif/network_provisioning==1.4.0` component:

- Manager mode is `NETWORK_PROV_MODE_SESSION_ONLY`, using BLE and Security 2. It does **not** call `network_prov_mgr_enable_provisioning()` and therefore does not expose the manager's `prov-config`, `prov-scan`, or `prov-ctrl` Wi-Fi endpoints.
- The firmware creates a SUPA-specific `custom-data` endpoint before BLE starts, then registers its handler after `NETWORK_PROV_START`. This follows the component's documented endpoint lifecycle.
- Security 2 salt/verifier are supplied for this lab session through the physically attached UART. The operator generates unique material using `tools/generate_sec2_lab.py`; the host-side PoP remains in its local mode-0600 file. The firmware does not persist or print the salt, verifier, or PoP. This UART bootstrap is a temporary lab mechanism, not the approved production manufacturing station flow.
- The custom endpoint accepts only a bounded ASCII payload `v1:<ssid_hex>:<password_hex>`. Hex encoding avoids delimiter ambiguity. The handler validates lengths, decodes into a zero-initialized `wifi_config_t`, reasserts `WIFI_STORAGE_RAM` immediately before `esp_wifi_set_config()`, and calls `esp_wifi_connect()`. Only one credential submission is accepted per boot.
- Wi-Fi initialization explicitly sets `wifi_init.nvs_enable = 0`; Lab-safe Kconfig also requires `CONFIG_ESP_WIFI_NVS_ENABLED=n`. The application does not initialize NVS or call any NVS API. NimBLE NVS persistence is disabled in the Lab-safe profile.
- Credential configuration is protected against concurrent endpoint submissions with a FreeRTOS mutex. Temporary `wifi_config_t` and UART line buffers are zeroized after use. Firmware logs connection state only, never SSID/password.
- The BLE Security 2 session and Wi-Fi connection remain alive for the lab session. A reboot starts a fresh session and requires a new UART-injected verifier and Wi-Fi configuration.
- After the first Wi-Fi `GOT_IP` event, the firmware creates an ephemeral UUID v4 and an ECDSA P-256 key in a global mbedTLS context. It generates a CSR with exactly `CN=<uuid>`, SAN URI `urn:supa:device:<uuid>`, and ECDSA-SHA256, then reparses and verifies the subject, curve, key pair, signature, and URI SAN before printing only the public CSR between `SUPA_CSR_BEGIN`/`SUPA_CSR_END` UART markers. The private key is never PEM-serialized, written to NVS/flash, or printed; the mbedTLS key context remains in RAM for the lifetime of this boot.

### Host-side command payload

For a known test SSID/password, encode UTF-8 bytes to lowercase hex and send the ASCII value to endpoint `custom-data`, e.g. `v1:<hex-ssid>:<hex-password>`. Do not put actual Wi-Fi credentials in shell history, CI logs, issue comments, or chat. The local helper `tools/send_lab_wifi.py` prompts for the SSID, hides the Wi-Fi password and PoP input, and uses the pinned ESP-IDF `esp_prov.py` Python transport APIs. It avoids putting the Wi-Fi password or PoP on the process command line. The helper and CSR output have not yet been exercised against a physical board; Android integration is not claimed. The CSR can be checked with `tools/validate_csr_profile.py`; no CA issuance or certificate installation is implemented in Lab-safe.

### Evidence boundary

CI can prove both ESP-IDF profile builds, Kconfig assertions, source-policy tests, and host-side validation. It cannot prove that the BLE Security 2 exchange, UART handling, Wi-Fi RAM storage, or absence of canary credentials in physical flash behaves correctly on the ESP32-WROOM-32U. Those require the separately authorized physical test after the backup is moved to persistent secure storage and the baseline flash/NVS is inspected read-only. No flash, erase, eFuse, or physical-board operation has been performed by this implementation.

Reference implementation/API: Espressif's pinned component example [wifi_prov_ext_protocomm](https://github.com/espressif/idf-extra-components/tree/5c3c76944396a08af71dbadeb66a6ad8000dbf1d/network_provisioning/examples/wifi_prov_ext_protocomm) and [manager.h](https://github.com/espressif/idf-extra-components/blob/5c3c76944396a08af71dbadeb66a6ad8000dbf1d/network_provisioning/include/network_provisioning/manager.h).


## 15. Operator UTC bootstrap over authenticated BLE (Lab-safe only)

The Product Owner approved a temporary lab clock source: the operator laptop supplies UTC over the already authenticated BLE Security 2 session. This is intentionally an operator-trusted input for isolated POC work, not a production time architecture.

### Protocol

1. The operator runs `tools/send_lab_wifi.py`. The helper displays the laptop's UTC clock and requires the operator to type `SYNC` after confirming that NTP or an equivalent time synchronization service is active.
2. After the BLE Security 2 session is established, the helper sends the Wi-Fi configuration to the existing `custom-data` endpoint.
3. After the operator sees the firmware's UART `Wi-Fi connected` message and confirms it in the helper, the helper takes a fresh Unix-seconds timestamp from the laptop and sends `v1:<10-digit-unix-seconds>` to the separate `lab-time` custom endpoint in the same authenticated Security 2 session. Firmware rejects the time endpoint until the Wi-Fi-connected event has occurred and binds it to the same protocomm session ID that submitted the Wi-Fi configuration.
4. Firmware accepts the time only after a Wi-Fi configuration has been accepted, only once per boot, and only within the bounded UTC interval **2025-01-01 inclusive to 2035-01-01 exclusive**. It calls `settimeofday()`, reads the clock back, and acknowledges with `TIME_ACCEPTED` only if the observed value is within three seconds of the supplied epoch.
5. The system clock is RAM/runtime state only. No time value is written to NVS or another persistent partition. Reboot returns to an unset clock and requires a new operator provisioning session.

The timestamp is generated immediately before transmission rather than when the helper starts. The helper rejects non-integer and out-of-window timestamps. The firmware independently validates exact payload length, decimal digits, date bounds, endpoint state, and the once-per-boot rule.

### Trust and limitations

- BLE Security 2 authenticates the provisioning client as the holder of the session PoP and protects the timestamp in transit. It does **not** prove that the operator laptop clock is correct or uncompromised.
- The operator's explicit `SYNC` confirmation is a procedural check, not a cryptographic time attestation. The laptop must be synchronized to a trusted time source before the session.
- This design has no signed time token, independent second source, monotonic anti-rollback anchor across reboot, RTC battery guarantee, or secure hardware clock. A malicious or misconfigured operator can supply an incorrect but in-range time.
- The clock bootstrap is not yet consumed by firmware certificate validation because certificate reception/validation is a later integration step. The host-side certificate validator currently uses the host clock. Do not claim on-device certificate validity acceptance.
- The endpoint is available only in the Lab-safe firmware profile and is not an approved production time-sync protocol.

### Evidence boundary

Host unit tests validate timestamp encoding and range rejection; static source-policy tests assert the dedicated endpoint, authenticated session mode, once-per-boot guard, volatile `settimeofday()` path, and absence of NVS persistence. ESP-IDF CI verifies both firmware profiles compile. Physical BLE exchange, operator clock synchronization, device clock readback, certificate validity checks on-device, and reboot behavior remain untested until a separate physical-test authorization is granted.


The operator UTC bootstrap was added in the Lab-safe-only lab-time endpoint. CI run #573 validates the build and host/static tests; it does not demonstrate a physical BLE time exchange or prove the laptop clock is correct. The helper waits for the UART Wi-Fi-connected message before sending the current UTC timestamp over the same Security 2 session.


## Lab-safe transport update — USB Serial (no Bluetooth required)

The operator confirmed that the development laptop has no Bluetooth capability. The Lab-safe implementation therefore uses the existing physical USB cable and CP210x USB-to-UART bridge. This is a Lab-only transport substitution; it does not change the approved production provisioning direction (BLE Security 2 with per-device PoP).

- The active Lab-safe entry point is still `main/app_main_lab_safe.c`, but it no longer starts NimBLE, BLE, Protocomm, or Network Provisioning. The Lab-safe profile disables Bluetooth/NimBLE and does not depend on the network_provisioning component.
- Firmware emits a readiness banner and also accepts a harmless `PING` frame, so opening the serial port after boot does not lose the initial banner. It then waits for a bounded ASCII UART frame at 115200 baud. Frames use `SUPA1|<body>|<CRC32>`; the CRC32 detects accidental corruption and is **not authentication**. The physical USB-UART connection and controlled lab operator are the trust boundary.
- The host helper is `tools/send_lab_wifi.py` (historical filename retained for compatibility; its current transport is USB Serial). It uses pinned `pyserial==3.5`, accepts `--port` or `SUPA_SERIAL_PORT`, and never places Wi-Fi credentials in command-line arguments.
- Wi-Fi SSID/password are hex-encoded inside the bounded frame. Firmware validates the frame checksum and field sizes, reasserts `WIFI_STORAGE_RAM`, uses `wifi_init.nvs_enable=0`, and zeroizes the application credential struct after handing it to the Wi-Fi driver.
- After the device reports Wi-Fi connected, the host displays laptop UTC and requires explicit `SYNC`. A fresh UTC timestamp is sent in a second CRC32-framed UART message. Firmware enforces the 2025–2035 window, updates the volatile clock with `settimeofday()`, reads it back, and fails closed on mismatch.
- The device generates the ephemeral UUID, P-256 private key, and CSR in RAM. Only the public CSR is printed between `SUPA_CSR_BEGIN` / `SUPA_CSR_END`. The helper requires an explicit `--csr-output` path outside the Git working tree and creates the public CSR file exclusively with mode `0600`; it never receives or exports the private key.
- Host tests cover frame CRC, payload bounds, plaintext absence in encoded Wi-fi data, timestamp bounds, malformed UART data, CSR framing, and safe CSR file creation.

Example (run from the repository root after installing `pyserial==3.5`):

```sh
python firmware/m5_2_1_phase_a/tools/send_lab_wifi.py \
  --port /dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0 \
  --csr-output /tmp/supa-lab-device.csr
```

**Security boundary:** CRC32 provides integrity detection against line noise only; it does not authenticate the host, encrypt UART traffic, or protect against anyone with physical access to the USB/UART pins. Use only a controlled, isolated lab network and disposable test credentials. This transport is not approved for production, and must never carry production enrollment tokens, production CA secrets, or tenant device credentials. Do not connect a live production device to this workflow.

**Hardware evidence:** This implementation is software/CI scope only. It has not been flashed or exercised on the physical ESP32. No flash erase, eFuse write, or merge is authorized by this change. The existing baseline backup/NVS inspection gates remain in force.