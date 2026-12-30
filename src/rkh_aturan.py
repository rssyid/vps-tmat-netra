"""Port logika status RKH & Realisasi WM (v6.4.1) dan pembentuk teks WhatsApp.

Membaca data tab Google Sheet hasil Google Sheets API v4 (UNFORMATTED_VALUE +
SERIAL_NUMBER) tanpa mengubah kode Google Apps Script.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from src.wa_routes import normalisasi_no_wa, valid_no_wa_id

WIB = ZoneInfo("Asia/Jakarta")
EPOCH_SHEETS = datetime(1899, 12, 30, tzinfo=WIB)
DASH = "\u2013"
KOL_ABAI = frozenset(
    {"Timestamp", "HK", "ID baris", "ID baris RKH", "Diinput oleh", "Wilayah"}
)

_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_DMY_RE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})")
_TS_DMY_RE = re.compile(
    r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\s+(\d{1,2})[:.](\d{2})(?::(\d{2}))?"
)
_TS_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T\s](\d{1,2})[:.](\d{2})(?::(\d{2}))?"
)


def bersih(val) -> str:
    """Normalisasi nilai sel menjadi string rapi."""
    if val is None or isinstance(val, bool):
        return "TRUE" if val is True else ("FALSE" if val is False else "")
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def serial_ke_datetime(val: int | float) -> datetime:
    """Konversi Google Sheets serial date number ke datetime WIB."""
    return EPOCH_SHEETS + timedelta(days=float(val))


def iso_date(val) -> str:
    """Parse berbagai bentuk tanggal menjadi string yyyy-mm-dd (atau kosong)."""
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, datetime):
        return (val.astimezone(WIB) if val.tzinfo else val).strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, (int, float)) and val > 20000:
        return serial_ke_datetime(val).strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s:
        return ""
    m = _ISO_RE.match(s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = _DMY_RE.match(s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return ""


def parse_timestamp(val) -> datetime | None:
    """Parse Timestamp Google Sheet ke datetime timezone-aware WIB."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, datetime):
        return val.astimezone(WIB) if val.tzinfo else val.replace(tzinfo=WIB)
    if isinstance(val, (int, float)) and val > 20000:
        return serial_ke_datetime(val)
    s = str(val).strip()
    if not s:
        return None
    m = _TS_ISO_RE.match(s)
    if m:
        try:
            return datetime(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                int(m.group(4)),
                int(m.group(5)),
                int(m.group(6) or 0),
                tzinfo=WIB,
            )
        except ValueError:
            return None
    m = _TS_DMY_RE.match(s)
    if m:
        try:
            return datetime(
                int(m.group(3)),
                int(m.group(2)),
                int(m.group(1)),
                int(m.group(4)),
                int(m.group(5)),
                int(m.group(6) or 0),
                tzinfo=WIB,
            )
        except ValueError:
            return None
    iso = iso_date(s)
    if iso:
        try:
            y, mo, d = map(int, iso.split("-"))
            return datetime(y, mo, d, tzinfo=WIB)
        except ValueError:
            return None
    return None


def tgl_pendek(iso: str) -> str:
    """Ubah yyyy-mm-dd ke dd/mm/yyyy."""
    m = _ISO_RE.match(str(iso or ""))
    if not m:
        return str(iso or "")
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"


def sama(a, b) -> bool:
    return bersih(a).lower() == bersih(b).lower()


def nama_kunci(s) -> str:
    return re.sub(r"\s+", " ", bersih(s).lower())


def nama_mirip(a: str, b: str) -> bool:
    """Port namaMirip_ dari Apps Script v6.4.1 (toleransi 1 huruf)."""
    sa = re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", "", str(a or "").lower())).strip()
    sb = re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", "", str(b or "").lower())).strip()
    if not sa or not sb:
        return False
    if sa == sb:
        return True
    if (
        len(sa) < 8
        or len(sb) < 8
        or len(sa.split(" ")) != len(sb.split(" "))
        or abs(len(sa) - len(sb)) > 1
        or sa[0] != sb[0]
    ):
        return False
    i = 0
    limit = min(len(sa), len(sb))
    while i < limit and sa[i] == sb[i]:
        i += 1
    ra = sa[i + 1 :]
    rb = sb[i + 1 :]
    return ra == rb or sa[i:] == rb or ra == sb[i:]


def orang_sama(a: str, b: str) -> bool:
    """Port orangSama_ dari Apps Script v6.4.1."""
    sa = bersih(a).lower()
    sb = bersih(b).lower()
    if not sa or not sb:
        return False
    if sa == sb:
        return True
    x = sa.split()
    y = sb.split()
    if (len(x) == 1 or len(y) == 1) and x[0] == y[0] and len(x[0]) >= 4:
        return True
    return nama_mirip(sa, sb)


def tabel_ke_baris(values: list[list]) -> list[dict]:
    """Ubah array 2D tab Sheet (baris 0 = header) menjadi list dict."""
    if not values or len(values) < 2:
        return []
    headers = [bersih(h) for h in values[0]]
    out: list[dict] = []
    for raw_row in values[1:]:
        if not any(cell not in (None, "") for cell in raw_row):
            continue
        row: dict = {}
        for idx, key in enumerate(headers):
            if not key:
                continue
            row[key] = raw_row[idx] if idx < len(raw_row) else ""
        row["_tgl"] = iso_date(row.get("Tanggal", ""))
        row["_ts"] = parse_timestamp(row.get("Timestamp", ""))
        out.append(row)
    return out


def libur_set(rows_libur: list[dict]) -> set[str]:
    """Port liburSet_ (abaikan baris dengan kolom Abaikan berawalan Y)."""
    hasil: set[str] = set()
    for r in rows_libur:
        tgl = r.get("_tgl") or iso_date(r.get("Tanggal", ""))
        if tgl and not re.match(r"^y", bersih(r.get("Abaikan")), re.I):
            hasil.add(tgl)
    return hasil


def adalah_hari_kerja(d: date, libur: set[str]) -> bool:
    """Hari kerja: Senin-Sabtu kecuali tanggal di tab Hari Libur."""
    return d.weekday() != 6 and d.isoformat() not in libur


def hari_kerja_berikutnya(d: date, libur: set[str]) -> date:
    """Cari hari kerja berikutnya (d+1 s.d. maks 31 hari ke depan)."""
    calon = d + timedelta(days=1)
    for _ in range(31):
        if adalah_hari_kerja(calon, libur):
            return calon
        calon += timedelta(days=1)
    return d + timedelta(days=1)


def tentukan_tanggal_target(sekarang_wib: datetime, libur: set[str]) -> dict:
    """Tentukan tanggal RKH dan Realisasi aktif sesuai jam WIB dan hari libur."""
    lokal = sekarang_wib.astimezone(WIB) if sekarang_wib.tzinfo else sekarang_wib.replace(tzinfo=WIB)
    hari_ini = lokal.date()
    hari_kerja = adalah_hari_kerja(hari_ini, libur)
    iso_real = hari_ini.isoformat()
    if lokal.hour < 12:
        iso_rkh = iso_real
    else:
        iso_rkh = hari_kerja_berikutnya(hari_ini, libur).isoformat()
    return {
        "hari": iso_real,
        "jam": lokal.hour,
        "hari_kerja": hari_kerja,
        "iso_rkh": iso_rkh,
        "iso_real": iso_real,
    }


def baca_pengaturan(values: list[list]) -> dict[str, str]:
    hasil: dict[str, str] = {}
    for row in (values or [])[1:]:
        if not row:
            continue
        k = bersih(row[0]).lower()
        if k:
            hasil[k] = bersih(row[1] if len(row) > 1 else "")
    return hasil


def baca_referensi(values_ref: list[list], values_daftar: list[list]) -> tuple[list[dict], list[dict]]:
    est: list[dict] = []
    for r in (values_ref or [])[1:]:
        estate = bersih(r[1] if len(r) > 1 else "")
        wilayah = bersih(r[2] if len(r) > 2 else "")
        if estate and wilayah:
            est.append(
                {
                    "kode": bersih(r[0] if len(r) > 0 else ""),
                    "estate": estate,
                    "wilayah": wilayah,
                    "region": bersih(r[3] if len(r) > 3 else ""),
                    "nama": bersih(r[4] if len(r) > 4 else ""),
                }
            )
    pic: list[dict] = []
    for r in (values_daftar or [])[1:]:
        nama = bersih(r[7] if len(r) > 7 else "")
        if nama:
            pic.append(
                {
                    "nama": nama,
                    "jabatan": bersih(r[8] if len(r) > 8 else ""),
                    "estate": bersih(r[9] if len(r) > 9 else ""),
                    "wilayah": bersih(r[10] if len(r) > 10 else ""),
                }
            )
    return est, pic


def baca_akses(values: list[list]) -> list[dict]:
    if not values or len(values) < 2:
        return []
    headers = [bersih(h) for h in values[0]]
    idx_wa = next(
        (i for i, h in enumerate(headers) if h.lower() == "no wa"),
        -1,
    )
    out: list[dict] = []
    for r in values[1:]:
        nama = bersih(r[0] if len(r) > 0 else "")
        if not nama:
            break
        wa_raw = r[idx_wa] if (idx_wa > -1 and idx_wa < len(r)) else ""
        out.append(
            {
                "nama": nama,
                "email": bersih(r[1] if len(r) > 1 else "").lower(),
                "peran": bersih(r[2] if len(r) > 2 else ""),
                "lingkup": bersih(r[3] if len(r) > 3 else "") or "Semua",
                "admin": bool(re.match(r"^y", bersih(r[4] if len(r) > 4 else ""), re.I)),
                "verif": bool(re.match(r"^y", bersih(r[6] if len(r) > 6 else ""), re.I)),
                "aktif": iso_date(r[7] if len(r) > 7 else ""),
                "induk": bersih(r[8] if len(r) > 8 else ""),
                "ttd": bersih(r[9] if len(r) > 9 else ""),
                "no_wa": normalisasi_no_wa(wa_raw),
            }
        )
    return out


def baca_wa_rekap_form(values: list[list]) -> list[tuple[str, str]]:
    """Fallback nomor WA dari tab 'Rekap Form Pemetaan' (kolom D nama, kolom M No WA)."""
    hasil: list[tuple[str, str]] = []
    for r in (values or [])[1:]:
        nama = bersih(r[3] if len(r) > 3 else "")
        wa = normalisasi_no_wa(r[12] if len(r) > 12 else "")
        if nama and valid_no_wa_id(wa):
            hasil.append((nama, wa))
    return hasil


def cari_no_wa(
    nama: str,
    akses_list: list[dict],
    rekapf_list: list[tuple[str, str]],
) -> str:
    for a in akses_list:
        if valid_no_wa_id(a.get("no_wa")) and orang_sama(a["nama"], nama):
            return a["no_wa"]
    for rn, rwa in rekapf_list:
        if valid_no_wa_id(rwa) and orang_sama(rn, nama):
            return rwa
    return ""


def _nilai_kode(key: str, val) -> str:
    if key == "Tanggal":
        iso = iso_date(val)
        if iso:
            return iso
    if isinstance(val, datetime):
        return (val.astimezone(WIB) if val.tzinfo else val).strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    return bersih(val)


def hash_baris(baris: list[dict]) -> str:
    """Port hashBaris_ dari Apps Script v6.4.1 (4 hex uppercase awal MD5)."""
    potongan: list[str] = []
    for r in baris:
        kunci = sorted(
            k for k in r.keys() if not k.startswith("_") and k not in KOL_ABAI
        )
        potongan.append("|".join(f"{k}={_nilai_kode(k, r.get(k, ''))}" for k in kunci))
    potongan.sort()
    teks = "\n".join(potongan)
    digest = hashlib.md5(teks.encode("utf-8")).digest()
    return digest[:2].hex().upper()


def _num(val) -> float:
    if val is None or isinstance(val, bool) or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def hitung_progres(
    tab_data: dict[str, list[list]],
    sekarang_wib: datetime,
    area_fallback: str = "THIP",
) -> dict:
    """Hitung status RKH & Realisasi per unit, setara apiProgres v6.4.1."""
    lokal = sekarang_wib.astimezone(WIB) if sekarang_wib.tzinfo else sekarang_wib.replace(tzinfo=WIB)
    pengaturan = baca_pengaturan(tab_data.get("Pengaturan") or [])
    area = pengaturan.get("nama area") or area_fallback or "THIP"

    est, pic = baca_referensi(
        tab_data.get("Referensi") or [],
        tab_data.get("Daftar Form") or [],
    )
    akses = baca_akses(tab_data.get("Akses") or [])
    rekapf = baca_wa_rekap_form(tab_data.get("Rekap Form Pemetaan") or [])
    libur = libur_set(tabel_ke_baris(tab_data.get("Hari Libur") or []))
    target = tentukan_tanggal_target(lokal, libur)
    iso_rkh = target["iso_rkh"]
    iso_real = target["iso_real"]

    rk = tabel_ke_baris(tab_data.get("RKH Kerja") or [])
    rp = tabel_ke_baris(tab_data.get("RKH Project") or [])
    qk = tabel_ke_baris(tab_data.get("Real Kerja") or [])
    qp = tabel_ke_baris(tab_data.get("Real Project") or [])
    verif_rows = tabel_ke_baris(tab_data.get("Verifikasi") or [])
    ttd_rows = tabel_ke_baris(tab_data.get("Tanda Tangan") or [])

    wil_unik: list[str] = []
    reg_w: dict[str, str] = {}
    for e in est:
        w = e["wilayah"]
        if w not in wil_unik:
            wil_unik.append(w)
        reg_w[w] = e["region"]

    def aktif_pada(nama: str, iso: str) -> bool:
        a = next((x for x in akses if orang_sama(x["nama"], nama)), None)
        return a is None or not a["aktif"] or a["aktif"] <= iso

    def koord_region(region: str, iso: str) -> dict | None:
        if not region:
            return None
        return next(
            (
                a
                for a in akses
                if re.search(r"koordinator", a["peran"], re.I)
                and sama(a["lingkup"], region)
                and (not a["aktif"] or a["aktif"] <= iso)
            ),
            None,
        )

    koord_list: list[dict] = []
    for a in akses:
        if re.search(r"koordinator", a["peran"], re.I) and re.match(
            r"^region", a["lingkup"], re.I
        ):
            ws = sorted({e["wilayah"] for e in est if e["region"] == a["lingkup"]})
            induk = next((w for w in ws if sama(w, a["induk"])), ws[0] if ws else "")
            koord_list.append(
                {
                    "nama": a["nama"],
                    "region": a["lingkup"],
                    "induk": induk,
                    "aktif": a["aktif"],
                }
            )

    nama_kpp = [
        p["nama"].lower()
        for p in pic
        if re.search(r"kpp", p["jabatan"], re.I)
        and re.search(r"asisten|krani", p["jabatan"], re.I)
    ]
    pic_w: dict[str, str] = {}
    for p in pic:
        if re.match(r"^wilayah", p["wilayah"], re.I):
            pic_w[p["nama"].lower()] = p["wilayah"]

    def unit_dari(row: dict) -> str:
        asisten = bersih(row.get("Asisten", "")).lower()
        if asisten in nama_kpp or any(orang_sama(k, asisten) for k in nama_kpp):
            return "KPP"
        ko = next((k for k in koord_list if orang_sama(k["nama"], asisten)), None)
        if ko and ko["induk"]:
            return ko["induk"]
        w = bersih(row.get("Wilayah", ""))
        if re.match(r"^wilayah", w, re.I):
            return w
        return pic_w.get(asisten, w)

    def kode_isi_unit(data_name: str, iso: str, unit: str) -> str:
        t_k = rk if data_name == "RKH" else qk
        t_p = rp if data_name == "RKH" else qp
        rows_k = [r for r in t_k if r["_tgl"] == iso and unit_dari(r) == unit]
        rows_p = [r for r in t_p if r["_tgl"] == iso and unit_dari(r) == unit]
        gabung = rows_k + rows_p
        return hash_baris(gabung) if gabung else ""

    def ttd_berlaku(data_name: str, iso: str, peran: str, unit: str) -> dict:
        kandidat = [
            r
            for r in ttd_rows
            if r["_tgl"] == iso
            and bersih(r.get("Data")) == data_name
            and bersih(r.get("Peran")) == peran
            and bersih(r.get("Unit")) == unit
        ]
        if not kandidat:
            return {"ada": False, "berlaku": False}
        kandidat.sort(key=lambda x: x["_ts"] or datetime.min.replace(tzinfo=WIB))
        z = kandidat[-1]
        z_ts = z["_ts"] or datetime.min.replace(tzinfo=WIB)
        if peran in ("Verifikator", "GEM"):
            v_list = [
                x
                for x in verif_rows
                if x["_tgl"] == iso
                and bersih(x.get("Data")) == data_name
                and bersih(x.get("Wilayah")) == unit
                and bersih(x.get("Asisten")) == "(semua)"
            ]
            if v_list:
                v_list.sort(key=lambda x: x["_ts"] or datetime.min.replace(tzinfo=WIB))
                v_last = v_list[-1]
                v_ts = v_last["_ts"] or datetime.min.replace(tzinfo=WIB)
                if re.match(r"^batal", bersih(v_last.get("Peran")), re.I) and v_ts >= z_ts:
                    return {"ada": True, "batal": True, "berlaku": False, "row": z}
        kode_kini = kode_isi_unit(data_name, iso, unit)
        # v6.3.2: tanda tangan Verifikator tetap berlaku walau isi diedit setelah verifikasi
        if peran == "Verifikator":
            return {"ada": True, "berlaku": True, "row": z, "kodeKini": kode_kini}
        return {
            "ada": True,
            "berlaku": bool(kode_kini and kode_kini == bersih(z.get("Kode"))),
            "row": z,
            "kodeKini": kode_kini,
        }

    def daftar_pic_unit(unit: str, iso: str) -> list[dict]:
        if unit == "KPP":
            kandidat = [
                p
                for p in pic
                if re.search(r"kpp", p["jabatan"], re.I)
                and re.search(r"asisten", p["jabatan"], re.I)
            ]
        else:
            kandidat = [
                p
                for p in pic
                if re.match(r"^(asisten|koordinator)", p["jabatan"], re.I)
                and not re.search(r"krani", p["jabatan"], re.I)
                and p["wilayah"] == unit
            ]
        hasil: list[dict] = []
        sudah: set[str] = set()
        for p in kandidat:
            if not aktif_pada(p["nama"], iso):
                continue
            key = nama_kunci(p["nama"])
            if key in sudah:
                continue
            sudah.add(key)
            hasil.append(
                {
                    "nama": p["nama"],
                    "jabatan": p["jabatan"],
                    "no_wa": cari_no_wa(p["nama"], akses, rekapf),
                }
            )
        return hasil

    def ringkas(rows: list[dict], iso: str, data_name: str, renc: list[dict] | None = None) -> list[dict]:
        units = wil_unik + ["KPP"]
        out: list[dict] = []
        for w in units:
            sub = [r for r in rows if r["_tgl"] == iso and unit_dari(r) == w]
            timestamps = [r["_ts"] for r in sub if r["_ts"] is not None]
            akhir = max(timestamps) if timestamps else None
            nama_pengirim: list[str] = []
            for r in sub:
                nm = bersih(r.get("Asisten"))
                if nm and nm not in nama_pengirim:
                    nama_pengirim.append(nm)

            v_list = [
                x
                for x in verif_rows
                if x["_tgl"] == iso
                and bersih(x.get("Data")) == data_name
                and bersih(x.get("Wilayah")) == w
                and bersih(x.get("Asisten")) == "(semua)"
            ]
            vz = None
            if v_list:
                v_list.sort(key=lambda x: x["_ts"] or datetime.min.replace(tzinfo=WIB))
                vz = v_list[-1]

            status = "Terkirim" if sub else "Belum"
            oleh = ""
            if sub and vz and not re.match(r"^batal", bersih(vz.get("Peran")), re.I):
                vz_ts = vz["_ts"]
                if akhir is None or (vz_ts is not None and vz_ts >= akhir):
                    status = "Diverifikasi"
                    oleh = bersih(vz.get("Diverifikasi oleh"))
                else:
                    status = "Diubah"
            if status == "Diubah":
                tv = ttd_berlaku(data_name, iso, "Verifikator", w)
                if tv.get("berlaku"):
                    status = "Diverifikasi"
                    oleh = bersih(tv["row"].get("Nama"))

            if renc is not None:
                p_count = sum(1 for r in renc if r["_tgl"] == iso and unit_dari(r) == w)
                ada_id = sum(1 for r in sub if bersih(r.get("ID baris RKH")))
                if sub and p_count > 0 and ada_id < p_count and status == "Terkirim":
                    status = "Sebagian"

            pics = daftar_pic_unit(w, iso)
            if w == "KPP":
                pj = " / ".join(p["nama"].split()[0] for p in pics if p["nama"])
            else:
                pj = " / ".join(p["nama"] for p in pics if p["nama"])

            koord = ""
            koord_aktif = ""
            if re.match(r"^wilayah", w, re.I) and sub:
                kr = koord_region(reg_w.get(w, ""), iso)
                koord_aktif = kr["nama"] if kr else ""
                tk = ttd_berlaku(data_name, iso, "Koordinator", w)
                if tk.get("berlaku"):
                    koord = bersih(tk["row"].get("Nama"))

            out.append(
                {
                    "unit": w,
                    "region": "Semua" if w == "KPP" else reg_w.get(w, ""),
                    "status": status,
                    "nama": ", ".join(nama_pengirim),
                    "pj": pj,
                    "pics": pics,
                    "jam": akhir.strftime("%H.%M") if akhir else "",
                    "baris": len(sub),
                    "hk": round(sum(_num(r.get("HK")) for r in sub), 2),
                    "oleh": oleh,
                    "koord": koord,
                    "koordAktif": koord_aktif,
                }
            )
        return out

    return {
        "area": area,
        "hari": target["hari"],
        "jam": target["jam"],
        "hari_kerja": target["hari_kerja"],
        "iso_rkh": iso_rkh,
        "iso_real": iso_real,
        "rkh": ringkas(rk, iso_rkh, "RKH"),
        "real": ringkas(qk, iso_real, "Realisasi", rk),
    }


def _cocok_exclude(nama: str, no_wa: str, exclude: list[str] | None) -> bool:
    if not exclude:
        return False
    for item in exclude:
        tok = str(item or "").strip()
        if not tok:
            continue
        digit = normalisasi_no_wa(tok)
        if valid_no_wa_id(digit) and no_wa and digit == no_wa:
            return True
        if orang_sama(tok, nama):
            return True
    return False


def bangun_pengingat_personal(
    progres: dict,
    exclude: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Kelompokkan pengingat (1 bubble gabungan) per PIC aktif yang belum kirim."""
    per_pic: dict[str, dict] = {}

    def tambah(doc_label: str, iso: str, unit_item: dict) -> None:
        if unit_item["status"] != "Belum":
            return
        unit = unit_item["unit"]
        for p in unit_item.get("pics") or []:
            nama = p["nama"]
            wa = p.get("no_wa") or ""
            if _cocok_exclude(nama, wa, exclude):
                continue
            key = nama_kunci(nama)
            entry = per_pic.setdefault(
                key,
                {"nama": nama, "no_wa": wa, "dokumen": [], "units": []},
            )
            if not entry["no_wa"] and wa:
                entry["no_wa"] = wa
            entry["dokumen"].append(f"{doc_label} {unit} ({tgl_pendek(iso)})")
            if unit not in entry["units"]:
                entry["units"].append(unit)

    for u in progres.get("real") or []:
        tambah("Realisasi", progres["iso_real"], u)
    for u in progres.get("rkh") or []:
        tambah("RKH", progres["iso_rkh"], u)

    area = progres["area"]
    tgl_header = tgl_pendek(progres["hari"])
    kirim_list: list[dict] = []
    tanpa_wa: list[dict] = []

    for key, info in per_pic.items():
        if not valid_no_wa_id(info["no_wa"]):
            tanpa_wa.append(
                {
                    "nama": info["nama"],
                    "unit": ", ".join(info["units"]),
                    "dokumen": info["dokumen"],
                }
            )
            continue
        baris_dok = "\n".join(f"- {d}" for d in info["dokumen"])
        teks = (
            f"Pengingat WM {area} ({tgl_header})\n\n"
            f"Halo Pak {info['nama']}, dokumen berikut belum masuk:\n"
            f"{baris_dok}\n\n"
            "Mohon segera diisi sebelum pukul 17.00 WIB. Terima kasih."
        )
        kirim_list.append(
            {
                "target_key": f"{info['no_wa']}|{key}",
                "nomor": info["no_wa"],
                "nama": info["nama"],
                "units": info["units"],
                "dokumen": info["dokumen"],
                "teks": teks,
            }
        )
    return kirim_list, tanpa_wa


def teks_pengingat_rekap(
    progres: dict,
    tanpa_wa: list[dict] | None = None,
) -> str:
    """Format rekap pengingat untuk admin/verifikator (selaras gIngat v6.4.1)."""
    b_r = [u for u in progres.get("rkh") or [] if u["status"] == "Belum"]
    b_q = [u for u in progres.get("real") or [] if u["status"] == "Belum"]
    if not b_r and not b_q:
        return ""

    def format_bagian(items: list[dict], label: str, iso: str) -> str:
        if not items:
            return ""
        baris = [
            f"- {x['unit']}{(' (' + x['pj'] + ')') if x.get('pj') else ''}: {label} {tgl_pendek(iso)} belum masuk"
            for x in items
        ]
        return "\n".join(baris)

    potongan = [
        format_bagian(b_q, "Realisasi", progres["iso_real"]),
        format_bagian(b_r, "RKH", progres["iso_rkh"]),
    ]
    isi = "\n".join(p for p in potongan if p)
    teks = (
        f"Pengingat WM {progres['area']} {tgl_pendek(progres['hari'])}:\n"
        f"{isi}\n"
        "Mohon segera diisi sebelum 17.00 WIB. Terima kasih."
    )
    if tanpa_wa:
        daftar_nama = ", ".join(x["nama"] for x in tanpa_wa)
        teks += (
            f"\n\nCatatan: No. WA belum terisi di tab Akses untuk: {daftar_nama}."
        )
    return teks


def teks_rekap_status(progres: dict, sekarang_wib: datetime) -> str:
    """Format rekap status RKH & Realisasi (selaras rekapWA v6.4.1)."""
    lokal = sekarang_wib.astimezone(WIB) if sekarang_wib.tzinfo else sekarang_wib.replace(tzinfo=WIB)
    jam = lokal.strftime("%H.%M")

    kategori = [
        ("\u23f3 Belum kirim", lambda x: x["status"] == "Belum", True),
        (
            "\U0001f50e Belum diperiksa",
            lambda x: x["status"] != "Belum"
            and bool(re.match(r"^Wilayah", x["unit"]))
            and not x.get("koord")
            and x["status"] != "Diverifikasi",
            False,
        ),
        (
            "\u270f\ufe0f Diubah, perlu verifikasi ulang",
            lambda x: x["status"] == "Diubah",
            False,
        ),
        (
            "\U0001f4e8 Terkirim, belum diverifikasi",
            lambda x: x["status"] in ("Terkirim", "Sebagian"),
            False,
        ),
        (
            "\u2705 Diverifikasi",
            lambda x: x["status"] == "Diverifikasi",
            False,
        ),
    ]

    def grp(items: list[dict]) -> str:
        baris: list[str] = []
        for label, pred, tampil_pj in kategori:
            cocok = [
                x["unit"].replace("Wilayah", "Wil")
                + (f" ({x['pj']})" if (tampil_pj and x.get("pj")) else "")
                for x in items
                if pred(x)
            ]
            if cocok:
                baris.append(f"{label}: {', '.join(cocok)}")
        return "\n".join(baris) if baris else "-"

    return (
        f"*Status RKH & Realisasi WM {progres['area']}*\n"
        f"{tgl_pendek(progres['iso_real'])}, {jam} WIB\n\n"
        f"*RKH {tgl_pendek(progres['iso_rkh'])}*\n"
        f"{grp(progres.get('rkh') or [])}\n\n"
        f"*Realisasi {tgl_pendek(progres['iso_real'])}*\n"
        f"{grp(progres.get('real') or [])}"
    )
