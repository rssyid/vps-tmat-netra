---
version: 2
slug: "serve-py"
primary_target: "serve.py"
related_targets: ["assets/app.css", "assets/dashboard.js", "assets/grafik.js", "aturan.py"]
---

# Surface Brief: Arsip TMAT per Jam (serve.py)

- **Scope & Mode:** `serve.py` (halaman `/` matriks 24 jam, `/stasiun/<imei>` detail stasiun, endpoint JSON `/api/matriks.json` dan `/api/stasiun/<imei>.json`), `assets/app.css`, `assets/dashboard.js`, `assets/grafik.js`, dan `aturan.py` sebagai satu sumber aturan bersama `wa_harian.py` serta `wa_menu.py`. Visitor mode: `operate` (code-led).
- **Audience & Job:** Operator kantor (desktop) yang memantau matriks 24 jam seluruh PT, tren grafik 3 tab, dan ekspor Excel, serta teknisi lapangan (HP di bawah cahaya terang maupun ruang gelap) yang mengecek alat bermasalah, memeriksa indikator perhatian, melihat status jaringan serta tren 24 jam, lalu menyalin laporan WhatsApp.
- **Constraints:** Bahasa Indonesia polos EYD (`bahasa-indonesia-plain`, sentence case, tanpa tanda pisah em dash, tanggal penuh, jam bertitik WIB, desimal koma, `kelembapan`), arsitektur Ponytail tanpa build step dan tanpa mengubah `archive_hourly.py` atau `ekspor.py`, satu sumber ambang batas di `aturan.py` (Web, `wa_harian.py`, `wa_menu.py` selalu sepakat), mode terang default untuk keterbacaan lapangan ditambah mode gelap `[data-theme="dark"]`, target sentuh minimal 44px di HP.

## Direction contract

**THESIS:** Dasbor operasional terstruktur bergaya CargoRix dengan sidebar mengambang yang bisa dilipat, bidang kerja inset membulat di atas kanvas netral, aksen lime elektrik `#9DE500` hanya untuk navigasi aktif dan aksi utama, serta dua kartu ringkasan distribusi bertumpuk yang interaktif agar status armada dan zona gambut terbaca dalam satu detik.

**OWN-WORLD:** Mode terang default (`--bg-outer: #FFFFFF`, `--bg-canvas: #F1F3F3`, `--bg-sidebar: #F9FBFB`, `--bg-card: #FFFFFF`, `--border: #E3E7E8`, `--ink: #090B0C`, `--ink-2: #374347`, `--muted: #5A6B70`) dengan dukungan penuh mode gelap (`[data-theme="dark"]`: `--bg-outer: #090B0C`, `--bg-canvas: #22292B`, `--bg-card: #161B1D`, `--ink: #F9FBFB`, `--muted: #9CA8AB`). Aksen utama lime (`--primary: #9DE500` terang, `#80CD00` gelap) berpasangan dengan teks gelap kontras tinggi (`#2B4408` / `#0C1800`). Warna semantik dipakai tegas hanya untuk kondisi nyata: aktif/baik (`#008A38` / `#05DF72`), waspada (`#B85D00` / `#FCBB00`), kritis/tidak kirim (`#CC0012` / `#FF6568`), info/hujan (`#0070AD` / `#00BCFE`), zona kering (`#B43C09` / `#FFF4ED`), dan zona sangat dangkal (`#1D4ED8` / `#EFF6FF`). Tipografi lokal `Mona Sans` (var 200-900) dan `JetBrains Mono` (400, 600, `tabular-nums`).

**STORY:** Operator langsung membaca kesehatan 57 alat dan distribusi zona KPN lewat dua kartu ringkasan interaktif di puncak halaman, menyaring armada secara instan tanpa muat ulang halaman, melompat ke stasiun atau aksi lewat Command Palette (`Ctrl+K`), membuka panel samping cepat untuk melihat grafik mini 3 hari, menyalin pesan WhatsApp terkelompok dari modal pratinjau, lalu mendalami 3 tab grafik di `/stasiun/<imei>`.

**FIRST VIEWPORT:** Sidebar kiri mengambang (248px, dapat dilipat menjadi rail 68px di desktop dan laci geser di HP) dengan merek Arsip TMAT, navigasi utama, filter Area/PT, serta lencana jumlah gangguan; bilah atas sticky translusen 60px dengan breadcrumb, pemicu pencarian cepat `Ctrl+K`, pil status sinkronisasi, sakelar muat ulang otomatis 5 menit, dan tombol ganti tema; diikuti kepala halaman (`<h1>` + lencana langsung), grid 2 kartu distribusi bertumpuk (`Status alat` dan `Kondisi gambut`), daftar `Perlu dicek` yang selaras dengan `aturan.py`, bilah filter lengkap, dan matriks 24 jam.

**INTERACTIVE CAPABILITIES (6 fitur dashboard + 3 tab grafik stasiun):**
1. Kartu ringkasan interaktif dengan batang distribusi bertumpuk horizontal yang memperbarui angka secara langsung dan baris rincian yang dapat diklik sebagai filter cepat.
2. Pencarian, filter (Area, PT, status pengiriman, zona KPN, uplink, hanya perlu dicek, perhatian), dan pengurutan instan di sisi klien tanpa muat ulang halaman, tersinkron ke URL dan tautan ekspor Excel.
3. Tooltip melayang adaptif pada setiap sel jam matriks 24 jam (waktu WIB, TMAT dan zona, hujan, kelembapan tanah, baterai, RTT).
4. Panel samping geser stasiun (`#station-drawer`) yang memuat `/api/stasiun/<imei>.json?hari=3` secara malas dengan KPI ringkas, lencana masalah dan indikator perhatian, serta grafik SVG mini sesuai tema aktif.
5. Modal pratinjau dan salin pesan WhatsApp (`#wa-modal`) dengan tab kategori (`semua`, `tidak_upload`, `baterai`), pemilih PT dari `paket_wa.per_pt`, dan tombol salin cepat dengan cadangan non-HTTPS.
6. Penyegaran JSON langsung (`#btn-refresh`) dan sakelar muat ulang otomatis 5 menit (`#toggle-autorefresh`, mati secara default, tersimpan di `localStorage`).
- Ditambah Command Palette global (`Ctrl+K` / `Cmd+K` / `/`) dan **3 tab grafik stasiun** di `/stasiun/<imei>` (`TMAT & hujan`, `Baterai`, `Jaringan RTT`) yang menggambar ulang otomatis saat tema berganti, lengkap dengan ekspor PNG 2x sesuai tema serta pengurutan dan paginasi tabel jam.

**RULES CONSISTENCY:** `aturan.py` menyatukan 8 ambang batas lingkungan (`ACTIVE_MAX_HOURS`, `LATE_MAX_HOURS`, `BATTERY_LOW_MAX`, `BATTERY_WARN_MAX`, `RTT_GOOD_MAX`, `RTT_WARN_MAX`, `TMAT_DRY_MAX`, `TMAT_SHALLOW_MIN`) serta memisahkan `masalah_alat` (khusus gangguan kirim dan baterai lemah, masuk `Perlu dicek` dan laporan WhatsApp) dari `indikator_perhatian` (baterai waspada dan sinyal lemah, hanya tampil informasional di web).

**FORM:** Dasbor Operasional CargoRix, `seed: none (pinned)`: user pinned redesign mengacu pada `shadcn-nextjs-cargorix-app-template.vercel.app` dengan mode terang default dan mode gelap lengkap.

**FINISH:** unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping asset verified.
