#!/usr/bin/env bash
# Kirim pesan "perlu dicek" ke nomor WhatsApp yang diizinkan, satu pesan
# (1 bubble) per PT. Dipanggil cron pukul 07.15 dan 16.15 WIB. WA_DRY=1 untuk uji
# tanpa mengirim. Kalau gagal, kirim notifikasi ke Telegram.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${TMAT_DIR:-$SCRIPT_DIR}"
LOG_PREFIX="$(date '+%Y-%m-%d %H:%M:%S')"
HERMES="${HERMES:-$HOME/.local/bin/hermes}"
HERMES_ENV="${HERMES_ENV:-$HOME/.hermes/.env}"
PY="${PY:-.venv/bin/python}"
WA_JEDA="${WA_JEDA:-2}"
WA_JEDA_JITTER="${WA_JEDA_JITTER:-2}"
WA_RETRY_JEDA="${WA_RETRY_JEDA:-20}"
[[ "$WA_JEDA" =~ ^[0-9]+$ ]] || WA_JEDA=2
[[ "$WA_JEDA_JITTER" =~ ^[0-9]+$ ]] || WA_JEDA_JITTER=0
[[ "$WA_RETRY_JEDA" =~ ^[0-9]+$ ]] || WA_RETRY_JEDA=20

catat_gagal() {
    echo "$LOG_PREFIX GAGAL: $1" >&2
    if [ "${WA_DRY:-0}" = "1" ]; then
        echo "[notifikasi telegram] $1"
        return 0
    fi
    printf 'Gagal kirim laporan TMAT ke WhatsApp pukul %s.\n%s\n' \
        "$(date '+%d/%m/%Y %H:%M') WIB" "$1" \
        | "$HERMES" send --to telegram \
        || echo "$LOG_PREFIX notifikasi Telegram juga gagal" >&2
}

if [ "${WA_DRY:-0}" != "1" ]; then
    LOCK_FILE="${WA_LOCK_FILE:-/tmp/tmat-kirim-wa.lock}"
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
        echo "$LOG_PREFIX proses kirim_wa.sh lain masih berjalan, melewati"
        exit 0
    fi
fi

if [ "${WA_ABAIKAN_BASI:-0}" != "1" ]; then
    KELUAR=0
    CEK_SEGAR="$("$PY" wa_harian.py cek-segar 2>&1)" || KELUAR=$?
    if [ "$KELUAR" != "0" ]; then
        if [ "${WA_DRY:-0}" = "1" ]; then
            echo "$LOG_PREFIX PERINGATAN (dry run): $CEK_SEGAR" >&2
        else
            catat_gagal "Pengiriman WhatsApp ditahan agar tidak mengirim alarm palsu. $CEK_SEGAR"
            exit 1
        fi
    fi
fi

KELUAR=0
DAFTAR_PESAN="$("$PY" wa_harian.py daftar 2>&1)" || KELUAR=$?
if [ "$KELUAR" = "1" ]; then
    # kode 1 berarti memang tidak ada yang perlu dicek, bukan kegagalan
    echo "$LOG_PREFIX tidak ada yang perlu dicek, tidak mengirim"
    exit 0
fi
if [ "$KELUAR" != "0" ]; then
    catat_gagal "Gagal mengambil daftar PT dari wa_harian.py (kode $KELUAR): $DAFTAR_PESAN"
    exit 1
fi

if [ "${WA_DRY:-0}" = "1" ]; then
    while IFS= read -r PT; do
        [ -z "$PT" ] && continue
        echo "=== PT $PT ==="
        "$PY" wa_harian.py "$PT"
    done <<<"$DAFTAR_PESAN"
    exit 0
fi

if [ -n "${WA_NOMOR:-}" ]; then
    DAFTAR="$WA_NOMOR"
else
    RAW_LINE="$(grep -m1 '^WHATSAPP_ALLOWED_USERS=' "$HERMES_ENV" 2>/dev/null || true)"
    DAFTAR="${RAW_LINE#WHATSAPP_ALLOWED_USERS=}"
    DAFTAR="$(printf '%s' "$DAFTAR" | tr -d "\"'\r " | tr ',' ' ')"
fi
read -ra NOMOR_LIST <<<"$DAFTAR"
if [ "${#NOMOR_LIST[@]}" = "0" ] || [ -z "${NOMOR_LIST[0]:-}" ]; then
    catat_gagal "WHATSAPP_ALLOWED_USERS kosong atau tidak ditemukan di $HERMES_ENV"
    exit 1
fi

PT_LIST=()
while IFS= read -r PT; do
    [ -z "$PT" ] && continue
    PT_LIST+=("$PT")
done <<<"$DAFTAR_PESAN"

TOTAL_KIRIM=$(( ${#PT_LIST[@]} * ${#NOMOR_LIST[@]} ))
SUDAH_KIRIM=0
GAGAL=0
for PT in "${PT_LIST[@]}"; do
    KELUAR=0
    TEKS="$("$PY" wa_harian.py "$PT" 2>&1)" || KELUAR=$?
    if [ "$KELUAR" != "0" ]; then
        catat_gagal "Pesan untuk PT $PT gagal dibuat (kode $KELUAR): $TEKS"
        GAGAL=1
        SUDAH_KIRIM=$(( SUDAH_KIRIM + ${#NOMOR_LIST[@]} ))
        continue
    fi
    PT_GAGAL=0
    for NOMOR in "${NOMOR_LIST[@]}"; do
        [ -z "$NOMOR" ] && continue
        SUDAH_KIRIM=$(( SUDAH_KIRIM + 1 ))
        HASIL=""
        TERKIRIM=0
        for COBA in 1 2 3; do
            HASIL="$("$HERMES" send --to "whatsapp:$NOMOR" --json <<<"$TEKS" 2>&1 || true)"
            if printf '%s' "$HASIL" | grep -q '"success": *true'; then
                echo "$LOG_PREFIX terkirim ke $NOMOR (PT $PT, percobaan $COBA)"
                TERKIRIM=1
                break
            fi
            echo "$LOG_PREFIX gagal ke $NOMOR (PT $PT) percobaan $COBA: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-200)" >&2
            [ "$COBA" -lt 3 ] && [ "$WA_RETRY_JEDA" -gt 0 ] && sleep "$WA_RETRY_JEDA"
        done
        if [ "$TERKIRIM" = "0" ]; then
            PT_GAGAL=1
            GAGAL=1
            catat_gagal "Laporan PT $PT gagal dikirim ke $NOMOR setelah 3 percobaan: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-300)"
        fi
        if [ "$SUDAH_KIRIM" -lt "$TOTAL_KIRIM" ] && [ "$WA_JEDA" -gt 0 ]; then
            JEDA_AKTUAL="$WA_JEDA"
            if [ "$WA_JEDA_JITTER" -gt 0 ]; then
                JEDA_AKTUAL=$(( WA_JEDA + (RANDOM % (WA_JEDA_JITTER + 1)) ))
            fi
            sleep "$JEDA_AKTUAL"
        fi
    done
    if [ "$PT_GAGAL" = "0" ]; then
        STATE_ERR=0
        STATE_OUT="$("$PY" wa_harian.py catat-terkirim "$PT" 2>&1)" || STATE_ERR=$?
        if [ "$STATE_ERR" != "0" ]; then
            GAGAL=1
            catat_gagal "Status laporan PT $PT gagal disimpan ke wa_state (kode $STATE_ERR): $STATE_OUT"
        else
            echo "$LOG_PREFIX $STATE_OUT"
        fi
    fi
done
exit $GAGAL
