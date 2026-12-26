#!/usr/bin/env bash
# Kirim pesan "perlu dicek" ke nomor WhatsApp yang diizinkan, satu pesan per
# kategori dan PT. Dipanggil cron pukul 07.15 dan 16.15 WIB. WA_DRY=1 untuk uji
# tanpa mengirim. Kalau gagal, kirim notifikasi ke Telegram.
set -euo pipefail

cd /home/ubuntu/tmat-monitor
LOG_PREFIX="$(date '+%Y-%m-%d %H:%M:%S')"
HERMES="/home/ubuntu/.local/bin/hermes"
PY=".venv/bin/python"

catat_gagal() {
    echo "$LOG_PREFIX GAGAL: $1" >&2
    if [ "${WA_DRY:-0}" = "1" ]; then
        echo "[notifikasi telegram] $1"
        return 0
    fi
    printf 'Gagal kirim ringkasan TMAT ke WhatsApp pukul %s.\n%s\n' \
        "$(date '+%d/%m/%Y %H:%M') WIB" "$1" \
        | "$HERMES" send --to telegram \
        || echo "$LOG_PREFIX notifikasi Telegram juga gagal" >&2
}

KELUAR=0
DAFTAR_PESAN="$("$PY" wa_harian.py daftar 2>&1)" || KELUAR=$?
if [ "$KELUAR" = "1" ]; then
    # kode 1 berarti memang tidak ada yang perlu dicek, bukan kegagalan
    echo "$LOG_PREFIX tidak ada yang perlu dicek, tidak mengirim"
    exit 0
fi
if [ "$KELUAR" != "0" ]; then
    catat_gagal "wa_harian.py daftar keluar kode $KELUAR: $DAFTAR_PESAN"
    exit 1
fi

if [ "${WA_DRY:-0}" = "1" ]; then
    while read -r KATEGORI PT; do
        [ -z "$KATEGORI" ] && continue
        echo "=== $KATEGORI $PT ==="
        "$PY" wa_harian.py "$KATEGORI" "$PT"
    done <<<"$DAFTAR_PESAN"
    exit 0
fi

DAFTAR="${WA_NOMOR:-$(grep '^WHATSAPP_ALLOWED_USERS=' /home/ubuntu/.hermes/.env \
    | cut -d= -f2 | tr -d ' ' | tr ',' ' ')}"
read -ra NOMOR_LIST <<<"$DAFTAR"
if [ "${#NOMOR_LIST[@]}" = "0" ]; then
    catat_gagal "WHATSAPP_ALLOWED_USERS kosong"
    exit 1
fi

GAGAL=0
while read -r KATEGORI PT; do
    [ -z "$KATEGORI" ] && continue
    KELUAR=0
    TEKS="$("$PY" wa_harian.py "$KATEGORI" "$PT" 2>&1)" || KELUAR=$?
    if [ "$KELUAR" != "0" ]; then
        catat_gagal "wa_harian.py $KATEGORI $PT keluar kode $KELUAR: $TEKS"
        GAGAL=1
        continue
    fi
    for NOMOR in "${NOMOR_LIST[@]}"; do
        [ -z "$NOMOR" ] && continue
        HASIL=""
        TERKIRIM=0
        for COBA in 1 2 3; do
            HASIL="$("$HERMES" send --to "whatsapp:$NOMOR" --json <<<"$TEKS" 2>&1 || true)"
            if printf '%s' "$HASIL" | grep -q '"success": *true'; then
                echo "$LOG_PREFIX terkirim ke $NOMOR ($KATEGORI $PT, percobaan $COBA)"
                TERKIRIM=1
                break
            fi
            echo "$LOG_PREFIX gagal ke $NOMOR ($KATEGORI $PT) percobaan $COBA: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-200)" >&2
            [ "$COBA" -lt 3 ] && sleep 20
        done
        if [ "$TERKIRIM" = "0" ]; then
            GAGAL=1
            catat_gagal "kirim WhatsApp $KATEGORI $PT ke $NOMOR gagal 3 kali: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-300)"
        fi
    done
done <<<"$DAFTAR_PESAN"
exit $GAGAL
