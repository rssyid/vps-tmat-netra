# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Dua kelompok pengguna utama di perkebunan KPN Plantations (Kalimantan Barat dan Riau):

1. Operator dan tim teknis kantor di desktop yang memantau matriks TMAT 24 jam per PT, membaca grafik multi-hari 3 tab (`TMAT & hujan`, `Baterai`, `Jaringan`), menyaring alat secara instan, dan mengunduh Excel.
2. Teknisi lapangan di ponsel (sering di bawah cahaya terang maupun kondisi gelap dengan sinyal GSM atau Starlink terbatas) yang memeriksa alat bermasalah, membuka laci ringkas 3 hari, membuka Netra360, dan menyalin laporan WhatsApp.

## Product Purpose

Menyediakan halaman arsip TMAT per jam berbasis SQLite yang ringan, cepat muat, dan tanpa proses build di VPS ([serve.py](file:///home/antigravity/rssyid/vps-tmat-netra/serve.py), [assets/app.css](file:///home/antigravity/rssyid/vps-tmat-netra/assets/app.css), [assets/dashboard.js](file:///home/antigravity/rssyid/vps-tmat-netra/assets/dashboard.js), [assets/grafik.js](file:///home/antigravity/rssyid/vps-tmat-netra/assets/grafik.js)), dengan satu sumber aturan ambang batas bersama di [aturan.py](file:///home/antigravity/rssyid/vps-tmat-netra/aturan.py) yang juga dipakai oleh [wa_harian.py](file:///home/antigravity/rssyid/vps-tmat-netra/wa_harian.py) dan [wa_menu.py](file:///home/antigravity/rssyid/vps-tmat-netra/wa_menu.py), berdampingan dengan [archive_hourly.py](file:///home/antigravity/rssyid/vps-tmat-netra/archive_hourly.py) dan [ekspor.py](file:///home/antigravity/rssyid/vps-tmat-netra/ekspor.py).

## Positioning

Dasbor operasional terstruktur bergaya CargoRix (mode terang default + mode gelap lengkap) yang langsung menonjolkan kesehatan armada, distribusi zona gambut KPN, daftar `Perlu dicek`, modal pratinjau WhatsApp terkelompok, dan tautan Netra360 tanpa ketergantungan framework berat atau CDN eksternal.

## Operating Context

- Berjalan di VPS memakai Python standar (`ThreadingHTTPServer`) membaca SQLite mode baca-saja (`data/tmat.db`) yang diisi tiap jam oleh `archive_hourly.py`.
- Tanpa build step dan tanpa CDN eksternal; memakai font lokal `Mona Sans` dan `JetBrains Mono` di `assets/fonts/` dengan cache panjang serta respons JSON gzip opsional (`/api/matriks.json`, `/api/stasiun/<imei>.json`).
- Web (`serve.py`), laporan WhatsApp harian (`wa_harian.py`), dan menu bot (`wa_menu.py`) berbagi logika dan ambang batas dari `aturan.py`, sehingga hitungan `Perlu dicek` serta teks WhatsApp selalu identik.

## Capabilities and Constraints

- Sumber data: Grafana `TMAT Multi View` (`datalab.netra360.id`, `orgId=19`), memantau stasiun di wilayah `Kalbar` dan `Riau`.
- Ambang batas terpusat di `aturan.py` (dapat diubah lewat `.env`):
  - Pengiriman: dihitung dari pembacaan `tmat_cm IS NOT NULL` terakhir (telemetri baterai/sinyal tetap memakai baris terbaru). `Aktif` (`<= ACTIVE_MAX_HOURS`, default `3 jam`), `Terlambat` (`> 3` sampai `<= LATE_MAX_HOURS`, default `24 jam`), `Tidak kirim` (`> 24 jam`), `Tidak ada data`.
  - Baterai (SOC): `Lemah` (`<= BATTERY_LOW_MAX`, default `30%`), `Waspada` (`> 30%` sampai `<= BATTERY_WARN_MAX`, default `50%`), `Normal` (`> 50%`).
  - Jaringan (RTT): `Baik` (`< RTT_GOOD_MAX`, default `150 ms`), `Waspada` (`>= 150` sampai `<= RTT_WARN_MAX`, default `500 ms`), `Lemah` (`> 500 ms`).
  - Zona TMAT KPN: `Kering` (`< TMAT_DRY_MAX`, default `-40 cm`), `Ideal` (`-40` sampai `-10 cm`), `Sangat dangkal` (`> TMAT_SHALLOW_MIN`, default `-10 cm`).
- Pemisahan aturan `Perlu dicek`:
  - **`Perlu dicek` (`masalah_alat`)**: hanya gangguan pengiriman (`Terlambat`, `Tidak kirim`, `Tidak ada data`) dan `Baterai lemah`. Daftar ini masuk ke seksi `Perlu dicek`, ringkasan bot, dan seluruh laporan WhatsApp.
  - **Indikator perhatian (`indikator_perhatian`)**: `Baterai waspada` dan `Sinyal lemah`. Hanya tampil sebagai informasi dan chip filter di web, tidak masuk `Perlu dicek` maupun pesan WhatsApp.
- Pengarsipan dan backfill otomatis (`archive_hourly.py`):
  - Setelah data reguler disimpan, sistem memeriksa celah data untuk alat yang sedang aktif mengirim (termasuk alat yang baru pulih), dengan batas mundur default `14` hari (`--backfill-days` / `ARCHIVE_BACKFILL_MAX_DAYS=14`).
  - Status pemeriksaan dicatat di tabel SQLite `backfill_state` dengan jeda ulang 3 jam dan batas 3 kali kosong untuk lubang data internal.
  - Opsi `--backfill-force` memaksa pemeriksaan termasuk alat tidak aktif dan mengabaikan jeda ulang; `--backfill-chunk-stations` mengatur jumlah query per batch.
- Pengiriman WhatsApp 1 bubble per PT dan menu bot (`aturan.py`, `wa_harian.py`, `wa_menu.py`, `kirim_wa.sh`):
  - Setiap PT dikirim dalam satu pesan yang mengelompokkan alat `Tidak kirim data`, `Baterai lemah`, lalu `Kembali normal` (untuk alat yang sebelumnya tercatat bermasalah di tabel snapshot `wa_state` SQLite dan kini pulih per kategori, lengkap dengan waktu mulai normal serta konteks gangguan sebelumnya), dipisahkan garis pemisah solid (`──────────────────────`). Di tiap bagian, alat diurutkan dari kejadian paling lama ke paling baru (pada `Tidak kirim data`, alat `Belum ada data di arsip` diletakkan paling atas). Jika 1 PT punya 0 masalah aktif tetapi ada alat baru pulih, pesan positif tetap dikirim sekali.
  - Kepala pesan memakai tanggal penuh EYD (`27 Desember 2026 pukul 01.37 WIB`), sedangkan baris rincian alat memakai format ringkas `dd/mm/yy HH.MM WIB` (misalnya `07/12/26 05.00 WIB`).
  - `wa_harian.py` mendukung `daftar`, `<PT>`, `<kategori> <PT>` (kompatibel mundur, keluar kode `1` bila 0 masalah dan 0 pulih), serta `catat-terkirim <PT>` yang dipanggil `kirim_wa.sh` setelah semua nomor penerima sukses (tidak dijalankan pada `WA_DRY=1`).
  - `wa_menu.py` mendukung `menu`, `ringkasan`, `perlu-dicek`, `pt [nama]`, `area [nama]`, `zona [PT|area]`, `cek [kata kunci]`, `info`, dan router teks bebas `jawab "<pesan>"`.
- Fitur interaktif:
  - 2 kartu ringkasan distribusi bertumpuk dengan pembulatan Hamilton (`persen_bulat` / `persenBulat`) yang selalu berjumlah `100%` dan baris `Total` eksplisit; filter tambahan (`Perlu dicek`, `Baterai lemah`) dipisahkan di luar blok total.
  - Pencarian, filter, dan pengurutan instan di sisi klien tersinkron ke URL dan tautan Excel.
  - Tooltip adaptif pada setiap sel matriks 24 jam.
  - Laci ringkas cepat (`#station-drawer`) memuat data 3 hari dan grafik mini SVG.
  - Modal pratinjau dan salin WhatsApp (`#wa-modal`) dengan tab `Gabungan`, `Tidak kirim data`, dan `Baterai lemah`, serta pemilih PT yang menampilkan jumlah alat perlu dicek dan alat yang baru kembali normal.
  - Penyegaran JSON langsung dan sakelar muat ulang otomatis 5 menit (mati secara default).
  - Command Palette global (`Ctrl+K` / `Cmd+K` / `/`).
  - 3 tab grafik di halaman detail stasiun (`TMAT & hujan`, `Baterai`, `Jaringan`) dengan ekspor PNG 2x sesuai tema, serta sort dan paginasi tabel jam.
- Bahasa Indonesia polos EYD: sentence case, tanpa tanda pisah em dash pada HTML, tanggal penuh pada judul dan kepala pesan, jam bertitik WIB, desimal koma, dan ejaan baku `kelembapan`.

## Accessibility & Inclusion

- Mode terang default untuk cahaya lapangan dan mode gelap penuh untuk ruangan redup dengan kontras teks terbaca (WCAG AA).
- Status pengiriman, baterai, jaringan, dan zona TMAT selalu disertai label teks eksplisit selain warna.
- Seluruh kontrol interaktif di layar HP (`<= 900px`) memiliki target sentuh minimum `44px`, navigasi keyboard jelas, dan menghormati `prefers-reduced-motion: reduce`.
