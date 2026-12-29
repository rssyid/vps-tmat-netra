---
name: Arsip TMAT Netra360
description: Sistem desain Dasbor Operasional CargoRix (mode terang default + mode gelap) untuk halaman arsip TMAT per jam.
colors:
  bg-outer: "#FFFFFF"
  bg-canvas: "#F1F3F3"
  bg-sidebar: "#F9FBFB"
  bg-card: "#FFFFFF"
  bg-subtle: "#F4F6F6"
  border: "#E3E7E8"
  border-strong: "#CFD6D8"
  ink: "#090B0C"
  ink-2: "#374347"
  muted: "#5A6B70"
  primary: "#9DE500"
  primary-hover: "#8FD100"
  primary-ink: "#2B4408"
  ok: "#006B2B"
  ok-dot: "#00A544"
  warn: "#9A4D00"
  warn-dot: "#DD7400"
  danger: "#CC0012"
  danger-dot: "#E40014"
  info: "#005E94"
  dry: "#B43C09"
  dry-bg: "#FFF4ED"
  dry-bar: "#C2410C"
  wet: "#1D4ED8"
  wet-bg: "#EFF6FF"
  wet-bar: "#2563EB"
  ideal-bar: "#CBD4D6"
  kosong-bar: "#E8ECEC"
  dark-outer: "#090B0C"
  dark-canvas: "#22292B"
  dark-card: "#161B1D"
  dark-subtle: "#1E2527"
  dark-ink: "#F9FBFB"
  dark-muted: "#9CA8AB"
  dark-primary: "#80CD00"
  dark-primary-ink: "#0C1800"
  dark-ok: "#05DF72"
  dark-warn: "#FCBB00"
  dark-danger: "#FF6568"
  dark-info: "#00BCFE"
typography:
  page-title:
    fontFamily: "'Mona Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "24px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  section-heading:
    fontFamily: "'Mona Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
  metric-figure:
    fontFamily: "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "28px"
    fontWeight: 600
    lineHeight: 1.1
    fontFeature: "'tnum' 1"
  body:
    fontFamily: "'Mona Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  telemetry:
    fontFamily: "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.4
    fontFeature: "'tnum' 1"
  label:
    fontFamily: "'Mona Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "12px"
    fontWeight: 500
    lineHeight: 1.35
rounded:
  sm: "6px"
  ctl: "12px"
  panel: "16px"
  card: "20px"
  pill: "999px"
---

# Design System: Arsip TMAT Netra360

## Arah Visual

Antarmuka (`serve.py`, `assets/app.css`, `assets/dashboard.js`, `assets/grafik.js`) memakai cangkang **CargoRix** tanpa build step:
- Sidebar kiri mengambang (`248px`, lipat menjadi rail `68px` di desktop via `body.sidebar-collapsed`, dan laci geser off-canvas pada `<= 960px`).
- Kanvas kerja inset membulat (`--bg-canvas`) dengan kartu permukaan bersih (`--bg-card`) dan bilah atas sticky translusen (`60px`).
- Aksen lime elektrik (`--primary`: `#9DE500` terang / `#80CD00` gelap) berpasangan teks gelap (`#2B4408` / `#0C1800`) khusus navigasi aktif dan satu aksi utama.
- Mode terang default agar mudah dibaca di lapangan; mode gelap penuh aktif melalui `[data-theme="dark"]` (tersimpan di `localStorage` kunci `tmat-theme` dengan skrip anti-FOUC).

## Warna dan Tipografi

- **Semantik**: Aktif/baik (`--ok`), terlambat/waspada (`--warn`), tidak kirim/kritis (`--danger`), info/hujan (`--info`), zona kering (`--dry`/`--dry-bg`), sangat dangkal (`--wet`/`--wet-bg`). Status sehat tampil tenang (titik hijau kecil + teks netral) tanpa pil hijau di setiap baris.
- **Font lokal** (`assets/fonts/`): `Mona Sans` variabel (`200 900`, `font-display: swap`) untuk UI dan judul; `JetBrains Mono` (`400`, `600`, `tabular-nums`) untuk angka TMAT, curah hujan, baterai, RTT, IMEI, dan matriks jam.
- **Bahasa**: Bahasa Indonesia polos EYD (sentence case, tanpa em dash, tanggal penuh, jam bertitik WIB, desimal koma, ejaan baku `kelembapan`).

## Komponen Utama

- **Kartu ringkasan interaktif** (`.overview-grid`, 2 kolom): `Status pengiriman` dan `Kondisi gambut (KPN)` dengan batang distribusi bertumpuk (`.stacked-bar`/`.sb-seg`) dan baris rincian yang dapat diklik sebagai filter cepat.
- **Bilah filter dan matriks 24 jam**: Pencarian, filter Area/PT/status/zona/uplink, chip `Hanya perlu dicek`, `Baterai waspada`, dan `Sinyal lemah`, serta pengurutan instan di sisi klien tersinkron ke URL dan tautan ekspor Excel. Chip filter aktif (`.active-filters`) memudahkan penghapusan per kriteria maupun `Hapus semua`. Header matriks sticky 2 baris (`top: 32px` untuk baris kedua).
- **Layar HP (`<= 900px`)**: Matriks berubah menjadi daftar datar 3 kolom (TMAT, baterai, jaringan `ms`) dengan pita 24 ruas warna zona (`.pita-24`). Filter lanjutan terlipat di balik tombol `Filter lanjutan` (`.filter-advanced`). Seluruh tombol, chip, baris filter distribusi (`.dist-row`), select, dan input memiliki tinggi sentuh minimum `44px`, dan input memakai `font-size: 16px` agar iOS Safari tidak melakukan zoom otomatis.
- **Aksesibilitas & keandalan antarmuka**: Skip link (`.skip-link`) ke `#main-content`, banner luring (`#offline-banner`), dan kerangka muat (`.skeleton`) pada laci detail stasiun.
- **Overlay**: Tooltip sel matriks adaptif (`#matriks-tip` dengan `.tip-head`, `.tip-grid`, dan tombol `Ringkasan alat` saat disematkan), laci detail cepat 3 hari (`#station-drawer` dengan `.drawer-kpis` dan grafik SVG mini), modal pratinjau WhatsApp (`#wa-modal` dengan `#wa-preview` setinggi `280px`), dan Command Palette global (`Ctrl+K` / `Cmd+K` / `/`) dengan dukungan ARIA combobox.
- **Grafik 3 tab stasiun (`/stasiun/<imei>`)**: `TMAT & hujan`, `Baterai` (SOC, tegangan, suhu), dan `Jaringan` (RTT ms) dengan garis ambang dinamis dari `aturan.py`, zoom via seret / tombol `+/−` / `Ctrl+gulir`, salin IMEI cepat, tooltip sentuh/kursor, ekspor PNG 2x sesuai tema aktif, serta sort dan paginasi tabel jam.

## Prinsip Jaga Mutu

- Jangan memakai em dash di antarmuka web, warna biru generik untuk semua tombol, atau ikon panah Unicode sebagai pengganti SVG.
- Jaga pemisahan visual antara `Perlu dicek` (merah/amber, masuk laporan WhatsApp) dan indikator perhatian informasional (`Baterai waspada`, `Sinyal lemah` bertanda `.tag-info`).
