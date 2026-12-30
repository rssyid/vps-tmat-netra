# TMAT Monitor

Dashboard arsip tinggi muka air tanah (TMAT) per jam untuk 57 alat di perkebunan KPN Plantations (Riau dan Kalimantan Barat). Data diambil dari Grafana Netra360, disimpan ke SQLite, lalu ditampilkan sebagai aplikasi web ringan tanpa build step dan dikirim sebagai laporan WhatsApp terjadwal.

## Isi

- `aturan.py` - satu sumber kebenaran ambang batas (`.env`), helper waktu WIB, pembulatan persentase Hamilton (`persen_bulat`), pemisahan `masalah_alat` vs `indikator_perhatian`, kueri stasiun yang membedakan TMAT terakhir terisi (`tmat_cm IS NOT NULL`) dari telemetri terbaru, serta pembentuk teks WhatsApp dan menu bot.
- `serve.py` - dashboard web bergaya CargoRix (Python standar, `ThreadingHTTPServer`, mode terang dan gelap) serta API JSON (`/api/matriks.json`, `/api/stasiun/<imei>.json`).
- `archive_hourly.py` - ambil data per jam dari Grafana, simpan ke `data/tmat.db`, termasuk backfill otomatis saat alat kembali mengirim.
- `ekspor.py` - unduh data Excel dari dashboard.
- `wa_harian.py` - cetak teks WhatsApp 1 pesan (bubble) per PT (`daftar`, `<PT>`, atau `<kategori> <PT>` untuk kompatibilitas mundur) memakai `aturan.py`.
- `wa_menu.py` - teks menu bot WhatsApp (`menu`, `ringkasan`, `perlu-dicek`, `pt`, `area`, `zona`, `cek`, `info`, `rekap`, `hujan`, dan router teks bebas `jawab`) memakai `aturan.py`.
- `kirim_wa.sh` - kirim 1 pesan WhatsApp per PT lewat Hermes, dipanggil cron 07.15 dan 16.15 WIB.
- `src/netra_client.py`, `src/parser.py` - klien Grafana (termasuk reuse sesi untuk backfill) dan parser data.
- `assets/app.css` - sistem desain CargoRix (mode terang default dan mode gelap `[data-theme="dark"]`).
- `assets/dashboard.js` - sidebar, ganti tema, Command Palette (`Ctrl+K`), filter/urut instan, tooltip matriks, laci detail cepat 3 hari, modal pratinjau WhatsApp, dan muat ulang JSON.
- `assets/grafik.js` - grafik SVG 3 tab (`TMAT & hujan`, `Baterai`, `Jaringan`), ekspor PNG 2x sesuai tema, serta pengurutan dan paginasi tabel jam.
- `assets/fonts/` - font lokal `Mona Sans` dan `JetBrains Mono`.
- `tests/` - tes unit (`test_archive.py`, `test_aturan.py`, `test_serve.py`).
- `PRODUCT.md`, `DESIGN.md` - catatan produk dan sistem desain.
- `contoh/tmat.db` - database contoh untuk mencoba dashboard.

## Coba dengan database contoh

`contoh/tmat.db` berisi 500 baris `reading` terbaru, 57 stasiun, dan 79 baris `run`. Ini salinan data asli 26 Desember 2026 tanpa perubahan.

Tanggal tidak digeser. Kalau dibuka beberapa hari kemudian, status pengiriman alat akan berubah mengikuti selisih terhadap jam sekarang. Tampilan, API, dan grafik tetap berfungsi.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python serve.py --port 3002 --db contoh/tmat.db
```

Buka `http://localhost:3002`.

Teks WhatsApp dan menu bot dari database contoh:

```bash
TMAT_DB=contoh/tmat.db .venv/bin/python wa_harian.py
TMAT_DB=contoh/tmat.db .venv/bin/python wa_harian.py daftar
TMAT_DB=contoh/tmat.db .venv/bin/python wa_harian.py THIP
TMAT_DB=contoh/tmat.db .venv/bin/python wa_harian.py tidak-upload THIP
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py menu
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py ringkasan
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py perlu-dicek
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py pt
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py pt THIP
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py area
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py zona
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py cek "EBO 75"
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py info
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py rekap
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py hujan
TMAT_DB=contoh/tmat.db .venv/bin/python wa_menu.py jawab "THIP"
```

Format pesan WhatsApp mengirim 1 bubble per PT. Kepala pesan memakai tanggal penuh EYD (`27 Desember 2026 pukul 01.37 WIB`), sedangkan baris rincian alat memakai format ringkas (`07/12/26 05.00 WIB`). Di dalamnya, alat `Tidak kirim data` ditampilkan lebih dulu lalu `Baterai lemah`, diikuti bagian `Kembali normal` untuk alat yang sebelumnya dilaporkan bermasalah pada siklus kirim terakhir dan kini sudah pulih (lengkap dengan waktu mulai pulih dan konteks gangguan sebelumnya; bila celah jam tertutup backfill otomatis, waktu dicatat dari data susulan masuk arsip), masing-masing dipisahkan garis solid (`──────────────────────`). Bila seluruh alat pada satu PT sudah pulih (0 masalah aktif), pesan positif tetap dikirim sekali dengan daftar alat yang baru kembali normal. Status pengiriman dihitung dari pembacaan `tmat_cm IS NOT NULL` terakhir agar alat yang hanya mengirim telemetri kosong tetap terdeteksi `Tidak kirim` / `Tidak ada data`. Perintah `<kategori> <PT>` tetap dipertahankan untuk kompatibilitas mundur, sedangkan `wa_harian.py catat-terkirim <PT>` dipakai `kirim_wa.sh` untuk memperbarui tabel snapshot `wa_state` di SQLite setelah semua nomor penerima sukses.

## Endpoint web dan JSON

- `GET /` - dashboard utama (ringkasan interaktif, `Perlu dicek`, matriks 24 jam).
- `GET /laporan` - laporan ketersediaan data, update terakhir, dan masalah per PT serta detail per alat.
- `GET /analisis` - analisis hubungan curah hujan, TMAT, dan kelembapan tanah tiap alat.
- `GET /stasiun/<imei>` - detail stasiun, grafik 3 tab, dan tabel jam.
- `GET /healthz` - status kesehatan server dan kesegaran pengarsipan (`?strict=1` mengembalikan HTTP `503` bila arsip basi atau gagal).
- `GET /api/matriks.json`, `GET /api/laporan.json`, `GET /api/analisis.json`, `GET /api/analisis/<imei>.json` - payload JSON (`Cache-Control: no-store`, gzip opsional).
- `GET /api/stasiun/<imei>.json?hari=3` (atau `?dari=&sampai=`) - deret waktu 10 kolom untuk laci ringkas dan integrasi.
- `GET /unduh/matriks.xlsx`, `GET /unduh/stasiun/<imei>.xlsx`, `GET /unduh/laporan-pt.xlsx`, `GET /unduh/laporan-alat.xlsx`, `GET /unduh/laporan-lengkap.xlsx` (2 sheet), `GET /unduh/analisis.xlsx`, dan `GET /unduh/analisis/<imei>.xlsx` - ekspor Excel mengikuti filter aktif.

Setiap tabel di seluruh halaman juga dilengkapi tombol `Salin gambar` (PNG 2x mode terang agar siap ditempel ke WhatsApp, Word, atau slide laporan). Pada HTTPS atau `localhost`, gambar langsung masuk ke clipboard dalam satu klik. Pada akses HTTP langsung ke IP VPS, tombol membuka pratinjau PNG siap klik kanan (`Salin gambar`) beserta tombol `Unduh PNG` dan panduan mengaktifkan salin satu klik di Chrome atau Edge.

## Jalankan dengan data asli

Salin `.env.example` ke `.env`, isi kredensial Grafana (`NETRA_*`), lalu:

```bash
.venv/bin/python archive_hourly.py --hours 3
.venv/bin/python serve.py --port 3002
```

Data tersimpan di `data/tmat.db` (mode WAL, tidak ikut ke git).

### Backfill otomatis

Setelah pengambilan data reguler disimpan, `archive_hourly.py` otomatis mencari celah data untuk alat yang sedang aktif mengirim (misalnya alat yang baru kembali kirim setelah sempat mati). Status pemeriksaan dicatat di tabel SQLite `backfill_state` agar lubang data lama tidak dicek berulang kali tanpa batas (jeda ulang 3 jam, berhenti setelah 3 kali kosong berturut-turut).

Alat yang masih tidak aktif dilewati tanpa query tambahan agar tetap ringan.

| Opsi CLI / Env | Default | Arti |
| --- | --- | --- |
| `--backfill-days` / `ARCHIVE_BACKFILL_MAX_DAYS` | `14` | Batas mundur backfill otomatis dalam hari (`0` untuk menonaktifkan) |
| `--backfill-force` | mati | Paksa backfill termasuk alat tidak aktif dan abaikan jeda ulang |
| `--backfill-chunk-stations` | `10` | Jumlah maksimal query backfill per batch |
| `--no-lock` | mati | Lewati kunci `flock` saat memang perlu menjalankan proses bersamaan |

Contoh memaksa backfill 14 hari:

```bash
.venv/bin/python archive_hourly.py --hours 3 --backfill-days 14 --backfill-force
```

Contoh cron:

```
10 * * * * cd /path/ke/tmat-monitor && .venv/bin/python archive_hourly.py --hours 3 >> logs/archive.log 2>&1
15 7,16 * * * /path/ke/tmat-monitor/kirim_wa.sh >> logs/wa.log 2>&1
```

`kirim_wa.sh` memakai kunci `flock`, mengecek kesegaran data lewat `wa_harian.py cek-segar` (lewati dengan `WA_ABAIKAN_BASI=1`), membaca daftar nomor dari `WHATSAPP_ALLOWED_USERS` di `~/.hermes/.env`, mengambil daftar PT lewat `wa_harian.py daftar`, lalu mengirim 1 pesan per PT memakai `hermes send` dengan jeda acak antar kiriman (`WA_JEDA`, default `2` detik, ditambah jitter `0..WA_JEDA_JITTER`, default `2` detik). Uji tanpa mengirim:

```bash
WA_DRY=1 bash kirim_wa.sh
```

## Ambang status dan variabel lingkungan

Seluruh ambang batas dikelola di `aturan.py` dan dapat disesuaikan lewat `.env`:

| Variabel | Default | Arti |
| --- | --- | --- |
| `ACTIVE_MAX_HOURS` | `3` | `Aktif` jika umur data `<=` nilai ini (jam) |
| `LATE_MAX_HOURS` | `24` | `Terlambat` jika di atas `ACTIVE_MAX_HOURS` sampai `<=` nilai ini; di atas itu `Tidak kirim` |
| `BATTERY_LOW_MAX` | `30` | `Baterai lemah` (`<=` nilai ini, masuk `Perlu dicek` dan WhatsApp) |
| `BATTERY_WARN_MAX` | `50` | `Baterai waspada` (informasi di web saja) |
| `RTT_GOOD_MAX` | `150` | `Baik` jika RTT `<` nilai ini (ms) |
| `RTT_WARN_MAX` | `500` | `Waspada` sampai `<=` nilai ini; `Sinyal lemah` di atasnya (informasi di web saja) |
| `TMAT_DRY_MAX` | `-40` | Zona `Kering` jika TMAT `<` nilai ini (cm) |
| `TMAT_SHALLOW_MIN` | `-10` | Zona `Sangat dangkal` jika TMAT `>` nilai ini (cm) |
| `ARCHIVE_BACKFILL_MAX_DAYS` | `14` | Batas mundur backfill otomatis dalam hari (`0` untuk menonaktifkan) |
| `ARCHIVE_STALE_MAX_HOURS` | `2.5` | Batas umur pengarsipan terakhir sebelum dianggap basi oleh `cek-segar`, `/healthz`, dan banner bot WA |
| `RETRY_BACKOFF_SECONDS` | `15,30,60` | Jeda coba ulang (detik) saat Grafana gagal diakses |
| `ARCHIVE_ALERT_TELEGRAM` | `0` | Isi `1` agar kegagalan `archive_hourly.py` mengirim notifikasi ke Telegram |
| `PUBLIC_BASE_URL` | kosong | URL publik dashboard (pakai domain HTTPS, mis. `https://web-iot.duckdns.org`, agar tautan grafik di balasan `Cek alat` WhatsApp bisa langsung diklik) |

Catatan: `Perlu dicek` di web, ringkasan bot, dan pesan WhatsApp hanya memuat gangguan pengiriman dan `Baterai lemah`. `Baterai waspada` serta `Sinyal lemah` tetap terlihat sebagai indikator perhatian dan filter di web.

## Fitur interaktif

- Sidebar dapat dilipat (desktop) atau menjadi laci geser (HP), lengkap dengan tombol ganti tema terang/gelap.
- Command Palette global (`Ctrl+K` / `Cmd+K` / `/`) untuk lompat ke stasiun, PT, atau aksi.
- Kartu distribusi bertumpuk yang bisa diklik sebagai filter cepat.
- Pencarian, filter multi-kriteria, chip filter aktif dengan tombol `Hapus semua`, dan pengurutan instan tersinkron ke URL serta ekspor Excel. Di layar HP, filter tambahan terlipat di balik tombol `Filter lanjutan`.
- Skip link navigasi, banner status luring, dan kerangka muat pada laci detail stasiun.
- Tooltip adaptif di setiap sel jam matriks 24 jam (dapat disematkan dengan klik/Enter/Space untuk membuka laci ringkasan alat).
- Laci detail cepat 3 hari dengan grafik mini SVG.
- Modal pratinjau dan salin WhatsApp dengan tab `Gabungan`, `Tidak kirim data`, `Baterai lemah`, serta pilihan PT yang menampilkan jumlah alat perlu dicek.
- Penyegaran JSON langsung dan sakelar muat ulang otomatis 5 menit (mati secara default, otomatis jeda saat tab tidak aktif).
- Grafik stasiun 3 tab (`TMAT & hujan`, `Baterai`, `Jaringan`) dengan zoom via seret, tombol `+/−`, atau `Ctrl+gulir`, tombol salin IMEI, dan ekspor PNG 2x sesuai tema.

## Keamanan & Batas Server Web

`serve.py` menambahkan header keamanan HTTP (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, COOP, CORP), Content Security Policy berbasis hash SHA-256 tanpa `'unsafe-inline'` pada `script-src`, batas koneksi konkuren, batas laju per IP, batas rentang tanggal kustom 90 hari, sanitasi log CRLF, serta netralisasi rumus Excel pada ekspor `.xlsx`.

Variabel lingkungan opsional (dapat diatur di `.env`):

| Variabel | Bawaan | Keterangan |
|---|---|---|
| `WEB_MAX_CONCURRENT` | `32` | Batas permintaan paralel sebelum server membalas `503`. |
| `WEB_RATE_LIMIT_RPM` | `120` | Batas permintaan halaman/API umum per menit per IP. |
| `WEB_HEAVY_RATE_LIMIT_RPM` | `25` | Batas permintaan berat (`/unduh/*`, `/api/analisis*`) per menit per IP. |
| `TRUST_PROXY` | `0` | Isi `1` hanya jika berjalan di belakang reverse proxy tepercaya (`X-Forwarded-For` / `X-Forwarded-Proto`). |
| `WEB_HSTS` | `0` | Isi `1` untuk selalu mengirim header `Strict-Transport-Security`. |

## Tes

```bash
.venv/bin/python -m unittest discover -s tests -v
bash -n kirim_wa.sh kirim_wa_rkh.sh
node --check assets/dashboard.js assets/grafik.js assets/tabel_gambar.js assets/laporan.js assets/analisis.js
```

## Notifikasi WhatsApp RKH & Realisasi WM (Google Sheets read-only)

Modul `rkh_auth.py`, `rkh_wa.py`, `src/rkh_sheets.py`, `src/rkh_aturan.py`, dan `kirim_wa_rkh.sh` membaca langsung Google Sheet RKH & Realisasi WM tanpa mengubah kode Google Apps Script, lalu mengirim notifikasi lewat Hermes:

- **Pengingat personal gabungan** (1 bubble per Asisten/PIC aktif di `Wilayah 1..n` dan `KPP`, mengikuti filter `rkhPersonal` di `~/.hermes/wa-routes.json`).
- **Rekap pengingat (> 15.00 WIB)** untuk admin/verifikator, termasuk catatan PIC yang belum punya nomor WA di tab `Akses`.
- **Rekap status RKH & Realisasi (`rekapWA`)** untuk admin/verifikator.
- Lewati otomatis hari Minggu dan tab `Hari Libur`; pada Sabtu sore target RKH otomatis bergeser ke hari kerja berikutnya.

### 1. Setup OAuth 2.0 Google Cloud (sekali saja)

1. Buka Google Cloud Console → aktifkan **Google Sheets API**.
2. Buka **OAuth consent screen** → pilih tipe akun Anda → **penting: ubah Publishing status ke `In production`** (jika dibiarkan `Testing`, Google mencabut `refresh_token` setiap 7 hari).
3. Buat kredensial **OAuth client ID** tipe **Desktop app**, unduh JSON-nya, lalu simpan sebagai `data/google_oauth_client.json`.
4. Isi `RKH_SHEETS` di `.env` (contoh `RKH_SHEETS=THIP:<ID1>,SNT:<ID2>` atau URL penuh Sheet).
5. Jalankan login read-only (scope `spreadsheets.readonly`):
   ```bash
   .venv/bin/python rkh_auth.py login
   .venv/bin/python rkh_auth.py cek
   ```

### 2. Uji coba aman sebelum live

```bash
.venv/bin/python rkh_wa.py pratinjau pengingat
.venv/bin/python rkh_wa.py pratinjau rekap
RKH_WA_DRY=1 bash kirim_wa_rkh.sh pengingat --slot 1500
RKH_WA_OVERRIDE_NOMOR=628XXXXXXXXXX bash kirim_wa_rkh.sh pengingat --slot uji
```

### 3. Integrasi dengan `server-monitor` (`~/.hermes/wa-routes.json`)

Jika file `~/.hermes/wa-routes.json` (dikelola dari tab **Hermes** di dashboard `server-monitor`) tersedia:
- `kirim_wa.sh` otomatis menyaring penerima per PT (`wa_harian.py penerima <PT>`). Jika suatu PT tidak punya penerima aktif, pengiriman dan pembaruan `wa_state` dilewati.
- `kirim_wa_rkh.sh` otomatis membaca penerima `rekap_status`, `pengingat_rekap`, serta konfigurasi `rkhPersonal` (`off` / `override` / `live`).
- Jika `~/.hermes/wa-routes.json` belum ada, kedua script tetap memakai fallback `.env` (`WHATSAPP_ALLOWED_USERS` / `RKH_WA_REKAP`).

Contoh cron WIB (jika dikelola manual, bukan lewat `server-monitor`):

```
0 15 * * 1-6 /path/ke/vps-tmat-netra/kirim_wa_rkh.sh pengingat --slot 1500 >> logs/rkh_wa.log 2>&1
30 16 * * 1-6 /path/ke/vps-tmat-netra/kirim_wa_rkh.sh pengingat --slot 1630 >> logs/rkh_wa.log 2>&1
15 17 * * 1-6 /path/ke/vps-tmat-netra/kirim_wa_rkh.sh rekap --slot 1715 >> logs/rkh_wa.log 2>&1
0 8 * * 1-6 /path/ke/vps-tmat-netra/kirim_wa_rkh.sh rekap --slot 0800 >> logs/rkh_wa.log 2>&1
```

