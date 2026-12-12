# SUPA M5.2.1 A3 — Final Reconciliation & Physical Preflight

**Tanggal pemeriksaan:** 2026-12-10, 16:00–17:00 WIB (host local time)  
**Repository:** `onegri-wakwaw/supa`  
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`  
**Keputusan:** **`READY_FOR_ENROLLMENT_REVIEW`** — seluruh gate teknis yang dapat diperiksa read-only sudah terpenuhi, termasuk verifikasi live firewall yang diberikan pengguna. Ini **bukan** izin enrollment; eksekusi tetap memerlukan authorization baru dan persetujuan eksplisit. Tidak ada enrollment, issuance, mTLS client session, atau operasi hardware yang dilakukan dalam pemeriksaan ini.

## Ringkasan keputusan

Pemeriksaan read-only yang dapat dijalankan berhasil menunjukkan API HTTPS dengan verifikasi CA aktif, PostgreSQL sehat, step-ca sehat, broker hidup dengan mTLS dan ACL/binding kosong, fingerprint root step-ca cocok dengan root yang dipin broker, RLS tenant scoping pada audit-event terbukti, dan regression tests terkait lulus.

Temuan audit ini mengubah dua blocker sebelumnya dari "tidak ada" menjadi "ada bukti":

1. **DNS:** resolver LAN `192.168.1.1` (authoritative untuk `home.arpa`) mengembalikan `mqtt-poc.home.arpa → 192.168.1.8` dan PTR yang benar. Namun resolver LAN menjawab **NXDOMAIN untuk AAAA** pada nama yang punya A record; `systemd-resolved` meng-cache NXDOMAIN itu per-nama, sehingga setelah sebuah query AAAA, `getent` laptop ikut gagal sampai cache di-flush. Query A-only (`getent ahostsv4`) stabil setelah flush. Sesi ESP32 tidak terpengaruh karena `endpoint.txt` memakai `broker_host=192.168.1.8` (IP literal); `mqtt-poc.home.arpa` hanya SNI/SAN.
2. **Identity probe:** bukti fisik ditemukan di host. `/tmp/a3-identity-probe.log` mencatat `SUPA1|DEVICE_ID_ACCEPTED` pada 2026-12-09 21:44:55, setelah flash app-only. Read-back partisi app (`5eb566b6…70c26`) sama persis dengan artifact `64309cb` profil `lab-safe`; NVS, partition table, dan bootloader identik sebelum/sesudah. Caveat: firmware tidak meng-echo UUID, sehingga keterkaitan UUID bersandar pada invokasi probe yang tercatat.
3. **Authorization:** lima authorization lama semuanya kedaluwarsa dan belum terpakai; issuance intent dan device credential tetap 0. Jangan gunakan authorization lama.
4. **Firewall:** unit `enabled`/`active`, apply terverifikasi oleh script, hash script cocok, dan tidak ada restart Docker/reboot setelah apply. Verifikasi live yang diberikan pengguna mengonfirmasi tepat 3 rule `supa-a3-broker:*` dengan urutan `est → allow → drop`; allow dibatasi `wlan0`/`192.168.1.0/24`/`192.168.1.8:18883`/`NEW`; drop menutup NEW lain; default `RETURN` mengikuti. Tidak ada perubahan firewall.
5. **Step-ca journal:** file journal live belum ada karena belum ada issuance; dibuat otomatis saat issuance pertama. Recovery live belum terbukti—bukti saat ini source + test.

Status ini menutup ketidaksesuaian audit sebelumnya: laporan lama menyebut DNS gagal total dan probe fisik tidak dijalankan, sedangkan kondisi aktual record A ada dan dapat di-resolve (dengan catatan cacat AAAA pada resolver LAN) serta bukti probe fisik ada. Tidak ada state yang dibuat ulang atau dihapus, dan tidak ada perubahan konfigurasi DNS/firewall yang dilakukan; satu-satunya tindakan adalah flush cache resolver setelah persetujuan. Dengan verifikasi live firewall, verdict teknis menjadi **`READY_FOR_ENROLLMENT_REVIEW`** — tetap bukan izin enrollment.

## 1. Git baseline dan rekonsiliasi perubahan lokal

### Baseline

| Item | Hasil |
|---|---|
| Branch | `feat/m5.2.1-phase-a-esp32-poc` |
| HEAD | `64309cb78e5725ac474ca699da950ebaad9458a2` |
| `origin/feat/m5.2.1-phase-a-esp32-poc` | `64309cb78e5725ac474ca699da950ebaad9458a2` |
| Ahead/behind branch origin | `0 / 0` |
| `origin/HEAD` dan `origin/main` | `06294630f26956e8545035614c1f82b737e5793a` (tidak diubah) |
| Working tree | 6 tracked modified; belum ada staging; untracked tercatat di bawah |

`git diff --stat`: **6 files changed, 119 insertions(+), 14 deletions(-)**. `git diff --cached --stat`: kosong. Working tree tidak di-reset, tidak di-clean, tidak di-stash, dan tidak ada commit/push.

### Enam modified files

| File | Pengelompokan | Ringkasan diff |
|---|---|---|
| `compose.yaml` | perubahan lokal bukan A3 | PostgreSQL port bind dipersempit ke IPv4/IPv6 loopback; tidak disentuh. Perlu pertahankan perubahan pengguna. |
| `docs/milestones/m5-2-1-a3-physical-readiness.md` | A3 | readiness evidence dan port physical broker diperbarui; klaim lama DNS/firewall/tenant perlu dibaca bersama temuan audit ini. |
| `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py` | A3 | default `--broker-port` dari 8883 ke 18883. |
| `firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py` | A3 | dua test default/override port; lambda test mengikat `candidate` sebagai default argument. |
| `infrastructure/a3-lab/create-platform-admin.sh` | A3/lab wrapper | memperbaiki ekspansi `BASH_SOURCE` dan env var yang sebelumnya escaped; validasi `manage.py`. |
| `infrastructure/mqtt/poc/README.md` | A3 | membedakan broker physical TLS/mTLS 18883 dari broker dev plaintext 1883. |

Perbedaan klaim audit lama “6 modified” versus diff stat “4 files” terpecahkan: laporan lama mencatat **4 files** sebelum perubahan `compose.yaml` dan `create-platform-admin.sh` masuk ke working tree. Pada baseline kini `git diff` secara aktual menunjukkan **6 files**. Periksa ulang sebelum laporan final ini: daftar modifikasi dan diff stat sama-sama 6.

### Untracked

`git status --short` menampilkan 10 top-level entries untracked:

1. `.opencode/` — 253 file skill/tooling non-A3 (tidak terkait).
2. `android/gradle/` — dua wrapper files (bukan A3).
3. `android/gradlew` (bukan A3).
4. `docs/milestones/m5-2-1-a3-broker-port-consistency-audit.md` (A3 report historis).
5. `docs/milestones/m5-2-1-a3-final-readiness-audit.md` (A3 report historis).
6. `docs/milestones/m5-2-1-a3-helper-port-default-fix.md` (A3 report).
7. `docs/milestones/m5-2-1-a3-physical-preflight-stage-1.md` (A3 report).
8. `infrastructure/a3-lab/test_create_platform_admin.py` (A3/lab wrapper regression test).
9. `infrastructure/mqtt/poc/broker-firewall.sh` (infrastruktur A3; script tidak dijalankan).
10. `infrastructure/mqtt/poc/supa-a3-broker-firewall.service` (unit file A3; tidak dipasang/diaktifkan oleh pemeriksaan ini).

`git ls-files --others --exclude-standard` menghitung 263 file di dalam entries tersebut, utamanya `.opencode/`; jumlah untracked entries pada porcelain bukan 13. Audit terdahulu yang menyebut 13 tidak cocok dengan hasil status sekarang. Tidak ada file untracked yang di-stage atau dihapus.

**Pre-existing check:** direktori `.opencode/` memiliki mtime 2026-11-14, sebelum perubahan A3; dokumentasinya tidak berada dalam git tree branch ini dan tidak terkait. `android/gradle/wrapper/gradle-wrapper.jar`, `gradle-wrapper.properties`, serta `android/gradlew` memiliki timestamp 2026-12-08 dan merupakan wrapper Android yang tidak masuk git. Tidak ada commit lokal/remote branch yang membuktikan file wrapper tersebut pernah tracked pada branch ini, sehingga secara historis sebelum A3 hanya dapat disebut *pra-ada menurut filesystem/timestamp dan konteks audit sebelumnya*, bukan dibuktikan lewat git history branch.

## 2. TLS API dan batas kepercayaan CA

### API HTTPS

Command yang dijalankan (tanpa `-k`/`--insecure`):

```bash
curl -sS --cacert /home/carone/.local/state/supa/a3-lab/api-root.crt \
  -o /dev/null -w 'HTTPS status=%{http_code} TLS_VERIFY=%{ssl_verify_result} remote_ip=%{remote_ip}\n' \
  https://supa-api.home.arpa:8443/api/schema/
```

Hasil aktual: `HTTPS status=200 TLS_VERIFY=0 remote_ip=192.168.1.8`, exit 0. Di curl, `ssl_verify_result=0` berarti verifikasi sertifikat berhasil; **bukan** verifikasi dinonaktifkan. `TLS_VERIFY=0` pada laporan terdahulu adalah label diagnostik untuk nilai hasil curl itu, bukan environment variable aplikasi/TLS setting. Tidak ditemukan penggunaan konfigurasi `TLS_VERIFY` yang mematikan verifikasi.

`openssl s_client` dengan `-CAfile api-root.crt -servername supa-api.home.arpa -verify_return_error` menghasilkan `Verification: OK`. Leaf sertifikat yang disajikan:

- Subject: kosong (sertifikat leaf tidak membawa DN subject; jangan mengarang CN).
- SAN: `DNS:supa-api.home.arpa` (critical).
- Issuer: `CN=Caddy Local Authority - ECC Intermediate`.
- Validity: 2026-12-10 08:01:57 GMT sampai 2026-12-10 20:01:57 GMT.
- SHA-256 fingerprint (re-check final 2026-12-10): `3A:B2:3F:67:85:DF:DD:DF:C9:D5:1D:30:83:DA:3E:D4:C1:5F:28:C8:BF:E9:8E:BE:E4:87:06:69:E8:88:B8:00`. Sertifikat leaf berumur pendek (notAfter 2026-12-10 20:01:57 GMT); fingerprint dapat berubah saat Caddy memperbarui. Verifikasi chain tetap `OK` terhadap root `D1:EA:87:00:…:21:99`.
- Intermediate issuer: `CN=Caddy Local Authority - 2026 ECC Root`.
- API root self-issued root fingerprint: `D1:EA:87:00:35:18:EC:79:78:78:84:D7:12:11:02:A9:03:1F:8B:17:B9:1F:EA:4E:62:47:29:1E:42:05:21:99`.
- Verifikasi OpenSSL dengan intermediate sebagai `-untrusted` dan root sebagai `-CAfile`: leaf `OK`.

### Trust boundaries

- API client/helper menggunakan Caddy API root melalui `--api-ca-file` (`supa-api.home.arpa:8443`).
- Sertifikat identitas perangkat menggunakan step-ca root dari `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` (`--root`).
- Broker server identity menggunakan broker lab CA (`--broker-ca`), sedangkan Mosquitto mempercayai step-ca root untuk **client certificate** lewat `cafile`.
- API root tidak dipakai sebagai broker/client device CA. Broker server CA bukan CA device.
- Firmware Lab-safe menerima sertifikat broker CA pada event `CERT_BROKER_CA`, lalu memasangnya ke `s_a3_broker_ca`; TLS MQTT memakai `MBEDTLS_SSL_VERIFY_REQUIRED`, `mbedtls_ssl_conf_ca_chain(&configuration, &s_a3_broker_ca, NULL)`, dan `mbedtls_ssl_set_hostname(..., s_a3_server_name)`. Firmware juga menerima `CERT_ROOT` sebagai root chain device pada konteks validasi terpisah. Ini membuktikan pemisahan kode, tetapi tidak membuktikan CA yang di-wire dari sesi ESP32 fisik.

### Fingerprint step-ca yang dipin

Root step-ca subject `O=SUPA M5.2.1 A3 Isolated POC, CN=SUPA M5.2.1 A3 Isolated POC Root CA`; self-issued; valid 2026-12-08 sampai 2036-12-05; SHA-256:

`D7:89:CB:7C:AC:6D:26:19:F0:16:A3:74:55:57:B3:B1:CE:7F:F3:24:32:D6:A3:21:CE:4D:4B:E3:87:DB:7B:B9`

Fingerprint ini sama dengan `/home/carone/.local/state/supa/mqtt-a3-physical/broker/step-ca-root.crt`. Backend `StepCaConfig` menerima root dari `SUPA_STEP_CA_ROOT_CERTIFICATE`; default yang dipakai `infrastructure/a3-lab/start-api.sh` menunjuk ke file root di atas. Runner API yang ada tidak mengekspor `SUPA_STEP_CA_*` pada environment proses saat diamati, dan tidak ditemukan journal SQLite pada path default. Maka kesamaan root yang dikonfigurasi file dan root broker terbukti; runtime adapter aktif/journal path saat ini **tidak** dapat dipastikan dari proses API yang berjalan.

## 3. RLS isolation (read-only, runtime role)

Koneksi menggunakan `supa_runtime` melalui `.env`, diverifikasi `current_user=supa_runtime`, `rolsuper=false`, `rolbypassrls=false`; query pemeriksaan RLS dijalankan pada sesi read-only (`BEGIN READ ONLY`/`ROLLBACK`). Tidak ada fixture dibuat atau diubah.

Tabel yang dipakai sebagai bukti: `platform_core_auditevent` (RLS enabled + forced, policy `tenant_scope_auditevent`; tenant predicate `tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid`). Tenant A = `01417050-8af5-4036-805f-2880a4997e5b` (`supa-a3-isolation-test`), Tenant B = `e47c98ed-266c-42de-9297-9c2cd8bd40d0` (`supa-a3-lab`). Keduanya marker data existing: Tenant A memiliki audit marker `837eb6ac-3dd2-4d4e-81a5-14e8fad727e4`, Tenant B marker `fafdb415-25d1-454a-9317-ee16b30af39c`.

SQL evidence utama:

```sql
BEGIN READ ONLY;
SELECT set_config('app.tenant_id', '<tenant-A>', true);
SELECT count(*) FROM platform_core_auditevent; -- 1
SELECT set_config('app.tenant_id', '<tenant-B>', true);
SELECT count(*) FROM platform_core_auditevent; -- 7
SELECT count(*) FROM platform_core_auditevent WHERE id='<tenant-A-marker>'; -- 0
SELECT set_config('app.tenant_id', '<tenant-A>', true);
SELECT count(*) FROM platform_core_auditevent WHERE id='<tenant-B-marker>'; -- 0
ROLLBACK;
SELECT coalesce(current_setting('app.tenant_id', true), 'NULL'); -- NULL/empty
```

Tanpa tenant context, query audit-event menghasilkan 0 baris. Query serupa pada `platform_core_deviceassignment`, `platform_core_deviceissuanceintent`, dan `platform_core_deviceenrollmentauthorization` juga menghasilkan 0. Context menggunakan `set_config(..., true)`, yaitu transaction-local; setelah rollback context kosong. Middleware menetapkan context dalam `transaction.atomic()` dan membersihkan ContextVar di `finally` dengan reset token. Hasil ini membuktikan isolasi positif/negatif pada tabel audit-event dan fail-closed no-context; tidak membuktikan seluruh tabel tenant-owned satu per satu. Data assignment yang ada hanya milik tenant B, maka tidak ada fixture kedua tenant untuk bukti positif kedua tenant pada tabel assignment.

Pengecualian: `platform_core_tenant` bukan RLS-enabled dan `supa_runtime` dapat membaca daftar tenant; tabel tersebut berfungsi sebagai registry/global lookup dan middleware memvalidasi status/membership. Jangan menafsirkan tabel non-RLS itu sebagai bukti akses lintas tenant ke data bisnis.

Re-check final (2026-12-10, read-only): `current_user=supa_runtime`, `rolsuper=false`, `rolbypassrls=false`; tanpa tenant context `auditevent=0` dan `deviceassignment=0`; dengan tenant lab `auditevent=7`, `deviceassignment=2`. Fail-closed tetap berlaku.

## 4. DNS broker

Audit ini memisahkan dua hal yang sebelumnya tercampur: **isi zone DNS** dan **cache negatif resolver laptop**.

### 4.1 Sumber otoritatif: resolver LAN

- `resolvectl status wlan0` → `Current DNS Server: 192.168.1.1`, `DNS Servers: 192.168.1.1`, `Default Route: yes`; `wlan0` = `192.168.1.8/24`, default via `192.168.1.1`.
- Query langsung ke resolver LAN (bukan stub): `dig @192.168.1.1 mqtt-poc.home.arpa A` → `192.168.1.8` (dua A record identik, TTL 0). TTL 0 berarti resolver tidak menyimpan cache untuk record ini.
- Reverse: `dig @192.168.1.1 -x 192.168.1.8` → `mqtt-poc.home.arpa.`
- `resolvectl query --cache=no mqtt-poc.home.arpa` → `192.168.1.8 -- link: wlan0` (exit 0). Ini melewati cache stub dan membuktikan record dapat di-resolve.
- `/etc/hosts` hanya memuat `192.168.1.8 supa-api.home.arpa`; tidak ada entri `mqtt-poc.home.arpa`. Jadi record berasal dari DNS LAN, bukan `/etc/hosts`.
- `getent ahostsv4 supa-api.home.arpa` → `192.168.1.8`.

### 4.2 Cache negatif stub laptop dan cacat AAAA pada resolver LAN

- Sebelum flush, `getent ahostsv4 mqtt-poc.home.arpa` exit 2. `dig @127.0.0.53 mqtt-poc.home.arpa` → `NXDOMAIN` dengan `AUTHORITY` SOA `home.arpa. ... SOA localhost. nobody.invalid.` dan TTL menurun normal (7180s → 7162s antar query): entri negatif di cache stub.
- `resolvectl show-cache` tidak menampilkan entri; ini keterbatasan tampilan systemd 262 untuk entri negatif/transien, bukan bukti cache kosong.
- **Akar masalah bukan sekadar cache basi.** Query AAAA langsung ke resolver LAN:
  ```bash
  dig @192.168.1.1 mqtt-poc.home.arpa AAAA
  # status: NXDOMAIN, flags: qr aa; AUTHORITY: home.arpa. SOA localhost. nobody.invalid.
  ```
  Resolver LAN (authoritative, flag `aa`) menjawab **NXDOMAIN** untuk AAAA pada nama yang punya A record. Semantik DNS yang benar adalah `NOERROR`/NODATA untuk tipe yang tidak ada; `NXDOMAIN` berarti seluruh nama tidak ada. `systemd-resolved` lalu meng-cache NXDOMAIN itu per-nama, sehingga query A berikutnya lewat stub ikut gagal.
- Bukti reproduksi: setelah `resolvectl flush-caches`, A-only stabil (`getent ahostsv4` tiga kali berturut-turut → `192.168.1.8`, exit 0). Tetapi setelah satu query AAAA (`dig @127.0.0.53 mqtt-poc.home.arpa AAAA` → `NXDOMAIN`), query A langsung menjadi `NXDOMAIN` dan `getent` kembali exit 2. Jadi entri negatif **dapat muncul kembali** setiap kali ada klien dual-stack/AAAA yang menanyakan nama ini.
- **Setelah persetujuan pengguna**, `resolvectl flush-caches` dijalankan (exit 0) dan A-only kembali bekerja. Ini memperbaiki cache saat ini, tetapi tidak memperbaiki perilaku AAAA resolver LAN.

### 4.3 Dampak ke laptop dan ESP32

- Laptop: resolusi hostname berfungsi untuk klien A-only (termasuk `getent ahostsv4` yang dipakai `physical.sh`) selama tidak ada query AAAA; query AAAA membuat nama gagal resolve sampai flush berikutnya. Ini rapuh, bukan gagal permanen. Catatan: `resolvectl query` tanpa `--type` tidak selalu memicu poisoning pada uji ini, tetapi query AAAA eksplisit/dual-stack jelas memicunya.
- `endpoint.txt` yang sudah ada menetapkan `broker_host=192.168.1.8` dan `broker_server_name=mqtt-poc.home.arpa`. Helper mengirim frame `BROKER|<host>|<port>|<server_name>`; firmware memakai `getaddrinfo(s_a3_host, ...)` untuk koneksi dan `mbedtls_ssl_set_hostname(s_a3_server_name)` untuk SNI/verifikasi hostname.
- Karena `broker_host` adalah IP literal, `getaddrinfo` tidak memerlukan DNS pada jalur sesi ini; DNS hanya relevan bila `broker_host` diubah menjadi hostname. Verifikasi hostname tetap berjalan memakai `mqtt-poc.home.arpa` dan cocok dengan sertifikat broker.
- Bila `broker_host` kelak diubah menjadi hostname, firmware memakai `hints.ai_family = AF_UNSPEC`; perilaku lwIP terhadap AAAA perlu diverifikasi lebih dulu, dan cacat AAAA resolver LAN harus diperbaiki. Firmware memakai DHCP DNS dari router (tidak ada override statis), jadi ESP32 akan menanyakan `192.168.1.1` dan mendapat A record yang sama.

### 4.4 Tindakan minimum (dijalankan dengan persetujuan)

Record DNS **sudah ada**; yang dibersihkan hanya cache negatif laptop:

```bash
resolvectl flush-caches
getent ahostsv4 mqtt-poc.home.arpa   # hasil: 192.168.1.8, exit 0
```

Perintah ini hanya mengubah state cache resolver (bukan konfigurasi persisten, bukan router/DHCP/NetworkManager/`/etc/hosts`). Dijalankan setelah persetujuan pengguna dan berhasil untuk saat ini.

Flush **tidak** memperbaiki cacat AAAA resolver LAN; nama dapat ter-poison lagi oleh query AAAA. Opsi yang lebih tahan lama (semua memerlukan persetujuan terpisah dan **tidak** dijalankan sekarang):

1. Ubah resolver LAN agar mengembalikan `NOERROR`/NODATA untuk AAAA `mqtt-poc.home.arpa` (perubahan konfigurasi router).
2. Tambahkan entri `/etc/hosts` di laptop (hanya membantu laptop, tidak ESP32; perubahan sistem).
3. Biarkan apa adanya karena sesi A3 memakai IP literal dan tidak memerlukan DNS.

Tidak ada hostname yang diganti menjadi IP untuk melewati SAN.

## 5. Broker dan firewall audit

### Broker/container aktual

`docker inspect` menunjukkan container `supa-mqtt-a3-physical` **running** sejak 2026-12-09, restart policy `unless-stopped`; mapping tepat `192.168.1.8:18883 -> container:18883/tcp`, tidak ada host mapping untuk 1883. Ini bertentangan dengan laporan readiness lama yang menyebut broker belum dipersiapkan. Container tidak disentuh.

Config yang dibaca dari container menetapkan `allow_anonymous false`, satu listener `18883`, `cafile /mosquitto/poc/step-ca-root.crt`, server `certfile`/`keyfile`, `require_certificate true`, TLS 1.2; plugin certificate-binding dan ACL-file plugin aktif. Log menunjukkan Mosquitto 2.1.4 running dan koneksi tanpa client certificate ditolak (`peer did not return a certificate`). TLS server handshake menggunakan SNI/hostname `mqtt-poc.home.arpa` dan CA yang benar berhasil `Verification: OK`; bila menggunakan step-ca CA sebagai server trust anchor handshake gagal, sebagaimana mestinya.

Broker leaf cert: subject `CN=mqtt-poc.home.arpa`, SAN `DNS:mqtt-poc.home.arpa`, issuer `CN=SUPA A3 Physical Broker Lab CA`, validity 2026-12-09 sampai 2027-01-08. SHA-256 fingerprint CA server tidak ditampilkan dalam bukti sebelumnya; pada pemeriksaan ini validitas chain server diverifikasi terhadap `/home/carone/.local/state/supa/mqtt-a3-physical/broker/server-ca.crt`. Fingerprint yang terkonfirmasi untuk `step-ca-root.crt` broker sama dengan root step-ca di atas.

State dir sudah ada; **tidak dihapus/dibuat ulang**. Metadata file (mode/owner): state root `0700`, broker `0755`; `server-ca.key` `0600` carone; `server.key` `0600` UID/GID Mosquitto 1883; cert public `0644`; ACL dan cert binding keduanya kosong, mode `0600`, owner 1883:1883. `endpoint.txt` menyatakan host `192.168.1.8`, port `18883`, server name `mqtt-poc.home.arpa`, tenant UUID `e47c98ed-266c-42de-9297-9c2cd8bd40d0`, `prepared-awaiting-device-binding`. Tidak ada isi private key dicetak.

Tenant registry `supa-a3-lab` aktif. Registry memiliki dua assignment aktif dengan device `pending_registration`; salah satunya identifier `SUPA-A3-ESP32-PHYSICAL-01`, satunya peer deny-test. Registry sendiri bukan bukti probe; bukti probe fisik ada di §6. Lima `DeviceEnrollmentAuthorization` ditemukan untuk lab tenant; semuanya expired pada 2026-12-09 dan `consumed_at` kosong. Issuance intents = 0; device credentials = 0. Tidak ada authorization/intent dibuat saat audit.

### Firewall

Bukti yang dapat dibaca tanpa privilese:

- `systemctl show supa-a3-broker-firewall.service` → `LoadState=loaded`, `ActiveState=active`, `SubState=exited`, `UnitFileState=enabled`, `NRestarts=0`, `ExecMainStatus=0`, `ExecMainStartTimestamp=2026-12-09 08:12:01 WIB`.
- Journal: `Applied and verified supa-a3-broker rules to DOCKER-USER (ip=192.168.1.8 if=wlan0 src=192.168.1.0/24 port=18883).` Pesan ini hanya dicetak setelah `verify()` lulus: tepat 3 rule bertanda `supa-a3-broker:`, rule `:est` berada di posisi pertama, dan `iptables -C` untuk ketiga rule berhasil. Jadi script sendiri memverifikasi isi dan urutan rule saat apply.
- SHA-256 script terpasang = salinan repo: `f173abe6…b7be`.
- Docker daemon start `2026-12-08 22:45:08 WIB`, `NRestarts=0`; unit apply `2026-12-09 08:12:01 WIB`; tidak ada reboot sejak `2026-12-08 22:44:49`; container `supa-mqtt-a3-physical` running sejak `2026-12-09T01:40:40Z`, `restarts=0`. Tidak ada restart Docker setelah rule diterapkan, sehingga rule hasil apply seharusnya masih ada.
- `docker info` → `Firewall Backend: iptables`; `iptables v1.8.13 (nf_tables)` — backend cocok dengan catatan script.

**Live verification (diberikan pengguna, read-only):** output perintah `iptables`/`iptables-nft` dijalankan pengguna dengan akses root dan telah direview. Hasil yang dikonfirmasi:

- Tepat **tiga** rule bertanda `supa-a3-broker:*` ada di chain `DOCKER-USER`.
- Urutan benar: `:est` → `:allow` → `:drop`.
- Rule `:allow` dibatasi ke `-i wlan0`, `-s 192.168.1.0/24`, `--ctorigdst 192.168.1.8`, `--ctorigdstport 18883`, `--ctstate NEW`.
- Rule `:drop` menutup NEW lain ke original destination/port yang sama.
- `RETURN` default mengikuti ketiga rule bertag.
- Output `iptables-nft` menunjukkan chain yang sama.
- Tidak ada perubahan firewall yang diperlukan/dilakukan.

Agent tidak dapat menjalankan `iptables -S` sendiri (tanpa root), sehingga bukti live ini diatribusikan ke pengguna; bukti tidak langsung dari agent tetap: unit `active/enabled`, `ExecMainStatus=0`, journal "Applied and verified", hash script cocok, dan tidak ada restart Docker/reboot setelah apply.

Risiko operasional (bukan perubahan yang dilakukan): unit memakai `Requires=docker.service` tanpa `PartOf=docker.service`. Jika Docker di-restart, unit dapat berhenti dan `ExecStop` menghapus rule tanpa re-apply otomatis sampai boot berikutnya. Saat audit ini tidak ada restart Docker.

Tidak ada `broker-firewall.sh` atau service yang dijalankan/diubah oleh audit ini.

## 6. Bukti physical identity probe dan integritas flash

Bukti ini ditemukan di host (bukan di repo) dan menutup temuan "probe fisik tidak dijalankan" pada laporan sebelumnya. Semua pembacaan read-only; tidak ada flash/probe baru dijalankan.

### 6.1 Artifact dan provenance

- ZIP: `~/Downloads/supa-m521-lab-safe-firmware-64309cb78e5725ac474ca699da950ebaad9458a2.zip`.
- `SHA256SUMS` di dalam ZIP: 10 entri, **0 mismatch**; `BUILD-METADATA.txt`: `profile=lab-safe`, `commit=64309cb78e5725ac474ca699da950ebaad9458a2`, `ref=refs/heads/feat/m5.2.1-phase-a-esp32-poc`, `run_id=48306749132`, `idf_version=ESP-IDF v5.5.2`.

### 6.2 Flash app-only dan read-back

- `/tmp/a3-write-output.log`: esptool v5.7.0, ESP32-D0WD-V3 rev v3.1, MAC `c8:2e:18:68:5f:b4`, `Writing at 0x00020000`, `Wrote 828960 bytes (526788 compressed) at 0x00020000`, `Hash of data verified.`, `Hard resetting via RTS pin...`.
- Read-back app: `app-after-flash.bin` SHA-256 `5eb566b6b04096245131c77c291b9f73be13353c38c59be59f8e2fa8c2756cc5` **sama persis** dengan entri `./build/lab-safe/supa_m521_phase_a.bin` di `SHA256SUMS` ZIP.
- `nvs-before.bin` (2026-12-09 20:16), `nvs-after-flash.bin` (21:44), `nvs-verify.bin` (21:47) semuanya `1df8949b2e345ab8c00cb81fb6b83686e20a4080f969e5cd8b8d520a07cdaba2` — identik.
- `partition-before.bin` = `partition-after-flash.bin` = `2c8095441c4034dac7a22e8877b863d3c7b8ba339a58a4f775e8a3ce03c305aa`; `boot-region.bin` = `boot-after-flash.bin` = `75516962b7e6d76746aa8711a052e19db154d0291d90718dfdae63b9432c1dbf` — identik.
- `app-before.bin` berbeda dari `app-after-flash.bin` sesuai harapan (app diganti).

Kesimpulan integritas: yang berubah hanya partisi app; NVS, partition table, dan bootloader tidak berubah. Firmware yang berjalan adalah artifact `64309cb` profil `lab-safe`.

### 6.3 Bukti probe identity

- `/tmp/a3-identity-probe.log` (mtime 2026-12-09 21:44:55, 170 byte) berisi:

  ```
  Identity probe: waiting for SUPA1|READY|LAB_SERIAL_ONLY...
  Firmware ready; sending one Registry DEVICE identity frame.
  SUPA1|DEVICE_ID_ACCEPTED; identity probe complete.
  ```

- Urutan waktu konsisten: write log selesai 21:40:25, read-back app 21:43:39, probe 21:44:55 — probe dijalankan setelah read-back pasca-flash, pada boot firmware artifact yang sama.
- Batasan bukti: firmware membalas `DEVICE_ID_ACCEPTED` tanpa mencetak UUID, dan log tidak memuat UUID. Mode `--identity-probe-only` tetap mewajibkan `--device-id` canonical UUID v4 (validasi sebelum cabang probe). Satu-satunya invokasi probe yang tercatat di shell history adalah `--device-id 314156cb-d762-4289-9f69-067a38118c19` (2026-12-09 18:45:22). Registry tenant memuat device dengan UUID itu (`SUPA-A3-ESP32-PHYSICAL-01`). Jadi keterkaitan UUID bersandar pada invokasi yang tercatat + device registry, bukan pada echo dari firmware.
- Tidak ditemukan output probe/`esptool` tambahan di `~/.local/share/opencode/shell` untuk 21:44; log `/tmp` adalah bukti utama.

### 6.4 Status

`DEVICE_ID_ACCEPTED` pada perangkat fisik: **ada bukti** (bukan lagi MISSING), dengan caveat UUID tidak di-echo. Flash app-only: **terbukti** dari hash read-back dan NVS/partition/boot yang identik.

## 7. Step-ca dan issuance recovery

- Container `supa-step-ca-poc`: `running`, health `healthy`; `step ca health --ca-url https://localhost:9000 --root /home/step/certs/root_ca.crt` → `ok` (exit 0).
- Step CLI dalam container: 0.30.2; Step CA: 0.30.2.
- Root fingerprint/validity pada §2; fingerprint cocok dengan trust anchor broker.
- SQLite `StepCaJournal` membuka `journal_mode=WAL`, `synchronous=FULL`; claim memakai transaksi `BEGIN IMMEDIATE`, `request_reference` primary key, dan idempotency membandingkan `csr_sha256` serta `profile_version`. Replay same reference/content tidak mengulang issue; mismatch menolak. State `submitting` diperlakukan ambiguous dan harus direconcile; timeout/hasil sign ambigu tidak di-retry blind.
- **Path journal default:** `$A3_LAB_STATE_DIR/step-ca-journal.sqlite3` → `/home/carone/.local/state/supa/a3-lab/step-ca-journal.sqlite3` (dari `start-api.sh`). Direktori `a3-lab` ada (mode `0700`, hanya berisi `api-root.crt`); file journal **belum ada**. `StepCaJournal.__init__` membuat parent (mode `0700`) dan tabel `issuance`/`revocation` saat pertama dipakai, jadi ketiadaan file berarti **belum ada issuance yang diproses**, bukan kegagalan.
- **Jalur issuance bersifat operator-driven:** `backend/platform_core/management/commands/process_device_issuance.py` (`--tenant-id`, `--intent-id`) memanggil `StepCaConfig.from_environment()`, yang mewajibkan `SUPA_STEP_CA_URL`, `_ROOT_CERTIFICATE`, `_PROVISIONER`, `_PROVISIONER_PASSWORD_FILE`, dan `_JOURNAL`. Tidak ada worker/timer yang berjalan. API web (`manage.py runserver`) tidak mengonstruksi issuer; endpoint enrollment hanya mencatat intent/CSR, sehingga env step-ca yang tidak ada di proses API bukan blocker API.
- **Prasyarat eksekusi issuance:** jalankan `process_device_issuance` dengan env `SUPA_STEP_CA_*` (mis. melalui `infrastructure/a3-lab/start-api.sh` atau export eksplisit). Tanpa env, command berhenti dengan `CommandError` yang jelas. Ini prasyarat operasional, bukan blocker review.
- Journal internal step-ca adalah Badger (`state/db/000000.vlog`, `MANIFEST`), terpisah dari `StepCaJournal` SUPA.
- **Recovery evidence:** tidak ada journal live yang dapat diaudit karena belum ada issuance. WAL/idempotency/reconcile terbukti melalui source + `test_step_ca.py` (termasuk journal privacy/sharing dan state `submitting` ambiguous), bukan melalui journal live. Jangan mengklaim recovery live sampai issuance pertama benar-benar diproses.
- Path-length enforcement dan chain bounds dibuktikan `test_a3_chain_bounds.py`; tidak ada CSR fisik disubmit. `test_step_ca.py` + enrollment suites lulus (lihat §8).

## 8. Regression test results

Perintah dijalankan lokal; bukan klaim CI.

| Command | Hasil |
|---|---|
| `.venv/bin/python -m pytest firmware/m5_2_1_phase_a/tools -q -rs` | exit 0; **138 passed, 1 skipped, 68 subtests passed**. Skip: `test_sec2_lab_integration.py` memerlukan ESP-IDF aktif. Mencakup A3 protocol dan send helper. |
| `.venv/bin/python -m pytest backend -q` | exit 0; **136 passed** (102.10s). Termasuk step-ca, enrollment, dan chain bounds. |
| `.venv/bin/python -m pytest infrastructure/a3-lab/test_create_platform_admin.py -q` | exit 0; **3 passed**. |
| `.venv/bin/python -m pytest infrastructure/mqtt/poc/test_render_live_registry_acl.py -q` | exit 0; **7 passed**. Ini renderer test, bukan live ACL reload test. |
| `.venv/bin/python -m ruff check firmware/m5_2_1_phase_a/tools/send_a3_live_session.py firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py infrastructure/a3-lab/test_create_platform_admin.py` | exit 0; All checks passed. |
| `docker compose -f compose.yaml config` | exit 0. |
| `docker compose -f infrastructure/a3-lab/compose.yaml config` dengan `A3_API_BIND_ADDRESS`, `A3_API_HOSTNAME`, `A3_API_PORT`, `A3_CADDY_DATA_DIR` di environment | exit 0. |
| `docker compose -f infrastructure/pki/step-ca/poc/compose.yaml config` | exit 0. |
| YAML parse (`yaml.safe_load`) untuk compose, a3-lab compose, step-ca compose, `.github/workflows/ci.yml`, `.github/dependabot.yml`, firmware `idf_component.yml` | exit 0. |
| `bash -n infrastructure/a3-lab/create-platform-admin.sh` dan `bash -n infrastructure/mqtt/poc/broker-firewall.sh` | exit 0. Tidak ada script firewall dieksekusi. |

Tidak ada lint debt pada file Python yang diperiksa run ini. Tidak ada migration, flash, hardware, signing, atau production data mutation.

### Final preflight re-run (2026-12-10)

```bash
# backend enrollment + step-ca journal/recovery + chain bounds (disposable test DB)
POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \
  .venv/bin/pytest -c backend/pytest.ini \
  backend/platform_core/tests/test_device_enrollment.py \
  backend/platform_core/tests/test_step_ca.py \
  backend/platform_core/tests/test_a3_chain_bounds.py -q
# 53 passed in 49.24s

.venv/bin/pytest firmware/m5_2_1_phase_a/tools -q
# 138 passed, 1 skipped, 68 subtests passed in 21.14s
```

Ditambah dua test authorization kedaluwarsa yang dijalankan terpisah: **2 passed** (`test_authorization_rejects_expired_token_and_invalid_or_wrong_device_csr`, `test_token_scoped_certificate_chain_rejects_expired_authorization`). Semua memakai disposable test DB; tidak ada authorization/intent dibuat di DB lab. Source memeriksa `authorization.expires_at <= now` sebelum membuat issuance intent, dan replay hanya diizinkan untuk idempotency key + CSR yang identik.

## 9. Physical preflight checklist

| Prasyarat | Hasil | Bukti/catatan |
|---|---|---|
| API HTTPS sehat dan verifikasi sertifikat aktif | PASS | HTTPS 200, `TLS_VERIFY=0`, `--cacert`, tanpa insecure bypass. |
| PostgreSQL sehat | PASS | container healthy; `pg_isready` menerima koneksi; RLS audit memakai runtime role read-only. |
| step-ca sehat | PASS | container healthy, health endpoint `ok`, CLI 0.30.2; root fingerprint cocok dengan broker. Journal live belum ada karena belum ada issuance (dibuat on-demand). |
| API surface enrollment | PASS | OpenAPI memuat `POST /api/v1/device-enrollment/submissions/`, `POST .../certificate-chain/`, dan `POST /api/v1/platform/tenants/{tenant_id}/devices/{device_id}/enrollment-authorizations/`. |
| Broker sehat dan listener mTLS | PASS (service) | running; mapping ke 192.168.1.8:18883; TLS server verify sukses; no-client-cert ditolak. |
| Broker DNS → tepat 192.168.1.8 | **PASS (A) / RAPUH (AAAA)** | `dig @192.168.1.1` → 192.168.1.8; PTR benar; `getent` A-only exit 0 setelah flush. Resolver LAN menjawab `NXDOMAIN` untuk AAAA, sehingga query AAAA mem-poison cache stub sampai flush berikutnya. Sesi A3 memakai IP literal sehingga tidak terdampak. |
| API/step-ca/broker CA trust boundary | PASS (konfigurasi) | Caddy, step-ca root, dan broker server CA dibedakan; fingerprint step-ca sama. |
| ACL deny-all / no device binding | PASS (file state) | ACL dan bindings kosong; belum ada credential. |
| Firewall backend/live rules | **PASS (live, user-supplied)** | Tepat 3 rule `supa-a3-broker:*` di `DOCKER-USER`, urutan `est → allow → drop`, allow dibatasi `wlan0`/`192.168.1.0/24`/`192.168.1.8:18883`/NEW, drop menutup NEW lain, default `RETURN`; output `iptables-nft` konsisten. |
| Registry tenant/device | PASS (data) | tenant aktif; 2 assignment aktif; 5 authorization kedaluwarsa & unconsumed; 0 issuance intent; 0 credential. |
| Firmware identity probe fisik | **PASS (dengan caveat)** | `/tmp/a3-identity-probe.log` → `DEVICE_ID_ACCEPTED` 2026-12-09 21:44:55; app read-back == artifact; NVS/partition/boot identik. UUID tidak di-echo; keterkaitan via invokasi tercatat. |
| `physical.sh prepare` effects | Diinspeksi, tidak dijalankan | script bisa menulis state/PKI/config/plugin, memulai container dan menulis endpoint; tidak aman untuk dijalankan sebagai pemeriksaan read-only, dan container sudah ada. |
| ESP32 enrollment, authorization/issuance, mTLS session | NOT RUN | tidak ada operasi dikerjakan/diizinkan. |

## 10. Verdict dan prasyarat

**Verdict teknis: `READY_FOR_ENROLLMENT_REVIEW`.**

Semua gate teknis yang dapat diperiksa secara read-only sudah terpenuhi: API HTTPS + verifikasi CA, PostgreSQL/RLS, step-ca health + root pinning, broker mTLS/SAN, firewall live (bukti pengguna), DNS A + PTR untuk jalur sesi (IP literal), integritas artifact + bukti probe fisik, Registry state, dan test suites. **Tidak ada blocker teknis yang tersisa untuk review enrollment.**

Ini **bukan** izin enrollment. `READY_FOR_ENROLLMENT_REVIEW` hanya berarti bukti layak dibawa ke gate review; eksekusi enrollment tetap memerlukan persetujuan eksplisit tersendiri.

### 10.1 Prasyarat eksekusi (bukan blocker review)

1. **Authorization baru wajib.** Lima authorization lama semuanya expired dan `consumed_at` kosong; jangan dipakai ulang:
   - `9dab3f12-250f-4ee9-aaf0-1ba08c69d420` (PEER-DENY-TEST, exp 2026-12-09 09:03:59Z)
   - `01007a7b-c0a0-4d3a-bb27-8576ae771bf4` (PHYSICAL, exp 09:05:51Z)
   - `a014f5ad-e381-4927-b60d-8ee61a5bd1fc` (PEER-DENY-TEST, exp 09:10:47Z)
   - `57fe112c-860e-4194-b4ba-14424d934338` (PHYSICAL, exp 09:11:29Z)
   - `8d816e4f-3f4f-44c1-a027-271915c90a30` (PHYSICAL, exp 09:33:47Z)
2. **Issuance worker:** jalankan `manage.py process_device_issuance --tenant-id … --intent-id …` dengan env `SUPA_STEP_CA_*`. Tidak ada worker/timer; tanpa env command berhenti dengan `CommandError`.
3. **Journal live:** `~/.local/state/supa/a3-lab/step-ca-journal.sqlite3` belum ada; dibuat otomatis saat issuance pertama. Recovery live belum terbukti—bukti saat ini source + test.
4. **DNS AAAA:** jangan ubah `broker_host` menjadi hostname sampai cacat AAAA resolver diperbaiki; sesi ini memakai IP literal.
5. **Identity UUID (opsional):** firmware tidak meng-echo UUID. Bila bukti eksplisit diinginkan, tambahkan echo UUID pada protokol probe di perubahan terpisah.

### 10.2 Tindakan berikutnya (paling kecil)

Minta persetujuan eksplisit untuk gate enrollment review. Jangan membuat authorization, issuance intent, CSR, atau certificate sampai persetujuan itu diberikan. Tidak ada perubahan sistem yang diperlukan saat ini.

**Ringkas teknis:** API/TLS, PostgreSQL/RLS, step-ca health + root pinning, broker mTLS/config, firewall live, DNS A/PTR, integritas artifact + probe fisik, Registry state, dan test suites semuanya lolos. Cacat AAAA resolver LAN dan ketiadaan journal live adalah gap observability/prasyarat, bukan blocker review.

**Ringkas otorisasi:** `READY_FOR_ENROLLMENT_REVIEW` **bukan** izin enrollment. Tidak ada authorization/intent/CSR/certificate yang dibuat, tidak ada sesi MQTT, tidak ada perubahan firewall/service, dan tidak ada commit/push dalam tugas ini.
