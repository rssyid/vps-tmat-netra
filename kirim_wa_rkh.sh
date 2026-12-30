#!/usr/bin/env bash
# Kirim notifikasi WhatsApp RKH & Realisasi WM (read-only dari Google Sheets)
# lewat Hermes. Dipanggil cron atau server-monitor (run-wa-schedule.js / Test).
#
# Pemakaian:
#   bash kirim_wa_rkh.sh <pengingat|rekap> [--slot LABEL] [--area AREA] [--paksa] [--abaikan-libur]
#
# Pengaman:
#   RKH_WA_DRY=1                  cetak ke stdout saja, tanpa Hermes & tanpa catat state
#   RKH_WA_OVERRIDE_NOMOR=628...  alihkan seluruh pengingat personal ke nomor uji
#   RKH_WA_TEST_NOMOR=628...      kirim 1 sampel aktual ke nomor uji saja (tanpa catat state)
#   RKH_WA_NO_STATE=1             lewati pencatatan SQLite rkh_wa_log
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${RKH_DIR:-${TMAT_DIR:-$SCRIPT_DIR}}"
LOG_PREFIX="$(date '+%Y-%m-%d %H:%M:%S')"
HERMES="${HERMES:-$HOME/.local/bin/hermes}"
HERMES_ENV="${HERMES_ENV:-$HOME/.hermes/.env}"
if [ -n "${PY:-}" ]; then
    PY_BIN="$PY"
elif [ -x ".venv/bin/python" ]; then
    PY_BIN=".venv/bin/python"
else
    PY_BIN="python3"
fi
RKH_WA_SCRIPT="${RKH_WA_SCRIPT:-rkh_wa.py}"
RKH_WA_JEDA="${RKH_WA_JEDA:-2}"
RKH_WA_JEDA_JITTER="${RKH_WA_JEDA_JITTER:-2}"
RKH_WA_RETRY_JEDA="${RKH_WA_RETRY_JEDA:-20}"
[[ "$RKH_WA_JEDA" =~ ^[0-9]+$ ]] || RKH_WA_JEDA=2
[[ "$RKH_WA_JEDA_JITTER" =~ ^[0-9]+$ ]] || RKH_WA_JEDA_JITTER=0
[[ "$RKH_WA_RETRY_JEDA" =~ ^[0-9]+$ ]] || RKH_WA_RETRY_JEDA=20

catat_gagal() {
    echo "$LOG_PREFIX GAGAL: $1" >&2
    catat_wa "GAGAL: $1" >/dev/null
    if [ "${RKH_WA_DRY:-0}" = "1" ] || [ -n "${RKH_WA_TEST_NOMOR:-}" ]; then
        echo "[notifikasi telegram] $1"
        return 0
    fi
    if [ -x "$HERMES" ]; then
        printf 'Gagal kirim laporan RKH WM ke WhatsApp pukul %s.\n%s\n' \
            "$(date '+%d/%m/%Y %H:%M') WIB" "$1" \
            | "$HERMES" send --to telegram \
            || echo "$LOG_PREFIX notifikasi Telegram juga gagal" >&2
    fi
}

WA_LOG_FILE="${WA_LOG_FILE:-$SCRIPT_DIR/logs/wa.log}"
catat_wa() {
    echo "$LOG_PREFIX $1"
    mkdir -p "$(dirname "$WA_LOG_FILE")"
    printf '%s\n' "$LOG_PREFIX $1" >> "$WA_LOG_FILE"
}

if [ "$#" -lt 1 ]; then
    echo "Pemakaian: $0 <pengingat|rekap> [--slot LABEL] [--area AREA] [--paksa] [--abaikan-libur]" >&2
    exit 2
fi

MODE="$1"
shift
if [ "$MODE" != "pengingat" ] && [ "$MODE" != "rekap" ]; then
    echo "Mode tidak dikenal: $MODE (gunakan pengingat atau rekap)" >&2
    exit 2
fi

EXTRA_ARGS=("$@")

if [ "${RKH_WA_DRY:-0}" != "1" ] && [ -z "${RKH_WA_TEST_NOMOR:-}" ]; then
    LOCK_FILE="${RKH_LOCK_FILE:-/tmp/rkh-kirim-wa.lock}"
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
        echo "$LOG_PREFIX proses kirim_wa_rkh.sh lain masih berjalan, melewati"
        exit 0
    fi
fi

KELUAR=0
ANTREAN_JSON="$(HERMES_ENV="$HERMES_ENV" "$PY_BIN" "$RKH_WA_SCRIPT" rencanakan "$MODE" "${EXTRA_ARGS[@]}" 2>&1)" || KELUAR=$?
if [ "$KELUAR" = "1" ]; then
    echo "$LOG_PREFIX tidak ada pesan RKH WM yang perlu dikirim"
    exit 0
fi
if [ "$KELUAR" != "0" ]; then
    catat_gagal "Gagal menyusun antrean RKH WM (kode $KELUAR): $ANTREAN_JSON"
    exit 1
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/rkh-wa.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

printf '%s' "$ANTREAN_JSON" > "$TMP_DIR/queue.json"
COUNT="$("$PY_BIN" - "$TMP_DIR/queue.json" "$TMP_DIR" << 'PYEOF'
import json, sys
from pathlib import Path

items = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out_dir = Path(sys.argv[2])
for idx, item in enumerate(items):
    (out_dir / f"item_{idx}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    (out_dir / f"text_{idx}.txt").write_text(str(item.get("teks", "")), encoding="utf-8")
print(len(items))
PYEOF
)"

if [ "${COUNT:-0}" -le 0 ]; then
    echo "$LOG_PREFIX antrean kosong, tidak mengirim"
    exit 0
fi

GAGAL=0
for (( i=0; i<COUNT; i++ )); do
    ITEM_FILE="$TMP_DIR/item_${i}.json"
    TEXT_FILE="$TMP_DIR/text_${i}.txt"
    read_field() {
        "$PY_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); v=d.get(sys.argv[2], ""); print("1" if v is True else ("0" if v is False else v))' "$ITEM_FILE" "$1"
    }
    AREA="$(read_field area)"
    JENIS="$(read_field jenis)"
    SLOT="$(read_field slot)"
    TARGET_KEY="$(read_field target_key)"
    NOMOR="$(read_field nomor)"
    NAMA="$(read_field nama)"
    ISO_RKH="$(read_field iso_rkh)"
    ISO_REAL="$(read_field iso_real)"
    HASH="$(read_field hash)"
    NO_STATE="$(read_field no_state)"

    if [ "${RKH_WA_DRY:-0}" = "1" ]; then
        echo "=== [$AREA | $JENIS] -> $NAMA ($NOMOR) ==="
        cat "$TEXT_FILE"
        echo ""
        continue
    fi

    TERKIRIM=0
    HASIL=""
    for COBA in 1 2 3; do
        HASIL="$("$HERMES" send --to "whatsapp:$NOMOR" --json < "$TEXT_FILE" 2>&1 || true)"
        if printf '%s' "$HASIL" | grep -q '"success": *true'; then
            catat_wa "terkirim ke $NOMOR (${WA_TOPIC_ID:-$MODE} | $AREA | $JENIS, percobaan $COBA)"
            TERKIRIM=1
            break
        fi
        catat_wa "gagal ke $NOMOR (${WA_TOPIC_ID:-$MODE} | $AREA | $JENIS) percobaan $COBA: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-200)"
        [ "$COBA" -lt 3 ] && [ "$RKH_WA_RETRY_JEDA" -gt 0 ] && sleep "$RKH_WA_RETRY_JEDA"
    done

    if [ "$TERKIRIM" = "0" ]; then
        GAGAL=1
        catat_gagal "Pesan RKH [$AREA | $JENIS] gagal dikirim ke $NOMOR setelah 3 percobaan: $(printf '%s' "$HASIL" | tr '\n' ' ' | cut -c1-300)"
    elif [ "${RKH_WA_NO_STATE:-0}" != "1" ] && [ -z "${RKH_WA_TEST_NOMOR:-}" ] && [ "$NO_STATE" != "1" ]; then
        STATE_ERR=0
        STATE_OUT="$("$PY_BIN" "$RKH_WA_SCRIPT" catat-terkirim \
            --area "$AREA" \
            --jenis "$JENIS" \
            --slot "$SLOT" \
            --target-key "$TARGET_KEY" \
            --iso-rkh "$ISO_RKH" \
            --iso-real "$ISO_REAL" \
            --hash "$HASH" 2>&1)" || STATE_ERR=$?
        if [ "$STATE_ERR" != "0" ]; then
            GAGAL=1
            catat_gagal "Status WA RKH [$AREA | $JENIS] gagal disimpan (kode $STATE_ERR): $STATE_OUT"
        fi
    fi

    if [ "$((i + 1))" -lt "$COUNT" ] && [ "$RKH_WA_JEDA" -gt 0 ]; then
        JEDA_AKTUAL="$RKH_WA_JEDA"
        if [ "$RKH_WA_JEDA_JITTER" -gt 0 ]; then
            JEDA_AKTUAL=$(( RKH_WA_JEDA + (RANDOM % (RKH_WA_JEDA_JITTER + 1)) ))
        fi
        sleep "$JEDA_AKTUAL"
    fi
done

exit "$GAGAL"
