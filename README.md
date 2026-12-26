# TMAT Monitor

Dashboard arsip tinggi muka air tanah (TMAT) per jam untuk 57 alat di perkebunan KPN Plantations (Riau dan Kalimantan Barat). Data diambil dari Grafana Netra360, disimpan ke SQLite, lalu ditampilkan sebagai halaman web ringan tanpa build step dan dikirim sebagai laporan WhatsApp terjadwal.

## Isi

- `serve.py` — dashboard web (Python standar, `ThreadingHTTPServer`) dan pembentuk teks WhatsApp.
- `archive_hourly.py` — ambil data per jam dari Grafana, simpan ke `data/tmat.db`.
- `ekspor.py` — unduh data Excel dari dashboard.
- `wa_harian.py` — cetak teks WhatsApp (gabungan, atau per kategori dan PT).
- `wa_menu.py` — teks menu WhatsApp (`ringkasan`, `info`).
- `kirim_wa.sh` — kirim pesan WhatsApp lewat Hermes, dipanggil cron 07.15 dan 16.15 WIB.
- `src/netra_client.py`, `src/parser.py` — klien Grafana dan parser data.
- `assets/` — font dan grafik.
- `tests/` — tes unit.
- `PRODUCT.md`, `DESIGN.md` — catatan produk dan desain.
- `contoh/tmat.db` — database contoh untuk mencoba dashboard.

## Coba dengan database contoh

`contoh/tmat.db` berisi 500 baris `reading` terbaru, 57 stasiun, dan 79 baris `run`. Ini salinan data asli 26 Desember 2026 tanpa perubahan.

Tanggal tidak digeser. Kalau dibuka beberapa hari kemudian, semua alat akan terbaca "Tidak kirim" karena dibandingkan dengan jam sekarang. Tampilan dan grafik tetap berfungsi.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python serve.py --port 3002 --db contoh/tmat.db
```

Buka http://localhost:3002.

Teks WhatsApp dari database contoh:

```bash
TMAT_DB=contoh/tmat.db .venv/bin/python wa_harian.py
```

## Jalankan dengan data asli

Salin `.env.example` ke `.env`, isi kredensial Grafana (`NETRA_*`), lalu:

```bash
.venv/bin/python archive_hourly.py --hours 3
.venv/bin/python serve.py --port 3002
```

Data tersimpan di `data/tmat.db` (tidak ikut ke git).

Contoh cron:

```
10 * * * * cd /path/ke/tmat-monitor && .venv/bin/python archive_hourly.py --hours 3 >> logs/archive.log 2>&1
15 7,16 * * * /path/ke/tmat-monitor/kirim_wa.sh >> logs/wa.log 2>&1
```

`kirim_wa.sh` membaca daftar nomor dari `WHATSAPP_ALLOWED_USERS` di `~/.hermes/.env` dan memakai `hermes send`. Uji tanpa mengirim:

```bash
WA_DRY=1 bash kirim_wa.sh
```

## Ambang status

- Pengiriman: Aktif (`<= 3 jam`), Terlambat (`3` sampai `24 jam`), Tidak kirim (`> 24 jam`), Tidak ada data.
- Baterai: Lemah (`<= 30%`), Waspada (`31` sampai `50%`), Normal (`> 50%`).
- Jaringan: Baik (`< 150 ms`), Waspada (`150` sampai `500 ms`), Lemah (`> 500 ms`).

## Tes

```bash
.venv/bin/python -m unittest discover -s tests
```
